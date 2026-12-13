from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "fetch-release-notes.py"

_spec = importlib.util.spec_from_file_location("fetch_release_notes", SCRIPT_PATH)
assert _spec is not None and _spec.loader is not None
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


class FetchReleaseNotesTests(unittest.TestCase):
    def test_reads_pinned_emhass_tag_from_compose(self) -> None:
        tag = mod.read_pinned_tag(REPO_ROOT / "docker-compose.yml", "emhass")
        self.assertRegex(tag, r"^v\d+\.\d+\.\d+$")

    def test_select_release_range_returns_oldest_to_newest(self) -> None:
        releases = [
            {"tag_name": "v0.20.0", "draft": False, "prerelease": False, "body": "twenty"},
            {"tag_name": "v0.19.0", "draft": False, "prerelease": False, "body": "nineteen"},
            {"tag_name": "v0.18.10-rc1", "draft": False, "prerelease": True, "body": "rc"},
            {"tag_name": "v0.18.10", "draft": False, "prerelease": False, "body": "auth"},
            {"tag_name": "v0.18.7", "draft": False, "prerelease": False, "body": "old"},
        ]
        selected = mod.select_release_range(releases, "v0.18.7", "v0.20.0")
        self.assertEqual([r["tag_name"] for r in selected], ["v0.18.10", "v0.19.0", "v0.20.0"])

    def test_select_release_range_rejects_downgrade(self) -> None:
        releases = [
            {"tag_name": "v0.20.0", "draft": False, "prerelease": False},
            {"tag_name": "v0.18.7", "draft": False, "prerelease": False},
        ]
        with self.assertRaises(ValueError):
            mod.select_release_range(releases, "v0.20.0", "v0.18.7")

    def test_select_release_range_raises_when_tag_missing(self) -> None:
        releases = [{"tag_name": "v0.20.0", "draft": False, "prerelease": False}]
        with self.assertRaises(ValueError):
            mod.select_release_range(releases, "v0.18.7", "v0.20.0")

    def test_format_release_notes_trims_pr_spam_and_surfaces_signals(self) -> None:
        releases = [
            {
                "tag_name": "v0.18.10",
                "published_at": "2026-11-15T00:00:00Z",
                "html_url": "https://example.invalid/v0.18.10",
                "body": (
                    "### Security\n"
                    "- The web API now requires a token (`Authorization: Bearer <token>`).\n\n"
                    "## What's Changed\n"
                    "* bump dependabot noise\n"
                ),
            }
        ]
        out = mod.format_release_notes("owner/repo", "v0.18.7", "v0.18.10", releases)
        self.assertIn("## High-Signal Breaking / Auth / Migration Lines", out)
        self.assertIn("[v0.18.10]", out)
        self.assertIn("Authorization: Bearer <token>", out)
        self.assertNotIn("bump dependabot noise", out)


if __name__ == "__main__":
    unittest.main()
