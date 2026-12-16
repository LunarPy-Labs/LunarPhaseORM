"""The tutorial's code and output, exactly as the docs show them.

The tutorial pages include files from docs_src/tutorial/ with pymdownx
snippets: the scripts the reader writes (blog/), the version of models.py
each chapter uses (models/), the seeder and the test files of chapter 9
(seeders/, tests_project/), and what the commands print (output/). These
tests follow the tutorial step by step in a fresh project directory and
compare every printed line with the files in output/, so the docs fail CI
when the library changes what they show.

After an intended change, rewrite the expected output with:

    UPDATE_DOCS_OUTPUT=1 pytest tests/test_docs_examples.py
"""
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

TUTORIAL = Path(__file__).resolve().parent.parent / "docs_src" / "tutorial"
OUTPUT = TUTORIAL / "output"
UPDATE = os.environ.get("UPDATE_DOCS_OUTPUT") == "1"
CLI = [sys.executable, "-c", "from lunarphase.cli.main import cli_entrypoint; cli_entrypoint()"]
# Rolling back chapter 6 drops a column, which SQLite supports from 3.35 on
# (chapter 6 says so under "Common mistakes").
SQLITE_DROP_COLUMN = sqlite3.sqlite_version_info >= (3, 35)

# Values that change on every run, replaced by the ones the docs show.
TIMESTAMPS = {"create_blog_tables": "1796199783", "add_tags_and_views": "1796200670"}
APPLIED_AT = {"create_blog_tables": "2026-12-02 08:23:03", "add_tags_and_views": "2026-12-02 08:37:50"}


def normalise(text):
    for name, stamp in TIMESTAMPS.items():
        text = re.sub(rf"\b\d{{10}}_{name}\b", f"{stamp}_{name}", text)
        text = re.sub(rf"({stamp}_{name}\.py \(batch \d+, applied: )[^)]*\)", rf"\g<1>{APPLIED_AT[name]})", text)
    text = re.sub(r"\(\d+ ms\)", "(4 ms)", text)  # seeder durations
    return re.sub(r" in \d+\.\d+s\b", " in 0.11s", text)  # pytest durations


