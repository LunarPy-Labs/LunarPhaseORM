from __future__ import annotations

from typing import Any, Dict, List, Tuple, Type

from lunarphase._rust import rust_attr
from lunarphase.core.model import Model
from lunarphase.db.engine import get_engine
from lunarphase.migrations.schema import SchemaExtractor

RustSchemaDiffEngine = rust_attr("SchemaDiffEngine")
HAS_RUST_DIFF = RustSchemaDiffEngine is not None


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


class MigrationDiff:
    @staticmethod
    async def generate_diff(models: List[Type[Model]]) -> Tuple[List[str], List[str]]:
        engine = get_engine()
        dialect = engine.dialect
        upgrade_all: List[str] = []
        downgrade_all: List[str] = []

        for model_cls in models:
            model_schema = SchemaExtractor.extract_from_model(model_cls, dialect)
            table_name = model_schema["table_name"]
            db_schema = await SchemaExtractor.extract_from_db(table_name)

            if HAS_RUST_DIFF:
                up, down = RustSchemaDiffEngine().diff_table(
                    table_name, model_schema["fields"], db_schema["columns"], dialect
                )
            else:
                up, down = diff_table(table_name, model_schema["fields"], db_schema["columns"])
            upgrade_all.extend(up)
            # Undo later models first (e.g. drop child tables before parents).
            downgrade_all[:0] = down

        return upgrade_all, downgrade_all
