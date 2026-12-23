"""GitHubSource file downloads: which host serves a skill's files."""

from unittest.mock import MagicMock, patch

import httpx
import pytest

from tools.skills_hub_github import GitHubAuth, GitHubSource


@pytest.mark.parametrize("raw_status", [200, 404])
def test_pinned_file_comes_from_raw_and_spends_no_api_call(monkeypatch, raw_status):
    """Every file of a skill folder was one Contents API call: an anonymous user (60/h) could
    never install a skill with ~58+ files (remotion-best-practices: 143 calls, rate_limited).
    A pinned file now comes from raw.githubusercontent.com; a raw miss (private repo) still
    falls back to the API."""
    import tools.skills_hub as hub
    hosts = []

    def fake_get(url, **_kw):
        hosts.append(url.split("/")[2])
        ok = "raw.githubusercontent.com" not in url or raw_status == 200
        return httpx.Response(200 if ok else raw_status, content=b"body" if ok else b"")

    monkeypatch.setattr(hub, "_skills_hub_http_get", fake_get)
    auth = MagicMock(spec=GitHubAuth)
    auth.get_headers.return_value = {}
    assert GitHubSource(auth)._fetch_file_bytes("o/r", "s/a b.md", ref="c" * 40) == b"body"
    assert hosts == (["raw.githubusercontent.com"] if raw_status == 200
                     else ["raw.githubusercontent.com", "api.github.com"])


def test_unreachable_raw_host_falls_back_to_the_api_and_is_tried_once(monkeypatch):
    """A DNS-poisoned or NXDOMAIN raw.githubusercontent.com (api.github.com fine) raises
    SSRFConnectionBlocked, a ValueError the raw attempt did not catch: every install failed before
    the API fallback. A dropped-packet firewall costs a 15 s timeout per file, so stop after one."""
    import tools.skills_hub as hub
    from utils.url_safety import SSRFConnectionBlocked
    hosts = []

    def fake_get(url, **_kw):
        hosts.append(url.split("/")[2])
        if "raw.githubusercontent.com" in url:
            raise SSRFConnectionBlocked("DNS resolution failed for: raw.githubusercontent.com")
        return httpx.Response(200, content=b"body")

    monkeypatch.setattr(hub, "is_safe_url", lambda _url: True)
    monkeypatch.setattr(hub, "check_website_access", lambda _url: None)
    monkeypatch.setattr(hub, "_ssrf_safe_http_get", fake_get)
    auth = MagicMock(spec=GitHubAuth)
    auth.get_headers.return_value = {}
    source = GitHubSource(auth)
    assert [source._fetch_file_bytes("o/r", f"s/{i}.md", ref="c" * 40) for i in range(3)] == [b"body"] * 3
    assert hosts == ["raw.githubusercontent.com"] + ["api.github.com"] * 3


class TestGitHubSourceFetchMissingReferencedFile:
    def _source(self):
        auth = MagicMock(spec=GitHubAuth)
        return GitHubSource(auth=auth)

    def test_fetch_skips_missing_referenced_file_and_keeps_the_rest(self):
        md = (
            "---\nname: demo\ndescription: demo\n---\n\n"
            "See [guide](references/guide.md) and `references/missing.md`.\n"
        )
        tree_entries = [
            {"path": "skills/demo/references/guide.md", "type": "blob", "mode": "100644"},
        ]
        source = self._source()
        with patch.object(source, "_fetch_file_content", return_value=md), \
             patch.object(source, "_get_repo_tree", return_value=("main", tree_entries)), \
             patch.object(source, "_fetch_file_bytes", return_value=b"# guide"):
            bundle = source.fetch("owner/repo/skills/demo")

        assert bundle is not None
        assert bundle.name == "demo"
        # The present referenced file is bundled…
        assert bundle.files["references/guide.md"] == b"# guide"
        # …and the missing one is warned about and skipped, not fatal.
        assert "references/missing.md" not in bundle.files
        # A referenced file that never arrived is a hole the preview must surface.
        assert bundle.metadata["complete"] is False

    def test_fetch_marks_a_full_tree_bundle_complete(self):
        md = "---\nname: demo\ndescription: demo\n---\n\nSee [guide](references/guide.md).\n"
        tree_entries = [
            {"path": "skills/demo/references/guide.md", "type": "blob", "mode": "100644"},
        ]
        source = self._source()
        with patch.object(source, "_fetch_file_content", return_value=md), \
             patch.object(source, "_get_repo_tree", return_value=("main", tree_entries)), \
             patch.object(source, "_fetch_file_bytes", return_value=b"# guide"):
            bundle = source.fetch("owner/repo/skills/demo")

        assert bundle is not None
        assert bundle.metadata["complete"] is True

    def test_fetch_marks_a_failed_tree_blob_download_incomplete(self):
        """A transient blob failure ships a partial file list; the flag must say so."""
        md = "---\nname: demo\ndescription: demo\n---\n\nBody.\n"
        tree_entries = [
            {"path": "skills/demo/scripts/run.sh", "type": "blob", "mode": "100644"},
        ]
        source = self._source()
        with patch.object(source, "_fetch_file_content", return_value=md), \
             patch.object(source, "_get_repo_tree", return_value=("main", tree_entries)), \
             patch.object(source, "_fetch_file_bytes", return_value=None):
            bundle = source.fetch("owner/repo/skills/demo")

        assert bundle is not None
        assert "scripts/run.sh" not in bundle.files
        assert bundle.metadata["complete"] is False
        # No tree sha recorded either: the update check must re-fetch the gap (#101454).
        assert bundle.metadata["source_revision"] == ""

    def test_fetch_marks_a_treeless_bundle_incomplete(self):
        """Without a repo tree only SKILL.md + referenced files were fetched — the
        manifest may not cover the whole skill directory."""
        md = "---\nname: demo\ndescription: demo\n---\n\nSee [guide](references/guide.md).\n"
        source = self._source()
        with patch.object(source, "_fetch_file_content", return_value=md), \
             patch.object(source, "_get_repo_tree", return_value=None), \
             patch.object(source, "_fetch_file_bytes", return_value=b"# guide"):
            bundle = source.fetch("owner/repo/skills/demo")

        assert bundle is not None
        assert bundle.files["references/guide.md"] == b"# guide"
        assert bundle.metadata["complete"] is False
