# Daikin Room Heating Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move Kids Room and Guest Room heating schedules to Home Assistant, routing between Daikin Perfera aircos (internal thermostat + configurable offset via Onecta) and local HomeKit Tado Gas CV based on live Zonneplan dynamic electricity/gas prices, outdoor temperature, battery SOC, and household presence, with a new `Heating` tab in the existing `Presence & Heating` dashboard.

**Architecture:** A new Home Assistant package (`home-assistant/ha_room_heating.yaml`) rendered from `config/site.env` provides per-room helpers (omitting `initial:` so `restore_state` persists user calibrations), live economics/health template sensors, a shared quota-safe routing script (`script.room_heating_apply`), per-room routing automations (`mode: queued`), and a read-only Kids Room comfort watchdog. Weekly schedules (`schedule.kids_room_heating`, `schedule.guest_room_heating`) are UI-managed Storage helpers (not YAML). A rendered view fragment (`home-assistant/dashboards/room_heating_view.yaml`) is idempotently upserted as a `Heating` tab into live `${HA_CONFIG_DIR}/dashboards/home_presence.yaml` during deploy without overwriting the HA-local `Presence` tab or committing personal tracker names.

**Tech Stack:** Home Assistant Container (2026.11+, YAML packages + modern `triggers:`/`conditions:`/`actions:`/`action:` syntax + Jinja templates + Lovelace), Bash (`render-ha-packages.sh`, `deploy-home-assistant.sh`), Python 3 + `ruamel.yaml` + `unittest` (`.venv/bin/python`).

## Global Constraints

- **No secrets, IPs, usernames, or device serials in tracked files** (`AGENTS.md`): all site-specific entity IDs and slugs MUST come from gitignored `config/site.env` via `__TOKEN__` placeholders rendered by `scripts/render-ha-packages.sh`.
- **Omit `initial:` on all user-tuned helpers** (`input_boolean`, `input_select`, `input_number`, `input_datetime`) so Home Assistant `restore_state` preserves calibrated offsets, targets, and switches across deploys/restarts.
- **Schedules MUST be UI Storage helpers**, not YAML `schedule:` blocks (YAML schedules are read-only in the HA UI).
- **Zero `| float(0)` traps on prices or quota:** validate numeric sensors with `is_number`; guard `this` (`this is defined and this is not none and this.state is defined`); treat `unknown` Onecta `ratelimit_remaining_day` (after HA restart) as healthy.
- **No `ratelimit` inside `binary_sensor.daikin_cheaper_than_gas`:** low quota must never trigger a switch to Gas CV that spends a call turning off an already-running cheap airco.
- **Safe action ordering + `continue_on_error: true` + failure alerts:**
  - **If Airco fails (unhealthy, low quota, or start fails), ALWAYS fall back to Gas CV with a push alert (`script.emhass_push_alert`), even when `heat_source == 'Airco Only'`.**
  - Gas route MUST turn HomeKit Tado ON *before* attempting Daikin `turn_off`, and verify Daikin actually left `heat` (alert if `turn_off` fails).
  - Airco route MUST start Daikin and confirm `heat` *before* turning HomeKit Tado OFF; if Daikin start fails, immediately fall back to Gas CV + push alert.
- **Summer / cooling protection without trapping Tado ON:** Fold `summer_block_heat` into `should_heat` (never abort globally before Route 1 can shut Tado off). Never call `climate.turn_off` on Daikin unless `states(airco) == 'heat'`.
- **HA Jinja rounding & clamping:** No built-in `clamp` filter and avoid banker's `round(0)` dead zone — use monotonic half-up `[[((target_c + offset_c + 0.5) | int), 18] | max, 26] | min`.
- **Use `.venv/bin/python` (`ruamel.yaml` + stdlib `unittest`; `jinja2` and `pyyaml` are NOT installed in `.venv`).**
- **Do not create git commits unless explicitly approved by the operator** (`AGENTS.md`).

---

## File Structure

| Action | File | Responsibility |
|---|---|---|
| Modify | `config/site.env.example` | Document exact room-heating placeholder keys (no real serials). |
| Modify | `docs/ENTITY_CONTRACT.md` | Replace obsolete lines 26–34 & update line 42 (`reterminal_room_heating`), plus document UI-created `schedule.*` helpers and room-heating entities. |
| Modify | `scripts/render-ha-packages.sh` | Render all `__TOKEN__` placeholders safely (`patsub_replacement` off, uniform non-empty guards) and fail closed if any `__[A-Z0-9_]+__` token remains unreplaced. |
| Modify | `scripts/lib/ha_config_merge.py` | Add `reterminal_room_heating: !include ha_room_heating.yaml` to `ENERGY_STACK_MANIFEST`. |
| Modify | `scripts/deploy-home-assistant.sh` | Upload `ha_room_heating.yaml` and safely (`mktemp`, `trap`, `remote_quote`, SSH exit-code check) upsert `Heating` view into live `dashboards/home_presence.yaml` if present. |
| Create | `home-assistant/ha_room_heating.yaml` | Helpers, economics/health template sensors, `script.room_heating_apply`, per-room routing automations, and Kids Room comfort watchdog. |
| Create | `home-assistant/dashboards/room_heating_view.yaml` | Rendered Lovelace `Heating` view fragment (economics strip + Kids Room & Guest Room cards). |
| Create | `scripts/lib/ha_dashboard_view_merge.py` | Pure Python (`ruamel.yaml`) helper + CLI to idempotently upsert (and deduplicate) a named view into an existing Lovelace YAML dashboard while preserving other views. |
| Create | `scripts/tests/test_render_ha_packages.py` | Tests for `render-ha-packages.sh` token substitution (packages + dashboards), missing required vars, secondary Tado fallback, and unreplaced-token fail-closed check. |
| Modify | `scripts/tests/test_ha_config_merge.py` | Assert `ENERGY_STACK_MANIFEST` includes `reterminal_room_heating`. |
| Modify | `scripts/tests/test_ha_wud_deploy.py` | Update mock `render-ha-packages.sh` `touch` fixture and add test covering live `home_presence.yaml` backup + `Heating` view upsert. |
| Create | `scripts/tests/test_room_heating_package.py` | Structural regression tests verifying YAML validity, omitted `initial:`, guarded `this.state`, COP/hysteresis/SOC guards, quota tiers, summer protection, safe action order, failure alerts, and `gas_reconcile` invariants. |
| Create | `scripts/tests/test_room_heating_dashboard.py` | Tests for `room_heating_view.yaml` structure and `ha_dashboard_view_merge.py` idempotent upsert, dedup, error handling, and CLI. |

---

### Task 0: Pre-Build Live Checks & Operator UI Prep (Manual Prerequisite)

**Files:**
- Modify (gitignored, local only): `config/site.env`

**Interfaces:**
- Produces: Verified HomeKit Tado controller entity IDs in `config/site.env` and two UI Storage schedules (`schedule.kids_room_heating`, `schedule.guest_room_heating`) on live HA.

- [ ] **Step 1: Verify Kids Room dual HomeKit Tado behavior (live HA Developer Tools → Actions)**
  1. Call `climate.set_hvac_mode` (`heat`) + `climate.set_temperature` (`20`) on Kids Room's HomeKit wall thermostat (`SU...`). Confirm in HA States whether the Kids Room HomeKit TRV (`VA...`) mirrors `heat`/`20` and whether the boiler fires.
  2. Reset to `off`. Repeat calling `VA...` directly to confirm which entity is the true zone controller (and whether setting the other to `off` keeps both closed).
  3. Record the primary zone controller as `KIDS_ROOM_TADO_CLIMATE`, the secondary HomeKit entity (if distinct) as `KIDS_ROOM_TADO_SECONDARY_CLIMATE` (or set equal to primary if one controls both), and the wall thermostat's temperature sensor (`sensor.tado_smart_thermostat_<serial>_current_temperature`) as `KIDS_ROOM_TADO_WALL_TEMP_SENSOR`.

