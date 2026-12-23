"""Tests for the dashboard skill editor endpoints and cron skill attachment.

The Skills page can now create/edit custom skills (SKILL.md) and the Cron
page can attach skills to jobs — closing the "SSH + nano is the only way"
gap for headless/VPS users. These tests pin:

- GET /api/skills/content returns raw SKILL.md (and profile-scopes).
- POST /api/skills creates a skill through the same validated write path
  as the agent's ``skill_manage`` tool (frontmatter validation enforced).
- PUT /api/skills/content rewrites an existing SKILL.md (404 on unknown).
- POST /api/cron/jobs accepts ``skills`` and persists it on the job;
  PUT /api/cron/jobs/{id} can update the list.
"""
import sys

import pytest


SKILL_MD = """---
name: {name}
description: a test skill
---

# {name}

Do the thing.
"""


def _write_skill(skills_dir, name, display_name=None):
    d = skills_dir / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        SKILL_MD.format(name=display_name or name), encoding="utf-8"
    )


@pytest.fixture
def isolated_profiles(tmp_path, monkeypatch, _isolate_hermes_home):
    """Isolated default home + one named profile, each with its own skills."""
    from hermes_constants import get_hermes_home
    from hermes_cli import profiles

    default_home = get_hermes_home()
    profiles_root = default_home / "profiles"
    worker_home = profiles_root / "worker_alpha"
    for home in (default_home, worker_home):
        (home / "skills").mkdir(parents=True, exist_ok=True)
        (home / "config.yaml").write_text("{}\n", encoding="utf-8")

    _write_skill(default_home / "skills", "dashboard-skill")
    _write_skill(worker_home / "skills", "worker-skill")

    monkeypatch.setattr(profiles, "_get_default_hermes_home", lambda: default_home)
    monkeypatch.setattr(profiles, "_get_profiles_root", lambda: profiles_root)
    return {"default": default_home, "worker_alpha": worker_home}


@pytest.fixture
def client(monkeypatch, isolated_profiles):
    try:
        from starlette.testclient import TestClient
    except ImportError:
        pytest.skip("fastapi/starlette not installed")

    from hermes_cli.web_server import app, _SESSION_HEADER_NAME, _SESSION_TOKEN

    c = TestClient(app)
    c.headers[_SESSION_HEADER_NAME] = _SESSION_TOKEN
    return c