class Project:
    """A reader's project directory, with the tutorial's environment variables."""

    def __init__(self, path):
        self.path = path
        self.env = {
            key: value for key, value in os.environ.items()
            if not key.startswith("LUNARPHASE_") or key == "LUNARPHASE_DISABLE_RUST"
        }
        self.env.update(LUNARPHASE_DATABASE_URL="sqlite:///blog.db", LUNARPHASE_MODELS="models")
        for script in (TUTORIAL / "blog").glob("*.py"):
            shutil.copy(script, path)

    def use_models(self, chapter):
        """The reader edits models.py: copy the version this chapter shows."""
        shutil.copy(TUTORIAL / "models" / f"{chapter}.py", self.path / "models.py")
        shutil.rmtree(self.path / "__pycache__", ignore_errors=True)

    def run(self, *command):
        done = subprocess.run(command, cwd=self.path, env=self.env, capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr
        return normalise(done.stdout)

    def python(self, script):
        return self.run(sys.executable, script)

    def lunarphase(self, *args):
        return self.run(*CLI, *args)

    def migration(self, name):
        [path] = (self.path / "migrations").glob(f"*_{name}.py")
        return re.sub(r"Timestamp: \d+", f"Timestamp: {TIMESTAMPS[name]}", path.read_text())


def expect(name, actual):
    path = OUTPUT / name
    if UPDATE:
        path.write_text(actual)
    assert actual == path.read_text(), f"output of {name} changed; see the module docstring"


def test_tutorial(tmp_path):
    project = Project(tmp_path)

    # 1. Your first program
    expect("hello.txt", project.python("hello.py"))

    # 2. Models and migrations
    project.use_models("02")
    expect("status-empty.txt", project.lunarphase("status"))
    expect("make-migration.txt", project.lunarphase("make:migration", "create_blog_tables"))
    expect("migration-file.py.txt", project.migration("create_blog_tables"))
    expect("migrate.txt", project.lunarphase("migrate"))
    expect("status-applied.txt", project.lunarphase("status"))

    # 3. Create, read, update, delete
    expect("crud.txt", project.python("crud.py"))

    # 4. Finding data, starting from an empty database
    expect("fresh.txt", project.lunarphase("fresh", "--force"))
    expect("finding-data.txt", project.python("finding_data.py"))

    # 5. Relations: new attributes, no new columns
    project.use_models("05")
    expect("make-migration-relations.txt", project.lunarphase("make:migration", "add_relations"))
    project.lunarphase("fresh", "--force")
    expect("relations.txt", project.python("relations.py"))

    # 6. Changing models: a new column and two new tables
    project.use_models("06")
    expect("make-migration-tags.txt", project.lunarphase("make:migration", "add_tags_and_views"))
    expect("migration-tags-file.py.txt", project.migration("add_tags_and_views"))
    expect("migrate-tags.txt", project.lunarphase("migrate"))
    expect("status-tags.txt", project.lunarphase("status"))
    if SQLITE_DROP_COLUMN:
        expect("rollback.txt", project.lunarphase("rollback"))
        expect("status-rolled-back.txt", project.lunarphase("status"))
        project.lunarphase("migrate")
    expect("fresh-tags.txt", project.lunarphase("fresh", "--force"))
    expect("tags.txt", project.python("tags.py"))

    # 7. Transactions and the Unit of Work
    project.lunarphase("fresh", "--force")
    expect("transactions.txt", project.python("transactions.py"))

    # 9. Factories and seeders (the tests of chapter 9 run in test_tutorial_web_api)
    expect("make-seeder.txt", project.lunarphase("make:seeder", "DatabaseSeeder"))
    expect("seeder-template.py.txt", (project.path / "seeders" / "database_seeder.py").read_text())
    shutil.copy(TUTORIAL / "seeders" / "database_seeder.py", project.path / "seeders")
    expect("db-seed.txt", project.lunarphase("db:seed"))
    expect("fresh-seed.txt", project.lunarphase("fresh", "--force", "--seed"))
    project.lunarphase("fresh", "--force")
    expect("factories-demo.txt", project.python("factories_demo.py"))


def test_docs_nav_lists_every_page_once():
    """mkdocs.yml's nav: each docs/en page once, each section once (both are easy to break when editing)."""
    root = TUTORIAL.parent.parent
    config = (root / "mkdocs.yml").read_text()
    nav = config[config.index("\nnav:\n"):]
    sections = re.findall(r"^  - ([^:\n]+):\s*$", nav, re.M)
    pages = re.findall(r"^\s+- (?:[^\n]*: )?([\w/.-]+\.md)\s*$", nav, re.M)
    assert len(sections) == len(set(sections)), sections
    assert sorted(pages) == sorted(set(pages)), [p for p in pages if pages.count(p) > 1]
    on_disk = sorted(str(p.relative_to(root / "docs" / "en")) for p in (root / "docs" / "en").rglob("*.md"))
    assert sorted(pages) == on_disk


def test_cheat_sheet():
    """docs_src/reference/cheatsheet.py: every snippet of the cheat sheet, with checks."""
    done = subprocess.run(
        [sys.executable, str(TUTORIAL.parent / "reference" / "cheatsheet.py")],
        capture_output=True, text=True, timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == "True {'title': 'Hello, world'}\n"


def test_tutorial_web_api(tmp_path):
    """Chapter 8. Runs where the web extras are installed (the CI integrations job)."""
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    project = Project(tmp_path)
    project.use_models("06")
    shutil.copy(TUTORIAL / "api_calls.py", tmp_path)
    project.lunarphase("make:migration", "create_blog_tables")
    project.lunarphase("migrate")
    expect("sample-data.txt", project.python("sample_data.py"))
    expect("api-calls.txt", project.python("api_calls.py"))

    # 9. Testing the API with pytest, against its own database
    shutil.copytree(TUTORIAL / "tests_project", project.path, dirs_exist_ok=True)
    expect("pytest.txt", project.run(sys.executable, "-m", "pytest", "-q"))
