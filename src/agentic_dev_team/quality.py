"""Structured model responses for regression testing and approval."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints


NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    decision: Literal["approve", "request_changes"]
    coverage: Literal["approve", "request_changes"]
    feedback: NonEmpty


class RegressionTest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    existing_test: str = ""
    path: str
    code: str
    scenario: NonEmpty


class SourceEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: NonEmpty
    find: str
    replace: str


class SourcePatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    summary: str
    edits: list[SourceEdit]