class TestSkillContent:
    def test_get_content_returns_raw_skill_md(self, client, isolated_profiles):
        resp = client.get("/api/skills/content", params={"name": "dashboard-skill"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "dashboard-skill"
        assert data["content"].startswith("---")
        assert "Do the thing." in data["content"]

    def test_content_lists_only_the_selected_skills_visible_files(self, client, isolated_profiles):
        root = isolated_profiles["worker_alpha"] / "skills" / "worker-skill"
        for name in ["scripts/nested/run.py", "README.md", "node_modules/@scope/package/index.js",
                     ".env", ".git/config", "__pycache__/junk.pyc", "venv/ignore.py",
                     ".hidden/run.sh", ".venv/script.py", "site-packages/module.py"]:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("private contents")
        if sys.platform != "win32":
            (root / "link").symlink_to(isolated_profiles["default"], target_is_directory=True)
            (root / "file-link").symlink_to(root / "README.md")
        response = client.get("/api/skills/content", params={"name": "worker-skill", "profile": "worker_alpha"})
        assert response.json()["files"] == [
            ".env", ".git/config", ".hidden/run.sh", ".venv/script.py", "README.md", "SKILL.md",
            "__pycache__/junk.pyc", "node_modules/@scope/package/index.js", "scripts/nested/run.py",
            "site-packages/module.py", "venv/ignore.py",
        ]
        assert response.json()["files_truncated"] is (sys.platform != "win32")
        assert "private contents" not in response.text

    def test_node_modules_remains_visible_without_listed_children(self, tmp_path, monkeypatch):
        from hermes_cli.web_routers import skills

        (tmp_path / "SKILL.md").write_text("Readable")
        (tmp_path / "node_modules").mkdir()
        (tmp_path / "scripts" / "node_modules").mkdir(parents=True)
        assert skills._skill_manifest(tmp_path)["node_modules_dirs"] == ["node_modules", "scripts/node_modules"]

        monkeypatch.setattr(skills, "_MANIFEST_LIMIT", 1)
        (tmp_path / "extra.txt").touch()
        manifest = skills._skill_manifest(tmp_path)
        assert manifest["files_truncated"]
        assert manifest["node_modules_dirs"] == ["node_modules"]

    def test_manifest_searches_past_file_limit_but_respects_directory_limit(self, tmp_path, monkeypatch):
        from hermes_cli.web_routers import skills

        monkeypatch.setattr(skills, "_MANIFEST_LIMIT", 3)
        tmp_path = tmp_path / "package"
        assets = tmp_path / "assets"
        (assets / "node_modules" / "pkg").mkdir(parents=True)
        (tmp_path / "scripts" / "node_modules").mkdir(parents=True)
        for i in range(4):
            (assets / str(i)).touch()
        manifest = skills._skill_manifest(tmp_path)
        assert manifest["files"] == ["assets/0", "assets/1", "assets/2"]
        assert manifest["files_truncated"]
        assert manifest["node_modules_dirs"] == ["assets/node_modules", "scripts/node_modules"]

        (assets / "extra").mkdir()
        manifest = skills._skill_manifest(tmp_path)
        assert manifest["files_truncated"]
        assert manifest["node_modules_dirs"] == ["assets/node_modules"]

    def test_manifest_records_later_node_modules_after_the_file_cap(self, tmp_path, monkeypatch):
        from hermes_cli.web_routers import skills

        node_modules = tmp_path / "node_modules"
        for i in range(601):
            package = node_modules / f"pkg{i:03d}"
            package.mkdir(parents=True)
            for name in ("package.json", "index.js", "LICENSE"):
                (package / name).write_text("bundled")
        (tmp_path / "scripts" / "node_modules").mkdir(parents=True)
        manifest = skills._skill_manifest(tmp_path)
        assert len(manifest["files"]) == skills._MANIFEST_LIMIT
        assert manifest["files_truncated"]
        # Packages queued before the cap must not spend the directory budget.
        assert manifest["node_modules_dirs"] == ["node_modules", "scripts/node_modules"]

    def test_manifest_prioritizes_ordinary_folders_over_hidden_and_dependency_trees(self, tmp_path):
        from hermes_cli.web_routers import skills

        (tmp_path / "SKILL.md").write_text("Readable")
        venv = tmp_path / ".venv"
        for i in range(601):
            (venv / f"lib{i:03d}").mkdir(parents=True)
        (tmp_path / "scripts" / "node_modules").mkdir(parents=True)
        manifest = skills._skill_manifest(tmp_path)
        assert manifest["files"] == ["SKILL.md"]
        assert manifest["files_truncated"]
        assert manifest["node_modules_dirs"] == ["scripts/node_modules"]

    def test_manifest_bounds_entries_even_in_one_wide_folder(self, tmp_path, monkeypatch):
        from contextlib import nullcontext
        from hermes_cli.web_routers import skills

        tmp_path = tmp_path / "wide"
        tmp_path.mkdir()
        for i in range(5):
            (tmp_path / str(i)).touch()
        with skills.os.scandir(tmp_path) as scan:
            entries = iter(list(scan))
        monkeypatch.setattr(skills, "_MANIFEST_ENTRY_LIMIT", 2)
        monkeypatch.setattr(skills.os, "scandir", lambda path: nullcontext(entries))
        manifest = skills._skill_manifest(tmp_path)
        assert manifest["files_truncated"]
        assert len(manifest["files"]) == 2
        assert len(list(entries)) == 3

    def test_manifest_skips_junctions_and_unreadable_or_unencodable_entries(self, tmp_path, monkeypatch):
        import contextlib
        from pathlib import Path
        from types import SimpleNamespace
        from hermes_cli.web_routers import skills
        from pm import filesystem

        def entry(name, *, directory=False):
            return SimpleNamespace(
                name=name,
                path=str(tmp_path / name),
                is_dir=lambda follow_symlinks=False, d=directory: d,
            )

        @contextlib.contextmanager
        def scandir(root):
            if Path(root) == tmp_path:
                yield iter([entry("junction", directory=True), entry("blocked-dir", directory=True),
                            entry("visible", directory=True), entry("SKILL.md"), entry("blocked-file"),
                            entry("caf\udce9.txt"), entry("café.txt")])
            else:
                yield iter([entry("nested.txt")])

        def link(path):
            if path.name.startswith("blocked"):
                raise PermissionError()
            return False

        monkeypatch.setattr(skills.os, "scandir", scandir)
        monkeypatch.setattr(filesystem, "is_junction", lambda path: path.name == "junction")
        monkeypatch.setattr(Path, "is_symlink", link)
        monkeypatch.setattr(Path, "is_file", lambda path: True)
        manifest = skills._skill_manifest(tmp_path)
        assert manifest == {"files": ["SKILL.md", "café.txt", "visible/nested.txt"], "files_truncated": True}

    def test_get_and_update_by_frontmatter_display_name(
        self, client, isolated_profiles
    ):
        skills_dir = isolated_profiles["default"] / "skills"
        _write_skill(skills_dir, "agong-deep-search-trace", "AGong Deep Search Trace")

        resp = client.get(
            "/api/skills/content", params={"name": "AGong Deep Search Trace"}
        )
        assert resp.status_code == 200

        new_content = resp.json()["content"].replace(
            "Do the thing.", "Do the NEW thing."
        )
        resp = client.put(
            "/api/skills/content",
            json={"name": "AGong Deep Search Trace", "content": new_content},
        )
        assert resp.status_code == 200
        skill_md = skills_dir / "agong-deep-search-trace" / "SKILL.md"
        assert "Do the NEW thing." in skill_md.read_text(encoding="utf-8")

    def test_get_content_scopes_to_profile(self, client, isolated_profiles):
        resp = client.get(
            "/api/skills/content",
            params={"name": "worker-skill", "profile": "worker_alpha"},
        )
        assert resp.status_code == 200
        # ...and the worker skill is invisible without the profile param.
        resp = client.get("/api/skills/content", params={"name": "worker-skill"})
        assert resp.status_code == 404


class TestSkillCreate:
    def test_create_writes_skill_md(self, client, isolated_profiles):
        resp = client.post(
            "/api/skills",
            json={"name": "my-new-skill", "content": SKILL_MD.format(name="my-new-skill")},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True
        skill_md = isolated_profiles["default"] / "skills" / "my-new-skill" / "SKILL.md"
        assert skill_md.exists()
        assert "Do the thing." in skill_md.read_text(encoding="utf-8")


    def test_create_rejects_missing_frontmatter(self, client, isolated_profiles):
        resp = client.post(
            "/api/skills",
            json={"name": "bad-skill", "content": "no frontmatter here"},
        )
        assert resp.status_code == 400
        assert "frontmatter" in resp.json()["detail"].lower()
        assert not (isolated_profiles["default"] / "skills" / "bad-skill").exists()


    def test_create_rejects_invalid_name(self, client, isolated_profiles):
        resp = client.post(
            "/api/skills",
            json={"name": "../escape", "content": SKILL_MD.format(name="x")},
        )
        assert resp.status_code == 400


class TestSkillUpdate:
    def test_update_rewrites_skill_md(self, client, isolated_profiles):
        new_content = SKILL_MD.format(name="dashboard-skill").replace(
            "Do the thing.", "Do the NEW thing."
        )
        resp = client.put(
            "/api/skills/content",
            json={"name": "dashboard-skill", "content": new_content},
        )
        assert resp.status_code == 200
        skill_md = (
            isolated_profiles["default"] / "skills" / "dashboard-skill" / "SKILL.md"
        )
        assert "Do the NEW thing." in skill_md.read_text(encoding="utf-8")


    def test_update_invalid_frontmatter_400(self, client, isolated_profiles):
        resp = client.put(
            "/api/skills/content",
            json={"name": "dashboard-skill", "content": "broken"},
        )
        assert resp.status_code == 400


class TestEditorEndpointsAuth:
    @pytest.mark.parametrize(
        "method,path,kwargs",
        [
            ("get", "/api/skills/content?name=dashboard-skill", {}),
            ("post", "/api/skills", {"json": {"name": "x", "content": "y"}}),
            ("put", "/api/skills/content", {"json": {"name": "x", "content": "y"}}),
        ],
    )
    def test_endpoints_401_without_token(
        self, client, isolated_profiles, method, path, kwargs
    ):
        from hermes_cli.web_server import _SESSION_HEADER_NAME

        client.headers.pop(_SESSION_HEADER_NAME, None)
        resp = getattr(client, method)(path, **kwargs)
        assert resp.status_code == 401


class TestCronJobSkills:
    def test_create_job_with_skills(self, client, isolated_profiles):
        resp = client.post(
            "/api/cron/jobs",
            json={
                "prompt": "do work",
                "schedule": "every 1h",
                "name": "skilled-job",
                "skills": ["dashboard-skill"],
            },
        )
        assert resp.status_code == 200
        job = resp.json()
        assert job["skills"] == ["dashboard-skill"]

        # Round-trip: the list endpoint carries the skills field too.
        listed = client.get("/api/cron/jobs", params={"profile": "default"}).json()
        match = [j for j in listed if j["id"] == job["id"]]
        assert match and match[0]["skills"] == ["dashboard-skill"]

    def test_update_job_skills(self, client, isolated_profiles):
        job = client.post(
            "/api/cron/jobs",
            json={"prompt": "do work", "schedule": "every 1h"},
        ).json()
        assert job.get("skills") in (None, [])

        resp = client.put(
            f"/api/cron/jobs/{job['id']}",
            json={"updates": {"skills": ["dashboard-skill", "worker-skill"]}},
            params={"profile": "default"},
        )
        assert resp.status_code == 200
        assert resp.json()["skills"] == ["dashboard-skill", "worker-skill"]

        # Clearing works too.
        resp = client.put(
            f"/api/cron/jobs/{job['id']}",
            json={"updates": {"skills": []}},
            params={"profile": "default"},
        )
        assert resp.status_code == 200
        assert resp.json()["skills"] == []
