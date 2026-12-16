"""Helpers shared by the web framework integrations."""
from typing import Any, Dict, Optional, Type, TypeVar

from lunarphase.core.uow import UnitOfWork, current_unit_of_work

M = TypeVar("M")


def require_unit_of_work(setup_hint: str) -> UnitOfWork:
    """The current request's unit of work, or a RuntimeError naming the missing setup."""
    uow = current_unit_of_work()
    if uow is None:
        raise RuntimeError(f"No unit of work for this request: {setup_hint}.")
    return uow


async def find_by_pk(model: Type[M], pk: Any) -> Optional[M]:
    """The ``model`` row whose primary key is ``pk``, or None."""
    return await model.where(**{model._primary_key_name: pk}).first()  # type: ignore[attr-defined]


def not_found_detail(model: type, detail: Optional[str]) -> str:
    return detail or f"{model.__name__} not found"


def model_to_dict(instance: Any) -> Dict[str, Any]:
    """Field values of a model instance (fields that were not loaded are None)."""
    values = instance.__dict__
    return {name: values.get(name) for name in instance._field_names}
