from __future__ import annotations

import warnings
from typing import Any, Dict, List, NamedTuple, Set, Tuple, Type

from lunarphase._rust import rust_attr
from lunarphase.core.fields import ForeignKeyField
from lunarphase.core.model import Model
from lunarphase.db.engine import get_engine, on_primary
from lunarphase.migrations.columns import ColumnChange, alter_statements, column_changes, extract_columns, sqlite_rebuild
from lunarphase.migrations.schema import (
    MANAGED_INDEX_PREFIXES,
    ForeignKeySpec,
    IndexSpec,
    SchemaExtractor,
    model_foreign_keys,
    model_indexes,
)

RustSchemaDiffEngine = rust_attr("SchemaDiffEngine")
HAS_RUST_DIFF = RustSchemaDiffEngine is not None


class MigrationWarning(UserWarning):
    """A model change the generated migration cannot apply (see the message)."""


def diff_table(
    table_name: str, fields: Dict[str, Dict[str, Any]], db_columns: Dict[str, str]
) -> Tuple[List[str], List[str]]:
    """Pure-Python twin of the Rust ``SchemaDiffEngine.diff_table``.

    Columns keep model declaration order; downgrade statements are returned in
    reverse order so they undo the upgrade step by step.
    """
    if not db_columns:
        defs = ", ".join(meta["column_ddl"] for meta in fields.values())
        return (
            [f"CREATE TABLE IF NOT EXISTS {table_name} ({defs});"],
            [f"DROP TABLE IF EXISTS {table_name};"],
        )

    upgrade: List[str] = []
    downgrade: List[str] = []
    for name, meta in fields.items():
        if name not in db_columns:
            upgrade.append(f"ALTER TABLE {table_name} ADD COLUMN {meta['add_column_ddl']};")
            downgrade.append(f"ALTER TABLE {table_name} DROP COLUMN {name};")
    for name, db_type in db_columns.items():
        if name not in fields:
            upgrade.append(f"ALTER TABLE {table_name} DROP COLUMN {name};")
            downgrade.append(f"ALTER TABLE {table_name} ADD COLUMN {name} {db_type};")
    downgrade.reverse()
    return upgrade, downgrade


def parents_first(models: List[Type[Model]]) -> List[Type[Model]]:
    """Models ordered so referenced tables come before the tables that reference
    them (stable otherwise; models in a reference cycle keep their order)."""
    included = set(models)
    ordered: List[Type[Model]] = []
    done: Set[Type[Model]] = set()
    visiting: Set[Type[Model]] = set()

    def visit(model: Type[Model]) -> None:
        if model in done or model in visiting:
            return
        visiting.add(model)
        for field in model._fields.values():
            if isinstance(field, ForeignKeyField):
                target = field.target_model
                if target in included and target is not model:
                    visit(target)
        visiting.discard(model)
        done.add(model)
        ordered.append(model)

    for model in models:
        visit(model)
    return ordered


def _add_constraint(table: str, fk: ForeignKeySpec) -> str:
    return (
        f"ALTER TABLE {table} ADD CONSTRAINT {fk.name} FOREIGN KEY ({fk.column}) "
        f"REFERENCES {fk.ref_table} ({fk.ref_column}) ON DELETE {fk.on_delete};"
    )


def _drop_constraint(table: str, fk: ForeignKeySpec, dialect: str) -> str:
    if dialect == "mysql":
        return f"ALTER TABLE {table} DROP FOREIGN KEY {fk.name};"
    return f"ALTER TABLE {table} DROP CONSTRAINT {fk.name};"


def _create_index(table: str, index: IndexSpec) -> str:
    return f"CREATE {'UNIQUE ' if index.unique else ''}INDEX {index.name} ON {table} ({', '.join(index.columns)});"


def _drop_index(table: str, index: IndexSpec, dialect: str) -> str:
    if dialect == "mysql":
        return f"DROP INDEX {index.name} ON {table};"
    return f"DROP INDEX {index.name};"


class MigrationPlan(NamedTuple):
    """The SQL of one migration.

    ``sqlite_rebuilt_tables`` lists SQLite tables the upgrade rebuilds;
    those statements must run with foreign keys off (the runner turns them
    off outside the transaction and checks the tables before committing).
    """

    upgrade: List[str]
    downgrade: List[str]
    sqlite_rebuilt_tables: Tuple[str, ...] = ()


def _describe(changes: List[ColumnChange]) -> str:
    parts = []
    for c in changes:
        what = [w for w, changed in (("type", c.type_changed), ("nullability", c.nullable_changed),
                                     ("default", c.default_changed)) if changed]
        parts.append(f"{c.name} ({', '.join(what)})")
    return ", ".join(parts)


