# Entity and package contract (cross-repo)

**Last updated:** 2026-08-30  
**Author:** Composer

EMHASS on the energy host and HA packages in this repo depend on stable entity IDs on Home Assistant. Some IDs are created by the **reterminal** repo (P1 MQTT aliases and daily helpers).

Site-specific entity IDs are set in **`config/site.env`** and rendered into HA packages at deploy time. See [SETUP.md](SETUP.md).

## Deploy order

1. **reterminal** — `ha_p1_mqtt_aliases.yaml`, `ha_helpers.yaml` (P1 + dashboard helpers)
2. **energy-stack** — `./scripts/setup-local.sh`, edit `config/site.env`, then HA + energy deploy

Deploying energy-stack HA packages before P1 aliases exist will leave templates `unavailable`.

## `config/site.env` → HA entity mapping

| `site.env` key | Default example | Used by |
|----------------|-----------------|---------|
| `ENVOY_PV_ENTITY` | `sensor.envoy_CHANGE_ME_current_power_production` | PV templates, monitoring, dashboard |
| `SIGEN_PLANT_SLUG` | `sigen_0` | All `*_plant_*` Sigen entities |
| `P1_POWER_NET_ENTITY` | `sensor.electricity_meter_power_net` | House load, monitoring |
| `P1_POWER_CONSUMPTION_ENTITY` | `sensor.electricity_meter_power_consumption` | Monitoring, dashboard |
| `P1_POWER_PRODUCTION_ENTITY` | `sensor.electricity_meter_power_production` | Monitoring, dashboard |
| `ZONNEPLAN_PRICE_SENSOR` | `sensor.zonneplan_current_electricity_tariff` | emhass-cron (docker env), room heating |
| `ZONNEPLAN_GAS_PRICE_SENSOR` | `sensor.zonneplan_current_tariff_gas` | Room heating gas-vs-airco cost comparison |
| `EMHASS_SOC_SENSOR` | `sensor.sigen_0_plant_battery_soc` | MPC `soc_init`; room heating renders `sensor.__SIGEN_PLANT_SLUG___plant_battery_soc` |
| `KIDS_ROOM_AIRCO_SLUG` | `kids_room_airco` | Daikin Onecta slug (Kids Room `climate.*`, health/quota entities) |
| `GUEST_ROOM_AIRCO_SLUG` | `guest_room_airco` | Daikin Onecta slug (Guest Room `climate.*`, health entities) |
| `AIRCO_RATELIMIT_REMAINING_SENSOR` | `sensor.kids_room_airco_ratelimit_remaining_day` | Onecta daily API quota guard |
| `HOME_OUTDOOR_TEMP_SENSOR` | `sensor.home_outdoor_temperature` | Outdoor temperature for room-heating COP curve |
| `HOUSEHOLD_PRESENCE_SENSOR` | `binary_sensor.anyone_effectively_home` | Household presence gate for room heating |
| `KIDS_ROOM_TADO_CLIMATE` | `climate.tado_smart_thermostat_CHANGE_ME` | Primary local HomeKit Tado thermostat (Kids Room) |
| `KIDS_ROOM_TADO_SECONDARY_CLIMATE` | `climate.tado_smart_radiator_thermostat_CHANGE_ME` | Secondary local HomeKit Tado valve (Kids Room; defaults to `KIDS_ROOM_TADO_CLIMATE` when omitted) |
| `KIDS_ROOM_TADO_WALL_TEMP_SENSOR` | `sensor.tado_smart_thermostat_CHANGE_ME_current_temperature` | Kids Room wall temperature sensor for comfort watchdog |
| `GUEST_ROOM_TADO_CLIMATE` | `climate.tado_smart_radiator_thermostat_CHANGE_ME` | Local HomeKit Tado valve (Guest Room) |

## Owned packages

| Package | Repo | Purpose |
|---------|------|---------|
| `reterminal_p1_mqtt` | reterminal | Legacy `sensor.electricity_meter_*` from MQTT P1 |
| `reterminal_energy` | reterminal | Daily kWh/cost helpers for reTerminal display |
| `reterminal_emhass*`, `reterminal_sigen_ems`, `reterminal_sigen_diagnostics`, `reterminal_room_heating` | energy-stack | MPC publish, monitoring, EMS scripts, Sigen diagnostics, Daikin/Tado room heating |

Package keys keep the `reterminal_emhass_*` prefix on live HA for zero-downtime (rename deferred).

