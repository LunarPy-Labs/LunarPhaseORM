import argparse
import asyncio
import importlib
import os
import sys
from typing import List, Optional, Sequence
from urllib.parse import urlsplit

from lunarphase.core.model import Model, ModelBase
from lunarphase.db.engine import DatabaseEngine, create_engine, get_engine
from lunarphase.migrations.runner import MIGRATIONS_DIR, MigrationRunner
from lunarphase.seeding import DEFAULT_SEEDER, SEEDERS_DIR, load_seeders, make_seeder, run_seeder

ENV_DATABASE_URL = "LUNARPHASE_DATABASE_URL"
ENV_MODELS = "LUNARPHASE_MODELS"
ENV_MIGRATIONS_DIR = "LUNARPHASE_MIGRATIONS_DIR"
ENV_SEEDERS_DIR = "LUNARPHASE_SEEDERS_DIR"


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--database-url", "-d",
        help=f"Database URL, e.g. sqlite:///app.db (default: ${ENV_DATABASE_URL})",
    )
    common.add_argument("--echo", action="store_true", help="Print every SQL statement")
    common.add_argument(
        "--migrations-dir",
        help=f"Directory holding migration files (default: ${ENV_MIGRATIONS_DIR} or '{MIGRATIONS_DIR}')",
    )
    common.add_argument(
        "--seeders-dir",
        help=f"Directory holding seeders (default: ${ENV_SEEDERS_DIR} or '{SEEDERS_DIR}')",
    )
    seed = argparse.ArgumentParser(add_help=False)
    seed.add_argument("--seed", action="store_true", help=f"Run {DEFAULT_SEEDER} afterwards")
    seed.add_argument("--seeder", help="Run this seeder afterwards (implies --seed)")

    parser = argparse.ArgumentParser(prog="lunarphase", description="LunarPhaseORM CLI Tool")
    subparsers = parser.add_subparsers(dest="command")

    make_mig = subparsers.add_parser(
        "make:migration", parents=[common], help="Generate a new DDL schema migration file"
    )
    make_mig.add_argument("name", help="Name of the migration e.g. create_users_table")
    make_mig.add_argument(
        "--models", "-m", action="append",
        help=(
            "Importable module that defines your models, e.g. myapp.models "
            f"(repeatable; default: comma-separated ${ENV_MODELS}). "
            "Set __abstract__ = True on base classes that have no table."
        ),
    )

    migrate = subparsers.add_parser("migrate", parents=[common, seed], help="Apply pending migrations as one batch")
    migrate.add_argument("--step", action="store_true", help="Record each migration as its own batch")

    rollback = subparsers.add_parser(
        "rollback", aliases=["migrate:rollback"], parents=[common],
        help="Roll back the last batch of migrations",
    )
    which = rollback.add_mutually_exclusive_group()
    which.add_argument("--step", type=_positive_int, help="Roll back the last N migrations instead")
    which.add_argument("--batch", type=_positive_int, help="Roll back this batch number instead")

    subparsers.add_parser("reset", aliases=["migrate:reset"], parents=[common], help="Roll back all migrations")
    refresh = subparsers.add_parser(
        "refresh", aliases=["migrate:refresh"], parents=[common, seed],
        help="Roll back all migrations (or the last N with --step), then migrate",
    )
    refresh.add_argument("--step", type=_positive_int, help="Roll back only the last N migrations")
    fresh = subparsers.add_parser(
        "fresh", aliases=["migrate:fresh"], parents=[common, seed],
        help="Drop EVERY table in the database, then migrate",
    )
    fresh.add_argument("--force", action="store_true", help="Do not ask for confirmation")
    subparsers.add_parser("status", aliases=["migrate:status"], parents=[common], help="Show migration status")

    make_seed = subparsers.add_parser("make:seeder", parents=[common], help="Create a seeder file")
    make_seed.add_argument("name", help=f"Class name, e.g. UserSeeder ({DEFAULT_SEEDER} is the one db:seed runs)")
    db_seed = subparsers.add_parser(
        "db:seed", aliases=["seed"], parents=[common], help="Fill the database with a seeder, in one transaction",
    )
    db_seed.add_argument("--class", dest="seeder_class", default=DEFAULT_SEEDER,
                         help=f"The seeder to run (default: {DEFAULT_SEEDER})")
    return parser


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {value}")
    return number


# Laravel-style aliases -> command names.
_ALIASES = {
    "migrate:rollback": "rollback", "migrate:reset": "reset", "migrate:refresh": "refresh",
    "migrate:fresh": "fresh", "migrate:status": "status", "seed": "db:seed",
}


def _describe_database(url: Optional[str], engine: DatabaseEngine) -> str:
    """The database for a confirmation prompt, without credentials."""
    if not url:
        return engine.dialect
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host += f":{parts.port}"
    return f"{parts.scheme}://{host}{parts.path}"


