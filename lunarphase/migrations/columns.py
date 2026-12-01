"""Changed columns: read them back, compare them with the model, alter them.

Types are compared in a normalized form per dialect (SQLite: by type
affinity, the only thing that affects how SQLite stores values), so a
column created by migrations never shows up as changed. Defaults that are
expressions (``CURRENT_TIMESTAMP``, ``nextval(...)``) are never compared.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, NamedTuple, Optional, Set, Tuple

from lunarphase.core.fields import FieldDescriptor
from lunarphase.db.engine import get_engine
from lunarphase.migrations.schema import _TABLE_RE, column_ddl, render_default


class _Expression:
    """A column default that is an SQL expression rather than a literal."""

    def __repr__(self) -> str:
        return "<expression>"


EXPRESSION = _Expression()

_INT_TYPES = ("tinyint", "smallint", "mediumint", "int", "integer", "bigint")
_FLOAT_TYPES = ("float", "double", "decimal", "real", "numeric")


class ColumnInfo(NamedTuple):
    name: str
    type: str  # as the database reports it, usable in DDL
    nullable: bool
    default: Any  # parsed literal, None for no default, or EXPRESSION
    default_sql: Optional[str]  # as the database reports it, usable in DDL
    primary_key: bool


class ColumnChange(NamedTuple):
    name: str
    field: FieldDescriptor
    current: ColumnInfo
    type_changed: bool
    nullable_changed: bool
    default_changed: bool


# --- reading columns back ---------------------------------------------------------

def _literal(text: str) -> Any:
    """A parsed SQL literal, or EXPRESSION."""
    upper = text.upper()
    if upper == "NULL":
        return None
    if upper in ("TRUE", "FALSE"):
        return upper == "TRUE"
    if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
        return text[1:-1].replace("''", "'")
    for convert in (int, float):
        try:
            return convert(text)
        except ValueError:
            pass
    return EXPRESSION


def _pg_default(raw: Optional[str]) -> Any:
    if raw is None:
        return None
    text = re.sub(r"(::[A-Za-z_ ]+(\([\d, ]+\))?(\[\])?)+$", "", raw.strip())  # 'a'::character varying
    while text.startswith("(") and text.endswith(")"):  # (-1)
        text = text[1:-1].strip()
    return _literal(text)


def _mysql_default(raw: Any, data_type: str, extra: str) -> Tuple[Any, Optional[str]]:
    """(parsed value, SQL for a DEFAULT clause) from information_schema."""
    if raw is None:
        return None, None
    text = str(raw)
    if "DEFAULT_GENERATED" in (extra or "").upper():
        sql = text if text.upper().startswith("CURRENT_TIMESTAMP") else f"({text})"
        return EXPRESSION, sql
    kind = data_type.lower()
    if kind in _INT_TYPES:
        return int(text), text
    if kind in _FLOAT_TYPES:
        return float(text), text
    return text, "'" + text.replace("\\", "\\\\").replace("'", "''") + "'"


def _pg_type(row: Dict[str, Any]) -> str:
    data_type, length = row["data_type"], row.get("character_maximum_length")
    if data_type == "character varying":
        return f"VARCHAR({length})" if length else "VARCHAR"
    if data_type == "character":
        return f"CHAR({length})" if length else "CHAR"
    if data_type in ("USER-DEFINED", "ARRAY"):
        return str(row["udt_name"])
    return str(data_type).upper()


async def extract_columns(table_name: str) -> Dict[str, ColumnInfo]:
    """The columns of a live table, by name, in table order ({} if it does not exist)."""
    if not _TABLE_RE.match(table_name):
        raise ValueError(f"Invalid table name: {table_name!r}")
    engine = get_engine()
    dialect = engine.dialect
    columns: Dict[str, ColumnInfo] = {}
    if dialect == "sqlite":
        for r in await engine.fetch_all(f'PRAGMA table_info("{table_name}");'):
            raw = r["dflt_value"]
            columns[r["name"]] = ColumnInfo(
                r["name"], r["type"] or "", not r["notnull"], None if raw is None else _literal(str(raw)), raw, bool(r["pk"]))
    elif dialect == "postgres":
        primary = {r["name"] for r in await engine.fetch_all(
            "SELECT a.attname AS name FROM pg_index ix "
            "JOIN pg_class t ON t.oid = ix.indrelid JOIN pg_namespace n ON n.oid = t.relnamespace "
            "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(ix.indkey) "
            "WHERE ix.indisprimary AND t.relname = ? AND n.nspname = current_schema();", (table_name,))}
        rows = await engine.fetch_all(
            "SELECT column_name, data_type, character_maximum_length, is_nullable, column_default, udt_name "
            "FROM information_schema.columns WHERE table_name = ? AND table_schema = current_schema() "
            "ORDER BY ordinal_position;", (table_name,))
        for r in rows:
            name = r["column_name"]
            columns[name] = ColumnInfo(
                name, _pg_type(r), r["is_nullable"] == "YES", _pg_default(r["column_default"]),
                r["column_default"], name in primary)
    elif dialect == "mysql":
        rows = await engine.fetch_all(
            "SELECT COLUMN_NAME AS name, COLUMN_TYPE AS column_type, DATA_TYPE AS data_type, "
            "IS_NULLABLE AS is_nullable, COLUMN_DEFAULT AS column_default, EXTRA AS extra, COLUMN_KEY AS column_key "
            "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ? "
            "ORDER BY ORDINAL_POSITION;", (table_name,))
        for r in rows:
            default, default_sql = _mysql_default(r["column_default"], str(r["data_type"]), str(r["extra"] or ""))
            columns[r["name"]] = ColumnInfo(
                r["name"], str(r["column_type"]), r["is_nullable"] == "YES", default, default_sql,
                r["column_key"] == "PRI")
    return columns


# --- comparing ---------------------------------------------------------------------

def sqlite_affinity(declared: str) -> str:
    """SQLite's type affinity for a declared column type (section 3.1 of its docs)."""
    t = declared.upper()
    if "INT" in t:
        return "INTEGER"
    if "CHAR" in t or "CLOB" in t or "TEXT" in t:
        return "TEXT"
    if "BLOB" in t or not t:
        return "BLOB"
    if "REAL" in t or "FLOA" in t or "DOUB" in t:
        return "REAL"
    return "NUMERIC"


