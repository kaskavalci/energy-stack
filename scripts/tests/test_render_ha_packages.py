"""Tests for scripts/render-ha-packages.sh token substitution and fail-closed checks."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
RENDER_SCRIPT = REPO_ROOT / "scripts" / "render-ha-packages.sh"
SOURCE_ENV_SCRIPT = REPO_ROOT / "scripts" / "lib" / "source-site-env.sh"

FULL_SITE_ENV = """\
ENVOY_PV_ENTITY=sensor.envoy_test_pv
SIGEN_PLANT_SLUG=sigen_0
P1_POWER_NET_ENTITY=sensor.p1_net
P1_POWER_CONSUMPTION_ENTITY=sensor.p1_cons
P1_POWER_PRODUCTION_ENTITY=sensor.p1_prod
ZONNEPLAN_PRICE_SENSOR=sensor.zp_elec
KIDS_ROOM_AIRCO_SLUG=kids_room_airco
GUEST_ROOM_AIRCO_SLUG=guest_room_airco
AIRCO_RATELIMIT_REMAINING_SENSOR=sensor.kids_room_airco_ratelimit_remaining_day
HOME_OUTDOOR_TEMP_SENSOR=sensor.home_outdoor_temperature
ZONNEPLAN_GAS_PRICE_SENSOR=sensor.zonneplan_current_tariff_gas
HOUSEHOLD_PRESENCE_SENSOR=binary_sensor.anyone_effectively_home
KIDS_ROOM_TADO_CLIMATE=climate.tado_kids_primary
KIDS_ROOM_TADO_SECONDARY_CLIMATE=climate.tado_kids_secondary
KIDS_ROOM_TADO_WALL_TEMP_SENSOR=sensor.tado_kids_temp
GUEST_ROOM_TADO_CLIMATE=climate.tado_guest_trv
"""


class RenderHaPackagesTests(unittest.TestCase):
    def _make_sandbox(
        self, site_env: str, template_yaml: str, dashboard_yaml: str = ""
    ) -> Path:
        tmp = Path(tempfile.mkdtemp(prefix="render-ha-test-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "scripts" / "lib").mkdir(parents=True)
        (tmp / "config").mkdir()
        (tmp / "home-assistant" / "dashboards").mkdir(parents=True)
        shutil.copy2(RENDER_SCRIPT, tmp / "scripts" / "render-ha-packages.sh")
        shutil.copy2(SOURCE_ENV_SCRIPT, tmp / "scripts" / "lib" / "source-site-env.sh")
        (tmp / "config" / "site.env").write_text(site_env, encoding="utf-8")
        (tmp / "home-assistant" / "ha_sample.yaml").write_text(
            template_yaml, encoding="utf-8"
        )
        if dashboard_yaml:
            (tmp / "home-assistant" / "dashboards" / "sample_view.yaml").write_text(
                dashboard_yaml, encoding="utf-8"
            )
        return tmp

    def _run_render(self, tmp: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(tmp / "scripts" / "render-ha-packages.sh")],
            cwd=tmp,
            capture_output=True,
            text=True,
            env={k: v for k, v in os.environ.items() if k in ("PATH", "HOME")},
        )

    def test_renders_all_room_heating_tokens_in_packages_and_dashboards(self) -> None:
        template = (
            "a: climate.__KIDS_ROOM_AIRCO_SLUG__\n"
            "b: climate.__GUEST_ROOM_AIRCO_SLUG__\n"
            "c: __AIRCO_RATELIMIT_REMAINING_SENSOR__\n"
            "d: __HOME_OUTDOOR_TEMP_SENSOR__\n"
            "e: __ZONNEPLAN_GAS_PRICE_SENSOR__\n"
            "f: __HOUSEHOLD_PRESENCE_SENSOR__\n"
            "g: __KIDS_ROOM_TADO_CLIMATE__\n"
            "h: __KIDS_ROOM_TADO_SECONDARY_CLIMATE__\n"
            "i: __KIDS_ROOM_TADO_WALL_TEMP_SENSOR__\n"
            "j: __GUEST_ROOM_TADO_CLIMATE__\n"
        )
        dashboard = "entity: climate.__KIDS_ROOM_AIRCO_SLUG__\n"
        tmp = self._make_sandbox(FULL_SITE_ENV, template, dashboard)
        res = self._run_render(tmp)
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        rendered = (tmp / ".rendered" / "home-assistant" / "ha_sample.yaml").read_text(
            encoding="utf-8"
        )
        self.assertIn("a: climate.kids_room_airco", rendered)
        self.assertIn("b: climate.guest_room_airco", rendered)
        self.assertIn("c: sensor.kids_room_airco_ratelimit_remaining_day", rendered)
        self.assertIn("d: sensor.home_outdoor_temperature", rendered)
        self.assertIn("e: sensor.zonneplan_current_tariff_gas", rendered)
        self.assertIn("f: binary_sensor.anyone_effectively_home", rendered)
        self.assertIn("g: climate.tado_kids_primary", rendered)
        self.assertIn("h: climate.tado_kids_secondary", rendered)
        self.assertIn("i: sensor.tado_kids_temp", rendered)
        self.assertIn("j: climate.tado_guest_trv", rendered)
        self.assertNotIn("__", rendered)
        rendered_dash = (
            tmp / ".rendered" / "home-assistant" / "dashboards" / "sample_view.yaml"
        ).read_text(encoding="utf-8")
        self.assertIn("entity: climate.kids_room_airco", rendered_dash)

    def test_secondary_tado_defaults_to_primary_when_omitted(self) -> None:
        env_no_sec = "\n".join(
            line
            for line in FULL_SITE_ENV.splitlines()
            if not line.startswith("KIDS_ROOM_TADO_SECONDARY_CLIMATE=")
        )
        tmp = self._make_sandbox(
            env_no_sec + "\n", "sec: __KIDS_ROOM_TADO_SECONDARY_CLIMATE__\n"
        )
        res = self._run_render(tmp)
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        rendered = (tmp / ".rendered" / "home-assistant" / "ha_sample.yaml").read_text(
            encoding="utf-8"
        )
        self.assertIn("sec: climate.tado_kids_primary", rendered)

    def test_fails_closed_when_required_tado_var_empty(self) -> None:
        env_missing = FULL_SITE_ENV.replace(
            "KIDS_ROOM_TADO_CLIMATE=climate.tado_kids_primary",
            "KIDS_ROOM_TADO_CLIMATE=",
        )
        tmp = self._make_sandbox(env_missing, "k: __KIDS_ROOM_TADO_CLIMATE__\n")
        res = self._run_render(tmp)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("__KIDS_ROOM_TADO_CLIMATE__", res.stderr)

    def test_fails_closed_on_unreplaced_placeholder(self) -> None:
        tmp = self._make_sandbox(FULL_SITE_ENV, "bad: __UNKNOWN_FUTURE_TOKEN__\n")
        res = self._run_render(tmp)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("__UNKNOWN_FUTURE_TOKEN__", res.stderr)


if __name__ == "__main__":
    unittest.main()
