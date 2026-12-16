"""SQL logging: create_engine(url, echo=True) and the ``lunarphase.sql`` logger.

Runs on SQLite, plus MySQL / PostgreSQL when LUNARPHASE_TEST_*_URL is set
(the logged SQL is what the driver receives, after placeholder conversion).
"""
import logging
import os

import pytest
import pytest_asyncio

from lunarphase import IntegerField, Model, StringField, create_engine
from lunarphase.cli.main import run_cli
from lunarphase.db import engine as engine_module

ENGINES = [pytest.param("sqlite:///:memory:", id="sqlite")] + [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]
PLACEHOLDER = {"sqlite": "?", "mysql": "%s", "postgres": "$1"}


class LgItem(Model):
    __tablename__ = "lg_items"
    name = StringField()
    qty = IntegerField()


@pytest.fixture(autouse=True)
def restore_logger():
    level = engine_module.sql_logger.level
    yield
    engine_module.sql_logger.setLevel(level)


@pytest_asyncio.fixture(params=ENGINES)
async def engine(request):
    engine = create_engine(request.param)
    await engine.execute("DROP TABLE IF EXISTS lg_items")
    await engine.execute("CREATE TABLE lg_items (id INTEGER PRIMARY KEY, name VARCHAR(50), qty INTEGER)")
    yield engine
    engine.echo = False
    await engine.execute("DROP TABLE IF EXISTS lg_items")


def logged(caplog):
    return [(r.levelname, r.getMessage()) for r in caplog.records if r.name == "lunarphase.sql"]


@pytest.mark.asyncio
async def test_echo_logs_statements_parameters_and_transactions(engine, caplog):
    engine.echo = True
    caplog.set_level(logging.INFO, logger="lunarphase.sql")

    await LgItem.create(id=1, name="bolt", qty=3)
    assert [i.name for i in await LgItem.where(LgItem.qty > 2).all()] == ["bolt"]
    async with engine.transaction():
        await LgItem.where(id=1).update(qty=4)
    with pytest.raises(RuntimeError):
        async with engine.transaction():
            await LgItem.where(id=1).update(qty=5)
            raise RuntimeError("undo")

    records = logged(caplog)
    assert all(level == "INFO" for level, _ in records)
    messages = [m for _, m in records]
    mark = PLACEHOLDER[engine.dialect]
    assert any(m.startswith("INSERT INTO lg_items") and "'bolt'" in m for m in messages)
    select = next(m for m in messages if m.startswith("SELECT") and "qty >" in m)
    assert mark in select and select.endswith("(2,)")  # the SQL the driver receives, then the parameters
    assert [m for m in messages if m in ("BEGIN", "COMMIT", "ROLLBACK")] == ["BEGIN", "COMMIT", "BEGIN", "ROLLBACK"]


@pytest.mark.asyncio
async def test_logger_level_controls_logging_without_echo(engine, caplog):
    caplog.set_level(logging.WARNING, logger="lunarphase.sql")
    await LgItem.query().count()
    assert logged(caplog) == []  # off by default

    caplog.set_level(logging.DEBUG, logger="lunarphase.sql")
    await LgItem.query().count()
    assert [level for level, _ in logged(caplog)] == ["DEBUG"]

    caplog.clear()
    engine.echo = True  # switchable at runtime
    await LgItem.query().count()
    assert [level for level, _ in logged(caplog)] == ["INFO"]


@pytest.mark.asyncio
async def test_long_parameters_are_truncated(caplog):
    engine = create_engine("sqlite:///:memory:", echo=True)
    caplog.set_level(logging.INFO, logger="lunarphase.sql")
    await engine.fetch_all("SELECT ?, ?", ("x" * 2000, 1))
    message = logged(caplog)[-1][1]
    assert message.endswith(" ...)") and len(message) < 600


def test_echo_without_logging_configuration_prints_to_stdout(monkeypatch):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.setattr(engine_module.sql_logger, "handlers", [])
    create_engine("sqlite:///:memory:", echo=True)
    create_engine("sqlite:///:memory:", echo=True)
    handlers = engine_module.sql_logger.handlers
    assert len(handlers) == 1 and isinstance(handlers[0], logging.StreamHandler)  # added once
    assert engine_module.sql_logger.level == logging.INFO


@pytest.mark.asyncio
async def test_cli_echo(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="lunarphase.sql")
    assert await run_cli(["status", "--echo", "-d", f"sqlite:///{tmp_path / 'app.db'}",
                          "--migrations-dir", str(tmp_path)]) == 0
    assert any("_lunarphase_migrations" in m for _, m in logged(caplog))