_PG_ALIASES = {
    "INT": "INTEGER", "INT4": "INTEGER", "SERIAL": "INTEGER", "INT8": "BIGINT", "BIGSERIAL": "BIGINT",
    "INT2": "SMALLINT", "FLOAT8": "DOUBLE PRECISION", "FLOAT4": "REAL", "BOOL": "BOOLEAN",
    "TIMESTAMP WITHOUT TIME ZONE": "TIMESTAMP", "TIMESTAMPTZ": "TIMESTAMP WITH TIME ZONE",
    "CHARACTER VARYING": "VARCHAR",
}
_MYSQL_ALIASES = {"INTEGER": "INT", "REAL": "DOUBLE", "DOUBLE PRECISION": "DOUBLE", "BOOLEAN": "TINYINT(1)", "BOOL": "TINYINT(1)"}


def canonical_type(declared: str, dialect: str) -> str:
    """A comparable form of a column type for ``dialect``."""
    t = re.sub(r"\s+", " ", declared.strip().upper())
    t = re.sub(r"\s*\(\s*", "(", re.sub(r"\s*\)", ")", re.sub(r"\s*,\s*", ",", t)))
    if dialect == "sqlite":
        return sqlite_affinity(t)
    if dialect == "postgres":
        t = re.sub(r"^CHARACTER VARYING", "VARCHAR", t)
        return _PG_ALIASES.get(t, t)
    if dialect == "mysql":
        t = re.sub(r"^(SMALLINT|MEDIUMINT|INT|INTEGER|BIGINT)\(\d+\)", r"\1", t)  # display widths
        t = re.sub(r"^TINYINT\((?!1\))\d+\)", "TINYINT", t)  # but TINYINT(1) is BOOLEAN
        return _MYSQL_ALIASES.get(t, t)
    return t


def model_default(field: FieldDescriptor, dialect: str) -> Any:
    """The column default a field asks for (None: none; Python-side defaults have none)."""
    return None if render_default(field, dialect) is None else field.default


def same_default(wanted: Any, current: Any) -> bool:
    if current is EXPRESSION:
        return True  # leave expression defaults alone
    if wanted is None or current is None:
        return wanted is None and current is None
    if isinstance(wanted, (bool, int, float)) and not isinstance(wanted, str):
        try:
            return float(wanted) == float(current)
        except (TypeError, ValueError):
            return False
    return str(current) == str(wanted)


def column_changes(fields: Dict[str, FieldDescriptor], current: Dict[str, ColumnInfo], dialect: str) -> List[ColumnChange]:
    """Changes to columns present in both the model and the table (primary keys excluded)."""
    changes = []
    for name, field in fields.items():
        info = current.get(name)
        if info is None or field.primary_key or info.primary_key:
            continue
        change = ColumnChange(
            name, field, info,
            type_changed=canonical_type(field.db_type(dialect), dialect) != canonical_type(info.type, dialect),
            nullable_changed=field.nullable != info.nullable,
            default_changed=not same_default(model_default(field, dialect), info.default),
        )
        if change.type_changed or change.nullable_changed or change.default_changed:
            changes.append(change)
    return changes


# --- altering: PostgreSQL and MySQL ------------------------------------------------

