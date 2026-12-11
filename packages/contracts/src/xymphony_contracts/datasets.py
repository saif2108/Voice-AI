"""Restricted data operations, never SQL or uploaded expressions."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class DataFilter(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    column: str = Field(min_length=1, max_length=64)
    operator: Literal["eq", "ne", "lt", "lte", "gt", "gte"] = "eq"
    value: str | int | float | bool | None


class DatasetQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    filters: tuple[DataFilter, ...] = Field(default=(), max_length=8)
    columns: tuple[str, ...] = Field(default=(), max_length=32)
    operation: Literal["select", "count", "sum", "average", "minimum", "maximum"] = "select"
    aggregate_column: str | None = Field(default=None, max_length=64)
    group_by: str | None = Field(default=None, max_length=64)
    sort_by: str | None = Field(default=None, max_length=64)
    descending: bool = False
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10000)

    @model_validator(mode="after")
    def valid_operation(self) -> "DatasetQuery":
        if self.operation not in {"select", "count"} and self.aggregate_column is None:
            raise ValueError("Numeric aggregation requires a column")
        if self.operation == "select" and self.group_by is not None:
            raise ValueError("Grouping requires an aggregation")
        if self.operation != "select" and (self.offset or self.sort_by or self.columns):
            raise ValueError("Projection, sorting and offset apply only to select")
        return self


class DatasetResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    document_id: UUID
    generation_id: UUID
    schema_types: dict[str, Literal["string", "number", "boolean", "null"]]
    operation: str
    matched_rows: int
    rows: tuple[dict[str, JsonValue], ...] = ()
    # Each selected record carries its stable one-based row identity; aggregates
    # carry a bounded list/digest describing every contributing row.
    row_numbers: tuple[int, ...] = ()
    provenance_sha256: str
    value: JsonValue = None
    truncated: bool = False
