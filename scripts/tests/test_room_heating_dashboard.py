"""Tests for room_heating_view.yaml and idempotent Lovelace view upsert."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ruamel.yaml import YAML

REPO_ROOT = Path(__file__).resolve().parents[2]
LIB = REPO_ROOT / "scripts" / "lib"
sys.path.insert(0, str(LIB))

from ha_dashboard_view_merge import upsert_dashboard_view  # noqa: E402

VIEW_PATH = REPO_ROOT / "home-assistant" / "dashboards" / "room_heating_view.yaml"
MERGE_CLI = LIB / "ha_dashboard_view_merge.py"

PRESENCE_DASHBOARD_FIXTURE = """\
title: Presence & Heating
views:
  - title: Presence
    path: presence
    icon: mdi:home-account
    cards:
      - type: tile
        entity: binary_sensor.anyone_effectively_home
"""


class RoomHeatingDashboardTests(unittest.TestCase):
    def test_view_yaml_parses_with_heating_path_and_key_entities(self) -> None:
        y = YAML(typ="safe")
        view = y.load(VIEW_PATH.read_text(encoding="utf-8"))
        self.assertEqual(view["path"], "heating")
        self.assertEqual(view["title"], "Heating")
        raw = VIEW_PATH.read_text(encoding="utf-8")
        for expected in (
            "binary_sensor.daikin_cheaper_than_gas",
            "sensor.room_heating_airco_cost_per_kwh_th",
            "sensor.room_heating_gas_cost_per_kwh_th",
            "input_boolean.guest_or_babysitter_home",
            "schedule.kids_room_heating",
            "schedule.guest_room_heating",
            "climate.__KIDS_ROOM_AIRCO_SLUG__",
            "climate.__GUEST_ROOM_AIRCO_SLUG__",
        ):
            self.assertIn(expected, raw)

    def test_upsert_adds_heating_view_and_preserves_presence_view(self) -> None:
        view_text = VIEW_PATH.read_text(encoding="utf-8")
        merged = upsert_dashboard_view(PRESENCE_DASHBOARD_FIXTURE, view_text)
        y = YAML(typ="safe")
        parsed = y.load(merged)
        paths = [v["path"] for v in parsed["views"]]
        self.assertEqual(paths, ["presence", "heating"])

    def test_upsert_is_idempotent_and_deduplicates_matching_views(self) -> None:
        view_text = VIEW_PATH.read_text(encoding="utf-8")
        dup_dash = (
            PRESENCE_DASHBOARD_FIXTURE
            + "  - title: Old Heating 1\n    path: heating\n    cards: []\n"
            + "  - title: Old Heating 2\n    path: heating\n    cards: []\n"
        )
        merged = upsert_dashboard_view(dup_dash, view_text)
        twice = upsert_dashboard_view(merged, view_text)
        y = YAML(typ="safe")
        parsed = y.load(twice)
        paths = [v["path"] for v in parsed["views"]]
        self.assertEqual(paths, ["presence", "heating"])

    def test_upsert_handles_missing_views_and_rejects_non_mapping_root(self) -> None:
        view_text = VIEW_PATH.read_text(encoding="utf-8")
        merged = upsert_dashboard_view("title: Empty\n", view_text)
        y = YAML(typ="safe")
        parsed = y.load(merged)
        self.assertEqual([v["path"] for v in parsed["views"]], ["heating"])
        with self.assertRaises(ValueError):
            upsert_dashboard_view("- not_a_mapping\n", view_text)

    def test_cli_merges_files_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            live = Path(td) / "live.yaml"
            out = Path(td) / "out.yaml"
            live.write_text(PRESENCE_DASHBOARD_FIXTURE, encoding="utf-8")
            res = subprocess.run(
                [sys.executable, str(MERGE_CLI), "--live", str(live), "--view", str(VIEW_PATH), "--out", str(out)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            y = YAML(typ="safe")
            parsed = y.load(out.read_text(encoding="utf-8"))
            self.assertEqual([v["path"] for v in parsed["views"]], ["presence", "heating"])


if __name__ == "__main__":
    unittest.main()
