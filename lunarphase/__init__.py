"""
LunarPhaseORM: Smart, Async-Native, High-Performance Python & Rust Object-Relational Mapper
"""

from __future__ import annotations

from lunarphase.core.model import Model, ModelBase, SoftDeletes
from lunarphase.core.fields import (
    FieldDescriptor,
    PrimaryKeyField,
    ForeignKeyField,
    Index,
    IntegerField,
    StringField,
    FloatField,
    BooleanField,
    DateTimeField,
    JSONField,
)
from lunarphase.core.ast import Count, Sum, Avg, Min, Max, Raw, and_, or_, not_
from lunarphase.core.relations import HasMany, BelongsTo, BelongsToMany, HasOne
from lunarphase.core.uow import UnitOfWork, IdentityMap
from lunarphase.db.engine import (
    DatabaseEngine, create_engine, set_engine, get_engine, SQLiteEngine, MySQLEngine, PostgresEngine,
)
from lunarphase.query.builder import QueryBuilder, CompoundQuery, CTE
from lunarphase.query.batcher import DeferredAutoBatcher
from lunarphase.migrations.runner import MigrationRunner
from lunarphase.seeding import Factory, Seeder

__version__ = "0.2.0"
__all__ = [
    "Model",
    "ModelBase",
    "SoftDeletes",
    "FieldDescriptor",
    "PrimaryKeyField",
    "ForeignKeyField",
    "Index",
    "IntegerField",
    "StringField",
    "FloatField",
    "BooleanField",
    "DateTimeField",
    "JSONField",
    "Count",
    "Sum",
    "Avg",
    "Min",
    "Max",
    "Raw",
    "and_",
    "or_",
    "not_",
    "HasMany",
    "BelongsTo",
    "HasOne",
    "BelongsToMany",
    "UnitOfWork",
    "IdentityMap",
    "create_engine",
    "set_engine",
    "get_engine",
    "DatabaseEngine",
    "SQLiteEngine",
    "MySQLEngine",
    "PostgresEngine",
    "QueryBuilder",
    "CompoundQuery",
    "CTE",
    "DeferredAutoBatcher",
    "MigrationRunner",
    "Factory",
    "Seeder",
]
