"""Pydantic v2 schemas generated from models: ``User.to_pydantic()``.

Three modes cover the usual API shapes:

* ``"read"``   - every field; for responses. Validates model instances
  directly (``from_attributes``), so ``Schema.model_validate(user)`` and
  FastAPI's ``response_model`` work with LunarPhaseORM objects.
* ``"create"`` - for request bodies that create a row: an auto-increment
  primary key is left out (the database generates it).
* ``"update"`` - for partial updates (PATCH): primary keys are left out and
  every field may be omitted; ``model_dump(exclude_unset=True)`` returns
  only the fields the client sent. An explicit ``null`` is accepted only for
  nullable fields.

The ``deleted_at`` column of SoftDeletes models is left out of "create" and
"update" schemas unless named in ``include=``: clients delete and restore
through your endpoints, not by sending the column.

Schemas are cached per model and arguments, so repeated calls return the
same class (one schema in the OpenAPI document, not duplicates).
"""
import re
import weakref
from datetime import datetime
from typing import Any, Dict, FrozenSet, Iterable, Optional, Tuple, Type, Union

from lunarphase.core.fields import (
    BooleanField,
    DateTimeField,
    FieldDescriptor,
    FloatField,
    ForeignKeyField,
    IntegerField,
    JSONField,
    PrimaryKeyField,
    StringField,
)

try:
    import pydantic
except ImportError:  # pragma: no cover - exercised only without the extra
    pydantic = None  # type: ignore[assignment]

MODES = ("read", "create", "update")
_NAME_SUFFIX = {"read": "", "create": "Create", "update": "Update"}

# Checked in order: subclasses before the classes they extend.
_PYTHON_TYPES: Tuple[Tuple[Type[FieldDescriptor], Any], ...] = (
    (PrimaryKeyField, int),
    (IntegerField, int),
    (FloatField, float),
    (BooleanField, bool),
    (DateTimeField, datetime),
    (StringField, str),
    (JSONField, Any),
)
_VARCHAR_RE = re.compile(r"^\s*VARCHAR\s*\(\s*(\d+)\s*\)\s*$", re.IGNORECASE)

# model class -> {arguments: schema}; weak so dropping a model drops its schemas.
_cache: "weakref.WeakKeyDictionary[type, Dict[Tuple[Any, ...], type]]" = weakref.WeakKeyDictionary()


def _require_pydantic() -> None:
    if pydantic is None or int(pydantic.VERSION.split(".")[0]) < 2:
        raise ImportError(
            "Model.to_pydantic() needs Pydantic v2. Install it with 'pip install \"lunarphase-orm[pydantic]\"'."
        )


def python_type(field: FieldDescriptor) -> Any:
    """The Python type of a field's values (``Any`` for JSON and custom fields)."""
    if isinstance(field, ForeignKeyField):
        return python_type(field.target_field)  # the referenced key's type
    for field_cls, py_type in _PYTHON_TYPES:
        if isinstance(field, field_cls):
            return py_type
    return Any


def _field_names(model: Any, value: Optional[Union[str, Iterable[str]]], what: str) -> Optional[FrozenSet[str]]:
    if value is None:
        return None
    names = frozenset([value] if isinstance(value, str) else value)
    unknown = sorted(names - set(model._fields))
    if unknown:
        raise ValueError(f"{model.__name__}.to_pydantic({what}=...): no field(s) named {', '.join(unknown)}")
    return names


def _definition(field: FieldDescriptor, mode: str) -> Tuple[Any, Any]:
    """``(annotation, FieldInfo)`` for ``pydantic.create_model``."""
    annotation = python_type(field)
    if field.nullable and annotation is not Any:
        annotation = Optional[annotation]

    constraints: Dict[str, Any] = {}
    if isinstance(field, StringField):
        match = _VARCHAR_RE.match(field.data_type or "")
        if match:  # the column would reject longer values on MySQL / PostgreSQL
            constraints["max_length"] = int(match.group(1))

    if mode == "update":
        # Omitted fields stay unset; defaults are not validated, so None does
        # not violate a non-nullable annotation, while an explicit null does.
        return annotation, pydantic.Field(None, **constraints)
    if field.primary_key:
        return annotation, pydantic.Field(..., **constraints)
    if field.default is not None:
        default = field.default
        if callable(default) or isinstance(default, (dict, list, set, bytearray)):
            # Fresh value per validation, as for model instances.
            return annotation, pydantic.Field(default_factory=field.get_default, **constraints)
        return annotation, pydantic.Field(default, **constraints)
    if field.nullable:
        return annotation, pydantic.Field(None, **constraints)
    return annotation, pydantic.Field(..., **constraints)


def _included(field: FieldDescriptor, mode: str) -> bool:
    if mode == "update":
        return not field.primary_key
    if mode == "create":
        return not (field.primary_key and getattr(field, "auto_increment", False))
    return True


def model_schema(
    model: Any,
    mode: str = "read",
    *,
    name: Optional[str] = None,
    include: Optional[Union[str, Iterable[str]]] = None,
    exclude: Optional[Union[str, Iterable[str]]] = None,
) -> type:
    """A Pydantic model for ``model``'s fields; see ``Model.to_pydantic()``."""
    _require_pydantic()
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}, got {mode!r}")
    include_names = _field_names(model, include, "include")
    exclude_names = _field_names(model, exclude, "exclude") or frozenset()
    key = (mode, name, include_names, exclude_names)

    per_model = _cache.get(model)
    if per_model is None:
        per_model = _cache[model] = {}
    schema = per_model.get(key)
    if schema is not None:
        return schema

    hidden = getattr(model, "_soft_delete_column", None) if mode != "read" and not include_names else None
    definitions = {
        field_name: _definition(field, mode)
        for field_name, field in model._fields.items()
        if (include_names is None or field_name in include_names)
        and field_name not in exclude_names
        and field_name != hidden
        and _included(field, mode)
    }
    schema = pydantic.create_model(  # type: ignore[call-overload]  # field definitions built dynamically
        name or f"{model.__name__}{_NAME_SUFFIX[mode]}",
        __config__=pydantic.ConfigDict(from_attributes=True),
        __module__=model.__module__,
        **definitions,
    )
    schema.__doc__ = f"{mode.capitalize()} schema generated from {model.__module__}.{model.__name__}."
    per_model[key] = schema
    return schema
