import json
from pathlib import Path

import pytest

from chase.store import Store

PROJECTS = [
    {"key": "ALPHA", "name": "알파 사업", "aliases": ["알파사업(구)"],
     "vault_paths": ["01_Projects/알파"], "hidden": False},
    {"key": "베타", "name": "베타 사업", "aliases": [], "vault_paths": ["01_Projects/베타"], "hidden": False},
    {"key": "개인", "name": "개인", "aliases": [], "vault_paths": [], "hidden": True},
]


def seed_projects(root: Path) -> None:
    data = Path(root) / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "projects.json").write_text(json.dumps(PROJECTS, ensure_ascii=False, indent=2), encoding="utf-8")


@pytest.fixture
def store(tmp_path):
    seed_projects(tmp_path)
    return Store.load(tmp_path)
