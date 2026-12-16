"""Factories, seeders and the make:seeder / db:seed commands.

Factory tests run on SQLite, plus MySQL / PostgreSQL when LUNARPHASE_TEST_*_URL is set.
"""
import logging
import os
import textwrap

import pytest
import pytest_asyncio

from lunarphase import Factory, ForeignKeyField, Model, Seeder, StringField, create_engine
from lunarphase.cli.main import run_cli
from lunarphase.migrations.diff import MigrationDiff
from lunarphase.seeding import load_seeders, seeder_file_name

ENGINES = [pytest.param("sqlite:///:memory:", id="sqlite")] + [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]


class SdTeam(Model):
    __tablename__ = "sd_teams"
    name = StringField(nullable=False)
    city = StringField()


class SdPlayer(Model):
    __tablename__ = "sd_players"
    team_id = ForeignKeyField(SdTeam, on_delete="CASCADE")
    name = StringField(nullable=False)
    role = StringField(default="player")

    def before_save(self):
        self.name = self.name.strip()


class SdTeamFactory(Factory[SdTeam]):
    model = SdTeam

    def definition(self, n):
        return {"name": f"Team {n}", "city": "Paris"}


class SdPlayerFactory(Factory[SdPlayer]):
    model = SdPlayer

    def definition(self, n):
        return {"team_id": SdTeamFactory, "name": f" Player {n} "}


class SdCaptainFactory(SdPlayerFactory):  # a "state" is a subclass
    def definition(self, n):
        return {**super().definition(n), "role": "captain"}


@pytest_asyncio.fixture(params=ENGINES)
async def engine(request):
    engine = create_engine(request.param)
    for table in ("sd_players", "sd_teams"):
        await engine.execute(f"DROP TABLE IF EXISTS {table}")
    for sql in (await MigrationDiff.generate_diff([SdTeam, SdPlayer]))[0]:
        await engine.execute(sql)
    SdTeamFactory.reset_sequence()
    SdPlayerFactory.reset_sequence()
    yield engine
    for table in ("sd_players", "sd_teams"):
        await engine.execute(f"DROP TABLE IF EXISTS {table}")


@pytest.mark.asyncio
async def test_make_and_create(engine):
    draft = SdTeamFactory.make()
    assert (draft.name, draft.city, draft.id, draft._persisted) == ("Team 1", "Paris", None, False)
    assert [t.name for t in SdTeamFactory.make_many(2, city="Rome")] == ["Team 2", "Team 3"]
    assert await SdTeam.query().count() == 0

    team = await SdTeamFactory.create(name="Lions")  # fields override the definition
    assert team._persisted and (await SdTeam.where(id=team.id).first()).name == "Lions"

    teams = await SdTeamFactory.create_many(3)
    assert [t.name for t in teams] == ["Team 5", "Team 6", "Team 7"]
    assert await SdTeam.query().count() == 4

    SdTeamFactory.reset_sequence()
    assert SdTeamFactory.make().name == "Team 1"


@pytest.mark.asyncio
async def test_related_factories_hooks_and_states(engine):
    player = await SdPlayerFactory.create()
    team = await SdTeam.where(id=player.team_id).first()
    assert team.name == "Team 1"  # created by SdTeamFactory first
    assert player.name == "Player 1"  # the model's before_save hook ran

    captain = await SdCaptainFactory.create(team_id=team.id)  # given: no new team
    assert (captain.role, captain.name) == ("captain", "Player 2")  # the sequence is per model
    assert await SdTeam.query().count() == 1

    with pytest.raises(TypeError, match=r"make\(\) does not save, so it cannot create team_id"):
        SdPlayerFactory.make()
    assert SdPlayerFactory.make(team_id=team.id).team_id == team.id


@pytest.mark.asyncio
async def test_create_many_is_one_transaction(engine, caplog):
    caplog.set_level(logging.DEBUG, logger="lunarphase.sql")
    await SdTeamFactory.create_many(3)
    messages = [r.getMessage() for r in caplog.records]
    assert messages.count("BEGIN") == 1 and messages[-1] == "COMMIT"


def test_factory_errors():
    class NoModel(Factory):
        def definition(self, n):
            return {}

    with pytest.raises(TypeError, match="model must be a Model subclass"):
        NoModel.make()

    class Typo(Factory[SdTeam]):
        model = SdTeam

        def definition(self, n):
            return {"nmae": "x"}

    with pytest.raises(TypeError, match="SdTeam has no field"):
        Typo.make()
    with pytest.raises(ValueError, match="non-negative integer"):
        SdTeamFactory.make_many(-1)


@pytest.mark.asyncio
async def test_seeders_call_each_other(engine, capsys):
    ran = []

    class TeamSeeder(Seeder):
        async def run(self):
            ran.append("teams")
            await SdTeamFactory.create_many(2)
            await self.call("PlayerSeeder")  # names work at every level

    class PlayerSeeder(Seeder):
        async def run(self):
            ran.append("players")

    class MainSeeder(Seeder):
        async def run(self):
            await self.call(TeamSeeder, "PlayerSeeder")

    await MainSeeder({"PlayerSeeder": PlayerSeeder}).run()
    assert ran == ["teams", "players", "players"]
    output = capsys.readouterr().out
    assert "Seeding: TeamSeeder" in output and "Seeded:  PlayerSeeder" in output
    with pytest.raises(LookupError, match="no seeder named 'Nope' .known: PlayerSeeder"):
        await MainSeeder({"PlayerSeeder": PlayerSeeder}).call("Nope")


