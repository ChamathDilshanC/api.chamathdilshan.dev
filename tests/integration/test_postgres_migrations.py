"""
@file test_postgres_migrations.py
@description Runs the Alembic migrations on a real, local PostgreSQL database
holding production-shaped content: upgrade from the last released revision,
use the new versioning tables through the API, downgrade and upgrade again,
and confirm no stored value changes along the way.

Skipped unless MIGRATION_DATABASE_URL names a local PostgreSQL database whose
name ends in "_migrate". The test drops and recreates that database's public
schema, so never point it at a database that holds anything of value.

@author ChamathDilshanC
@created 2026-12-05
@lastModified 2026-12-05
"""

import asyncio
import json
import os
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.core import db as db_module
from app.main import app
from app.services import versions

URL = os.environ.get("MIGRATION_DATABASE_URL", "").strip()
ROOT = Path(__file__).resolve().parents[2]
# The last revision the released API ran; Phase 02 adds 0006 onwards.
RELEASED = "0005_ai_provider_metadata"
OLD_TABLES = {
    "sections": "key",
    "projects": "id",
    "posts": "id",
    "experiences": "id",
    "skills": "id",
    "media": "id",
    "project_studio_drafts": "id",
}


def _usable(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme.startswith("postgresql")
        and parsed.hostname in {"localhost", "127.0.0.1"}
        and parsed.path.endswith("_migrate")
    )


pytestmark = pytest.mark.skipif(
    not _usable(URL),
    reason="set MIGRATION_DATABASE_URL to a local postgresql+asyncpg://.../<name>_migrate",
)


def alembic(*args: str) -> str:
    env = {**os.environ, "DATABASE_URL": URL}
    done = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout + done.stderr


def run[T](engine: AsyncEngine, work: Any) -> T:
    async def go() -> T:
        async with engine.begin() as conn:
            result: T = await work(conn)
            return result

    return asyncio.run(go())


def j(value: Any) -> str:
    return json.dumps(value)


async def seed(conn: Any) -> None:
    """Rows shaped like the released site's: classic sections, cards, articles, documents."""
    now = datetime(2026, 1, 15, 10, tzinfo=UTC)
    # Stored the way the released API saves media: every key present.
    url = "https://res.cloudinary.com/demo/image/upload/v1/site/projects/1/hero.jpg"
    image = {"url": url, "alt": ""}
    await conn.execute(
        text("insert into sections (key, data, updated_at) values (:k, cast(:d as jsonb), :t)"),
        [
            {"k": "home.hero", "d": j({"image": url, "cta": {"label": "Go"}}), "t": now},
            {"k": "site", "d": j({"name": "Chamath", "email": "hello@example.com"}), "t": now},
        ],
    )
    await conn.execute(
        text(
            "insert into projects (slug, title, category, year, summary, intro, discover, explore,"
            " results, thumbnail, hero, gallery, tech, live_url, repo_url, featured, published,"
            " sort_order, created_at, updated_at, template, template_config, studio_content, seo,"
            " repositories) values (:slug, :title, 'Web', '2025', 'S', 'I', 'D', 'E',"
            " cast(:results as jsonb), cast(:img as jsonb), cast(:img as jsonb),"
            " cast(:gallery as jsonb), cast(:tech as jsonb), 'https://example.com', null, true,"
            " :published, :order, :t, :t, 'legacy', '{}'::jsonb, '{}'::jsonb, '{}'::jsonb,"
            " '[]'::jsonb)"
        ),
        [
            {
                **row,
                "results": j([{"label": "Users", "value": "10k"}]),
                "img": j(image),
                "gallery": j([image]),
                "tech": j(["Next.js", "FastAPI"]),
                "t": now,
            }
            for row in (
                {"slug": "atlas", "title": "Atlas", "published": True, "order": 0},
                {"slug": "hidden", "title": "Hidden", "published": False, "order": 1},
            )
        ],
    )
    sections = [
        {"title": "Intro", "paragraphs": ["One.", "Two."], "images": [image, image], "videos": []},
        {"title": "More", "paragraphs": ["Three."], "images": [], "videos": []},
    ]
    await conn.execute(
        text(
            "insert into posts (slug, title, category, date, excerpt, cover, sections, published,"
            " created_at, updated_at) values (:slug, :title, 'Notes', :date, 'E',"
            " cast(:cover as jsonb), cast(:sections as jsonb), true, :t, :t)"
        ),
        [
            {
                "slug": "first-post",
                "title": "First post",
                "date": date(2025, 5, 1),
                "cover": j(
                    {
                        "kind": "video",
                        "url": "https://res.cloudinary.com/demo/video/upload/v1/c.mp4",
                        "alt": "",
                        "poster": None,
                    }
                ),
                "sections": j(sections),
                "t": now,
            }
        ],
    )
    document = {
        "id": "abcdefghijkl",
        "label": "Service letter",
        "publicId": "site/experience/letter",
        "version": 3,
        "resourceType": "image",
        "format": "png",
        "pages": 1,
        "bytes": 2048,
        "originalFilename": "letter.png",
    }
    await conn.execute(
        text(
            "insert into experiences (company, company_url, logo, location, roles, published,"
            " created_at, updated_at, documents) values ('Acme', null, null, 'Colombo',"
            " cast(:roles as jsonb), true, :t, :t, cast(:docs as jsonb))"
        ),
        [
            {
                # Every role the released API saved carries all of these keys.
                "roles": j(
                    [
                        {
                            "title": "Engineer",
                            "employmentType": "Full-time",
                            "start": "2023-01",
                            "end": None,
                            "summary": "",
                            "highlights": [],
                            "skills": [],
                        }
                    ]
                ),
                "docs": j([document]),
                "t": now,
            }
        ],
    )
    await conn.execute(
        text(
            "insert into skills (name, category, icon, featured, visible, sort_order, created_at,"
            " updated_at) values ('Python', 'Backend', null, true, true, 0, :t, :t)"
        ),
        [{"t": now}],
    )
    await conn.execute(
        text(
            "insert into media (public_id, kind, url, format, width, height, bytes, duration,"
            " alt, original_filename, created_at) values ('site/projects/1/hero', 'image',"
            " :url, 'jpg', 2560, 1440, 812345, null, 'Hero', 'hero.jpg', :t)"
        ),
        [{"url": url, "t": now}],
    )
    # 0005 stored provider failures as plain json; 0011 converts it to jsonb.
    await conn.execute(
        text(
            "insert into project_studio_drafts (id, project_id, repository_url, status, analysis,"
            " evidence, template, media_layout, privacy_consent, created_at, updated_at,"
            " provider, provider_failures) values ('draft-1', 1, 'https://github.com/o/r',"
            " 'generated', '{}'::jsonb, '[]'::jsonb, 'minimal-case-study', 'cinematic-hero',"
            " true, :t, :t, 'groq', cast(:failures as json))"
        ),
        [{"t": now, "failures": j([{"provider": "gemini", "reason": "quota"}])}],
    )


