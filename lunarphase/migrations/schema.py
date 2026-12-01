from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Dict, NamedTuple, Optional, Type

from lunarphase.core.fields import FieldDescriptor, ForeignKeyField, JSONField
from lunarphase.core.model import Model
from lunarphase.db.engine import get_engine

_TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?$")
_MYSQL_NO_SUCH_TABLE = 1146
# PostgreSQL truncates identifiers at 63 bytes, MySQL rejects names over 64.
_MAX_CONSTRAINT_NAME = 60
# pg_constraint.confdeltype codes.
_PG_DELETE_ACTIONS = {"a": "NO ACTION", "r": "RESTRICT", "c": "CASCADE", "n": "SET NULL", "d": "SET DEFAULT"}


class ForeignKeySpec(NamedTuple):
    """A single-column FOREIGN KEY constraint."""

    column: str
    ref_table: str
    ref_column: str
    on_delete: str
    name: Optional[str] = None  # constraint name (None for SQLite, which has none)

    def same_target(self, other: "ForeignKeySpec") -> bool:
        return (self.ref_table, self.ref_column, self.on_delete) == (other.ref_table, other.ref_column, other.on_delete)


def foreign_key_name(table: str, column: str) -> str:
    """Deterministic constraint name, shortened with a hash when too long."""
    name = f"fk_{table}_{column}".replace(".", "_")
    if len(name) <= _MAX_CONSTRAINT_NAME:
        return name
    digest = hashlib.sha1(name.encode()).hexdigest()[:8]
    return f"{name[:_MAX_CONSTRAINT_NAME - 9]}_{digest}"


def model_foreign_keys(model_cls: Type[Model]) -> Dict[str, ForeignKeySpec]:
    """The FOREIGN KEY constraints a model declares, by column."""
    table = model_cls.__tablename__
    return {
        name: ForeignKeySpec(name, field.target_table, field.target_column, field.on_delete,
                             foreign_key_name(table, name))
        for name, field in model_cls._fields.items()
        if isinstance(field, ForeignKeyField)
    }


def references_clause(field: ForeignKeyField) -> str:
    return f"REFERENCES {field.target_table} ({field.target_column}) ON DELETE {field.on_delete}"


def render_default(field: FieldDescriptor, dialect: str) -> Optional[str]:
    """SQL literal for a field's static default, or None if it has none.

    Callable and container defaults are applied by Python on insert only.
    """
    default = field.default
    if default is None or callable(default) or isinstance(field, JSONField):
        return None
    if isinstance(default, bool):
        if dialect == "postgres":
            return "TRUE" if default else "FALSE"
        return "1" if default else "0"
    if isinstance(default, int):
        return str(default)
    if isinstance(default, float):
        return repr(default) if math.isfinite(default) else None
    if isinstance(default, str):
        return "'" + default.replace("'", "''") + "'"
    return None


def column_ddl(name: str, field: FieldDescriptor, dialect: str, for_add_column: bool = False) -> str:
    """Column definition used in CREATE TABLE / ALTER TABLE ADD COLUMN."""
    db_type = field.db_type(dialect)
    if field.primary_key and field.auto_increment and db_type.upper() == "INTEGER":
        if dialect == "mysql":
            return f"{name} INT AUTO_INCREMENT PRIMARY KEY"
        if dialect == "postgres":
            return f"{name} SERIAL PRIMARY KEY"
        return f"{name} INTEGER PRIMARY KEY AUTOINCREMENT"

    parts = [name, db_type]
    default_sql = render_default(field, dialect)
    if field.primary_key:
        parts.append("PRIMARY KEY NOT NULL")
    elif not field.nullable and (default_sql is not None or not for_add_column):
        # Adding a NOT NULL column without a default fails on tables that
        # already have rows (always on SQLite), so it is added as nullable.
        parts.append("NOT NULL")
    if default_sql is not None:
        parts.append(f"DEFAULT {default_sql}")
    if dialect == "sqlite" and isinstance(field, ForeignKeyField):
        # SQLite cannot add constraints later (no ALTER TABLE ADD CONSTRAINT),
        # so the reference is part of the column. PostgreSQL and MySQL get
        # separate ALTER TABLE statements (MySQL ignores column REFERENCES).
        parts.append(references_clause(field))
    return " ".join(parts)


