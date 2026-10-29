"""Puts the project root on sys.path so tests/ can `import planner`.

pytest prepends the directory holding the root conftest.py, which is what makes the plain
`import planner` in tests/test_planner.py resolve. The export checks also share a scratch fixture.
"""
import shutil
import uuid
from pathlib import Path

import pytest


@pytest.fixture
def artifact_dir():
    """A portable scratch folder; avoid restrictive Windows tempfile ACLs."""
    root = Path(__file__).resolve().parent / "tmp"
    path = root / ("test-" + uuid.uuid4().hex)
    path.mkdir(parents=True)
    yield path
    if path.resolve().is_relative_to(root.resolve()):
        shutil.rmtree(path)