## Required entities (minimum)

| Entity / sensor | Provided by | Used by |
|-----------------|-------------|---------|
| `sensor.electricity_meter_power_net` | reterminal P1 aliases | `ha_emhass_sensors.yaml`, house load |
| `sensor.electricity_meter_power_*` | reterminal P1 aliases | Monitoring, dashboards |
| `sensor.emhass_house_load_power_w` | energy-stack templates | Instantaneous unclamped raw house load balance (diagnostic W: `grid + pv - batt`) |
| `sensor.emhass_house_load_sample_w` | energy-stack templates | EMHASS history / naive-forecast source, sampled every minute (W). States: `valid` (raw >= 0), `valid_noise_clamp` ([-200, 0) clamped to 0), `held_estimate` (holds previous valid during Envoy lag <= 600s), `invalid` (hold expired or sources stale) |
| `binary_sensor.emhass_house_load_valid` | energy-stack templates | House load sample quality gate (`on` for `valid`, `valid_noise_clamp`, `held_estimate`; `off` for `invalid`) |
| `sensor.emhass_pv_power_w` | energy-stack templates | PV observation |
| `binary_sensor.emhass_envoy_required` | energy-stack templates | Envoy freshness required when sun up + dawn grace elapsed + forecast material (>=150 W), decoupled from MPC freshness |
| `sensor.zonneplan_current_electricity_tariff` | HA HACS | emhass-cron price fetch |
| `input_text.emhass_planned_profit_payload` | energy-stack helpers | Cron compact planned-profit JSON transport (≤255 chars) |
| `sensor.emhass_planned_profit_today` | energy-stack templates | Trading dashboard planned covered-slot profit |
| `sensor.sigen_0_plant_battery_soc` | sigenergy2mqtt | MPC `soc_init` |
| Envoy `sensor.envoy_*` | HA integration | PV truth (AC-coupled) |

## Sigen diagnostics (verified 2026-08-05)

Live Odroid HA dump + energy-host MQTT. Plant slug `sigen_0` from
`SIGEN_PLANT_SLUG`. Design:
[specs/2026-08-05-sigen-diagnostics-dashboard-design.md](superpowers/specs/2026-08-05-sigen-diagnostics-dashboard-design.md).

### Plant / inverter (sigenergy2mqtt HA discovery)

| Entity | Role |
|--------|------|
| `sensor.sigen_0_plant_battery_soc` | SOC |
| `sensor.sigen_0_plant_battery_soh` | SOH |
| `sensor.sigen_0_plant_battery_power` | Battery power |
| `sensor.sigen_0_inverter_1_average_cell_temperature` | Avg cell °C (`state_class=measurement`, since-protocol V1.8) |
| `sensor.sigen_0_inverter_1_max_battery_temperature` | Max battery °C |
| `sensor.sigen_0_inverter_1_min_battery_temperature` | Min battery °C |
| `sensor.sigen_0_inverter_1_temperature` | PCS °C |
| `sensor.sigen_0_inverter_1_average_cell_voltage` | Avg cell V |
| `sensor.sigen_0_inverter_1_available_battery_charge_energy` | Available charge kWh |
| `sensor.sigen_0_inverter_1_available_battery_discharge_energy` | Available discharge kWh |
| `switch.sigen_0_plant_remote_ems` | Remote EMS (dashboard: `simple-entity` only) |
| `select.sigen_0_plant_remote_ems_control_mode` | EMS mode (dashboard: `simple-entity` only) |
| `sensor.sigen_0_plant_grid_status` | Grid status |
| `sensor.sigen_0_plant_grid_sensor_status` | Grid sensor status |
| `sensor.sigen_0_plant_alarms` | Plant alarms (clear = `No Alarm`) |
| `sensor.sigen_0_general_alarm_3` | Plant ESS alarms |
| `sensor.sigen_0_general_alarm_4` | Plant gateway alarms |
| `sensor.sigen_0_general_pcs_alarm` | Plant PCS alarms |
| `sensor.sigen_0_inverter_1_alarm_3` | Inverter ESS alarms |
| `sensor.sigen_0_inverter_1_alarm_4` | Inverter gateway alarms |
| `sensor.sigen_0_inverter_1_pcs_alarm` | Inverter PCS alarms |

### Bridge metrics (HA discovery → `sensor.sigenergy2mqtt_*`)