class SchemaExtractor:
    """Extracts schema representation from Python Model classes and live DB."""

    @staticmethod
    def extract_from_model(model_cls: Type[Model], dialect: str = "sqlite") -> Dict[str, Any]:
        table_name = model_cls.__tablename__
        fields_meta = {}
        for name, field in model_cls._fields.items():
            fields_meta[name] = {
                "data_type": field.db_type(dialect),
                "nullable": field.nullable,
                "primary_key": field.primary_key,
                "auto_increment": field.auto_increment,
                "default": field.default,
                "default_sql": render_default(field, dialect),
                "column_ddl": column_ddl(name, field, dialect),
                "add_column_ddl": column_ddl(name, field, dialect, for_add_column=True),
            }
        return {"table_name": table_name, "fields": fields_meta}

    @staticmethod
    async def extract_from_db(table_name: str) -> Dict[str, Any]:
        """Live columns of ``table_name`` ({} when the table does not exist).

        Connection or permission errors propagate; treating them as "no table"
        would generate CREATE TABLE statements for tables that already exist.
        """
        if not _TABLE_RE.match(table_name):
            raise ValueError(f"Invalid table name: {table_name!r}")
        engine = get_engine()
        dialect = engine.dialect
        columns: Dict[str, str] = {}

        if dialect == "sqlite":
            rows = await engine.fetch_all(f'PRAGMA table_info("{table_name}");')
            for r in rows:
                columns[r["name"]] = r.get("type") or ""
        elif dialect == "mysql":
            try:
                rows = await engine.fetch_all(f"DESCRIBE `{table_name}`;")
            except Exception as exc:
                if getattr(exc, "args", (None,))[:1] == (_MYSQL_NO_SUCH_TABLE,):
                    rows = []
                else:
                    raise
            for r in rows:
                col_name = str(r.get("Field") or r.get("field"))
                columns[col_name] = r.get("Type") or r.get("type") or "VARCHAR(255)"
        elif dialect == "postgres":
            rows = await engine.fetch_all(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_name = ? AND table_schema = current_schema() "
                "ORDER BY ordinal_position;",
                (table_name,),
            )
            for r in rows:
                columns[r["column_name"]] = r.get("data_type") or "text"
        return {"table_name": table_name, "columns": columns}

    @staticmethod
    async def extract_foreign_keys(table_name: str) -> Dict[str, ForeignKeySpec]:
        """Single-column FOREIGN KEY constraints of a live table, by column ({} if none)."""
        if not _TABLE_RE.match(table_name):
            raise ValueError(f"Invalid table name: {table_name!r}")
        engine = get_engine()
        dialect = engine.dialect
        found: Dict[str, ForeignKeySpec] = {}

        if dialect == "sqlite":
            rows = await engine.fetch_all(f'PRAGMA foreign_key_list("{table_name}");')
            columns_per_fk: Dict[Any, int] = {}
            for r in rows:
                columns_per_fk[r["id"]] = columns_per_fk.get(r["id"], 0) + 1
            for r in rows:
                if columns_per_fk[r["id"]] == 1:  # composite keys are not managed
                    found[r["from"]] = ForeignKeySpec(
                        r["from"], r["table"], r["to"], (r["on_delete"] or "NO ACTION").upper())
        elif dialect == "postgres":
            rows = await engine.fetch_all(
                "SELECT con.conname AS name, att.attname AS column_name, ref.relname AS ref_table, "
                "refatt.attname AS ref_column, con.confdeltype::text AS on_delete "  # "char": bytes in asyncpg
                "FROM pg_constraint con "
                "JOIN pg_class rel ON rel.oid = con.conrelid "
                "JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace "
                "JOIN pg_class ref ON ref.oid = con.confrelid "
                "JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = con.conkey[1] "
                "JOIN pg_attribute refatt ON refatt.attrelid = con.confrelid AND refatt.attnum = con.confkey[1] "
                "WHERE con.contype = 'f' AND rel.relname = ? AND nsp.nspname = current_schema() "
                "AND array_length(con.conkey, 1) = 1;",
                (table_name,),
            )
            for r in rows:
                action = _PG_DELETE_ACTIONS.get(str(r["on_delete"]), str(r["on_delete"]))
                found[r["column_name"]] = ForeignKeySpec(
                    r["column_name"], r["ref_table"], r["ref_column"], action, r["name"])
        elif dialect == "mysql":
            rows = await engine.fetch_all(
                "SELECT k.CONSTRAINT_NAME AS name, k.COLUMN_NAME AS column_name, "
                "k.REFERENCED_TABLE_NAME AS ref_table, k.REFERENCED_COLUMN_NAME AS ref_column, "
                "r.DELETE_RULE AS on_delete, "
                "(SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE k2 "
                " WHERE k2.CONSTRAINT_SCHEMA = k.CONSTRAINT_SCHEMA AND k2.TABLE_NAME = k.TABLE_NAME "
                " AND k2.CONSTRAINT_NAME = k.CONSTRAINT_NAME) AS column_count "
                "FROM information_schema.KEY_COLUMN_USAGE k "
                "JOIN information_schema.REFERENTIAL_CONSTRAINTS r "
                "ON r.CONSTRAINT_SCHEMA = k.CONSTRAINT_SCHEMA AND r.CONSTRAINT_NAME = k.CONSTRAINT_NAME "
                "AND r.TABLE_NAME = k.TABLE_NAME "
                "WHERE k.TABLE_SCHEMA = DATABASE() AND k.TABLE_NAME = ? AND k.REFERENCED_TABLE_NAME IS NOT NULL;",
                (table_name,),
            )
            for r in rows:
                if int(r["column_count"]) == 1:
                    found[r["column_name"]] = ForeignKeySpec(
                        r["column_name"], r["ref_table"], r["ref_column"], str(r["on_delete"]).upper(), r["name"])
        return found
