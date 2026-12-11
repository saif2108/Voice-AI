"""Bounded safe parsing and typed relational-data operations without eval/SQL."""

import csv
import json
import math
import operator
from collections import defaultdict
from hashlib import sha256
from io import StringIO
from typing import Any, Literal, cast
from uuid import UUID

from pydantic import JsonValue

from xymphony_contracts.datasets import DatasetQuery, DatasetResult

MAX_ROWS = 10000
MAX_COLUMNS = 32
MAX_CELL = 4000
DataType = Literal["string", "number", "boolean", "null"]


def parse_dataset(
    content: str, extension: str
) -> tuple[dict[str, DataType], list[dict[str, JsonValue]]]:
    if len(content.encode()) > 2 * 1024 * 1024:
        raise ValueError("Dataset exceeds 2 MB")
    if extension == ".csv":
        reader = csv.reader(StringIO(content), strict=True)
        columns = next(reader, [])
        rows = []
        for index, values in enumerate(reader):
            if index >= MAX_ROWS or len(values) != len(columns):
                raise ValueError("CSV row limit or column count is invalid")
            rows.append(dict(zip(columns, (_csv_value(v) for v in values), strict=True)))
    elif extension == ".json":

        def pairs(values: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
            result = dict(values)
            if len(result) != len(values):
                raise ValueError("Duplicate JSON keys")
            return result

        rows = json.loads(
            content,
            object_pairs_hook=pairs,
            parse_constant=lambda _v: (_ for _ in ()).throw(ValueError("Nonfinite number")),
        )
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            raise ValueError("JSON must be a nonempty array of flat objects")
        columns = list(rows[0])
    else:
        raise ValueError("Dataset must be CSV or JSON")
    if not rows or len(rows) > MAX_ROWS or not 1 <= len(columns) <= MAX_COLUMNS:
        raise ValueError("Dataset row/column limits exceeded")
    if len(set(columns)) != len(columns) or any(
        not isinstance(c, str) or not c.strip() or len(c) > 64 or "\x00" in c for c in columns
    ):
        raise ValueError("Invalid or duplicate column names")
    schema: dict[str, DataType] = dict.fromkeys(columns, "null")
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(columns):
            raise ValueError("Rows must have identical columns")
        for key, value in row.items():
            kind: DataType
            if value is None:
                continue
            if isinstance(value, bool):
                kind = "boolean"
            elif isinstance(value, (int, float)) and math.isfinite(value) and abs(value) <= 1e100:
                kind = "number"
            elif isinstance(value, str) and len(value) <= MAX_CELL and "\x00" not in value:
                # Strings, including formula-like strings, remain inert data.
                kind = "string"
            else:
                raise ValueError("Only bounded scalar cells are supported")
            if schema[key] not in {"null", kind}:
                raise ValueError("Mixed column types are unsupported")
            schema[key] = kind
    return schema, rows


def _csv_value(value: str) -> JsonValue:
    if len(value) > MAX_CELL or "\x00" in value:
        raise ValueError("Invalid cell")
    if not value:
        return None
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    # Keep identifiers with leading zeroes as strings.
    import re

    if re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?", value):
        number = float(value) if "." in value else int(value)
        if not math.isfinite(number) or abs(number) > 1e100:
            raise ValueError("Numeric cell exceeds bounds")
        return number
    return value


def query_rows(
    *,
    document_id: UUID,
    generation_id: UUID,
    schema: dict[str, DataType],
    rows: list[tuple[int, dict[str, JsonValue]]],
    query: DatasetQuery,
) -> DatasetResult:
    columns = (
        *query.columns,
        *(f.column for f in query.filters),
        *(c for c in (query.aggregate_column, query.group_by, query.sort_by) if c),
    )
    if any(c not in schema for c in columns):
        raise ValueError("Query references an unknown column")
    if query.operation not in {"select", "count"}:
        assert query.aggregate_column is not None
        if schema[query.aggregate_column] != "number":
            raise ValueError("Aggregation requires a numeric column")
    for f in query.filters:
        kind = (
            "null"
            if f.value is None
            else (
                "boolean"
                if isinstance(f.value, bool)
                else "number"
                if isinstance(f.value, (int, float))
                else "string"
            )
        )
        if kind != "null" and schema[f.column] != kind:
            raise ValueError("Filter value does not match the column type")
        if f.operator not in {"eq", "ne"} and kind not in {"string", "number"}:
            raise ValueError("Ordered comparison requires a string or number")

    def matches(row: dict[str, JsonValue]) -> bool:
        for f in query.filters:
            v = row[f.column]
            if f.operator == "eq" and v != f.value:
                return False
            if f.operator == "ne" and v == f.value:
                return False
            if f.operator not in {"eq", "ne"}:
                if v is None:
                    return False
                if not {
                    "lt": operator.lt,
                    "lte": operator.le,
                    "gt": operator.gt,
                    "gte": operator.ge,
                }[f.operator](cast(Any, v), cast(Any, f.value)):
                    return False
        return True

    selected = [(n, row) for n, row in rows if matches(row)]
    numbers = [n for n, _ in selected]
    digest = sha256(json.dumps(numbers, separators=(",", ":")).encode()).hexdigest()
    base: dict[str, Any] = dict(
        document_id=document_id,
        generation_id=generation_id,
        schema_types=schema,
        operation=query.operation,
        matched_rows=len(selected),
        provenance_sha256=digest,
    )
    if query.operation == "select":
        if query.sort_by:
            sort_by = query.sort_by
            selected.sort(
                key=lambda entry: (entry[1][sort_by] is None, cast(Any, entry[1][sort_by])),
                reverse=query.descending,
            )
        page = selected[query.offset : query.offset + query.limit]
        return DatasetResult(
            **base,
            rows=tuple({c: row[c] for c in query.columns or schema} for _, row in page),
            row_numbers=tuple(n for n, _ in page),
            truncated=query.offset + len(page) < len(selected),
        )

    def aggregate(group: list[tuple[int, dict[str, JsonValue]]]) -> JsonValue:
        if query.operation == "count":
            return len(group)
        assert query.aggregate_column is not None
        values = [
            cast(int | float, r[query.aggregate_column])
            for _, r in group
            if r[query.aggregate_column] is not None
        ]
        if not values:
            return None
        if query.operation == "sum":
            total = sum(values)
        elif query.operation == "average":
            total = sum(values) / len(values)
        elif query.operation == "minimum":
            total = min(values)
        else:
            total = max(values)
        if not math.isfinite(total):
            raise ValueError("Aggregate exceeds numeric bounds")
        return total

    value: JsonValue
    if query.group_by:
        groups: dict[str, list[tuple[int, dict[str, JsonValue]]]] = defaultdict(list)
        for number, row in selected:
            groups[json.dumps(row[query.group_by], ensure_ascii=False)].append((number, row))
        if len(groups) > 100:
            raise ValueError("Grouping exceeds 100 groups")
        value = [
            {"group": json.loads(key), "value": aggregate(group)}
            for key, group in sorted(groups.items())
        ]
    else:
        value = aggregate(selected)
    return DatasetResult(
        **base, value=value, row_numbers=tuple(numbers[:100]), truncated=len(numbers) > 100
    )