def test_seeder_file_names():
    assert seeder_file_name("UserSeeder") == "user_seeder.py"
    assert seeder_file_name("DatabaseSeeder") == "database_seeder.py"
    assert seeder_file_name("HTTPLogSeeder") == "http_log_seeder.py"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

MODELS = """
from lunarphase import Factory, Model, StringField

class SdCliUser(Model):
    __tablename__ = "sd_cli_users"
    name = StringField(nullable=False)

class SdCliUserFactory(Factory[SdCliUser]):
    model = SdCliUser

    def definition(self, n):
        return {"name": f"user{n}"}
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "sd_cli_models.py").write_text(MODELS)
    url = f"sqlite:///{tmp_path / 'app.db'}"
    return tmp_path, ["-d", url]


def write(path, source):
    path.write_text(textwrap.dedent(source))


async def user_names(url_args):
    engine = create_engine(url_args[1])
    rows = await engine.fetch_all("SELECT name FROM sd_cli_users ORDER BY id")
    await engine.disconnect()
    return [r["name"] for r in rows]


@pytest.mark.asyncio
async def test_make_seeder_and_db_seed(project, capsys):
    root, db = project
    assert await run_cli(["make:migration", "users", "--models", "sd_cli_models", *db]) == 0
    assert await run_cli(["make:seeder", "DatabaseSeeder", *db]) == 0
    assert await run_cli(["make:seeder", "UserSeeder", *db]) == 0
    assert sorted(os.listdir(root / "seeders")) == ["database_seeder.py", "user_seeder.py"]
    assert "class UserSeeder(Seeder)" in (root / "seeders" / "user_seeder.py").read_text()
    assert 'self.call("UserSeeder", "PostSeeder")' in (root / "seeders" / "database_seeder.py").read_text()
    assert await run_cli(["make:seeder", "UserSeeder", *db]) == 1  # never overwritten
    assert "already exists" in capsys.readouterr().err
    assert await run_cli(["make:seeder", "user-seeder", *db]) == 1

    # The generated files work as they are: no-op seeders.
    assert await run_cli(["migrate", "--seed", *db]) == 0
    assert "Seeding: DatabaseSeeder" in capsys.readouterr().out

    write(root / "seeders" / "user_seeder.py", """
        from lunarphase import Seeder
        from sd_cli_models import SdCliUserFactory

        class UserSeeder(Seeder):
            async def run(self):
                await SdCliUserFactory.create_many(2)
    """)
    write(root / "seeders" / "database_seeder.py", """
        from lunarphase import Seeder

        class DatabaseSeeder(Seeder):
            async def run(self):
                await self.call("UserSeeder")
    """)
    assert await run_cli(["db:seed", *db]) == 0
    output = capsys.readouterr().out
    assert output.index("Seeding: DatabaseSeeder") < output.index("Seeding: UserSeeder")
    assert "Database seeding completed." in output
    assert len(await user_names(db)) == 2
    assert await run_cli(["seed", "--class", "UserSeeder", *db]) == 0  # alias
    assert len(await user_names(db)) == 4

    assert await run_cli(["fresh", "--force", "--seeder", "UserSeeder", *db]) == 0
    assert len(await user_names(db)) == 2


@pytest.mark.asyncio
async def test_failed_seeding_changes_nothing(project, capsys):
    root, db = project
    assert await run_cli(["make:migration", "users", "--models", "sd_cli_models", *db]) == 0
    assert await run_cli(["migrate", *db]) == 0
    (root / "seeders").mkdir()
    write(root / "seeders" / "database_seeder.py", """
        from lunarphase import Seeder
        from sd_cli_models import SdCliUser

        class DatabaseSeeder(Seeder):
            async def run(self):
                await SdCliUser.create(name="first")
                await self.call("BrokenSeeder")

        class BrokenSeeder(Seeder):
            async def run(self):
                await SdCliUser.create(name=None)  # NOT NULL
    """)
    assert await run_cli(["db:seed", *db]) == 1
    assert "IntegrityError" in capsys.readouterr().err
    assert await user_names(db) == []  # "first" was rolled back too


@pytest.mark.asyncio
async def test_seed_errors_and_custom_directory(project, capsys):
    root, db = project
    assert await run_cli(["db:seed", *db]) == 1
    assert "no seeders directory 'seeders'" in capsys.readouterr().err

    (root / "seeders").mkdir()
    assert await run_cli(["db:seed", *db]) == 1
    assert "create it with `lunarphase make:seeder DatabaseSeeder`" in capsys.readouterr().err

    assert await run_cli(["make:seeder", "DemoSeeder", "--seeders-dir", "database/seeds", *db]) == 0
    assert await run_cli(["db:seed", "--class", "DemoSeeder", "--seeders-dir", "database/seeds", *db]) == 0
    assert "Seeded:  DemoSeeder" in capsys.readouterr().out


def test_load_seeders_reloads_a_directory_of_the_same_name(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name, seeder in (("one", "FirstSeeder"), ("two", "SecondSeeder")):
        directory = tmp_path / name / "seeders"
        directory.mkdir(parents=True)
        write(directory / "main.py", f"""
            from lunarphase import Seeder

            class {seeder}(Seeder):
                async def run(self):
                    pass
        """)
        assert list(load_seeders(str(directory))) == [seeder]