Upstream MQTT topics are `sigenergy2mqtt/metrics/<name>`. On this site they
appear as Home Assistant entities with the IDs below (not under `sigen_0_`).

| Entity | MQTT topic (source) |
|--------|---------------------|
| `sensor.sigenergy2mqtt_started` | `sigenergy2mqtt/metrics/started` |
| `sensor.sigenergy2mqtt_modbus_protocol` | `…/modbus_protocol` |
| `sensor.sigenergy2mqtt_modbus_read_errors` | `…/modbus_read_errors` |
| `sensor.sigenergy2mqtt_modbus_write_errors` | `…/modbus_write_errors` |
| `sensor.sigenergy2mqtt_modbus_read_mean` | `…/modbus_read_mean` |
| `sensor.sigenergy2mqtt_modbus_read_max` | `…/modbus_read_max` |
| `sensor.sigenergy2mqtt_modbus_write_mean` | `…/modbus_write_mean` |
| `sensor.sigenergy2mqtt_modbus_write_max` | `…/modbus_write_max` |
| `sensor.sigenergy2mqtt_modbus_reads_sec` | `…/modbus_reads_sec` |
| `sensor.sigenergy2mqtt_modbus_cache_hit_percentage` | `…/modbus_cache_hit_percentage` |
| `sensor.sigenergy2mqtt_mqtt_publish_failures` | `…/mqtt_publish_failures` |
| `sensor.sigenergy2mqtt_mqtt_physical_publish_percentage` | `…/mqtt_physical_publish_percentage` |

These metric sensors currently have **no** `state_class` → dashboard history
uses `history-graph`, not `statistics-graph`.

### Bridge health (deployed package entities)

Live topics (2026-08-05): `sigenergy2mqtt/health/state`,
`sigenergy2mqtt/health/attributes`. Exposed in HA via MQTT sensors in
`ha_sigen_diagnostics.yaml` (energy-stack); dashboard card **Bridge liveness**
shows `secondary_info: last-updated` on every row.

| Entity | Source |
|--------|--------|
| `sensor.sigenergy2mqtt_health` | `sigenergy2mqtt/health/state` (`default_entity_id`, `expire_after: 180`) |
| `binary_sensor.sigenergy2mqtt_mqtt_connected` | attributes `MQTT Connected` (fallback `mqtt_connected`) → ON/OFF payloads, `expire_after: 180` |
| `binary_sensor.sigenergy2mqtt_modbus_connected` | attributes `Modbus Connected` (fallback `modbus_connected`) → ON/OFF payloads, `expire_after: 180` |
| `sensor.sigenergy2mqtt_overdue_topics` | attributes `Overdue Topics` (fallback `overdue_topics`), `expire_after: 180` |
| `sensor.sigenergy2mqtt_health_timestamp` | attributes Unix epoch `timestamp` (fallback `Timestamp`; `unknown` if omitted), `expire_after: 180` |

On this site `monitored_topics` is currently **0**, so `overdue_topics` stays
**0** vacuously — prefer **health state**, the **connected** binaries, and
**health_timestamp** / **last-updated** for freshness.

Retained MQTT health topics can replay on HA restart; `expire_after: 180`
still applies **after** HA receives the message. Operators should watch
**last-updated** and **health_timestamp**, not assume a replayed payload is
live bridge traffic.

## Room heating (Daikin Onecta + Tado HomeKit)

Package `reterminal_room_heating` (`home-assistant/ha_room_heating.yaml`, rendered from `config/site.env`) provides per-room helpers (omitting `initial:` so `restore_state` preserves calibrated values), live economics/health template sensors, `script.room_heating_apply`, per-room routing automations, and a Kids Room comfort watchdog.

### UI-managed Storage schedules

Create these two weekly schedules via **Settings → Devices & services → Helpers → Schedule** (not YAML, so they stay editable in the HA UI):

| Entity | Purpose |
|--------|---------|
| `schedule.kids_room_heating` | Weekly heating schedule for Kids Room |
| `schedule.guest_room_heating` | Weekly heating schedule for Guest Room |

### Dashboard view

`home-assistant/dashboards/room_heating_view.yaml` is rendered from `config/site.env` and idempotently upserted as the `Heating` view into live `${HA_CONFIG_DIR}/dashboards/home_presence.yaml` during deploy without overwriting the HA-local `Presence` tab.

## Related repos

- **reterminal** — ESPHome firmware + P1 alias package