def alter_statements(table: str, change: ColumnChange, dialect: str) -> Tuple[List[str], List[str]]:
    """(upgrade, downgrade) statements for one changed column on PostgreSQL or MySQL."""
    field, info, name = change.field, change.current, change.name
    if dialect == "mysql":
        # MODIFY takes the whole column definition.
        old = f"{name} {info.type}{'' if info.nullable else ' NOT NULL'}"
        if info.default_sql is not None:
            old += f" DEFAULT {info.default_sql}"
        return ([f"ALTER TABLE {table} MODIFY COLUMN {column_ddl(name, field, dialect)};"],
                [f"ALTER TABLE {table} MODIFY COLUMN {old};"])
    up: List[str] = []
    down: List[str] = []
    prefix = f"ALTER TABLE {table} ALTER COLUMN {name}"
    if change.type_changed:
        new_type = field.db_type(dialect)
        up.append(f"{prefix} TYPE {new_type} USING {name}::{new_type};")
        down.insert(0, f"{prefix} TYPE {info.type} USING {name}::{info.type};")
    if change.default_changed:
        literal = render_default(field, dialect)
        up.append(f"{prefix} SET DEFAULT {literal};" if literal is not None else f"{prefix} DROP DEFAULT;")
        down.insert(0, f"{prefix} SET DEFAULT {info.default_sql};" if info.default_sql is not None else f"{prefix} DROP DEFAULT;")
    if change.nullable_changed:
        up.append(f"{prefix} {'DROP' if field.nullable else 'SET'} NOT NULL;")
        down.insert(0, f"{prefix} {'SET' if field.nullable else 'DROP'} NOT NULL;")
    return up, down


# --- altering: SQLite table rebuild ------------------------------------------------

REBUILD_PREFIX = "_lunarphase_new_"


async def sqlite_rebuild(
    table: str, fields: Dict[str, FieldDescriptor], current: Dict[str, ColumnInfo],
    index_sql: List[str], model_index_names: Set[str],
) -> Tuple[Optional[Tuple[List[str], List[str]]], Optional[str]]:
    """``((upgrade, downgrade), None)`` rebuilding ``table`` as the model describes,
    or ``(None, reason)`` when it cannot be done safely.

    SQLite's documented procedure (create the new table, copy the rows,
    drop the old table, rename the new one, recreate the indexes). It must
    run with foreign keys off, which the migration runner arranges.
    ``index_sql`` are the model's CREATE INDEX statements; other indexes on
    the table that are not managed (``ix_`` / ``uq_`` or a model's name)
    are recreated as they were, when their columns still exist.
    """
    engine = get_engine()
    rows = await engine.fetch_all(
        "SELECT type, name, sql FROM sqlite_master WHERE tbl_name = ? OR (type = 'view' AND sql LIKE ?);",
        (table, f"%{table}%"))
    if any(r["type"] in ("trigger", "view") for r in rows):
        return None, "triggers or views use the table"
    create_sql = next((r["sql"] for r in rows if r["type"] == "table" and r["name"] == table), None)
    pattern = re.compile(r"^\s*CREATE\s+TABLE\s+(IF\s+NOT\s+EXISTS\s+)?([\"`\[]?)" + re.escape(table) + r"[\"`\]]?", re.I)
    if not create_sql or not pattern.match(create_sql):
        return None, "its CREATE TABLE statement could not be read"
    temp = REBUILD_PREFIX + table

    defs = [column_ddl(name, field, "sqlite", for_add_column=name not in current) for name, field in fields.items()]
    kept = [name for name in fields if name in current]
    hand_made = [
        r["sql"] for r in rows
        if r["type"] == "index" and r["sql"]
        and not r["name"].startswith(("ix_", "uq_")) and r["name"] not in model_index_names
    ]
    upgrade = [
        f"CREATE TABLE {temp} ({', '.join(defs)});",
        f"INSERT INTO {temp} ({', '.join(kept)}) SELECT {', '.join(kept)} FROM {table};",
        f"DROP TABLE {table};",
        f"ALTER TABLE {temp} RENAME TO {table};",
        *index_sql,
        *(sql + ";" for sql in hand_made if _index_columns_exist(sql, fields)),
    ]
    old_indexes = [r["sql"] for r in rows if r["type"] == "index" and r["sql"]]
    restored = [name for name in current if name in fields]
    downgrade = [
        pattern.sub(f"CREATE TABLE {temp}", create_sql, count=1) + ";",
        f"INSERT INTO {temp} ({', '.join(restored)}) SELECT {', '.join(restored)} FROM {table};",
        f"DROP TABLE {table};",
        f"ALTER TABLE {temp} RENAME TO {table};",
        *(sql + ";" for sql in old_indexes),
    ]
    return (upgrade, downgrade), None


def _index_columns_exist(index_sql: str, fields: Dict[str, FieldDescriptor]) -> bool:
    match = re.search(r"\(([^()]*)\)\s*$", index_sql.strip().rstrip(";"))
    if not match:
        return False
    names = [part.strip().split()[0].strip('"`[]') for part in match.group(1).split(",") if part.strip()]
    return all(name in fields for name in names)
