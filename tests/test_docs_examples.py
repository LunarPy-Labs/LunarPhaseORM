"""The tutorial's code and output, exactly as the docs show them.

The tutorial pages include files from docs_src/tutorial/ with pymdownx
snippets: the scripts the reader runs (blog/) and what they print (output/).
This test follows the tutorial step by step in a fresh project directory and
compares every printed line with the files in output/, so the docs fail CI
when the library changes what they show.

After an intended change, rewrite the expected output with:

    UPDATE_DOCS_OUTPUT=1 pytest tests/test_docs_examples.py
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

TUTORIAL = Path(__file__).resolve().parent.parent / "docs_src" / "tutorial"
OUTPUT = TUTORIAL / "output"
UPDATE = os.environ.get("UPDATE_DOCS_OUTPUT") == "1"
CLI = [sys.executable, "-c", "from lunarphase.cli.main import cli_entrypoint; cli_entrypoint()"]

# Values that change on every run, replaced by the ones the docs show.
TIMESTAMP = "1796199783"
APPLIED_AT = "2026-12-02 08:23:03"


def normalise(text):
    text = re.sub(r"\b\d{10}(?=_create_blog_tables)", TIMESTAMP, text)
    text = re.sub(r"Timestamp: \d+", f"Timestamp: {TIMESTAMP}", text)
    return re.sub(r"applied: \d{4}-\d\d-\d\d \d\d:\d\d:\d\d", f"applied: {APPLIED_AT}", text)


class Project:
    """A reader's project directory, with the tutorial's environment variables."""

    def __init__(self, path):
        self.path = path
        self.env = {
            key: value for key, value in os.environ.items()
            if not key.startswith("LUNARPHASE_") or key == "LUNARPHASE_DISABLE_RUST"
        }
        self.env.update(LUNARPHASE_DATABASE_URL="sqlite:///blog.db", LUNARPHASE_MODELS="models")

    def run(self, *command):
        done = subprocess.run(command, cwd=self.path, env=self.env, capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr
        return normalise(done.stdout)

    def python(self, script):
        return self.run(sys.executable, script)

    def lunarphase(self, *args):
        return self.run(*CLI, *args)


def expect(name, actual):
    path = OUTPUT / name
    if UPDATE:
        path.write_text(actual)
    assert actual == path.read_text(), f"output of {name} changed; see the module docstring"


@pytest.fixture
def project(tmp_path):
    for script in (TUTORIAL / "blog").glob("*.py"):
        shutil.copy(script, tmp_path)
    return Project(tmp_path)


def test_tutorial(project):
    # 1. Your first program
    expect("hello.txt", project.python("hello.py"))

    # 2. Models and migrations
    expect("status-empty.txt", project.lunarphase("status"))
    expect("make-migration.txt", project.lunarphase("make:migration", "create_blog_tables"))
    [migration] = (project.path / "migrations").glob("*_create_blog_tables.py")
    expect("migration-file.py.txt", normalise(migration.read_text()))
    expect("migrate.txt", project.lunarphase("migrate"))
    expect("status-applied.txt", project.lunarphase("status"))

    # 3. Create, read, update, delete
    expect("crud.txt", project.python("crud.py"))

    # 4. Finding data, starting from an empty database
    expect("fresh.txt", project.lunarphase("fresh", "--force"))
    expect("finding-data.txt", project.python("finding_data.py"))
