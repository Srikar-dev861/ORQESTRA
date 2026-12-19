"""Task type field schema (A6-1) and form validation built from a snapshot (A6-3)."""
import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model, field_validator, model_validator

FIELD_TYPES = ("text", "number", "date", "single_select", "multi_select", "file", "user")


class FieldDef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    label: str = Field(min_length=1, max_length=80)
    type: Literal["text", "number", "date", "single_select", "multi_select", "file", "user"]
    required: bool = False
    default: Any = None
    options: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _check(self):
        if self.type in ("single_select", "multi_select"):
            if not self.options:
                raise ValueError(f"field '{self.key}' needs at least one option")
            if len(set(self.options)) != len(self.options):
                raise ValueError(f"field '{self.key}' has duplicate options")
        elif self.options:
            raise ValueError(f"options are only for select fields ('{self.key}')")
        if self.default not in (None, "", []):
            try:
                _py_value(self, self.default)
            except (ValueError, TypeError) as e:
                raise ValueError(f"default for '{self.key}' is invalid: {e}")
        return self


class FieldSchema(BaseModel):
    fields: list[FieldDef] = Field(max_length=30)

    @field_validator("fields")
    @classmethod
    def _unique(cls, v: list[FieldDef]):
        keys = [f.key for f in v]
        if len(set(keys)) != len(keys):
            raise ValueError("field keys must be unique")
        return v


def _py_value(f: FieldDef, v: Any) -> Any:
    if f.type == "text":
        if not isinstance(v, str) or len(v) > 5000:
            raise ValueError("must be text up to 5000 characters")
        return v
    if f.type == "number":
        if isinstance(v, bool) or not isinstance(v, (int, float, str)):
            raise ValueError("must be a number")
        return float(v) if not isinstance(v, int) else v
    if f.type == "date":
        return dt.date.fromisoformat(str(v)).isoformat()
    if f.type == "single_select":
        if v not in f.options:
            raise ValueError(f"must be one of {f.options}")
        return v
    if f.type == "multi_select":
        if not isinstance(v, list) or any(x not in f.options for x in v):
            raise ValueError(f"must be a list of {f.options}")
        return v
    if f.type in ("file", "user"):
        if not isinstance(v, str):
            raise ValueError("must be an id")
        return v
    raise ValueError("unknown type")


def form_model(snapshot: list[dict]):
    """Pydantic model for one task's form, built from its frozen field schema."""
    fields: dict[str, Any] = {}
    defs = [FieldDef.model_validate(d) for d in snapshot]
    for f in defs:
        fields[f.key] = (Any, ... if f.required else None)
    Model = create_model("TaskForm", __config__=ConfigDict(extra="forbid"), **fields)

    def validate(data: dict) -> dict:
        obj = Model.model_validate(data)
        out, errors = {}, []
        for f in defs:
            v = getattr(obj, f.key)
            if v in (None, "", []):
                if f.required:
                    errors.append({"field": f.key, "message": "this field is required"})
                continue
            try:
                out[f.key] = _py_value(f, v)
            except (ValueError, TypeError) as e:
                errors.append({"field": f.key, "message": str(e)})
        return {"values": out, "errors": errors, "file_fields": [f.key for f in defs if f.type == "file"],
                "user_fields": [f.key for f in defs if f.type == "user"]}
    return validate