async def snapshot(conn: Any) -> dict[str, list[dict[str, Any]]]:
    """Every row of the tables the released API had, old columns only."""
    found: dict[str, list[dict[str, Any]]] = {}
    for table, key in OLD_TABLES.items():
        rows = await conn.execute(text(f"select row_to_json(t) from {table} t order by {key}"))
        found[table] = [row[0] for row in rows]
    return found


def old_columns(
    now: dict[str, list[dict[str, Any]]], before: dict[str, list[dict[str, Any]]]
) -> dict[str, list[dict[str, Any]]]:
    return {
        table: [{k: row[k] for k in before[table][0]} for row in rows]
        for table, rows in now.items()
    }


def test_migrations_keep_released_content_on_postgresql() -> None:
    engine = create_async_engine(URL, poolclass=NullPool)

    async def reset(conn: Any) -> None:
        await conn.execute(text("drop schema public cascade"))
        await conn.execute(text("create schema public"))

    run(engine, reset)
    alembic("upgrade", RELEASED)
    run(engine, seed)
    before = run(engine, snapshot)

    alembic("upgrade", "head")
    after = run(engine, snapshot)
    assert old_columns(after, before) == before
    assert [p["archived"] for p in after["projects"]] == [False, False]
    assert [(p["tags"], p["body"]) for p in after["posts"]] == [([], None)]

    async def column_type(conn: Any) -> str:
        found = await conn.execute(
            text(
                "select data_type from information_schema.columns where"
                " table_name = 'project_studio_drafts' and column_name = 'provider_failures'"
            )
        )
        return str(found.scalar_one())

    assert run(engine, column_type) == "jsonb"
    # The models match the migrated schema: nothing left for autogenerate.
    assert "No new upgrade operations detected" in alembic("check")

    db_module.use_engine(engine)
    with TestClient(app) as client:
        posts = client.get("/api/posts").json()
        assert [(p["slug"], len(p["sections"][0]["images"])) for p in posts] == [("first-post", 2)]
        assert [p["slug"] for p in client.get("/api/projects").json()] == ["atlas"]
        job = client.get("/api/experience").json()[0]
        assert "publicId" not in json.dumps(job)

        async def edit_publish_restore() -> list[str]:
            async with db_module.get_sessionmaker()() as db:
                live = await versions.state(db, "post", 1)
                draft = {**live.live, "title": "First post, revised"}
                await versions.save_draft(db, "post", 1, draft, "owner@example.test")
                seen = [client.get("/api/posts").json()[0]["title"]]
                await versions.publish(db, "post", 1, "owner@example.test")
                seen.append(client.get("/api/posts").json()[0]["title"])
                history = await versions.revisions(db, "post", 1)
                restored = await versions.restore(
                    db, "post", 1, history[-1].id, "owner@example.test"
                )
                seen.append(str(restored.draft and restored.draft["title"]))
                seen.append(str(len(history)))
                return seen

        seen = asyncio.run(edit_publish_restore())
        # A draft leaves the live article alone until it is published; the
        # baseline version restores into a draft for review.
        assert seen == ["First post", "First post, revised", "First post", "2"]

    alembic("downgrade", RELEASED)
    assert run(engine, column_type) == "json"
    rolled_back = run(engine, snapshot)
    edited = {**before["posts"][0], "updated_at": rolled_back["posts"][0]["updated_at"]}
    assert rolled_back == {**before, "posts": [{**edited, "title": "First post, revised"}]}
    alembic("upgrade", "head")
    asyncio.run(engine.dispose())
