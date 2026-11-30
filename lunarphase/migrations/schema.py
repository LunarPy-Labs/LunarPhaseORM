from __future__ import annotations

import math
import re
from typing import Any, Dict, Optional, Type

from lunarphase.core.fields import FieldDescriptor, JSONField
from lunarphase.core.model import Model
from lunarphase.db.engine import get_engine

_TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?$")
_MYSQL_NO_SUCH_TABLE = 1146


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
                col_name = r.get("Field") or r.get("field")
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
