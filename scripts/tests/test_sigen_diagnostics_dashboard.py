"""Structural regression tests for the Sigen diagnostics dashboard."""

from __future__ import annotations

import unittest
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

REPO_ROOT = Path(__file__).resolve().parents[2]
DASHBOARD = REPO_ROOT / "home-assistant" / "dashboards" / "sigen_diagnostics.yaml"
PACKAGE = REPO_ROOT / "home-assistant" / "ha_sigen_diagnostics.yaml"

# Live health attributes payload sample (sigenergy2mqtt:2026.12.12, Title Case keys)
HEALTH_ATTRIBUTES_TITLE_CASE_FIXTURE = {
    "status": "healthy",
    "Uptime_secs": 186.134770279,
    "Modbus Connections": 1,
    "MQTT Connections": 4,
    "Monitored Topics": 263,
    "Overdue Topics": 0,
    "Modbus Connected": True,
    "MQTT Connected": True,
}
# Legacy health attributes payload sample (energy host, 2026-08-05, snake_case keys)
HEALTH_ATTRIBUTES_FIXTURE = {
    "status": "healthy",
    "mqtt_connected": True,
    "modbus_connected": True,
    "overdue_topics": 0,
    "monitored_topics": 0,
    "timestamp": 1785955534,
}
HEALTH_TIMESTAMP_ISO = "2026-08-05T18:45:34+00:00"
HEALTH_EXPIRE_AFTER = 180
BRIDGE_LIVENESS_ENTITIES = [
    "sensor.sigenergy2mqtt_health",
    "binary_sensor.sigenergy2mqtt_mqtt_connected",
    "binary_sensor.sigenergy2mqtt_modbus_connected",
    "sensor.sigenergy2mqtt_overdue_topics",
    "sensor.sigenergy2mqtt_health_timestamp",
]
BRIDGE_METRIC_ENTITIES = [
    "sensor.sigenergy2mqtt_started",
    "sensor.sigenergy2mqtt_modbus_protocol",
    "sensor.sigenergy2mqtt_modbus_read_errors",
    "sensor.sigenergy2mqtt_modbus_write_errors",
    "sensor.sigenergy2mqtt_modbus_read_mean",
    "sensor.sigenergy2mqtt_modbus_read_max",
    "sensor.sigenergy2mqtt_modbus_write_mean",
    "sensor.sigenergy2mqtt_modbus_write_max",
    "sensor.sigenergy2mqtt_modbus_reads_sec",
    "sensor.sigenergy2mqtt_modbus_cache_hit_percentage",
    "sensor.sigenergy2mqtt_mqtt_publish_failures",
    "sensor.sigenergy2mqtt_mqtt_physical_publish_percentage",
]
TEMP_ENTITIES = [
    "sensor.__SIGEN_PLANT_SLUG___inverter_1_average_cell_temperature",
    "sensor.__SIGEN_PLANT_SLUG___inverter_1_max_battery_temperature",
    "sensor.__SIGEN_PLANT_SLUG___inverter_1_min_battery_temperature",
    "sensor.__SIGEN_PLANT_SLUG___inverter_1_temperature",
]
BRIDGE_HISTORY_ENTITIES = [
    "sensor.sigenergy2mqtt_modbus_read_errors",
    "sensor.sigenergy2mqtt_modbus_write_errors",
    "sensor.sigenergy2mqtt_modbus_read_mean",
]
PRESERVED_CARD_TITLES = [
    "Battery health",
    "Status and alarms",
    "Bridge liveness",
    "Bridge metrics",
    "Battery and PCS temperatures — last 7 days",
    "Bridge Modbus errors and read mean — last 7 days",
]
EMHASS_EVENT_ENTITY = "input_text.emhass_alert_event"


def load_yaml(path: Path) -> Mapping[str, Any]:
    with path.open(encoding="utf-8") as stream:
        document = YAML(typ="safe").load(stream)
    if not isinstance(document, Mapping):
        raise TypeError(f"{path} root must be a mapping")
    return document


