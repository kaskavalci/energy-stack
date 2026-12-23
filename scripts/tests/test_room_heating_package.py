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
        self.assertIn("is_state(airco_entity, 'heat') and is_state(tado_primary_entity, 'heat')", gas_branch)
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

    def test_route3_tado_calls_continue_on_error_and_alert_on_start_failure(self) -> None:
        choose = load_package()["script"]["room_heating_apply"]["sequence"][2]["choose"]
        tado_branch = choose[2]["sequence"][1]["else"]
        set_mode_step = tado_branch[0]["then"][0]
        set_temp_step = tado_branch[1]["then"][0]
        self.assertEqual(set_mode_step["action"], "climate.set_hvac_mode")
        self.assertTrue(set_mode_step.get("continue_on_error"))
        self.assertEqual(set_temp_step["action"], "climate.set_temperature")
        self.assertTrue(set_temp_step.get("continue_on_error"))
        tado_then_text = str(tado_branch[0]["then"])
        self.assertIn("wait_template", tado_then_text)
        self.assertIn("Room Heating: Tado Start Failed", tado_then_text)

    def test_route2_start_failure_fallback_continues_on_error_and_alerts_when_tado_unavailable(self) -> None:
        choose = load_package()["script"]["room_heating_apply"]["sequence"][2]["choose"]
        tado_if = choose[1]["sequence"][1]["then"][2]["then"][1]
        for step in tado_if["then"][:2]:
            self.assertTrue(step.get("continue_on_error"), f"{step['action']} must set continue_on_error: true")
        self.assertIn("wait_template", tado_if["then"][2])
        self.assertIn("Room Heating: Tado Start Failed", str(tado_if["then"][3]))
        self.assertIn("else", tado_if)
        self.assertEqual(tado_if["else"][0]["action"], "script.emhass_push_alert")
        self.assertEqual(tado_if["else"][0]["data"]["title"], "Room Heating: Tado Unavailable")

    def test_watch_suppresses_only_pending_airco_start_with_tado_heating(self) -> None:
        sequence = load_package()["script"]["room_heating_apply"]["sequence"]
        guard = sequence[1]["value_template"]
        self.assertIn("== 'tado_watch'", guard)
        self.assertIn("and use_airco and airco_state != 'heat'", guard)
        self.assertIn("and is_state(tado_primary_entity, 'heat')", guard)
        self.assertIn("!= 'gas_reconcile'", sequence[0]["variables"]["notify_enabled"])

    def test_late_daikin_start_and_cooling_alert_guard(self) -> None:
        autos = {a["id"]: a for a in load_package()["automation"]}
        for aid, slug in (
            ("kids_room_smart_heating_control", "__KIDS_ROOM_AIRCO_SLUG__"),
            ("guest_room_smart_heating_control", "__GUEST_ROOM_AIRCO_SLUG__"),
        ):
            cond = autos[aid]["conditions"][1]["value_template"]
            triggers = {t.get("id"): t for t in autos[aid]["triggers"]}
            late = triggers["daikin_heat"]
            self.assertEqual(late["entity_id"], f"climate.{slug}")
            self.assertEqual(late["to"], "heat")
            self.assertIn("trigger.id != 'daikin_heat'", cond)
            self.assertIn(f"is_state('{triggers['tado_watch']['entity_id']}', 'heat')", cond)
            alert_cond = autos[aid]["actions"][2]["if"][0]["value_template"]
            self.assertIn(f"states('climate.{slug}') not in ['cool', 'dry']", alert_cond)
            apply_data = autos[aid]["actions"][3]["data"]
            self.assertEqual(apply_data["trigger_id"], "{{ trigger.id }}")


if __name__ == "__main__":
    unittest.main()
