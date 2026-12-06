"""
@file test_skill_names.py
@description One skill per name, ignoring case and stray whitespace: create,
update and draft publishing answer 409 and change nothing; a skill may change
the case of its own name; the database index catches writes that bypass the
service and races past its check; and migration 0012 refuses to run over
existing duplicates instead of deleting them.

@author ChamathDilshanC
@created 2026-12-07
@lastModified 2026-12-07
"""

import asyncio
import importlib.util
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.core.db import get_sessionmaker
from app.models import Skill
from app.services import skills

ADMIN = "/api/admin"
ROOT = Path(__file__).resolve().parents[2]


def skill(name: str, **overrides: Any) -> dict[str, Any]:
    return {"name": name, "category": "Frontend Development", **overrides}


def names(client: TestClient) -> list[str]:
    return [s["name"] for s in client.get(f"{ADMIN}/skills").json()]


@pytest.mark.parametrize("duplicate", ["react", "REACT", "  React ", "React\t"])
def test_create_refuses_a_name_that_exists_in_any_case(
    signed_in: TestClient, duplicate: str
) -> None:
    assert signed_in.post(f"{ADMIN}/skills", json=skill("React")).status_code == 201
    res = signed_in.post(f"{ADMIN}/skills", json=skill(duplicate))
    assert res.status_code == 409
    assert res.json()["detail"] == 'A skill named "React" already exists.'
    assert names(signed_in) == ["React"]


def test_names_are_stored_trimmed(signed_in: TestClient) -> None:
    made = signed_in.post(f"{ADMIN}/skills", json=skill("  Next.js   App  Router ")).json()
    assert made["name"] == "Next.js App Router"


def test_update_refuses_another_skills_name(signed_in: TestClient) -> None:
    signed_in.post(f"{ADMIN}/skills", json=skill("React"))
    vue = signed_in.post(f"{ADMIN}/skills", json=skill("Vue")).json()
    res = signed_in.put(f"{ADMIN}/skills/{vue['id']}", json=skill("react"))
    assert res.status_code == 409
    assert sorted(names(signed_in)) == ["React", "Vue"]


def test_a_skill_may_change_the_case_of_its_own_name(signed_in: TestClient) -> None:
    made = signed_in.post(f"{ADMIN}/skills", json=skill("Nextjs")).json()
    res = signed_in.put(f"{ADMIN}/skills/{made['id']}", json=skill("NextJS"))
    assert res.status_code == 200, res.text
    assert names(signed_in) == ["NextJS"]


def test_publishing_a_draft_cannot_rename_onto_another_skill(signed_in: TestClient) -> None:
    signed_in.post(f"{ADMIN}/skills", json=skill("React"))
    vue = signed_in.post(f"{ADMIN}/skills", json=skill("Vue")).json()
    saved = signed_in.put(f"{ADMIN}/content/skill/{vue['id']}/draft", json=skill("REACT"))
    assert saved.status_code == 200, saved.text
    res = signed_in.post(f"{ADMIN}/content/skill/{vue['id']}/publish")
    assert res.status_code == 409
    assert sorted(names(signed_in)) == ["React", "Vue"]


def test_a_race_past_the_check_still_ends_in_409(
    signed_in: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in.post(f"{ADMIN}/skills", json=skill("React"))

    async def raced(*_: Any, **__: Any) -> None:  # both saves checked before either committed
        return None

    monkeypatch.setattr(skills, "ensure_unique_name", raced)
    res = signed_in.post(f"{ADMIN}/skills", json=skill("react"))
    assert res.status_code == 409
    assert names(signed_in) == ["React"]


def test_the_database_refuses_a_duplicate_written_directly(client: TestClient) -> None:
    async def write_twice() -> None:
        async with get_sessionmaker()() as db:
            db.add(Skill(name="Docker", category="Cloud & DevOps", sort_order=1))
            await db.commit()
            db.add(Skill(name="docker", category="Cloud & DevOps", sort_order=2))
            await db.commit()

    with pytest.raises(IntegrityError):
        asyncio.run(write_twice())


def _migration() -> Any:
    path = ROOT / "migrations" / "versions" / "0012_unique_skill_names.py"
    spec = importlib.util.spec_from_file_location("m0012", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_stops_on_existing_duplicates_and_deletes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    engine = create_engine(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE skills (id INTEGER PRIMARY KEY, name VARCHAR(60))"))
        conn.execute(text("INSERT INTO skills (name) VALUES ('Go'), ('go'), ('Rust')"))
        migration = _migration()
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
        with pytest.raises(RuntimeError, match=r"go \(x2\)"):
            migration.upgrade()
        assert conn.execute(text("SELECT count(*) FROM skills")).scalar_one() == 3

        conn.execute(text("DELETE FROM skills WHERE name = 'go'"))
        migration.upgrade()
        with pytest.raises(IntegrityError):
            conn.execute(text("INSERT INTO skills (name) VALUES ('RUST')"))