def iter_mappings(value: Any) -> Iterator[Mapping[str, Any]]:
    if isinstance(value, Mapping):
        yield value
        for child in value.values():
            yield from iter_mappings(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_mappings(child)


def entity_rows(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    rows: list[Mapping[str, Any]] = []
    for node in iter_mappings(document):
        entities = node.get("entities")
        if not isinstance(entities, list):
            continue
        for item in entities:
            if isinstance(item, Mapping) and "entity" in item:
                rows.append(item)
            elif isinstance(item, str):
                rows.append({"entity": item})
    return rows


class SigenDiagnosticsPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.package = load_yaml(PACKAGE)
        cls.sensors = {
            s["default_entity_id"]: s for s in cls.package["mqtt"]["sensor"]
        }
        cls.binary = {
            s["default_entity_id"]: s for s in cls.package["mqtt"]["binary_sensor"]
        }

    def test_health_sensor_contract(self) -> None:
        s = self.sensors["sensor.sigenergy2mqtt_health"]
        self.assertEqual(s["state_topic"], "sigenergy2mqtt/health/state")
        self.assertEqual(s["expire_after"], HEALTH_EXPIRE_AFTER)
        self.assertNotIn("object_id", s)

    def test_attribute_sensors_contract(self) -> None:
        overdue = self.sensors["sensor.sigenergy2mqtt_overdue_topics"]
        ts = self.sensors["sensor.sigenergy2mqtt_health_timestamp"]
        for s in (overdue, ts):
            self.assertEqual(s["state_topic"], "sigenergy2mqtt/health/attributes")
            self.assertEqual(s["expire_after"], HEALTH_EXPIRE_AFTER)
            self.assertNotIn("object_id", s)
        self.assertEqual(
            overdue["value_template"],
            "{{ value_json.get('Overdue Topics', value_json.get('overdue_topics')) }}",
        )
        self.assertEqual(ts["device_class"], "timestamp")
        self.assertEqual(
            ts["value_template"],
            "{% set ts = value_json.get('timestamp', value_json.get('Timestamp')) %}"
            "{{ (ts | int) | as_datetime if ts is not none else none }}",
        )

    def test_overdue_topics_title_case_and_fallback(self) -> None:
        overdue = self.sensors["sensor.sigenergy2mqtt_overdue_topics"]
        expr = overdue["value_template"].strip().removeprefix("{{").removesuffix("}}").strip()
        eval_tpl = lambda payload: eval(expr, {"__builtins__": {}}, {"value_json": payload})  # noqa: S307

        # New Title Case payload (2026.12.12)
        self.assertEqual(eval_tpl(HEALTH_ATTRIBUTES_TITLE_CASE_FIXTURE), 0)
        self.assertEqual(eval_tpl({**HEALTH_ATTRIBUTES_TITLE_CASE_FIXTURE, "Overdue Topics": 4}), 4)
        # Legacy snake_case fallback
        self.assertEqual(eval_tpl(HEALTH_ATTRIBUTES_FIXTURE), 0)
        self.assertEqual(eval_tpl({**HEALTH_ATTRIBUTES_FIXTURE, "overdue_topics": 3}), 3)
        # Falsy Title Case value (0) must not fall back to legacy key
        self.assertEqual(eval_tpl({"Overdue Topics": 0, "overdue_topics": 5}), 0)
        # Missing keys return None without raising
        self.assertIsNone(eval_tpl({}))

    def test_timestamp_template_matches_live_fixture(self) -> None:
        # Mirror HA template intent in Python for legacy, Title Case, and missing timestamp payloads.
        from datetime import datetime, timezone

        def render_timestamp(payload: Mapping[str, Any]) -> str | None:
            ts = payload.get("timestamp", payload.get("Timestamp"))
            if ts is None:
                return None
            return datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()

        # Legacy snake_case payload with Unix epoch timestamp
        self.assertEqual(render_timestamp(HEALTH_ATTRIBUTES_FIXTURE), HEALTH_TIMESTAMP_ISO)
        # Title Case Timestamp fallback
        self.assertEqual(render_timestamp({"Timestamp": 1785955534}), HEALTH_TIMESTAMP_ISO)
        # New 2026.12.12 payload omits timestamp -> renders None cleanly
        self.assertIsNone(render_timestamp(HEALTH_ATTRIBUTES_TITLE_CASE_FIXTURE))

    def test_binary_connected_payload_mapping(self) -> None:
        for eid, title_key, legacy_key in (
            ("binary_sensor.sigenergy2mqtt_mqtt_connected", "MQTT Connected", "mqtt_connected"),
            ("binary_sensor.sigenergy2mqtt_modbus_connected", "Modbus Connected", "modbus_connected"),
        ):
            s = self.binary[eid]
            self.assertEqual(s["state_topic"], "sigenergy2mqtt/health/attributes")
            self.assertEqual(s["expire_after"], HEALTH_EXPIRE_AFTER)
            self.assertEqual(s["payload_on"], "ON")
            self.assertEqual(s["payload_off"], "OFF")
            self.assertEqual(
                s["value_template"],
                f"{{{{ 'ON' if value_json.get('{title_key}', value_json.get('{legacy_key}')) else 'OFF' }}}}",
            )
            self.assertNotIn("object_id", s)

            expr = s["value_template"].strip().removeprefix("{{").removesuffix("}}").strip()
            eval_tpl = lambda payload: eval(expr, {"__builtins__": {}}, {"value_json": payload})  # noqa: S307

            # New Title Case payload (True and False)
            self.assertEqual(eval_tpl(HEALTH_ATTRIBUTES_TITLE_CASE_FIXTURE), "ON")
            self.assertEqual(eval_tpl({**HEALTH_ATTRIBUTES_TITLE_CASE_FIXTURE, title_key: False}), "OFF")
            # Legacy snake_case fallback (True and False)
            self.assertEqual(eval_tpl(HEALTH_ATTRIBUTES_FIXTURE), "ON")
            self.assertEqual(eval_tpl({**HEALTH_ATTRIBUTES_FIXTURE, legacy_key: False}), "OFF")
            # Falsy Title Case value (False) must not fall back to legacy True
            self.assertEqual(eval_tpl({title_key: False, legacy_key: True}), "OFF")
            # Missing keys resolve cleanly to OFF without raising
            self.assertEqual(eval_tpl({}), "OFF")


class SigenDiagnosticsDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.dashboard = load_yaml(DASHBOARD)

    def test_single_view_native_only(self) -> None:
        views = self.dashboard.get("views", [])
        self.assertEqual(len(views), 1)
        custom_types = {
            node.get("type")
            for node in iter_mappings(self.dashboard)
            if isinstance(node.get("type"), str)
            and str(node["type"]).startswith("custom:")
        }
        self.assertEqual(custom_types, set())
        self.assertEqual(self.dashboard.get("resources", []), [])

    def test_temperature_statistics_graph(self) -> None:
        graphs = [
            n
            for n in iter_mappings(self.dashboard)
            if n.get("type") == "statistics-graph"
        ]
        self.assertEqual(len(graphs), 1)
        graph = graphs[0]
        self.assertEqual(graph.get("days_to_show"), 7)
        self.assertEqual(graph.get("period"), "hour")
        self.assertEqual(graph.get("chart_type"), "line")
        self.assertEqual(graph.get("stat_types"), ["mean"])
        entities = [
            e["entity"] if isinstance(e, Mapping) else e for e in graph["entities"]
        ]
        self.assertEqual(entities, TEMP_ENTITIES)

    def test_bridge_history_graph(self) -> None:
        graphs = [
            n
            for n in iter_mappings(self.dashboard)
            if n.get("type") == "history-graph"
        ]
        self.assertEqual(len(graphs), 1)
        graph = graphs[0]
        self.assertEqual(graph.get("hours_to_show"), 168)
        entities = [
            e["entity"] if isinstance(e, Mapping) else e for e in graph["entities"]
        ]
        self.assertEqual(entities, BRIDGE_HISTORY_ENTITIES)

    def test_every_switch_and_select_is_simple_entity(self) -> None:
        by_id = {r["entity"]: r for r in entity_rows(self.dashboard)}
        for eid in (
            "switch.__SIGEN_PLANT_SLUG___plant_remote_ems",
            "select.__SIGEN_PLANT_SLUG___plant_remote_ems_control_mode",
        ):
            self.assertIn(eid, by_id, msg=f"{eid} must be on dashboard")
            self.assertEqual(
                by_id[eid].get("type"),
                "simple-entity",
                msg=f"{eid} must be simple-entity",
            )
        for row in entity_rows(self.dashboard):
            eid = str(row["entity"])
            if eid.startswith(("switch.", "select.")):
                self.assertEqual(
                    row.get("type"),
                    "simple-entity",
                    msg=f"{eid} must be simple-entity",
                )

    def test_no_writable_control_rows(self) -> None:
        for row in entity_rows(self.dashboard):
            eid = str(row["entity"])
            self.assertFalse(eid.startswith(("button.", "script.", "number.")))
            self.assertNotIn("tap_action", row)

    def test_all_bridge_metrics_show_last_updated(self) -> None:
        bridge_metrics_cards = [
            n
            for n in iter_mappings(self.dashboard)
            if n.get("type") == "entities"
            and isinstance(n.get("entities"), list)
            and "bridge metric" in str(n.get("title", "")).lower()
        ]
        self.assertEqual(
            len(bridge_metrics_cards),
            1,
            msg="expected one Bridge metrics entities card",
        )
        card = bridge_metrics_cards[0]
        by_id: dict[Any, Mapping[str, Any]] = {}
        for item in card["entities"]:
            if isinstance(item, Mapping) and "entity" in item:
                by_id[item["entity"]] = item
            elif isinstance(item, str):
                by_id[item] = {"entity": item}
        for eid in BRIDGE_METRIC_ENTITIES:
            self.assertIn(eid, by_id, msg=f"{eid} must be on Bridge metrics card")
            self.assertEqual(
                by_id[eid].get("secondary_info"),
                "last-updated",
                msg=eid,
            )

    def test_health_entities_on_dashboard(self) -> None:
        ids = {r["entity"] for r in entity_rows(self.dashboard)}
        for eid in BRIDGE_LIVENESS_ENTITIES:
            self.assertIn(eid, ids)

    def test_all_bridge_liveness_show_last_updated(self) -> None:
        bridge_liveness_cards = [
            n
            for n in iter_mappings(self.dashboard)
            if n.get("type") == "entities"
            and isinstance(n.get("entities"), list)
            and "bridge liveness" in str(n.get("title", "")).lower()
        ]
        self.assertEqual(
            len(bridge_liveness_cards),
            1,
            msg="expected one Bridge liveness entities card",
        )
        card = bridge_liveness_cards[0]
        by_id: dict[Any, Mapping[str, Any]] = {}
        for item in card["entities"]:
            if isinstance(item, Mapping) and "entity" in item:
                by_id[item["entity"]] = item
            elif isinstance(item, str):
                by_id[item] = {"entity": item}
        for eid in BRIDGE_LIVENESS_ENTITIES:
            self.assertIn(eid, by_id, msg=f"{eid} must be on Bridge liveness card")
            self.assertEqual(
                by_id[eid].get("secondary_info"),
                "last-updated",
                msg=eid,
            )

    def test_preserved_health_and_liveness_cards_remain(self) -> None:
        titles = {
            n.get("title")
            for n in iter_mappings(self.dashboard)
            if isinstance(n.get("title"), str)
        }
        for title in PRESERVED_CARD_TITLES:
            self.assertIn(title, titles, msg=f"preserved card missing: {title}")

    def test_emhass_events_logbook_card(self) -> None:
        cards = [
            n
            for n in iter_mappings(self.dashboard)
            if n.get("type") == "logbook"
        ]
        self.assertEqual(len(cards), 1, msg="expected one EMHASS events logbook card")
        card = cards[0]
        self.assertEqual(card.get("title"), "EMHASS events")
        self.assertEqual(card.get("hours_to_show"), 48)
        self.assertEqual(card.get("name_detail"), "entity")
        target = card.get("target")
        self.assertIsInstance(target, Mapping)
        self.assertEqual(target.get("entity_id"), [EMHASS_EVENT_ENTITY])
        views = self.dashboard.get("views", [])
        self.assertEqual(len(views), 1)
        view_cards = views[0].get("cards", [])
        self.assertIsInstance(view_cards, list)
        self.assertEqual(view_cards[-1], card)


if __name__ == "__main__":
    unittest.main()