def _confirm_fresh(where: str) -> bool:
    if not sys.stdin.isatty():
        _error("fresh drops every table; pass --force to run it non-interactively.")
        return False
    answer = input(f"This drops EVERY table in {where}, including tables not created by migrations. "
                   "Type 'yes' to continue: ")
    return answer.strip().lower() == "yes"


def discover_models(module_names: Sequence[str]) -> List[type]:
    """Import ``module_names`` and return the models they define or re-export."""
    cwd = os.getcwd()
    if cwd not in sys.path:
        sys.path.insert(0, cwd)  # console scripts do not put the project on sys.path

    modules = [importlib.import_module(name) for name in module_names]
    names = {m.__name__ for m in modules}
    exported = {
        id(obj) for m in modules for obj in vars(m).values()
        if isinstance(obj, ModelBase) and obj is not Model
    }
    return [
        cls for cls in ModelBase.registry
        if id(cls) in exported
        or cls.__module__ in names
        or any(cls.__module__.startswith(n + ".") for n in names)
    ]


def _error(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)


async def _seed(engine: DatabaseEngine, seeders_dir: str, name: str) -> None:
    """Run one seeder (and those it calls) in a single transaction."""
    seeders = load_seeders(seeders_dir)
    seeder = seeders.get(name)
    if seeder is None:
        hint = f"; create it with `lunarphase make:seeder {name}`" if name == DEFAULT_SEEDER else ""
        known = ", ".join(sorted(seeders)) or "none"
        raise LookupError(f"no seeder named {name!r} in {seeders_dir}/ (found: {known}){hint}")
    async with engine.transaction():
        await run_seeder(seeder, seeders)
    print("Database seeding completed.")


async def run_cli(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    url = args.database_url or os.environ.get(ENV_DATABASE_URL)
    engine: Optional[DatabaseEngine] = None
    try:
        engine = create_engine(url) if url else get_engine()
        if args.echo:
            engine.echo = True
    except (RuntimeError, ValueError) as exc:
        if isinstance(exc, RuntimeError):
            _error(f"no database configured. Pass --database-url or set ${ENV_DATABASE_URL}.")
        else:
            _error(str(exc))
        return 2

    migrations_dir = args.migrations_dir or os.environ.get(ENV_MIGRATIONS_DIR) or MIGRATIONS_DIR
    seeders_dir = args.seeders_dir or os.environ.get(ENV_SEEDERS_DIR) or SEEDERS_DIR
    runner = MigrationRunner(migrations_dir=migrations_dir)
    command = _ALIASES.get(args.command, args.command)
    seed_after = getattr(args, "seeder", None) or (DEFAULT_SEEDER if getattr(args, "seed", False) else None)

    try:
        if command == "make:migration":
            module_names = args.models or [
                m.strip() for m in os.environ.get(ENV_MODELS, "").split(",") if m.strip()
            ]
            if not module_names:
                _error(f"no models given. Pass --models myapp.models or set ${ENV_MODELS}.")
                return 2
            models = discover_models(module_names)
            if not models:
                _error(f"no Model subclasses found in: {', '.join(module_names)}")
                return 2
            await runner.make_migration(args.name, models)
        elif command == "migrate":
            await runner.migrate(step=args.step)
        elif command == "rollback":
            await runner.rollback(step=args.step, batch=args.batch)
        elif command == "reset":
            await runner.reset()
        elif command == "refresh":
            await runner.refresh(step=args.step)
        elif command == "fresh":
            if not args.force and not _confirm_fresh(_describe_database(url, engine)):
                print("Cancelled.")
                return 2
            await runner.fresh()
        elif command == "make:seeder":
            path = make_seeder(args.name, seeders_dir)
            print(f"Created seeder: {path}")
        elif command == "db:seed":
            await _seed(engine, seeders_dir, args.seeder_class)
        elif command == "status":
            applied, pending = await runner.status()
            print("\n--- LunarPhaseORM Migration Status ---")
            if not applied and not pending:
                print("No migrations found.")
            for r in applied:
                print(f" [X] {r['name']} (batch {r['batch']}, applied: {r['applied_at']})")
            for name in pending:
                print(f" [ ] {name} (pending)")
            print("--------------------------------------\n")
        if seed_after and command in ("migrate", "refresh", "fresh"):
            await _seed(engine, seeders_dir, seed_after)
        return 0
    except Exception as exc:
        _error(f"{type(exc).__name__}: {exc}")
        return 1
    finally:
        await engine.disconnect()


def cli_entrypoint():
    sys.exit(asyncio.run(run_cli()))


if __name__ == "__main__":
    cli_entrypoint()
