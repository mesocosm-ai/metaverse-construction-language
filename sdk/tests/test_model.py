"""The SDK's model layer is standard-library only: these tests pin that surface."""

from __future__ import annotations

import enum

import pytest

from mcl_sdk.model import BaseModel, ConfigDict, Field, model_validator


class Color(str, enum.Enum):
    RED = "red"


class Inner(BaseModel):
    value: int = 0


class Record(BaseModel):
    name: str
    count: int = 3
    tags: list[str] = Field(default_factory=list)
    inner: Inner = Field(default_factory=Inner)
    color: Color = Color.RED
    optional: str | None = None


def test_defaults_and_factories_are_independent_per_instance() -> None:
    first = Record(name="a")
    second = Record(name="b")
    first.tags.append("x")
    assert second.tags == []
    assert first.inner is not second.inner
    assert first.count == 3 and first.color is Color.RED and first.optional is None


def test_required_field_is_enforced() -> None:
    with pytest.raises(TypeError):
        Record()  # type: ignore[call-arg]


def test_model_dump_recurses_and_converts() -> None:
    dump = Record(name="a", inner=Inner(value=7)).model_dump(mode="json")
    assert dump["inner"] == {"value": 7}
    assert dump["color"] == "red"
    assert dump["tags"] == []


def test_model_dump_excludes_none() -> None:
    assert "optional" not in Record(name="a").model_dump(exclude_none=True)


def test_aliases() -> None:
    class Aliased(BaseModel):
        internal: str = Field("x", alias="external")

    assert Aliased(external="v").internal == "v"
    assert Aliased().model_dump(by_alias=True) == {"external": "x"}


def test_after_validator_runs_and_may_mutate() -> None:
    class Normalized(BaseModel):
        value: str

        @model_validator(mode="after")
        def _normalize(self) -> "Normalized":
            self.value = self.value.strip().lower()
            return self

    assert Normalized(value="  Hello ").value == "hello"


def test_extra_forbid_rejects_unknown_fields() -> None:
    class Strict(BaseModel):
        model_config = ConfigDict(extra="forbid")
        value: int = 0

    with pytest.raises(ValueError):
        Strict(value=1, surprise=2)
    assert Strict(value=1).model_dump() == {"value": 1}


def test_model_validate_and_copy() -> None:
    record = Record.model_validate({"name": "a"})
    assert record.name == "a"
    assert record.model_copy(update={"name": "b"}).name == "b"
    assert record.name == "a"