class MigrationDiff:
    @staticmethod
    @on_primary
    async def generate_plan(models: List[Type[Model]]) -> MigrationPlan:
        """The SQL bringing the database to ``models``.

        Order: foreign keys and indexes that go away are dropped first (SQLite
        cannot drop an indexed column, MySQL an index a foreign key needs),
        then tables and columns change (changed columns are altered on
        PostgreSQL and MySQL, rebuilt on SQLite), then new foreign keys are
        added (on PostgreSQL and MySQL; SQLite declares them in the column
        definitions), then new indexes. The downgrade undoes this in reverse.
        """
        engine = get_engine()
        dialect = engine.dialect
        fk_drops_up: List[str] = []
        index_drops_up: List[str] = []
        tables_up: List[str] = []
        alters_up: List[str] = []
        fk_adds_up: List[str] = []
        index_creates_up: List[str] = []
        index_drops_down: List[str] = []  # undo index_creates_up
        fk_drops_down: List[str] = []  # undo fk_adds_up
        alters_down: List[str] = []  # undo alters_up
        tables_down: List[str] = []
        fk_restores_down: List[str] = []  # undo fk_drops_up
        index_restores_down: List[str] = []  # undo index_drops_up
        rebuilt: List[str] = []

        for model_cls in parents_first(list(models)):
            model_schema = SchemaExtractor.extract_from_model(model_cls, dialect)
            table_name = model_schema["table_name"]
            db_columns = (await SchemaExtractor.extract_from_db(table_name))["columns"]
            current = await extract_columns(table_name) if db_columns else {}
            changes = column_changes(model_cls._fields, current, dialect)
            wanted = model_indexes(model_cls)
            present = await SchemaExtractor.extract_indexes(table_name) if db_columns else {}
            model_fks = model_foreign_keys(model_cls)
            db_fks = await SchemaExtractor.extract_foreign_keys(table_name) if db_columns else {}

            if dialect == "sqlite" and db_columns:
                fk_changed = any(
                    (model_fks.get(c) is None) != (db_fks.get(c) is None)
                    or (c in model_fks and c in db_fks and not db_fks[c].same_target(model_fks[c]))
                    for c in set(model_fks) | set(db_fks) if c in db_columns and c in model_cls._fields
                )
                if changes or fk_changed:
                    result, reason = await sqlite_rebuild(
                        table_name, model_cls._fields, current,
                        [_create_index(table_name, index) for index in wanted.values()], set(wanted))
                    if result is not None:
                        up, down = result
                        tables_up.extend(up)
                        tables_down[:0] = down
                        rebuilt.append(table_name)
                        continue
                    warnings.warn(
                        f"{table_name}: changing {_describe(changes) or 'foreign keys'} needs a table rebuild, "
                        f"which is not done because {reason}; the migration does not include it.",
                        MigrationWarning, stacklevel=2,
                    )

            if HAS_RUST_DIFF and RustSchemaDiffEngine is not None:
                up, down = RustSchemaDiffEngine().diff_table(
                    table_name, model_schema["fields"], db_columns, dialect
                )
            else:
                up, down = diff_table(table_name, model_schema["fields"], db_columns)
            tables_up.extend(up)
            # Undo later models first (e.g. drop child tables before parents).
            tables_down[:0] = down

            if dialect != "sqlite":
                for change in changes:
                    up, down = alter_statements(table_name, change, dialect)
                    alters_up.extend(up)
                    alters_down[:0] = down

            for name, index in wanted.items():
                existing_index = present.get(name)
                if existing_index == index:
                    continue
                if existing_index is not None:
                    index_drops_up.append(_drop_index(table_name, existing_index, dialect))
                    index_restores_down.append(_create_index(table_name, existing_index))
                index_creates_up.append(_create_index(table_name, index))
                if db_columns:  # a new table's DROP TABLE removes its indexes
                    index_drops_down.insert(0, _drop_index(table_name, index, dialect))
            for name, existing_index in present.items():
                if name not in wanted and name.startswith(MANAGED_INDEX_PREFIXES):
                    index_drops_up.append(_drop_index(table_name, existing_index, dialect))
                    index_restores_down.append(_create_index(table_name, existing_index))

            if dialect == "sqlite":
                continue  # constraints are part of the column definitions
            for column, fk in model_fks.items():
                existing = db_fks.get(column)
                if existing is not None and existing.same_target(fk):
                    continue
                if existing is not None:
                    fk_drops_up.append(_drop_constraint(table_name, existing, dialect))
                    fk_restores_down.append(_add_constraint(table_name, existing))
                fk_adds_up.append(_add_constraint(table_name, fk))
                fk_drops_down.insert(0, _drop_constraint(table_name, fk, dialect))
            for column, existing in db_fks.items():
                if column not in model_fks:
                    fk_drops_up.append(_drop_constraint(table_name, existing, dialect))
                    fk_restores_down.append(_add_constraint(table_name, existing))

        upgrade = fk_drops_up + index_drops_up + tables_up + alters_up + fk_adds_up + index_creates_up
        downgrade = (index_drops_down + fk_drops_down + alters_down + tables_down
                     + fk_restores_down + index_restores_down)
        return MigrationPlan(upgrade, downgrade, tuple(rebuilt))

    @staticmethod
    async def generate_diff(models: List[Type[Model]]) -> Tuple[List[str], List[str]]:
        """``(upgrade, downgrade)`` of ``generate_plan()``.

        When SQLite tables are rebuilt, both lists are wrapped in
        ``PRAGMA foreign_keys = OFF / ON``, which only takes effect when the
        statements run one by one outside a transaction. ``lunarphase
        migrate`` handles this itself (and checks the foreign keys).
        """
        plan = await MigrationDiff.generate_plan(models)
        if not plan.sqlite_rebuilt_tables:
            return plan.upgrade, plan.downgrade
        off, on = ["PRAGMA foreign_keys = OFF;"], ["PRAGMA foreign_keys = ON;"]
        return off + plan.upgrade + on, off + plan.downgrade + on