- [ ] **Step 2: Verify Tado Cloud Global Home/Away + `TIMER` overlay interaction**
  1. While Kids Room HomeKit Tado is set to `heat`, check the Tado app to confirm it reads **"Until ended by user"** (and does not inherit `kidsroom_cloud`'s `default_overlay_type: TIMER` / 60-min auto-cancel).
  2. Call `climate.set_preset_mode` (`preset_mode: home`) on `climate.living_room_cloud` (simulating `Heating: Return Home`) and note whether Kids Room HomeKit reverts to `off` within 5 s.
  3. Restore Kids Room Tado to its current state.

- [ ] **Step 3: Create the two UI Storage Schedule helpers in HA**
  In HA UI → *Settings → Devices & services → Helpers → Create Helper → Schedule*:
  1. Name: `Kids Room Heating` → verify entity ID is `schedule.kids_room_heating` (populate your desired night/day heating blocks).
  2. Name: `Guest Room Heating` → verify entity ID is `schedule.guest_room_heating` (leave empty or populate desired blocks).

- [ ] **Step 4: Populate room-heating keys in gitignored `config/site.env`**
  Append/update these keys in `config/site.env` with your live values:
  ```bash
  KIDS_ROOM_AIRCO_SLUG=kids_room_airco
  GUEST_ROOM_AIRCO_SLUG=guest_room_airco
  AIRCO_RATELIMIT_REMAINING_SENSOR=sensor.kids_room_airco_ratelimit_remaining_day
  HOME_OUTDOOR_TEMP_SENSOR=sensor.home_outdoor_temperature
  ZONNEPLAN_GAS_PRICE_SENSOR=sensor.zonneplan_current_tariff_gas
  HOUSEHOLD_PRESENCE_SENSOR=binary_sensor.anyone_effectively_home
  KIDS_ROOM_TADO_CLIMATE=<verified HomeKit Kids Room controller climate entity>
  KIDS_ROOM_TADO_SECONDARY_CLIMATE=<other Kids Room HomeKit climate entity, or same as primary>
  KIDS_ROOM_TADO_WALL_TEMP_SENSOR=<HomeKit Kids Room wall thermostat current_temperature sensor>
  GUEST_ROOM_TADO_CLIMATE=<HomeKit Guest Room TRV climate entity>
  ```

---

### Task 1: Render Pipeline, Deploy Manifest & Contract Docs

**Files:**
- Modify: `config/site.env.example:22-39`
- Modify: `scripts/render-ha-packages.sh:1-48`
- Modify: `scripts/lib/ha_config_merge.py:51-62`
- Modify: `scripts/deploy-home-assistant.sh:147-152`
- Modify: `docs/ENTITY_CONTRACT.md:26-43,140-144`
- Create: `scripts/tests/test_render_ha_packages.py`
- Modify: `scripts/tests/test_ha_config_merge.py:51-78`
- Modify: `scripts/tests/test_ha_wud_deploy.py:98-111`

**Interfaces:**
- Consumes: `config/site.env` sourced via `scripts/lib/source-site-env.sh`.
- Produces: Rendered `__KIDS_ROOM_AIRCO_SLUG__`, `__GUEST_ROOM_AIRCO_SLUG__`, `__AIRCO_RATELIMIT_REMAINING_SENSOR__`, `__HOME_OUTDOOR_TEMP_SENSOR__`, `__ZONNEPLAN_GAS_PRICE_SENSOR__`, `__HOUSEHOLD_PRESENCE_SENSOR__`, `__KIDS_ROOM_TADO_CLIMATE__`, `__KIDS_ROOM_TADO_SECONDARY_CLIMATE__`, `__KIDS_ROOM_TADO_WALL_TEMP_SENSOR__`, `__GUEST_ROOM_TADO_CLIMATE__` tokens in `.rendered/home-assistant/` (packages & dashboards), fail-closed unreplaced-token check, and `ENERGY_STACK_MANIFEST.packages["reterminal_room_heating"]`.

- [ ] **Step 1: Write failing tests for render pipeline and manifest ownership**

Create `scripts/tests/test_render_ha_packages.py`:
```python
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
```

Add assertion in `scripts/tests/test_ha_config_merge.py` inside `test_energy_stack_preserves_third_party_packages`:
```python
        self.assertIn(
            "reterminal_room_heating: !include ha_room_heating.yaml",
            out,
        )
```

- [ ] **Step 2: Run new tests to verify they fail**

Run:
```bash
./.venv/bin/python -m unittest scripts/tests/test_render_ha_packages.py scripts/tests/test_ha_config_merge.py -v
```
Expected: FAIL — `render-ha-packages.sh` leaves new tokens unreplaced and does not fail on `__UNKNOWN_FUTURE_TOKEN__`; `ha_config_merge` lacks `reterminal_room_heating`.

- [ ] **Step 3: Update `scripts/render-ha-packages.sh`, `config/site.env.example`, `scripts/lib/ha_config_merge.py`, `scripts/deploy-home-assistant.sh`, `scripts/tests/test_ha_wud_deploy.py`, and `docs/ENTITY_CONTRACT.md`**

Update `scripts/render-ha-packages.sh`:
```bash
#!/usr/bin/env bash
# Render home-assistant/*.yaml templates using config/site.env __PLACEHOLDER__ tokens.
set -euo pipefail
shopt -u patsub_replacement 2>/dev/null || true
unset CDPATH 2>/dev/null || true
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=lib/source-site-env.sh
source "${ROOT}/scripts/lib/source-site-env.sh"

OUT="${ROOT}/.rendered/home-assistant"
STAMP="${ROOT}/.rendered/render-stamp"

ENVOY_PV_ENTITY="${ENVOY_PV_ENTITY:-}"
SIGEN_PLANT_SLUG="${SIGEN_PLANT_SLUG:-}"
P1_POWER_NET_ENTITY="${P1_POWER_NET_ENTITY:-}"
P1_POWER_CONSUMPTION_ENTITY="${P1_POWER_CONSUMPTION_ENTITY:-}"
P1_POWER_PRODUCTION_ENTITY="${P1_POWER_PRODUCTION_ENTITY:-}"
ZONNEPLAN_PRICE_SENSOR="${ZONNEPLAN_PRICE_SENSOR:-}"
KIDS_ROOM_AIRCO_SLUG="${KIDS_ROOM_AIRCO_SLUG:-kids_room_airco}"
GUEST_ROOM_AIRCO_SLUG="${GUEST_ROOM_AIRCO_SLUG:-guest_room_airco}"
AIRCO_RATELIMIT_REMAINING_SENSOR="${AIRCO_RATELIMIT_REMAINING_SENSOR:-sensor.kids_room_airco_ratelimit_remaining_day}"
HOME_OUTDOOR_TEMP_SENSOR="${HOME_OUTDOOR_TEMP_SENSOR:-sensor.home_outdoor_temperature}"
ZONNEPLAN_GAS_PRICE_SENSOR="${ZONNEPLAN_GAS_PRICE_SENSOR:-sensor.zonneplan_current_tariff_gas}"
HOUSEHOLD_PRESENCE_SENSOR="${HOUSEHOLD_PRESENCE_SENSOR:-binary_sensor.anyone_effectively_home}"
KIDS_ROOM_TADO_CLIMATE="${KIDS_ROOM_TADO_CLIMATE:-}"
KIDS_ROOM_TADO_SECONDARY_CLIMATE="${KIDS_ROOM_TADO_SECONDARY_CLIMATE:-${KIDS_ROOM_TADO_CLIMATE}}"
KIDS_ROOM_TADO_WALL_TEMP_SENSOR="${KIDS_ROOM_TADO_WALL_TEMP_SENSOR:-}"
GUEST_ROOM_TADO_CLIMATE="${GUEST_ROOM_TADO_CLIMATE:-}"

replace_if_set() {
  local token="$1"
  local value="$2"
  if [[ -n "${value}" ]]; then
    content="${content//${token}/${value}}"
  fi
}

render_file() {
  local src="$1"
  local dest="$2"
  local content
  content="$(<"$src")"
  replace_if_set "__ENVOY_PV_ENTITY__" "${ENVOY_PV_ENTITY}"
  replace_if_set "__SIGEN_PLANT_SLUG__" "${SIGEN_PLANT_SLUG}"
  replace_if_set "__P1_POWER_NET_ENTITY__" "${P1_POWER_NET_ENTITY}"
  replace_if_set "__P1_POWER_CONSUMPTION_ENTITY__" "${P1_POWER_CONSUMPTION_ENTITY}"
  replace_if_set "__P1_POWER_PRODUCTION_ENTITY__" "${P1_POWER_PRODUCTION_ENTITY}"
  replace_if_set "__ZONNEPLAN_PRICE_SENSOR__" "${ZONNEPLAN_PRICE_SENSOR}"
  replace_if_set "__KIDS_ROOM_AIRCO_SLUG__" "${KIDS_ROOM_AIRCO_SLUG}"
  replace_if_set "__GUEST_ROOM_AIRCO_SLUG__" "${GUEST_ROOM_AIRCO_SLUG}"
  replace_if_set "__AIRCO_RATELIMIT_REMAINING_SENSOR__" "${AIRCO_RATELIMIT_REMAINING_SENSOR}"
  replace_if_set "__HOME_OUTDOOR_TEMP_SENSOR__" "${HOME_OUTDOOR_TEMP_SENSOR}"
  replace_if_set "__ZONNEPLAN_GAS_PRICE_SENSOR__" "${ZONNEPLAN_GAS_PRICE_SENSOR}"
  replace_if_set "__HOUSEHOLD_PRESENCE_SENSOR__" "${HOUSEHOLD_PRESENCE_SENSOR}"
  replace_if_set "__KIDS_ROOM_TADO_CLIMATE__" "${KIDS_ROOM_TADO_CLIMATE}"
  replace_if_set "__KIDS_ROOM_TADO_SECONDARY_CLIMATE__" "${KIDS_ROOM_TADO_SECONDARY_CLIMATE}"
  replace_if_set "__KIDS_ROOM_TADO_WALL_TEMP_SENSOR__" "${KIDS_ROOM_TADO_WALL_TEMP_SENSOR}"
  replace_if_set "__GUEST_ROOM_TADO_CLIMATE__" "${GUEST_ROOM_TADO_CLIMATE}"
  printf '%s' "$content" > "$dest"

  local leftover
  leftover="$(grep -Eo '__[A-Z0-9_]+__' "$dest" | sort -u || true)"
  if [[ -n "$leftover" ]]; then
    echo "ERROR: Unreplaced placeholder(s) in ${dest} (source ${src}):" >&2
    printf '%s\n' "$leftover" | sed 's/^/  /' >&2
    rm -f "$dest"
    exit 1
  fi
}

mkdir -p "${OUT}/dashboards"

for f in "${ROOT}"/home-assistant/*.yaml; do
  [[ -f "$f" ]] || continue
  render_file "$f" "${OUT}/$(basename "$f")"
done

for f in "${ROOT}"/home-assistant/dashboards/*.yaml; do
  [[ -f "$f" ]] || continue
  render_file "$f" "${OUT}/dashboards/$(basename "$f")"
done

if command -v shasum >/dev/null 2>&1; then
  shasum -a 256 "${ROOT}/config/site.env" | awk '{print $1}' > "${STAMP}"
elif command -v sha256sum >/dev/null 2>&1; then
  sha256sum "${ROOT}/config/site.env" | awk '{print $1}' > "${STAMP}"
else
  stat -f '%m' "${ROOT}/config/site.env" > "${STAMP}" 2>/dev/null || stat -c '%Y' "${ROOT}/config/site.env" > "${STAMP}"
fi

echo "Rendered HA packages -> ${OUT}"
```

Update `config/site.env.example` lines 32–38:
```bash
KIDS_ROOM_AIRCO_SLUG=kids_room_airco
GUEST_ROOM_AIRCO_SLUG=guest_room_airco
AIRCO_RATELIMIT_REMAINING_SENSOR=sensor.kids_room_airco_ratelimit_remaining_day
HOME_OUTDOOR_TEMP_SENSOR=sensor.home_outdoor_temperature
ZONNEPLAN_GAS_PRICE_SENSOR=sensor.zonneplan_current_tariff_gas
HOUSEHOLD_PRESENCE_SENSOR=binary_sensor.anyone_effectively_home
KIDS_ROOM_TADO_CLIMATE=climate.tado_smart_thermostat_CHANGE_ME
KIDS_ROOM_TADO_SECONDARY_CLIMATE=climate.tado_smart_radiator_thermostat_CHANGE_ME
KIDS_ROOM_TADO_WALL_TEMP_SENSOR=sensor.tado_smart_thermostat_CHANGE_ME_current_temperature
GUEST_ROOM_TADO_CLIMATE=climate.tado_smart_radiator_thermostat_CHANGE_ME
```

Update `scripts/lib/ha_config_merge.py` inside `ENERGY_STACK_MANIFEST.packages` (around line 60):
```python
        "reterminal_sigen_diagnostics": "!include ha_sigen_diagnostics.yaml",
        "reterminal_room_heating": "!include ha_room_heating.yaml",
```

Update `scripts/deploy-home-assistant.sh` line 147:
```bash
for f in ha_emhass.yaml ha_emhass_sensors.yaml ha_emhass_dashboard.yaml ha_emhass_monitoring.yaml ha_emhass_helpers.yaml ha_sigen_ems.yaml ha_sigen_diagnostics.yaml ha_room_heating.yaml; do
```

Update `scripts/tests/test_ha_wud_deploy.py` around line 107:
```python
            "touch \"$PWD/.rendered/home-assistant/ha_sigen_diagnostics.yaml\"\n"
            "touch \"$PWD/.rendered/home-assistant/ha_room_heating.yaml\"\n"
```

Update `docs/ENTITY_CONTRACT.md`:
1. Replace lines 26–34 (`config/site.env` mapping table) so obsolete keys (`KIDS_ROOM_AIRCO_CLIMATE`, `GUEST_ROOM_AIRCO_CLIMATE`, `KIDS_ROOM_AIRCO_OUTDOOR_TEMP_SENSOR`) are replaced cleanly with the exact keys above (`KIDS_ROOM_AIRCO_SLUG`, `GUEST_ROOM_AIRCO_SLUG`, `HOME_OUTDOOR_TEMP_SENSOR`, `HOUSEHOLD_PRESENCE_SENSOR`, `KIDS_ROOM_TADO_CLIMATE`, `KIDS_ROOM_TADO_SECONDARY_CLIMATE`, `KIDS_ROOM_TADO_WALL_TEMP_SENSOR`, `GUEST_ROOM_TADO_CLIMATE`, `AIRCO_RATELIMIT_REMAINING_SENSOR`, `ZONNEPLAN_GAS_PRICE_SENSOR`) and note on line 28 that room heating uses `sensor.__SIGEN_PLANT_SLUG___plant_battery_soc`.
2. Update line 42 (`Owned packages`) to include `reterminal_room_heating`.
3. Add a `## Room heating (Daikin Onecta + Tado HomeKit)` section before `## Related repos` documenting the two UI-managed Storage schedules (`schedule.kids_room_heating`, `schedule.guest_room_heating`) and the `Heating` view merged into live `dashboards/home_presence.yaml`.

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
./.venv/bin/python -m unittest scripts/tests/test_render_ha_packages.py scripts/tests/test_ha_config_merge.py scripts/tests/test_ha_wud_deploy.py -v
```
Expected: ALL PASS.

---

### Task 2: Room Heating Helpers & Economics/Health Template Sensors

**Files:**
- Create: `home-assistant/ha_room_heating.yaml`
- Create: `scripts/tests/test_room_heating_package.py`

**Interfaces:**
- Consumes: Rendered tokens from Task 1.
- Produces:
  - Helpers (all without `initial:`): `input_boolean.guest_or_babysitter_home`, `input_datetime.airco_quiet_start`, `input_datetime.airco_quiet_end`, `input_boolean.{kids_room,guest_room}_smart_heating`, `input_boolean.{kids_room,guest_room}_follow_presence`, `input_select.{kids_room,guest_room}_heat_source`, `input_number.{kids_room,guest_room}_target_temp`, `input_number.{kids_room,guest_room}_airco_offset`
  - Sensors: `sensor.room_heating_airco_cop_estimate`, `sensor.room_heating_gas_cost_per_kwh_th`, `sensor.room_heating_airco_cost_per_kwh_th`
  - Binary sensors: `binary_sensor.daikin_cheaper_than_gas`, `binary_sensor.kids_room_airco_healthy`, `binary_sensor.guest_room_airco_healthy`

- [ ] **Step 1: Write failing structural regression tests for helpers and template sensors**

Create `scripts/tests/test_room_heating_package.py`:
```python
"""Structural regression tests for home-assistant/ha_room_heating.yaml."""

from __future__ import annotations

import unittest
from pathlib import Path

from ruamel.yaml import YAML

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = REPO_ROOT / "home-assistant" / "ha_room_heating.yaml"


def load_package() -> dict:
    y = YAML(typ="safe")
    return y.load(PACKAGE_PATH.read_text(encoding="utf-8"))


class RoomHeatingHelpersAndSensorsTests(unittest.TestCase):
    def test_package_exists_and_parses_as_valid_yaml(self) -> None:
        data = load_package()
        self.assertIsInstance(data, dict)

    def test_no_yaml_schedule_blocks_defined(self) -> None:
        data = load_package()
        self.assertNotIn("schedule", data)

    def test_user_tuned_helpers_omit_initial(self) -> None:
        data = load_package()
        for domain in ("input_boolean", "input_select", "input_number", "input_datetime"):
            section = data.get(domain, {})
            self.assertTrue(section, f"expected helpers in {domain}")
            for name, cfg in section.items():
                self.assertNotIn(
                    "initial",
                    cfg or {},
                    f"{domain}.{name} must omit 'initial:' so HA restore_state preserves values",
                )

    def test_heat_source_options_include_explicit_off(self) -> None:
        data = load_package()
        expected = ["Auto (Cheapest)", "Airco Only", "Gas Only", "Off"]
        for room in ("kids_room", "guest_room"):
            opts = data["input_select"][f"{room}_heat_source"]["options"]
            self.assertEqual(opts, expected)

    def test_daikin_cheaper_than_gas_guards_this_uses_home_outdoor_temp_and_excludes_ratelimit(self) -> None:
        text = PACKAGE_PATH.read_text(encoding="utf-8")
        block = text.split("unique_id: daikin_cheaper_than_gas", 1)[1].split(
            "unique_id: kids_room_airco_healthy", 1
        )[0]
        self.assertIn("this is defined and this is not none and this.state is defined", block)
        self.assertIn("__HOME_OUTDOOR_TEMP_SENSOR__", block)
        self.assertNotIn("ratelimit", block)
        self.assertNotIn("| float(0)", block)
        self.assertIn("is_number", block)
        self.assertIn("Command Discharging", block)
        self.assertIn("-3.5", block)
        self.assertIn("-2.0", block)

    def test_airco_healthy_checks_mode_conflict_error_and_holiday(self) -> None:
        text = PACKAGE_PATH.read_text(encoding="utf-8")
        for slug in ("__KIDS_ROOM_AIRCO_SLUG__", "__GUEST_ROOM_AIRCO_SLUG__"):
            self.assertIn(f"binary_sensor.{slug}_climatecontrol_is_in_mode_conflict", text)
            self.assertIn(f"binary_sensor.{slug}_climatecontrol_is_in_error_state", text)
            self.assertIn(f"binary_sensor.{slug}_climatecontrol_is_holiday_mode_active", text)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
./.venv/bin/python -m unittest scripts/tests/test_room_heating_package.py -v
```
Expected: FAIL (`FileNotFoundError` for `ha_room_heating.yaml`).

- [ ] **Step 3: Create `home-assistant/ha_room_heating.yaml` with helpers and template sensors**

Create `home-assistant/ha_room_heating.yaml`:
```yaml
# Smart Room Heating (Kids Room & Guest Room): Daikin Onecta + local HomeKit Tado fallback.
# Rendered from config/site.env via scripts/render-ha-packages.sh.
# Schedules (schedule.kids_room_heating, schedule.guest_room_heating) MUST be UI Storage helpers.
# User-tuned helpers intentionally omit `initial:` so HA restore_state preserves calibrations.

input_boolean:
  guest_or_babysitter_home:
    name: Guest or babysitter home
    icon: mdi:account-supervisor
  kids_room_smart_heating:
    name: Kids room smart heating
    icon: mdi:thermostat-auto
  kids_room_follow_presence:
    name: Kids room follow presence
    icon: mdi:home-account
  guest_room_smart_heating:
    name: Guest room smart heating
    icon: mdi:thermostat-auto
  guest_room_follow_presence:
    name: Guest room follow presence
    icon: mdi:home-account

input_select:
  kids_room_heat_source:
    name: Kids room heat source
    icon: mdi:fire-circle
    options:
      - Auto (Cheapest)
      - Airco Only
      - Gas Only
      - "Off"
  guest_room_heat_source:
    name: Guest room heat source
    icon: mdi:fire-circle
    options:
      - Auto (Cheapest)
      - Airco Only
      - Gas Only
      - "Off"

input_number:
  kids_room_target_temp:
    name: Kids room target temperature
    min: 15.0
    max: 22.0
    step: 0.5
    mode: box
    unit_of_measurement: "°C"
    icon: mdi:thermometer
  kids_room_airco_offset:
    name: Kids room airco offset
    min: 0.0
    max: 5.0
    step: 0.5
    mode: box
    unit_of_measurement: "°C"
    icon: mdi:thermometer-plus
  guest_room_target_temp:
    name: Guest room target temperature
    min: 15.0
    max: 22.0
    step: 0.5
    mode: box
    unit_of_measurement: "°C"
    icon: mdi:thermometer
  guest_room_airco_offset:
    name: Guest room airco offset
    min: 0.0
    max: 5.0
    step: 0.5
    mode: box
    unit_of_measurement: "°C"
    icon: mdi:thermometer-plus

input_datetime:
  airco_quiet_start:
    name: Airco quiet fan start
    has_date: false
    has_time: true
    icon: mdi:weather-night
  airco_quiet_end:
    name: Airco quiet fan end
    has_date: false
    has_time: true
    icon: mdi:weather-sunny

template:
  - sensor:
      - name: Room heating airco COP estimate
        unique_id: room_heating_airco_cop_estimate
        default_entity_id: sensor.room_heating_airco_cop_estimate
        state_class: measurement
        icon: mdi:heat-pump
        state: >
          {% set raw_t = states('__HOME_OUTDOOR_TEMP_SENSOR__') %}
          {% if not (raw_t | is_number) %}
            3.2
          {% else %}
            {% set t = raw_t | float %}
            {% if t <= -3.0 %}
              2.5
            {% elif t <= 2.0 %}
              {{ (2.5 + (t + 3.0) * (3.1 - 2.5) / 5.0) | round(2) }}
            {% elif t <= 7.0 %}
              {{ (3.1 + (t - 2.0) * (3.8 - 3.1) / 5.0) | round(2) }}
            {% elif t <= 12.0 %}
              {{ (3.8 + (t - 7.0) * (4.2 - 3.8) / 5.0) | round(2) }}
            {% else %}
              4.2
            {% endif %}
          {% endif %}

      - name: Room heating gas cost per kWh thermal
        unique_id: room_heating_gas_cost_per_kwh_th
        default_entity_id: sensor.room_heating_gas_cost_per_kwh_th
        unit_of_measurement: "€/kWh"
        state_class: measurement
        icon: mdi:fire
        availability: "{{ states('__ZONNEPLAN_GAS_PRICE_SENSOR__') | is_number }}"
        state: >
          {{ (states('__ZONNEPLAN_GAS_PRICE_SENSOR__') | float / 9.0) | round(4) }}

      - name: Room heating airco cost per kWh thermal
        unique_id: room_heating_airco_cost_per_kwh_th
        default_entity_id: sensor.room_heating_airco_cost_per_kwh_th
        unit_of_measurement: "€/kWh"
        state_class: measurement
        icon: mdi:air-conditioner
        availability: >
          {{ states('__ZONNEPLAN_PRICE_SENSOR__') | is_number
             and states('sensor.room_heating_airco_cop_estimate') | is_number }}
        state: >
          {% set elec = states('__ZONNEPLAN_PRICE_SENSOR__') | float %}
          {% set cop = states('sensor.room_heating_airco_cop_estimate') | float %}
          {{ (elec / cop) | round(4) }}

  - binary_sensor:
      - name: Daikin cheaper than gas
        unique_id: daikin_cheaper_than_gas
        default_entity_id: binary_sensor.daikin_cheaper_than_gas
        icon: mdi:cash-check
        state: >
          {% set prev_on = (this is defined and this is not none and this.state is defined and this.state == 'on') %}
          {% set raw_t = states('__HOME_OUTDOOR_TEMP_SENSOR__') %}
          {% set t = raw_t | float if (raw_t | is_number) else 5.0 %}
          {% set cold_ok = (t >= -3.5) if prev_on else (t >= -2.0) %}
          {% if not cold_ok %}
            false
          {% else %}
            {% set raw_e = states('__ZONNEPLAN_PRICE_SENSOR__') %}
            {% set raw_g = states('__ZONNEPLAN_GAS_PRICE_SENSOR__') %}
            {% set raw_cop = states('sensor.room_heating_airco_cop_estimate') %}
            {% if not (raw_e | is_number and raw_g | is_number and raw_cop | is_number) %}
              {{ t >= 2.0 }}
            {% else %}
              {% set airco_cost = (raw_e | float) / (raw_cop | float) %}
              {% set gas_cost = (raw_g | float) / 9.0 %}
              {% if airco_cost < gas_cost %}
                true
              {% else %}
                {% set raw_soc = states('sensor.__SIGEN_PLANT_SLUG___plant_battery_soc') %}
                {% set ems_mode = states('select.__SIGEN_PLANT_SLUG___plant_remote_ems_control_mode') %}
                {% set ems_discharging = ems_mode.startswith('Command Discharging') %}
                {% if (raw_soc | is_number) and (not ems_discharging) %}
                  {% set soc = raw_soc | float %}
                  {% set soc_ok = (soc >= 25.0) if prev_on else (soc >= 35.0) %}
                  {% set mult = 1.35 if soc >= 50.0 else 1.15 %}
                  {{ soc_ok and (airco_cost < gas_cost * mult) }}
                {% else %}
                  false
                {% endif %}
              {% endif %}
            {% endif %}
          {% endif %}
        attributes:
          outdoor_temp_c: "{{ states('__HOME_OUTDOOR_TEMP_SENSOR__') }}"
          cop_estimate: "{{ states('sensor.room_heating_airco_cop_estimate') }}"
          gas_cost_per_kwh_th: "{{ states('sensor.room_heating_gas_cost_per_kwh_th') }}"
          airco_cost_per_kwh_th: "{{ states('sensor.room_heating_airco_cost_per_kwh_th') }}"

      - name: Kids room airco healthy
        unique_id: kids_room_airco_healthy
        default_entity_id: binary_sensor.kids_room_airco_healthy
        device_class: connectivity
        state: >
          {{ states('climate.__KIDS_ROOM_AIRCO_SLUG__') not in ['unavailable', 'unknown']
             and not is_state('binary_sensor.__KIDS_ROOM_AIRCO_SLUG___climatecontrol_is_in_mode_conflict', 'on')
             and not is_state('binary_sensor.__KIDS_ROOM_AIRCO_SLUG___climatecontrol_is_in_error_state', 'on')
             and not is_state('binary_sensor.__KIDS_ROOM_AIRCO_SLUG___climatecontrol_is_holiday_mode_active', 'on') }}

      - name: Guest room airco healthy
        unique_id: guest_room_airco_healthy
        default_entity_id: binary_sensor.guest_room_airco_healthy
        device_class: connectivity
        state: >
          {{ states('climate.__GUEST_ROOM_AIRCO_SLUG__') not in ['unavailable', 'unknown']
             and not is_state('binary_sensor.__GUEST_ROOM_AIRCO_SLUG___climatecontrol_is_in_mode_conflict', 'on')
             and not is_state('binary_sensor.__GUEST_ROOM_AIRCO_SLUG___climatecontrol_is_in_error_state', 'on')
             and not is_state('binary_sensor.__GUEST_ROOM_AIRCO_SLUG___climatecontrol_is_holiday_mode_active', 'on') }}
```

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
./.venv/bin/python -m unittest scripts/tests/test_room_heating_package.py -v
```
Expected: ALL PASS.

---

### Task 3: Routing Script, Per-Room Control Automations & Comfort Watchdog

**Files:**
- Modify: `home-assistant/ha_room_heating.yaml` (append `script:` and `automation:` blocks using consistent modern HA 2026.11 `action:` syntax)
- Modify: `scripts/tests/test_room_heating_package.py` (add script & automation safety tests)

**Interfaces:**
- Consumes: All helpers and template sensors from Task 2, UI Storage schedules (`schedule.kids_room_heating`, `schedule.guest_room_heating`), and existing `script.emhass_push_alert` from `home-assistant/ha_emhass_monitoring.yaml`.
- Produces: `script.room_heating_apply`, `automation.kids_room_smart_heating_control`, `automation.guest_room_smart_heating_control`, `automation.kids_room_heating_comfort_watchdog`.

- [ ] **Step 1: Write failing tests for script & automation invariants**

Append to `scripts/tests/test_room_heating_package.py`:
```python
class RoomHeatingControlTests(unittest.TestCase):
    def test_apply_script_and_automations_use_queued_mode(self) -> None:
        data = load_package()
        apply_script = data["script"]["room_heating_apply"]
        self.assertEqual(apply_script["mode"], "queued")
        self.assertGreaterEqual(apply_script["max"], 10)
        autos = {a["id"]: a for a in data["automation"]}
        for aid in ("kids_room_smart_heating_control", "guest_room_smart_heating_control"):
            self.assertEqual(autos[aid]["mode"], "queued")
            self.assertGreaterEqual(autos[aid]["max"], 10)

    def test_consistent_modern_action_syntax_no_legacy_service_key(self) -> None:
        text = PACKAGE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("service:", text)

    def test_summer_block_folds_into_should_heat_and_never_turns_off_cool_or_dry(self) -> None:
        text = PACKAGE_PATH.read_text(encoding="utf-8")
        script_txt = text.split("room_heating_apply:", 1)[1].split("\nautomation:", 1)[0]
        self.assertIn("summer_block_heat:", script_txt)
        self.assertIn("not summer_block_heat", script_txt)
        self.assertIn("airco_state in ['cool', 'dry']", script_txt)
        self.assertIn("airco_state == 'heat'", script_txt)
        self.assertNotIn("airco_state != 'off'", script_txt)

    def test_monotonic_half_up_rounding_and_26_upper_clamp(self) -> None:
        text = PACKAGE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("| clamp", text)
        self.assertIn("((target_c + offset_c + 0.5) | int)", text)
        self.assertIn(", 18] | max, 26] | min", text)

    def test_return_home_delay_lives_in_automations_not_script(self) -> None:
        text = PACKAGE_PATH.read_text(encoding="utf-8")
        script_txt = text.split("room_heating_apply:", 1)[1].split("\nautomation:", 1)[0]
        auto_txt = text.split("\nautomation:", 1)[1]
        self.assertNotIn("gas_delay_seconds", script_txt)
        self.assertIn("trigger.id == 'return_home'", auto_txt)
        self.assertIn("seconds: 25", auto_txt)

    def test_gas_route_starts_tado_before_daikin_turn_off_with_verify_alert(self) -> None:
        text = PACKAGE_PATH.read_text(encoding="utf-8")
        gas_branch = text.split("# Route 3: Gas CV", 1)[1].split("\nautomation:", 1)[0]
        tado_idx = gas_branch.index("action: climate.set_hvac_mode")
        daikin_off_idx = gas_branch.index("action: climate.turn_off")
        self.assertLess(tado_idx, daikin_off_idx)
        self.assertIn("continue_on_error: true", gas_branch)
        self.assertIn("wait_template:", gas_branch)
        self.assertIn("Daikin Turn-Off Failed", gas_branch)

    def test_airco_route_starts_daikin_verifies_heat_and_falls_back_to_gas_on_failure(self) -> None:
        text = PACKAGE_PATH.read_text(encoding="utf-8")
        airco_branch = text.split("# Route 2: Daikin Airco", 1)[1].split("# Route 3: Gas CV", 1)[0]
        daikin_heat_idx = airco_branch.index("hvac_mode: heat")
        tado_off_idx = airco_branch.index('hvac_mode: "off"')
        self.assertLess(daikin_heat_idx, tado_off_idx)
        self.assertIn("seconds: 3", airco_branch)
        self.assertIn("states(airco_entity) == 'heat'", airco_branch)
        self.assertIn("Daikin Start Failed", airco_branch)
        self.assertIn("states(tado_primary_entity) not in ['off', 'unavailable', 'unknown']", airco_branch)

    def test_gas_reconcile_handles_unavailable_airco_and_never_triggers_on_airco_route(self) -> None:
        text = PACKAGE_PATH.read_text(encoding="utf-8")
        auto_txt = text.split("\nautomation:", 1)[1]
        self.assertIn("not is_state('climate.__KIDS_ROOM_AIRCO_SLUG__', 'heat')", auto_txt)
        self.assertIn("not is_state('climate.__GUEST_ROOM_AIRCO_SLUG__', 'heat')", auto_txt)
        self.assertIn("gas_routed", auto_txt)

    def test_presence_triggers_guard_startup_transitions_and_watchdog_present(self) -> None:
        text = PACKAGE_PATH.read_text(encoding="utf-8")
        auto_txt = text.split("\nautomation:", 1)[1]
        self.assertIn("event: start", auto_txt)
        self.assertIn("from: \"off\"", auto_txt)
        self.assertIn("from: \"on\"", auto_txt)
        self.assertIn("minutes: 20", auto_txt)
        self.assertIn("kids_room_heating_comfort_watchdog", auto_txt)
        self.assertIn("__KIDS_ROOM_TADO_WALL_TEMP_SENSOR__", auto_txt)
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
./.venv/bin/python -m unittest scripts/tests/test_room_heating_package.py -v
```
Expected: FAIL (`KeyError: 'script'`).

- [ ] **Step 3: Append `script:` and `automation:` blocks to `home-assistant/ha_room_heating.yaml`**

Append to `home-assistant/ha_room_heating.yaml`:
```yaml
script:
  room_heating_apply:
    alias: Room heating apply
    mode: queued
    max: 10
    fields:
      room_key:
        selector:
          text:
      airco_entity:
        selector:
          entity:
      airco_healthy_entity:
        selector:
          entity:
      tado_primary_entity:
        selector:
          entity:
      tado_secondary_entity:
        default: ""
        selector:
          text:
    sequence:
      - variables:
          smart_on: "{{ is_state('input_boolean.' ~ room_key ~ '_smart_heating', 'on') }}"
          heat_source: "{{ states('input_select.' ~ room_key ~ '_heat_source') }}"
          sched_on: "{{ is_state('schedule.' ~ room_key ~ '_heating', 'on') }}"
          follow_presence: "{{ is_state('input_boolean.' ~ room_key ~ '_follow_presence', 'on') }}"
          override_home: "{{ is_state('input_boolean.guest_or_babysitter_home', 'on') }}"
          anyone_home: "{{ is_state('__HOUSEHOLD_PRESENCE_SENSOR__', 'on') }}"
          presence_ok: "{{ (not follow_presence) or override_home or anyone_home }}"
          airco_state: "{{ states(airco_entity) }}"
          airco_healthy: "{{ is_state(airco_healthy_entity, 'on') }}"
          daikin_cheaper: "{{ is_state('binary_sensor.daikin_cheaper_than_gas', 'on') }}"
          raw_outdoor: "{{ states('__HOME_OUTDOOR_TEMP_SENSOR__') }}"
          outdoor_c: "{{ raw_outdoor | float if (raw_outdoor | is_number) else 5.0 }}"
          summer_block_heat: "{{ (airco_state in ['cool', 'dry']) or (outdoor_c >= 18.0 and airco_state != 'heat') }}"
          should_heat: "{{ sched_on and presence_ok and (heat_source != 'Off') and (not summer_block_heat) }}"
          raw_quota: "{{ states('__AIRCO_RATELIMIT_REMAINING_SENSOR__') }}"
          quota_remaining: "{{ raw_quota | float | int if (raw_quota | is_number) else 100 }}"
          raw_target: "{{ states('input_number.' ~ room_key ~ '_target_temp') }}"
          target_c: "{{ raw_target | float if (raw_target | is_number) else 17.0 }}"
          raw_offset: "{{ states('input_number.' ~ room_key ~ '_airco_offset') }}"
          offset_c: "{{ raw_offset | float if (raw_offset | is_number) else 2.5 }}"
          daikin_setpoint: "{{ [[((target_c + offset_c + 0.5) | int), 18] | max, 26] | min }}"
          quiet_start: "{{ states('input_datetime.airco_quiet_start') if states('input_datetime.airco_quiet_start') not in ['unknown', 'unavailable', ''] else '19:01:00' }}"
          quiet_end: "{{ states('input_datetime.airco_quiet_end') if states('input_datetime.airco_quiet_end') not in ['unknown', 'unavailable', ''] else '08:01:00' }}"
          now_t: "{{ now().strftime('%H:%M:%S') }}"
          is_quiet_time: >-
            {% if quiet_start > quiet_end %}
              {{ now_t >= quiet_start or now_t < quiet_end }}
            {% else %}
              {{ now_t >= quiet_start and now_t < quiet_end }}
            {% endif %}
          desired_fan: "{{ 'quiet' if is_quiet_time else 'auto' }}"
          airco_curr_temp: "{{ state_attr(airco_entity, 'temperature') | float(-999) }}"
          airco_curr_fan: "{{ state_attr(airco_entity, 'fan_mode') | default('', true) }}"
          tado_secondary_safe: "{{ tado_secondary_entity | default('', true) | trim }}"
          has_secondary_tado: "{{ (tado_secondary_safe != '') and (tado_secondary_safe != tado_primary_entity) }}"
          can_use_airco: >-
            {{ airco_healthy and (airco_state == 'heat' or quota_remaining >= 10) }}
          use_airco: >-
            {{ should_heat and (
                 (heat_source == 'Airco Only' and can_use_airco)
                 or (heat_source == 'Auto (Cheapest)' and daikin_cheaper and can_use_airco)
               ) }}
          use_gas: "{{ should_heat and (not use_airco) }}"
          airco_forced_fallback_reason: >-
            {% if heat_source in ['Auto (Cheapest)', 'Airco Only'] and use_gas %}
              {% if not airco_healthy %}
                airco_unhealthy
              {% elif airco_state != 'heat' and quota_remaining < 10 %}
                quota_low
              {% else %}
                ""
              {% endif %}
            {% else %}
              ""
            {% endif %}

      - condition: template
        value_template: "{{ smart_on }}"

      - choose:
          # Route 1: Not Heating (schedule off, away, heat_source == Off, or summer_block_heat)
          - conditions:
              - condition: template
                value_template: "{{ not should_heat }}"
            sequence:
              - if:
                  - condition: template
                    value_template: "{{ airco_state == 'heat' }}"
                then:
                  - action: climate.turn_off
                    continue_on_error: true
                    target:
                      entity_id: "{{ airco_entity }}"
                  - wait_template: "{{ states(airco_entity) != 'heat' }}"
                    timeout: "00:00:15"
                    continue_on_timeout: true
                  - if:
                      - condition: template
                        value_template: "{{ not wait.completed }}"
                    then:
                      - action: script.emhass_push_alert
                        data:
                          title: "Room Heating: Daikin Turn-Off Failed"
                          message: "{{ room_key }} ({{ airco_entity }}) stayed in heat mode after turn_off attempt."
              - if:
                  - condition: template
                    value_template: "{{ states(tado_primary_entity) not in ['off', 'unavailable', 'unknown'] }}"
                then:
                  - action: climate.set_hvac_mode
                    continue_on_error: true
                    target:
                      entity_id: "{{ tado_primary_entity }}"
                    data:
                      hvac_mode: "off"
              - if:
                  - condition: template
                    value_template: "{{ has_secondary_tado and states(tado_secondary_safe) not in ['off', 'unavailable', 'unknown'] }}"
                then:
                  - action: climate.set_hvac_mode
                    continue_on_error: true
                    target:
                      entity_id: "{{ tado_secondary_safe }}"
                    data:
                      hvac_mode: "off"

          # Route 2: Daikin Airco (start & confirm Daikin FIRST; fall back to Gas CV + alert if start fails)
          - conditions:
              - condition: template
                value_template: "{{ use_airco }}"
            sequence:
              - variables:
                  starting_from_off: "{{ airco_state != 'heat' }}"
                  # On cold start, always set desired_fan when quota >= 10 so bedtime starts never blast loud.
                  need_temp_write: >-
                    {{ (starting_from_off or quota_remaining >= 20)
                       and ((airco_curr_temp - daikin_setpoint) | abs > 0.1) }}
                  need_fan_write: >-
                    {{ (starting_from_off or quota_remaining >= 30)
                       and (airco_curr_fan != desired_fan) }}
              - if:
                  - condition: template
                    value_template: "{{ starting_from_off }}"
                then:
                  - action: climate.set_hvac_mode
                    continue_on_error: true
                    target:
                      entity_id: "{{ airco_entity }}"
                    data:
                      hvac_mode: heat
                  - wait_template: "{{ states(airco_entity) == 'heat' }}"
                    timeout: "00:00:15"
                    continue_on_timeout: true
                  - if:
                      - condition: template
                        value_template: "{{ not wait.completed }}"
                    then:
                      - action: script.emhass_push_alert
                        data:
                          title: "Room Heating: Daikin Start Failed"
                          message: "{{ room_key }} ({{ airco_entity }}) failed to enter heat mode — falling back to Gas CV."
                      - if:
                          - condition: template
                            value_template: "{{ states(tado_primary_entity) not in ['unavailable', 'unknown'] }}"
                        then:
                          - action: climate.set_hvac_mode
                            target:
                              entity_id: "{{ tado_primary_entity }}"
                            data:
                              hvac_mode: heat
                          - action: climate.set_temperature
                            target:
                              entity_id: "{{ tado_primary_entity }}"
                            data:
                              temperature: "{{ target_c }}"
                      - stop: "Daikin start failed; Gas CV fallback activated"
                  - delay:
                      seconds: 3
              - if:
                  - condition: template
                    value_template: "{{ need_temp_write }}"
                then:
                  - action: climate.set_temperature
                    continue_on_error: true
                    target:
                      entity_id: "{{ airco_entity }}"
                    data:
                      temperature: "{{ daikin_setpoint }}"
                  - if:
                      - condition: template
                        value_template: "{{ need_fan_write }}"
                    then:
                      - delay:
                          seconds: 3
              - if:
                  - condition: template
                    value_template: "{{ need_fan_write }}"
                then:
                  - action: climate.set_fan_mode
                    continue_on_error: true
                    target:
                      entity_id: "{{ airco_entity }}"
                    data:
                      fan_mode: "{{ desired_fan }}"
              - if:
                  - condition: template
                    value_template: "{{ states(tado_primary_entity) not in ['off', 'unavailable', 'unknown'] }}"
                then:
                  - action: climate.set_hvac_mode
                    continue_on_error: true
                    target:
                      entity_id: "{{ tado_primary_entity }}"
                    data:
                      hvac_mode: "off"
              - if:
                  - condition: template
                    value_template: "{{ has_secondary_tado and states(tado_secondary_safe) not in ['off', 'unavailable', 'unknown'] }}"
                then:
                  - action: climate.set_hvac_mode
                    continue_on_error: true
                    target:
                      entity_id: "{{ tado_secondary_safe }}"
                    data:
                      hvac_mode: "off"

          # Route 3: Gas CV (start HomeKit Tado FIRST; then turn Daikin off + verify/alert)
          - conditions:
              - condition: template
                value_template: "{{ use_gas }}"
            sequence:
              - if:
                  - condition: template
                    value_template: "{{ airco_forced_fallback_reason | trim == 'quota_low' and states(tado_primary_entity) != 'heat' }}"
                then:
                  - action: script.emhass_push_alert
                    data:
                      title: "Room Heating: Onecta Quota Low"
                      message: "{{ room_key }} fell back to Gas CV because Onecta quota is low ({{ quota_remaining }} left)."
              - if:
                  - condition: template
                    value_template: "{{ states(tado_primary_entity) in ['unavailable', 'unknown'] }}"
                then:
                  - action: script.emhass_push_alert
                    data:
                      title: "Room Heating: Tado Unavailable"
                      message: "{{ room_key }} needs Gas CV fallback but {{ tado_primary_entity }} is {{ states(tado_primary_entity) }}."
                else:
                  - if:
                      - condition: template
                        value_template: "{{ states(tado_primary_entity) != 'heat' }}"
                    then:
                      - action: climate.set_hvac_mode
                        target:
                          entity_id: "{{ tado_primary_entity }}"
                        data:
                          hvac_mode: heat
                  - if:
                      - condition: template
                        value_template: "{{ (state_attr(tado_primary_entity, 'temperature') | float(-999) - target_c) | abs > 0.1 }}"
                    then:
                      - action: climate.set_temperature
                        target:
                          entity_id: "{{ tado_primary_entity }}"
                        data:
                          temperature: "{{ target_c }}"
              - if:
                  - condition: template
                    value_template: "{{ airco_state == 'heat' }}"
                then:
                  - action: climate.turn_off
                    continue_on_error: true
                    target:
                      entity_id: "{{ airco_entity }}"
                  - wait_template: "{{ states(airco_entity) != 'heat' }}"
                    timeout: "00:00:15"
                    continue_on_timeout: true
                  - if:
                      - condition: template
                        value_template: "{{ not wait.completed }}"
                    then:
                      - action: script.emhass_push_alert
                        data:
                          title: "Room Heating: Daikin Turn-Off Failed"
                          message: "{{ room_key }} switched to Gas CV but {{ airco_entity }} stayed in heat mode (possible dual heating)."

automation:
  - id: kids_room_smart_heating_control
    alias: "Room Heating: Kids Room Control"
    mode: queued
    max: 10
    triggers:
      - trigger: state
        entity_id: schedule.kids_room_heating
        not_from:
          - unknown
          - unavailable
      - trigger: state
        entity_id:
          - input_boolean.kids_room_smart_heating
          - input_select.kids_room_heat_source
          - input_boolean.kids_room_follow_presence
          - input_boolean.guest_or_babysitter_home
        not_from:
          - unknown
          - unavailable
      - trigger: state
        entity_id:
          - input_number.kids_room_target_temp
          - input_number.kids_room_airco_offset
        for:
          seconds: 10
        not_from:
          - unknown
          - unavailable
      - trigger: state
        entity_id: binary_sensor.daikin_cheaper_than_gas
        for:
          minutes: 20
        not_from:
          - unknown
          - unavailable
      - trigger: state
        entity_id: binary_sensor.kids_room_airco_healthy
        id: airco_unhealthy
        from: "on"
        to: "off"
        for:
          minutes: 5
      - trigger: state
        entity_id: binary_sensor.kids_room_airco_healthy
        from: "off"
        to: "on"
        for:
          minutes: 2
      - trigger: state
        entity_id: __HOUSEHOLD_PRESENCE_SENSOR__
        from: "on"
        to: "off"
        for:
          minutes: 20
      - trigger: state
        entity_id: __HOUSEHOLD_PRESENCE_SENSOR__
        id: return_home
        from: "off"
        to: "on"
      - trigger: homeassistant
        id: ha_start
        event: start
      - trigger: time
        at:
          - input_datetime.airco_quiet_start
          - input_datetime.airco_quiet_end
      - trigger: state
        entity_id:
          - input_datetime.airco_quiet_start
          - input_datetime.airco_quiet_end
        not_from:
          - unknown
          - unavailable
      - trigger: state
        entity_id: __KIDS_ROOM_TADO_CLIMATE__
        for:
          seconds: 30
        not_from:
          - unknown
          - unavailable
      - trigger: time_pattern
        minutes: "/20"
        id: gas_reconcile
    conditions:
      - condition: state
        entity_id: input_boolean.kids_room_smart_heating
        state: "on"
      - condition: template
        value_template: >-
          {% set heat_source = states('input_select.kids_room_heat_source') %}
          {% set follow = is_state('input_boolean.kids_room_follow_presence', 'on') %}
          {% set presence_ok = (not follow)
             or is_state('input_boolean.guest_or_babysitter_home', 'on')
             or is_state('__HOUSEHOLD_PRESENCE_SENSOR__', 'on') %}
          {% set raw_q = states('__AIRCO_RATELIMIT_REMAINING_SENSOR__') %}
          {% set quota = raw_q | float | int if (raw_q | is_number) else 100 %}
          {% set gas_routed = (heat_source == 'Gas Only')
             or (heat_source == 'Auto (Cheapest)'
                 and (not is_state('binary_sensor.daikin_cheaper_than_gas', 'on')
                      or not is_state('binary_sensor.kids_room_airco_healthy', 'on')
                      or quota < 10))
             or (heat_source == 'Airco Only'
                 and (not is_state('binary_sensor.kids_room_airco_healthy', 'on')
                      or quota < 10)) %}
          {{ trigger.id != 'gas_reconcile'
             or (is_state('schedule.kids_room_heating', 'on')
                 and presence_ok
                 and gas_routed
                 and not is_state('climate.__KIDS_ROOM_AIRCO_SLUG__', 'heat')) }}
    actions:
      - if:
          - condition: template
            value_template: "{{ trigger.id == 'ha_start' }}"
        then:
          - delay:
              seconds: 60
      - if:
          - condition: template
            value_template: "{{ trigger.id == 'return_home' }}"
        then:
          - delay:
              seconds: 25
      - if:
          - condition: template
            value_template: >-
              {% set raw_t = states('__HOME_OUTDOOR_TEMP_SENSOR__') %}
              {% set t = raw_t | float if (raw_t | is_number) else 5.0 %}
              {% set follow = is_state('input_boolean.kids_room_follow_presence', 'on') %}
              {% set presence_ok = (not follow)
                 or is_state('input_boolean.guest_or_babysitter_home', 'on')
                 or is_state('__HOUSEHOLD_PRESENCE_SENSOR__', 'on') %}
              {{ trigger.id == 'airco_unhealthy'
                 and is_state('schedule.kids_room_heating', 'on')
                 and presence_ok
                 and t < 18.0
                 and states('input_select.kids_room_heat_source') in ['Auto (Cheapest)', 'Airco Only'] }}
        then:
          - action: script.emhass_push_alert
            data:
              title: "Room Heating: Kids Room Airco Unhealthy"
              message: "Kids room airco unavailable, in error, holiday, or mode conflict for 5m — falling back to Gas CV."
      - action: script.room_heating_apply
        data:
          room_key: kids_room
          airco_entity: climate.__KIDS_ROOM_AIRCO_SLUG__
          airco_healthy_entity: binary_sensor.kids_room_airco_healthy
          tado_primary_entity: __KIDS_ROOM_TADO_CLIMATE__
          tado_secondary_entity: __KIDS_ROOM_TADO_SECONDARY_CLIMATE__

  - id: guest_room_smart_heating_control
    alias: "Room Heating: Guest Room Control"
    mode: queued
    max: 10
    triggers:
      - trigger: state
        entity_id: schedule.guest_room_heating
        not_from:
          - unknown
          - unavailable
      - trigger: state
        entity_id:
          - input_boolean.guest_room_smart_heating
          - input_select.guest_room_heat_source
          - input_boolean.guest_room_follow_presence
          - input_boolean.guest_or_babysitter_home
        not_from:
          - unknown
          - unavailable
      - trigger: state
        entity_id:
          - input_number.guest_room_target_temp
          - input_number.guest_room_airco_offset
        for:
          seconds: 10
        not_from:
          - unknown
          - unavailable
      - trigger: state
        entity_id: binary_sensor.daikin_cheaper_than_gas
        for:
          minutes: 20
        not_from:
          - unknown
          - unavailable
      - trigger: state
        entity_id: binary_sensor.guest_room_airco_healthy
        id: airco_unhealthy
        from: "on"
        to: "off"
        for:
          minutes: 5
      - trigger: state
        entity_id: binary_sensor.guest_room_airco_healthy
        from: "off"
        to: "on"
        for:
          minutes: 2
      - trigger: state
        entity_id: __HOUSEHOLD_PRESENCE_SENSOR__
        from: "on"
        to: "off"
        for:
          minutes: 20
      - trigger: state
        entity_id: __HOUSEHOLD_PRESENCE_SENSOR__
        id: return_home
        from: "off"
        to: "on"
      - trigger: homeassistant
        id: ha_start
        event: start
      - trigger: time
        at:
          - input_datetime.airco_quiet_start
          - input_datetime.airco_quiet_end
      - trigger: state
        entity_id:
          - input_datetime.airco_quiet_start
          - input_datetime.airco_quiet_end
        not_from:
          - unknown
          - unavailable
      - trigger: state
        entity_id: __GUEST_ROOM_TADO_CLIMATE__
        for:
          seconds: 30
        not_from:
          - unknown
          - unavailable
      - trigger: time_pattern
        minutes: "/20"
        id: gas_reconcile
    conditions:
      - condition: state
        entity_id: input_boolean.guest_room_smart_heating
        state: "on"
      - condition: template
        value_template: >-
          {% set heat_source = states('input_select.guest_room_heat_source') %}
          {% set follow = is_state('input_boolean.guest_room_follow_presence', 'on') %}
          {% set presence_ok = (not follow)
             or is_state('input_boolean.guest_or_babysitter_home', 'on')
             or is_state('__HOUSEHOLD_PRESENCE_SENSOR__', 'on') %}
          {% set raw_q = states('__AIRCO_RATELIMIT_REMAINING_SENSOR__') %}
          {% set quota = raw_q | float | int if (raw_q | is_number) else 100 %}
          {% set gas_routed = (heat_source == 'Gas Only')
             or (heat_source == 'Auto (Cheapest)'
                 and (not is_state('binary_sensor.daikin_cheaper_than_gas', 'on')
                      or not is_state('binary_sensor.guest_room_airco_healthy', 'on')
                      or quota < 10))
             or (heat_source == 'Airco Only'
                 and (not is_state('binary_sensor.guest_room_airco_healthy', 'on')
                      or quota < 10)) %}
          {{ trigger.id != 'gas_reconcile'
             or (is_state('schedule.guest_room_heating', 'on')
                 and presence_ok
                 and gas_routed
                 and not is_state('climate.__GUEST_ROOM_AIRCO_SLUG__', 'heat')) }}
    actions:
      - if:
          - condition: template
            value_template: "{{ trigger.id == 'ha_start' }}"
        then:
          - delay:
              seconds: 60
      - if:
          - condition: template
            value_template: "{{ trigger.id == 'return_home' }}"
        then:
          - delay:
              seconds: 25
      - if:
          - condition: template
            value_template: >-
              {% set raw_t = states('__HOME_OUTDOOR_TEMP_SENSOR__') %}
              {% set t = raw_t | float if (raw_t | is_number) else 5.0 %}
              {% set follow = is_state('input_boolean.guest_room_follow_presence', 'on') %}
              {% set presence_ok = (not follow)
                 or is_state('input_boolean.guest_or_babysitter_home', 'on')
                 or is_state('__HOUSEHOLD_PRESENCE_SENSOR__', 'on') %}
              {{ trigger.id == 'airco_unhealthy'
                 and is_state('schedule.guest_room_heating', 'on')
                 and presence_ok
                 and t < 18.0
                 and states('input_select.guest_room_heat_source') in ['Auto (Cheapest)', 'Airco Only'] }}
        then:
          - action: script.emhass_push_alert
            data:
              title: "Room Heating: Guest Room Airco Unhealthy"
              message: "Guest room airco unavailable, in error, holiday, or mode conflict for 5m — falling back to Gas CV."
      - action: script.room_heating_apply
        data:
          room_key: guest_room
          airco_entity: climate.__GUEST_ROOM_AIRCO_SLUG__
          airco_healthy_entity: binary_sensor.guest_room_airco_healthy
          tado_primary_entity: __GUEST_ROOM_TADO_CLIMATE__
          tado_secondary_entity: ""

  # Read-only comfort watchdog (0 Onecta API calls). Note: if HA restarts while already drifted,
  # fires on the next False -> True transition (accepted Phase 1 behavior).
  - id: kids_room_heating_comfort_watchdog
    alias: "Room Heating: Kids Room Comfort Watchdog"
    mode: single
    triggers:
      - trigger: template
        value_template: >-
          {% set raw_cur = states('__KIDS_ROOM_TADO_WALL_TEMP_SENSOR__') %}
          {% set raw_tgt = states('input_number.kids_room_target_temp') %}
          {% if is_state('input_boolean.kids_room_smart_heating', 'on')
                and is_state('schedule.kids_room_heating', 'on')
                and is_state('climate.__KIDS_ROOM_AIRCO_SLUG__', 'heat')
                and (raw_cur | is_number) and (raw_tgt | is_number) %}
            {% set diff = (raw_cur | float) - (raw_tgt | float) %}
            {{ diff < -2.0 or diff > 2.5 }}
          {% else %}
            false
          {% endif %}
        for:
          minutes: 60
    actions:
      - action: script.emhass_push_alert
        data:
          title: "Room Heating: Kids Room Temp Drift"
          message: >-
            Kids room wall temp is {{ states('__KIDS_ROOM_TADO_WALL_TEMP_SENSOR__') }} °C
            vs target {{ states('input_number.kids_room_target_temp') }} °C while Daikin is heating.
            Consider adjusting Kids room airco offset ({{ states('input_number.kids_room_airco_offset') }} °C).
```

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
./.venv/bin/python -m unittest scripts/tests/test_room_heating_package.py -v
```
Expected: ALL PASS.

---

### Task 4: `Heating` Tab in Existing `Presence & Heating` Dashboard

**Files:**
- Create: `home-assistant/dashboards/room_heating_view.yaml`
- Create: `scripts/lib/ha_dashboard_view_merge.py`
- Create: `scripts/tests/test_room_heating_dashboard.py`
- Modify: `scripts/deploy-home-assistant.sh:150-158`
- Modify: `scripts/tests/test_ha_wud_deploy.py:108-122` (add `room_heating_view.yaml` touch, pass `ha_dashboard_view_merge.py` to real python, and add deploy test with live `home_presence.yaml`)

**Interfaces:**
- Consumes: Rendered `home-assistant/dashboards/room_heating_view.yaml` and all entities from Tasks 2–3.
- Produces: `upsert_dashboard_view(dashboard_text: str, view_text: str) -> str` (idempotently inserts, updates, and deduplicates the `path: heating` view in live `${HA_CONFIG_DIR}/dashboards/home_presence.yaml` without touching the HA-local `Presence` view).

- [ ] **Step 1: Write failing tests for the view YAML and idempotent dashboard view merge**

Create `scripts/tests/test_room_heating_dashboard.py`:
```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
./.venv/bin/python -m unittest scripts/tests/test_room_heating_dashboard.py -v
```
Expected: FAIL (`ModuleNotFoundError: No module named 'ha_dashboard_view_merge'`).

- [ ] **Step 3: Create `scripts/lib/ha_dashboard_view_merge.py` and `home-assistant/dashboards/room_heating_view.yaml`, and wire into `scripts/deploy-home-assistant.sh` & `test_ha_wud_deploy.py`**

Create `scripts/lib/ha_dashboard_view_merge.py`:
```python
"""Idempotently upsert a Lovelace view into an existing YAML dashboard."""

from __future__ import annotations

import argparse
from io import StringIO
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq


def _yaml() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.default_flow_style = False
    y.width = 4096
    return y


def upsert_dashboard_view(dashboard_text: str, view_text: str) -> str:
    y = _yaml()
    dash = y.load(dashboard_text)
    view = y.load(view_text)
    if not isinstance(dash, CommentedMap):
        raise ValueError("dashboard root must be a mapping")
    if not isinstance(view, CommentedMap) or not view.get("path"):
        raise ValueError("view must be a mapping with a non-empty 'path'")

    views = dash.get("views")
    if views is None:
        views = CommentedSeq()
        dash["views"] = views
    if not isinstance(views, list):
        raise ValueError("dashboard 'views' must be a list")

    target_path = view["path"]
    new_views = CommentedSeq()
    inserted = False
    for existing in views:
        if isinstance(existing, dict) and existing.get("path") == target_path:
            if not inserted:
                new_views.append(view)
                inserted = True
        else:
            new_views.append(existing)
    if not inserted:
        new_views.append(view)
    dash["views"] = new_views

    buf = StringIO()
    y.dump(dash, buf)
    return buf.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", required=True, type=Path)
    parser.add_argument("--view", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    merged = upsert_dashboard_view(
        args.live.read_text(encoding="utf-8"),
        args.view.read_text(encoding="utf-8"),
    )
    args.out.write_text(merged, encoding="utf-8")


if __name__ == "__main__":
    main()
```

Create `home-assistant/dashboards/room_heating_view.yaml`:
```yaml
title: Heating
path: heating
icon: mdi:heat-pump
cards:
  - type: grid
    columns: 2
    square: false
    cards:
      - type: tile
        entity: binary_sensor.daikin_cheaper_than_gas
        name: Daikin Cheaper Than Gas
      - type: tile
        entity: input_boolean.guest_or_babysitter_home
        name: Guest / Babysitter Home
      - type: tile
        entity: sensor.room_heating_airco_cost_per_kwh_th
        name: Airco Cost (kWh heat)
      - type: tile
        entity: sensor.room_heating_gas_cost_per_kwh_th
        name: Gas Cost (kWh heat)

  - type: entities
    title: Heating Economics & Onecta Quota
    show_header_toggle: false
    entities:
      - entity: __HOME_OUTDOOR_TEMP_SENSOR__
        name: Outdoor Temperature
      - entity: sensor.room_heating_airco_cop_estimate
        name: Estimated Perfera COP
      - entity: __AIRCO_RATELIMIT_REMAINING_SENSOR__
        name: Onecta API Calls Left Today
      - entity: input_datetime.airco_quiet_start
        name: Quiet Fan Start
      - entity: input_datetime.airco_quiet_end
        name: Quiet Fan End

  - type: entities
    title: Kids Room Heating
    show_header_toggle: false
    entities:
      - entity: input_boolean.kids_room_smart_heating
      - entity: input_select.kids_room_heat_source
      - entity: input_boolean.kids_room_follow_presence
      - entity: schedule.kids_room_heating
        name: Weekly Schedule (tap to edit)
      - entity: input_number.kids_room_target_temp
      - entity: input_number.kids_room_airco_offset
      - entity: binary_sensor.kids_room_airco_healthy
      - entity: climate.__KIDS_ROOM_AIRCO_SLUG__
        name: Kids Room Airco
      - entity: __KIDS_ROOM_TADO_WALL_TEMP_SENSOR__
        name: Kids Room Wall Temp (Tado)
      - entity: __KIDS_ROOM_TADO_CLIMATE__
        name: Kids Room Tado (Gas Fallback)
      - entity: sensor.__KIDS_ROOM_AIRCO_SLUG___climatecontrol_heating_daily_electrical_consumption
        name: Kids Room Airco Heating Today

  - type: entities
    title: Guest Room Heating
    show_header_toggle: false
    entities:
      - entity: input_boolean.guest_room_smart_heating
      - entity: input_select.guest_room_heat_source
      - entity: input_boolean.guest_room_follow_presence
      - entity: schedule.guest_room_heating
        name: Weekly Schedule (tap to edit)
      - entity: input_number.guest_room_target_temp
      - entity: input_number.guest_room_airco_offset
      - entity: binary_sensor.guest_room_airco_healthy
      - entity: climate.__GUEST_ROOM_AIRCO_SLUG__
        name: Guest Room Airco
      - entity: __GUEST_ROOM_TADO_CLIMATE__
        name: Guest Room Tado (Gas Fallback)
      - entity: sensor.__GUEST_ROOM_AIRCO_SLUG___climatecontrol_heating_daily_electrical_consumption
        name: Guest Room Airco Heating Today
```

Update `scripts/deploy-home-assistant.sh` right after line 151 (uploading dashboards) using `mktemp` + `trap`, `remote_quote`, and explicit SSH exit-code distinction (`0` = file exists → merge, `1` = file absent → skip, any other exit code → fail deploy):
```bash
HOME_PRESENCE_REMOTE="${HA_CONFIG_DIR}/dashboards/home_presence.yaml"
HOME_PRESENCE_RC=0
remote "test -f $(remote_quote "${HOME_PRESENCE_REMOTE}")" || HOME_PRESENCE_RC=$?
if [[ "${HOME_PRESENCE_RC}" -eq 0 ]]; then
  TMP_HP_DIR="$(mktemp -d)"
  trap 'rm -rf "${TMP_HP_DIR}"' EXIT
  remote "cp $(remote_quote "${HOME_PRESENCE_REMOTE}") $(remote_quote "${HA_CONFIG_DIR}/backups/${BACKUP_PREFIX}-${STAMP}/home_presence.yaml")"
  remote "cat $(remote_quote "${HOME_PRESENCE_REMOTE}")" > "${TMP_HP_DIR}/live.yaml"
  PYTHONPATH="${ROOT}/scripts/lib" "$PYTHON" "${ROOT}/scripts/lib/ha_dashboard_view_merge.py" \
    --live "${TMP_HP_DIR}/live.yaml" \
    --view "${RENDERED}/dashboards/room_heating_view.yaml" \
    --out "${TMP_HP_DIR}/merged.yaml"
  upload "${TMP_HP_DIR}/merged.yaml" "dashboards/home_presence.yaml"
elif [[ "${HOME_PRESENCE_RC}" -ne 1 ]]; then
  echo "SSH error checking ${HOME_PRESENCE_REMOTE} (exit ${HOME_PRESENCE_RC})" >&2
  exit "${HOME_PRESENCE_RC}"
fi
```

Update `scripts/tests/test_ha_wud_deploy.py`:
1. Add `touch "$PWD/.rendered/home-assistant/dashboards/room_heating_view.yaml"` to the mock `render-ha-packages.sh`.
2. In the mock `.venv/bin/python` (around line 116), pass `*ha_dashboard_view_merge.py` through to the real `.venv/bin/python` (or `sys.executable`), and add a test method `test_full_deploy_upserts_heating_view_into_existing_home_presence_dashboard` that pre-populates `ha_config_dir/dashboards/home_presence.yaml` and asserts the backup is written and both `presence` and `heating` views exist in the uploaded `home_presence.yaml`.

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
./.venv/bin/python -m unittest scripts/tests/test_room_heating_dashboard.py scripts/tests/test_ha_wud_deploy.py -v
```
Expected: ALL PASS.

---

### Task 5: Full Verification, Deploy & Live Acceptance

**Files:**
- Verify all modified/created files across `energy-stack`.
- Update `memory-bank/activeContext.md` after successful live deploy (per `AGENTS.md`).

- [ ] **Step 1: Run full `scripts/tests` suite and local render check**

Run:
```bash
./.venv/bin/python -m unittest discover -s scripts/tests -v
./scripts/render-ha-packages.sh
```
Expected: All tests PASS; render succeeds with zero unreplaced `__TOKEN__` warnings and produces `.rendered/home-assistant/ha_room_heating.yaml` and `.rendered/home-assistant/dashboards/room_heating_view.yaml`.

- [ ] **Step 2: Deploy to Home Assistant**

Run:
```bash
./scripts/deploy-home-assistant.sh
```
Expected: `hass --script check_config -c /config` passes with exit 0, HA container restarts cleanly, `home_presence.yaml` backup + merged `Heating` tab uploaded, backup directory printed.

- [ ] **Step 3: Initialize UI helpers & run live acceptance checks**
  1. Open **`Presence & Heating` → `Heating`** tab in HA UI and confirm both `Presence` and `Heating` tabs render cleanly with live `€/kWh` heat costs and Onecta quota.
  2. Set initial helper values in HA UI:
     - `input_datetime.airco_quiet_start`: `19:01`, `input_datetime.airco_quiet_end`: `08:01`
     - `input_number.kids_room_target_temp`: `17.0`, `input_number.kids_room_airco_offset`: `2.5`
     - `input_boolean.kids_room_follow_presence`: `on`, `input_boolean.guest_room_follow_presence`: `off`
     - `input_select.kids_room_heat_source`: `Auto (Cheapest)`, `input_select.guest_room_heat_source`: `Off`
  3. Disable the **Kids Room** schedule in the Tado app (set constant `Off` / frost protection).
  4. Turn `input_boolean.kids_room_smart_heating` → `on` during an active schedule block and verify:
     - `climate.kids_room_airco` turns to `heat` at `min(max(int(target + offset + 0.5), 18), 26)` with `quiet` (night) / `auto` (day) fan, and local HomeKit Kids Room Tado stays `off`.
     - Switch `kids_room_heat_source` → `Gas Only`: HomeKit Tado switches to `heat` at `17.0 °C` and Daikin turns `off`.
     - Switch back to `Auto (Cheapest)`: Daikin resumes and Tado turns `off`.
  5. Leave Guest Room `smart_heating: off` for 5–7 nights while observing Kids Room comfort, `ratelimit_remaining_day` (> 80/day), and nighttime P1 gas (~0 m³ when Living Room is idle), then enable Guest Room.

- [ ] **Step 4: Update `memory-bank/activeContext.md`**
  Record deploy date, HA backup path, live check results, and confirm no secrets or serials were committed.
