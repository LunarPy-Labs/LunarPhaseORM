"""Guards against the version drifting between the files that declare it."""
import re
from pathlib import Path

import lunarphase

ROOT = Path(__file__).resolve().parent.parent


def _declared_version(filename: str) -> str:
    text = (ROOT / filename).read_text(encoding="utf-8")
    match = re.search(r'^version = "([^"]+)"', text, re.MULTILINE)
    assert match, f"no version in {filename}"
    return match.group(1)


def test_version_is_consistent_everywhere():
    version = lunarphase.__version__
    assert _declared_version("pyproject.toml") == version
    assert _declared_version("Cargo.toml") == version


def test_changelog_has_an_entry_for_the_current_version():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{lunarphase.__version__}]" in changelog
