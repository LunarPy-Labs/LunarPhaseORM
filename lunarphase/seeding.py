"""Seeders and model factories, like Laravel's.

A **factory** describes how to build a model instance with test or demo data::

    class UserFactory(Factory[User]):
        model = User

        def definition(self, n: int) -> dict:
            return {"name": f"User {n}", "email": f"user{n}@example.com"}

    user = await UserFactory.create(name="Ada")    # saved; fields override the definition
    users = await UserFactory.create_many(10)
    draft = UserFactory.make()                      # not saved

A **seeder** fills the database; ``lunarphase db:seed`` runs ``DatabaseSeeder``
from the ``seeders/`` directory (see ``lunarphase make:seeder``)::

    class DatabaseSeeder(Seeder):
        async def run(self) -> None:
            await self.call("UserSeeder", "PostSeeder")
"""
from __future__ import annotations

import importlib
import itertools
import os
import re
import sys
import time
from typing import Any, Dict, Generic, Iterator, List, Optional, Type, TypeVar, Union, cast

from lunarphase.core.model import Model
from lunarphase.db.engine import get_engine

M = TypeVar("M", bound=Model)

SEEDERS_DIR = "seeders"
DEFAULT_SEEDER = "DatabaseSeeder"

# Sequence numbers per model, so factories of one model (UserFactory and an
# AdminFactory built on it) never hand out the same number.
_sequences: Dict[type, Iterator[int]] = {}


class Factory(Generic[M]):
    """Builds instances of ``model`` from ``definition()``; subclass it per model."""

    model: Type[M]

    def definition(self, n: int) -> Dict[str, Any]:
        """Field values for the ``n``-th instance (1, 2, 3, ... per model).

        A value may be another factory (class or instance): ``create()``
        creates that row first and stores its primary key, e.g.
        ``"author_id": AuthorFactory``.
        """
        raise NotImplementedError(f"{type(self).__name__} must define definition(self, n)")

    @classmethod
    def reset_sequence(cls) -> None:
        """Start the model's sequence numbers at 1 again (e.g. between tests)."""
        _sequences.pop(cls._model(), None)

    @classmethod
    def _model(cls) -> Type[M]:
        model: Any = getattr(cls, "model", None)
        if not (isinstance(model, type) and issubclass(model, Model)):
            raise TypeError(f"{cls.__name__}.model must be a Model subclass, got {model!r}")
        return cast(Type[M], model)

    @classmethod
    def _attributes(cls, overrides: Dict[str, Any]) -> Dict[str, Any]:
        model = cls._model()
        sequence = _sequences.get(model)
        if sequence is None:
            sequence = _sequences[model] = itertools.count(1)
        values = dict(cls().definition(next(sequence)))
        values.update(overrides)
        unknown = sorted(set(values) - set(model._fields))
        if unknown:
            raise TypeError(f"{cls.__name__}: {model.__name__} has no field(s) {', '.join(unknown)}")
        return values

    @classmethod
    def make(cls, **overrides: Any) -> M:
        """An unsaved instance. Fields whose definition is a factory must be given."""
        values = cls._attributes(overrides)
        pending = [name for name, value in values.items() if _is_factory(value)]
        if pending:
            raise TypeError(
                f"{cls.__name__}.make() does not save, so it cannot create {', '.join(pending)}; "
                "pass a value or use create()"
            )
        return cls._model()(**values)

    @classmethod
    def make_many(cls, count: int, **overrides: Any) -> List[M]:
        return [cls.make(**overrides) for _ in range(_count(count))]

    @classmethod
    async def create(cls, **overrides: Any) -> M:
        """A saved instance (``Model.create()``, so model hooks run)."""
        values = cls._attributes(overrides)
        for name, value in values.items():
            if _is_factory(value):
                related = await value.create()
                values[name] = getattr(related, related._primary_key_name)
        return await cls._model().create(**values)

    @classmethod
    async def create_many(cls, count: int, **overrides: Any) -> List[M]:
        """``count`` saved instances, inserted in one transaction."""
        async with get_engine().transaction():
            return [await cls.create(**overrides) for _ in range(_count(count))]


def _is_factory(value: Any) -> bool:
    return isinstance(value, Factory) or (isinstance(value, type) and issubclass(value, Factory))


def _count(count: Any) -> int:
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError(f"count must be a non-negative integer, got {count!r}")
    return count


