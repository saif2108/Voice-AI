from uuid import uuid4

import pytest

from xymphony_api.structured_data import parse_dataset, query_rows
from xymphony_contracts.datasets import DatasetQuery


def query(data, **kwargs):
    schema, rows = parse_dataset(data, ".csv")
    return query_rows(
        document_id=uuid4(),
        generation_id=uuid4(),
        schema=schema,
        rows=list(enumerate(rows, 1)),
        query=DatasetQuery(**kwargs),
    )


DATA = "id,team,amount\n001,East,12\n002,West,7\n003,East,18\n"


def test_exact_lookup_projection_sort_and_row_identity():
    result = query(DATA, filters=[{"column": "id", "value": "001"}], columns=["amount"])
    assert result.rows == ({"amount": 12},) and result.row_numbers == (1,)
    result = query(DATA, sort_by="amount", descending=True, limit=1)
    assert result.row_numbers == (3,) and result.truncated


@pytest.mark.parametrize(
    "operation,value",
    [("sum", 37), ("average", 37 / 3), ("minimum", 7), ("maximum", 18), ("count", 3)],
)
def test_numeric_operations(operation, value):
    result = query(DATA, operation=operation, aggregate_column="amount")
    assert result.value == value and result.matched_rows == 3
    assert len(result.provenance_sha256) == 64 and result.row_numbers == (1, 2, 3)


def test_grouping_and_typed_rejection():
    assert query(DATA, operation="sum", aggregate_column="amount", group_by="team").value == [
        {"group": "East", "value": 30},
        {"group": "West", "value": 7},
    ]
    with pytest.raises(ValueError, match="type"):
        query(DATA, filters=[{"column": "amount", "value": "12"}])
    with pytest.raises(ValueError, match="unknown column"):
        query(DATA, columns=["DROP TABLE users"])


@pytest.mark.parametrize(
    "content,extension",
    [
        ('[{"a":1,"a":2}]', ".json"),
        ('[{"a":NaN}]', ".json"),
        ('[{"a":{"x":1}}]', ".json"),
        ('[{"a":1},{"a":"x"}]', ".json"),
        ("a,a\n1,2", ".csv"),
        ("a,b\n1", ".csv"),
        ("a\n" + "x" * 4001, ".csv"),
    ],
)
def test_malformed_and_unbounded_data_rejected(content, extension):
    with pytest.raises(ValueError):
        parse_dataset(content, extension)


def test_formula_is_inert_string():
    schema, rows = parse_dataset("a\n=SUM(A1:A3)\n", ".csv")
    assert schema == {"a": "string"} and rows == [{"a": "=SUM(A1:A3)"}]


def test_dataset_tool_nested_filter_schema_resolves_at_root():
    from xymphony_api.dataset_tool import register_dataset_tool
    from xymphony_tools.registry import ToolRegistry
    from xymphony_tools.validation import validate_tool_arguments

    registry = ToolRegistry()
    register_dataset_tool(registry)
    tool = registry.get("query_dataset")
    validate_tool_arguments(
        tool.parameters,
        {
            "document_id": str(uuid4()),
            "query": {"filters": [{"column": "id", "operator": "eq", "value": "A"}]},
        },
    )


def test_dataset_tool_invalid_aggregate_is_safe_actionable_error():
    from xymphony_api.dataset_tool import query_dataset
    from xymphony_contracts.tools import ToolErrorCode
    from xymphony_tools.domain import ToolExecutionContext
    from xymphony_tools.errors import ToolExecutionFailure

    with pytest.raises(ToolExecutionFailure) as raised:
        query_dataset(
            str(uuid4()),
            {"operation": "sum", "aggregate_column": "amount", "columns": ["secret_column"]},
            context=ToolExecutionContext(),
        )
    assert raised.value.error_code == ToolErrorCode.INVALID_ARGUMENTS
    assert "only for select" in raised.value.message
    assert "secret_column" not in raised.value.message