class Seeder:
    """Fills the database. Override ``run()``; call other seeders with ``call()``."""

    def __init__(self, seeders: Optional[Dict[str, Type["Seeder"]]] = None):
        #: Seeders known by name (those in the seeders directory, for ``call("Name")``).
        self.seeders: Dict[str, Type[Seeder]] = dict(seeders or {})

    async def run(self) -> None:
        raise NotImplementedError(f"{type(self).__name__} must define async def run(self)")

    async def call(self, *seeders: Union[str, Type["Seeder"]]) -> None:
        """Run other seeders in order, given as classes or by class name."""
        for seeder in seeders:
            await run_seeder(self._resolve(seeder), self.seeders)

    def _resolve(self, seeder: Union[str, Type["Seeder"]]) -> Type["Seeder"]:
        if isinstance(seeder, str):
            found = self.seeders.get(seeder)
            if found is None:
                known = ", ".join(sorted(self.seeders)) or "none"
                raise LookupError(f"no seeder named {seeder!r} (known: {known})")
            return found
        if isinstance(seeder, type) and issubclass(seeder, Seeder):
            return seeder
        raise TypeError(f"expected a Seeder class or name, got {seeder!r}")


async def run_seeder(seeder: Type[Seeder], seeders: Optional[Dict[str, Type[Seeder]]] = None) -> None:
    """Run one seeder, printing its name and duration."""
    name = seeder.__name__
    print(f"Seeding: {name}")
    started = time.perf_counter()
    await seeder(seeders).run()
    print(f"Seeded:  {name} ({(time.perf_counter() - started) * 1000:.0f} ms)")


def load_seeders(directory: str = SEEDERS_DIR) -> Dict[str, Type[Seeder]]:
    """Import every module of ``directory`` (a package, e.g. ``seeders/``) and
    return the Seeder classes they define, by class name.

    The directory's parent goes on ``sys.path``, so seeders and the models they
    import load like the rest of the project (``from seeders.users import ...``).
    """
    path = os.path.abspath(directory)
    if not os.path.isdir(path):
        raise FileNotFoundError(f"no seeders directory {directory!r}; create one with `lunarphase make:seeder`")
    parent, package = os.path.split(path)
    if not package.isidentifier():
        raise ValueError(f"the seeders directory name must be a valid Python identifier, got {package!r}")
    cwd = os.getcwd()
    if cwd not in sys.path:
        sys.path.insert(0, cwd)  # the project's own modules (models, factories)
    if parent in sys.path:
        sys.path.remove(parent)
    sys.path.insert(0, parent)  # first, so this directory wins over others of the same name
    # Import the current files, not modules imported by an earlier call (or
    # another directory of the same name).
    for module_name in [m for m in sys.modules if m == package or m.startswith(package + ".")]:
        del sys.modules[module_name]
    importlib.invalidate_caches()

    found: Dict[str, Type[Seeder]] = {}
    for file_name in sorted(os.listdir(path)):
        stem, extension = os.path.splitext(file_name)
        if extension != ".py" or stem.startswith("_") or not stem.isidentifier():
            continue
        module = importlib.import_module(f"{package}.{stem}")
        for value in vars(module).values():
            if isinstance(value, type) and issubclass(value, Seeder) and value is not Seeder:
                found.setdefault(value.__name__, value)
    return found


def seeder_file_name(class_name: str) -> str:
    """``UserSeeder`` -> ``user_seeder.py``."""
    snake = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", class_name).lower()
    return f"{snake}.py"


SEEDER_TEMPLATE = '''"""{name}: run it with `lunarphase db:seed --class {name}`."""
from lunarphase import Seeder


class {name}(Seeder):
    async def run(self) -> None:
        # await User.create(name="Ada")
        # await UserFactory.create_many(10)
        pass
'''

DATABASE_SEEDER_TEMPLATE = '''"""The seeder `lunarphase db:seed` runs."""
from lunarphase import Seeder


class DatabaseSeeder(Seeder):
    async def run(self) -> None:
        # Run other seeders, in order, by class name:
        # await self.call("UserSeeder", "PostSeeder")
        pass
'''


def make_seeder(name: str, directory: str = SEEDERS_DIR) -> str:
    """Write a new seeder file and return its path."""
    if not name.isidentifier() or not name[0].isupper():
        raise ValueError(f"a seeder name must be a class name such as UserSeeder, got {name!r}")
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, seeder_file_name(name))
    if os.path.exists(path):
        raise FileExistsError(f"{path} already exists")
    template = DATABASE_SEEDER_TEMPLATE if name == DEFAULT_SEEDER else SEEDER_TEMPLATE
    with open(path, "w") as handle:
        handle.write(template.format(name=name))
    return path
