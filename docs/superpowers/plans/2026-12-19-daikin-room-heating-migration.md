# Daikin Airco Room Heating Migration Plan (Kids Room & Guest Room)

**Date:** 2026-12-19 *(revised 2026-12-20 after Step 1.1 completion, presence check, adversarial edge-case review, and Living Room AC ROI analysis)*  
**Status:** Step 1.1 (Daikin rename + Onecta polling) **DONE**; pre-build Tado checks & Step 1.2 **READY TO IMPLEMENT**  
**Scope:** Move heating schedules for Kids Room and Guest Room from Tado (gas CV) to Home Assistant as the single brain, routing primarily to the existing Daikin Perfera aircos via Onecta (using Daikin's internal thermostat + configurable offset), respecting household presence, with automatic Gas CV fallback. Optional Phase 2 upgrades both Daikin units to 100% local MQTT control via Faikout.

---

## 1. Motivation & Baseline Measurements (Dec 12–19, 2026)

- **Room profile (Kids Room):** ~11.1 m² / ~26.9 m³ (main 2.53 m × 3.61 m × 2.49 m + dakkapel ~1.93 m × 1.0 m × 2.13 m).
- **Measured Kids Room Tado heating (7.67 days, avg outdoor temp 8.3 °C):**
  - Active **24.8 hours** (~3.2 h/day, 17 cycles) — more hours than the Living Room (16.3 h).
  - **15.0 hours at night (21:00–08:00)**, of which **12.8 hours** Kids Room was the *only* zone firing the central gas CV boiler.
  - Estimated Kids Room gas usage: **~5.7–5.8 m³** over 7.67 days (~0.75 m³/day, ~22–23% of total house gas / ~32% of space-heating gas).
- **Economics (Dec 2026 Zonneplan dynamic tariffs):**
  - Gas CV: ~€1.64/m³ ÷ 9.0 kWh/m³ (condensing HR boiler) ≈ **€0.182 / kWh heat**.
  - Daikin Perfera (`FTXM20A5V1B` on `2MXM40A2V1B9`) at COP 3.2–3.8: breaks even with gas up to **€0.55–€0.70/kWh** electricity (~€0.48/kWh near 0 °C). At typical night/battery-shifted electricity (€0.22–€0.28/kWh), airco heat costs **~€0.06–€0.09 / kWh** (~60% cheaper than gas).
  - Estimated savings for Kids Room alone: **~€140–€175 per heating season** (Nov–Mar) at €0 hardware cost.

---

## 2. Hardware & Integration Constraints

| Component | Model / Integration | Key Constraint / Note |
|---|---|---|
| Indoor units (×2) | Daikin Perfera `FTXM20A5V1B` (2.0 kW) | `min_temp: 18 °C`, `max_temp: 32 °C`, `fan_modes: [auto, quiet, 1..5]`. Ceiling sensor reads ~2–3 °C warmer than wall height. |
| Outdoor unit | Daikin `2MXM40A2V1B9` (4.0 kW, **2-port max**) | Shared by both indoor units; min heating output ~1.2–1.4 kW thermal with 1 indoor unit active. Mode conflict (`is_in_mode_conflict`) causes silent zero heat while `climate` stays `heat`. |
| Wi-Fi adapters (×2) | Daikin `BRP069C4x` | Cloud-only (Onecta API); **no local HTTP API**. |
| Onecta Cloud API | `daikin_onecta` (HA) | **200 requests/day per account** shared across both units + polling (resets at `00:00 UTC` = `01:00 CET` / `02:00 CEST`). Polling widened to 20–30 min leaves ~140–150 calls/day headroom. |
| Local Tado valves | HomeKit Controller (`climate.tado_*`) | 100% local, zero cloud limits. Kids Room has **two** HomeKit entities (wall thermostat + TRV); Guest Room has one (TRV). |
| Household presence | `binary_sensor.anyone_effectively_home` | Already used by `Heating: Global Tado Away` & `Heating: Return Home (Resume Schedule)`. Tracks the 2 adults (`zone.home`) — does **not** track kids/babysitters/guests directly. |
| Outdoor temp | `sensor.home_outdoor_temperature` | Primary outdoor temp source. Do **not** use Daikin's outdoor sensor as primary — it freezes stale when both indoor units are `off`. |
| Battery / EMHASS | Sigenergy 19 kWh + EMHASS | Nighttime steady inverter load (~200–400 W) is easy to cover from cheap-hour battery charge; SOC tie-breaker must yield when EMHASS is in `Command Discharging`. |

---

## 3. Phase 1 — Daikin Onecta Rollout (Internal Thermostat + Offset)

**Strategy decision:** Start with Daikin Onecta using **Daikin's own internal thermostat + a configurable offset** (no external thermostat bang-bang loop). This uses only ~2–4 Onecta calls/room/day, keeps smooth low-wattage inverter modulation (quietest & highest COP), and proves comfort/savings before investing in Faikout.

### Step 1.1 — HA UI Cleanup & Entity Rename — **DONE (2026-12-20)**

- [x] Verified zero existing YAML/Lovelace references to old swapped Daikin entities.
- [x] Renamed devices & recreated entity IDs cleanly:
  - `climate.kids_room_airco`, `sensor.kids_room_airco_*`, `binary_sensor.kids_room_airco_*`
  - `climate.guest_room_airco`, `sensor.guest_room_airco_*`, `binary_sensor.guest_room_airco_*`
- [x] Increased Daikin Onecta polling interval (verified `ratelimit_remaining_day = 184` at 08:32 CET).

### Step 1.1b — Pre-Build Live Checks & UI Prep (5 min, BEFORE writing YAML)

1. **Empirically verify Kids Room dual HomeKit Tado behavior:**
   - Kids Room has both a wall thermostat (`SU...`) and a TRV (`VA...`) in HomeKit.
   - Test `climate.set_hvac_mode: heat` + `set_temperature` on `SU...` vs `VA...` in Developer Tools → Actions to confirm which entity actually drives the zone & fires the boiler, and whether both mirror each other.
   - Record the true controller entity (and secondary guard entity if needed) in `config/site.env`.
2. **Empirically verify Tado Cloud Global Home/Away + `TIMER` overlay interaction:**
   - Set Kids Room Tado to `heat` via HomeKit; check in the Tado app that it holds **"Until ended by user"** (and does not inherit `kidsroom_cloud`'s `default_overlay_type: TIMER` / 60-min auto-cancel).
   - Trigger `climate.living_room_cloud` `preset_mode: home` (simulating `Heating: Return Home`) and confirm whether it wipes out the HomeKit overlay. *(Our automation adds a 25 s Gas CV reconciliation delay + local HomeKit watcher regardless.)*
3. **Create UI Schedule Helpers (Storage — NOT YAML!):**
   - YAML `schedule:` helpers are **read-only in the HA UI**. Create these two helpers via *Settings → Devices & services → Helpers → Create Helper → Schedule*:
     - `schedule.kids_room_heating`
     - `schedule.guest_room_heating`
4. **Disable Tado schedules for these 2 rooms only (once package is deployed & tested):**
   - In the Tado app, set **Kids Room** (and **Guest Room** when ready) schedule to `Off` / frost protection. Leave Living Room, Kitchen, Bedroom, and Attic unchanged on Tado.
5. **Add entity keys to gitignored `config/site.env`** (and mirror placeholders in `config/site.env.example` + `docs/ENTITY_CONTRACT.md`):
   - `KIDS_ROOM_AIRCO_CLIMATE` (`climate.kids_room_airco`)
   - `GUEST_ROOM_AIRCO_CLIMATE` (`climate.guest_room_airco`)
   - `KIDS_ROOM_AIRCO_MODE_CONFLICT_SENSOR` (`binary_sensor.kids_room_airco_climatecontrol_is_in_mode_conflict`)
   - `KIDS_ROOM_AIRCO_ERROR_SENSOR` (`binary_sensor.kids_room_airco_climatecontrol_is_in_error_state`)
   - `KIDS_ROOM_AIRCO_HOLIDAY_SENSOR` (`binary_sensor.kids_room_airco_climatecontrol_is_holiday_mode_active`)
   - `GUEST_ROOM_AIRCO_MODE_CONFLICT_SENSOR` (`binary_sensor.guest_room_airco_climatecontrol_is_in_mode_conflict`)
   - `GUEST_ROOM_AIRCO_ERROR_SENSOR` (`binary_sensor.guest_room_airco_climatecontrol_is_in_error_state`)
   - `GUEST_ROOM_AIRCO_HOLIDAY_SENSOR` (`binary_sensor.guest_room_airco_climatecontrol_is_holiday_mode_active`)
   - `AIRCO_RATELIMIT_REMAINING_SENSOR` (`sensor.kids_room_airco_ratelimit_remaining_day`)
   - `HOME_OUTDOOR_TEMP_SENSOR` (`sensor.home_outdoor_temperature`)
   - `KIDS_ROOM_TADO_CLIMATE` *(local HomeKit zone-controller entity verified in Check 1)*
   - `KIDS_ROOM_TADO_WALL_TEMP_SENSOR` *(local HomeKit wall thermostat `current_temperature` for read-only comfort watchdog)*
   - `GUEST_ROOM_TADO_CLIMATE` *(local HomeKit Guest Room TRV entity)*
   - `ZONNEPLAN_GAS_PRICE_SENSOR` (`sensor.zonneplan_current_tariff_gas`)
   - `HOUSEHOLD_PRESENCE_SENSOR` (`binary_sensor.anyone_effectively_home`)

---

### Step 1.2 — Home Assistant Package (`home-assistant/ha_room_heating.yaml`)

#### Helpers (IMPORTANT: **omit `initial:`** on all user-tuned helpers so HA `restore_state` preserves values across deploys/restarts!)
- **House-wide:**
  - `input_boolean.guest_or_babysitter_home` — manual override that keeps heating on even when `anyone_effectively_home == off`.
  - `input_datetime.airco_quiet_start` / `input_datetime.airco_quiet_end` — quiet-fan window aligned to actual kids' bedtime (e.g., `19:00` → `08:00`, checked at `:01` or via template).
- **Per room (`kids_room`, `guest_room`):**
  - `input_boolean.<room>_smart_heating` — `on` = HA controls room; `off` = **manual takeover (HA hands off)** without unexpectedly killing manual sessions.
  - `input_select.<room>_heat_source` — options: `Auto (Cheapest)`, `Airco Only`, `Gas Only`, **`Off`** *(unambiguous active shutoff)*.
  - `input_boolean.<room>_follow_presence` — whether `anyone_effectively_home == off` pauses this room (recommended: `on` for Kids Room, **`off`** for Guest Room).
  - `input_number.<room>_target_temp` — `15.0–22.0 °C`, step `0.5` *(set via UI to `17.0 °C` after deploy)*.
  - `input_number.<room>_airco_offset` — `0.0–5.0 °C`, step `0.5` *(set via UI to `2.5 °C` after deploy; `mode: box` or 10 s debounce on triggers)*.
- **Schedules (UI-managed Storage Helpers, NOT defined in YAML):**
  - `schedule.kids_room_heating`, `schedule.guest_room_heating` — fail safe to `off` if `unknown`/`unavailable`.

#### Template Sensors
1. **`binary_sensor.daikin_cheaper_than_gas`** *(pure economics + outdoor temp + SOC tie-breaker; deliberately **excludes** Onecta `ratelimit` so low quota never wastes a call shutting off an already-running cheap airco)*:
   - **Outdoor temp:** Primary `HOME_OUTDOOR_TEMP_SENSOR` (fallback to weather entity; never rely on stale Daikin outdoor temp when units are `off`).
   - **Cold cutoff with hysteresis:**
     - Turn `off` (Gas CV) when `outdoor_temp < -3.5 °C`; only resume Airco when `outdoor_temp >= -2.0 °C`.
   - **Smooth piecewise-linear Perfera COP curve** *(avoids step-function chattering)*:
     - Linearly interpolate between `(-3 °C, 2.5)` → `(2 °C, 3.1)` → `(7 °C, 3.8)` → `(12 °C+, 4.2)`.
   - **Numeric validation (`is_number`, NEVER `| float(0)`):**
     - If `elec_price` or `gas_price` is non-numeric (`unknown`/`unavailable`), fail safe to `true` (Airco) whenever `outdoor_temp >= 2.0 °C` (Airco beats gas ~95% of Dutch winter hours).
   - **Battery SOC tie-breaker with hysteresis & EMHASS export guard:**
     - `gas_heat_cost = gas_price / 9.0`
     - `airco_heat_cost = elec_price / COP`
     - `ems_discharging = states('select.__SIGEN_PLANT_SLUG___plant_remote_ems_control_mode').startswith('Command Discharging')`
     - SOC tie-breaker allowed only when `not ems_discharging` and SOC has hysteresis (`>= 35%` to enable, `< 25%` to drop; `1.15×` break-even buffer for 35–50% SOC, `1.35×` above 50% SOC).
2. **`binary_sensor.<room>_airco_healthy`** *(catches silent multi-split zero-heat failures)*:
   - `true` iff `climate.<room>_airco` not in `['unavailable', 'unknown']` **AND** `is_in_mode_conflict`, `is_in_error_state`, `is_holiday_mode_active` are all `!= 'on'`.

#### Per-Room Routing Automation (`mode: queued`, `max: 10`)
- **Triggers:**
  - `schedule.<room>_heating` state change (`not_from: ['unknown', 'unavailable']`)
  - `input_boolean.<room>_smart_heating`, `input_select.<room>_heat_source`, `input_boolean.<room>_follow_presence`, `input_boolean.guest_or_babysitter_home`
  - `input_number.<room>_target_temp`, `input_number.<room>_airco_offset` with **`for: "00:00:10"`** *(slider-drag debounce)*
  - `binary_sensor.daikin_cheaper_than_gas` with **`for: "00:20:00"`** *(strictly longer than one 15-min Zonneplan tariff slot)*
  - `binary_sensor.<room>_airco_healthy` → `off` (`for: "00:05:00"`) → Gas CV fallback + push alert via `script.emhass_push_alert`
  - `binary_sensor.<room>_airco_healthy` → `on` (`for: "00:02:00"`, `from: 'off'`) → recovery back to Airco
  - `HOUSEHOLD_PRESENCE_SENSOR` → `off` (`for: "00:20:00"` — prevents GPS-flap / quick-errand thrashing) and → `on` (immediate; 25 s delay before Gas CV write to beat `Heating: Return Home`)
  - `homeassistant: start` (with 60 s settle delay)
  - Fan-mode time boundaries at `:01` (`19:01`, `08:01` or `input_datetime` + 1 min) so they never collide with `:00` schedule edges
  - Local HomeKit Tado state change (`for: "00:00:30"`) + periodic local 20-min check while routed to Gas CV *(defends against Tado Cloud Global Home/Away or child knob overrides; zero Onecta calls)*
- **Global Bail-Out Guards (before taking any action):**
  - Abort if `input_boolean.<room>_smart_heating != 'on'` *(manual takeover)*.
  - **Summer / cooling safety:** Abort if `states(airco) in ['cool', 'dry']` OR (`outdoor_temp >= 18 °C` and `states(airco) != 'heat'`). Never turn off `cool`/`dry`/`fan_only`!
- **Effective Demand Calculation:**
  - `presence_ok = (follow_presence == 'off') or (guest_or_babysitter_home == 'on') or (anyone_effectively_home == 'on')`
  - `should_heat = (schedule == 'on') and presence_ok and (heat_source != 'Off')`
- **Quota Policy (checked inside actions, treating `unknown` after HA restart as healthy):**
  - `ratelimit < 30`: skip optional fan-mode-only switches.
  - `ratelimit < 20`: keep an already-heating airco running; skip minor setpoint adjustments.
  - `ratelimit < 10`: block *starting* Airco from `off` (reserve remaining calls for `turn_off`); route new starts to Gas CV.
- **Safe Action Ordering (prevents total heat loss on Onecta 429/outage):**
  1. **Not Heating (`not should_heat`):**
     - If `states(airco) == 'heat'` → `climate.turn_off` (Daikin) with `continue_on_error: true` (+ alert if failed).
     - If HomeKit Tado != `off` → `climate.set_hvac_mode: off`.
  2. **Route = Airco** (`heat_source == 'Airco Only'` or (`Auto (Cheapest)` and `daikin_cheaper_than_gas == 'on'` and `airco_healthy == 'on'` and `(states(airco) == 'heat' or ratelimit >= 10)`)):
     - Compute `daikin_setpoint = [[((target_temp + airco_offset) | round(0)), 18] | max, 26] | min` *(no built-in `clamp` filter in HA Jinja; `26 °C` upper bound allows 4 °C ceiling offset)*.
     - Compute `desired_fan = 'quiet'` during quiet window else `'auto'`.
     - **Command Daikin FIRST** (only calling attributes that differ numerically: `(curr | float(-999) - daikin_setpoint) | abs > 0.1`, with **3-second delays** between `set_hvac_mode` → `set_temperature` → `set_fan_mode` when transitioning from `off`).
     - **ONLY after Daikin commands succeed**, set HomeKit Tado (and secondary Kids Room Tado entity if applicable) to `off`.
  3. **Route = Gas CV** (`Gas Only`, or `daikin_cheaper_than_gas == 'off'`, or `airco_healthy == 'off'`, or `ratelimit < 10` from `off`):
     - **Start HomeKit Tado FIRST** (`heat` + `target_temp`; push alert via `script.emhass_push_alert` if HomeKit Tado is `unavailable`).
     - Then, if `states(airco) == 'heat'`, call `climate.turn_off` (Daikin) with **`continue_on_error: true`** (+ push alert if `turn_off` fails so dual-heating cannot go unnoticed).

#### Read-Only Comfort Watchdog Automation (Kids Room — **0 Onecta API calls**)
- Triggers when `schedule.kids_room_heating == 'on'` and `climate.kids_room_airco == 'heat'` for `60 min`, and Kids Room's local Tado wall temperature (`KIDS_ROOM_TADO_WALL_TEMP_SENSOR`) stays `< target - 2.0 °C` or `> target + 2.5 °C` for `30 min` → sends a push notification via `script.emhass_push_alert` suggesting an offset adjustment (also catches cold-start `quiet` stratification or bad offset calibration).

#### Dashboard UI (`Presence & Heating` — `dashboards/home_presence.yaml`)
- **Decision (2026-12-20):** Integrate into the existing **`Presence & Heating`** YAML dashboard (`dashboards/home_presence.yaml`, currently HA-host-local) by adding a second **`Heating`** tab/view alongside the existing `Presence` tab (no separate sidebar entry).
- **Contents of the `Heating` view:**
  - **Economics & Health strip:** live Airco vs Gas €/kWh_th comparison, `binary_sensor.daikin_cheaper_than_gas`, `HOME_OUTDOOR_TEMP_SENSOR`, `AIRCO_RATELIMIT_REMAINING_SENSOR`, quiet-fan window (`input_datetime.airco_quiet_start`/`end`), and `input_boolean.guest_or_babysitter_home` override.
  - **Kids Room card & Guest Room card:** `smart_heating`, `heat_source` (`Auto / Airco / Gas / Off`), `follow_presence`, `target_temp`, `airco_offset`, clickable `schedule.<room>_heating` (UI Storage helper), `airco_healthy` status, plus live Daikin & local HomeKit Tado states/temperatures.
- *(At implementation time, decide whether to keep `dashboards/home_presence.yaml` updated directly on HA or bring it under `energy-stack` git + `deploy-home-assistant.sh` management.)*

---

### Step 1.2b — `energy-stack` Repo & Deploy Wiring Checklist

Before running `./scripts/deploy-home-assistant.sh`, update all four repo touchpoints so deploys and tests stay green:
1. **`scripts/render-ha-packages.sh`:** Add substitutions for all new Step 1.1b tokens (plus `EMHASS_SOC_SENSOR` or reuse `sensor.__SIGEN_PLANT_SLUG___plant_battery_soc`) AND add a post-render guard failing if `grep -E '__[A-Z0-9_]+__'` matches any rendered YAML.
2. **`scripts/deploy-home-assistant.sh` (line ~147):** Add `ha_room_heating.yaml` to the uploaded package filename list.
3. **`scripts/lib/ha_config_merge.py`:** Add `ha_room_heating` entry to `ENERGY_STACK_MANIFEST`.
4. **Unit tests:**
   - Update `scripts/tests/test_ha_config_merge.py` and `scripts/tests/test_ha_wud_deploy.py` (hardcoded mock `touch` list in `render-ha-packages.sh` test fixture).
   - Add dedicated package tests `scripts/tests/test_room_heating_package.py` covering COP curve, hysteresis, `is_number` guards, summer-cooling protection, quota tiers, presence override, and safe action ordering.
5. **Docs:** Update `config/site.env.example` and `docs/ENTITY_CONTRACT.md` (including UI-created `schedule.*` helpers).

---

### Step 1.3 — Rollout & 1-Week Verification

1. Deploy via `./scripts/deploy-home-assistant.sh` (`check_config` + container restart).
2. Set initial helper values in HA UI (`target_temp: 17.0`, `airco_offset: 2.5`, `kids_room_follow_presence: on`, `guest_room_follow_presence: off`, UI schedules).
3. Enable **Kids Room** only (`Auto (Cheapest)`) for 5–7 nights; leave Guest Room `Off` until verified.
4. Verify:
   - `ratelimit_remaining_day` stays comfortably `> 80` each evening.
   - Kids Room wall temp (`KIDS_ROOM_TADO_WALL_TEMP_SENSOR`) holds close to target without comfort watchdog alerts; start schedule 15–30 min before quiet hours if cold-start stratification occurs, and tweak `airco_offset` once if needed.
   - Nighttime P1 gas drops to ~0 m³ when Living Room is idle; Daikin daily heating kWh is ~1.5–2.5 kWh/day.
   - Test **Gas CV fallback** (`heat_source → Gas Only`), **Presence Away** (verify 20-min delay & `guest_or_babysitter_home` override), and **HA restart recovery** (restart HA mid-schedule and confirm state reconciles).
   - *(Note: IR remote changes made directly to Daikin won't be visible to HA until the next 20–30 min Onecta poll — accepted Phase 1 limitation, resolved by Phase 2 Faikout.)*
5. Enable **Guest Room** using the same flow.

---

## 4. Phase 2 — Optional Upgrade to 100% Local Control (Faikout)

If Phase 1 proves comfortable and profitable, upgrade both `FTXM20A5V1B` units to **Faikout** (RevK's ESP32-S3 successor to Faikin) to eliminate Onecta Cloud completely, remove the 200 calls/day limit, fix IR-remote desync, and unlock native MQTT external temperature feedback (using local Tado in Kids Room or an Aranet4 in Guest Room so the inverter modulates smoothly to exact `16.5 °C` / `17.5 °C` without offsets).

### Shopping List (2× sets — one per indoor unit)
- **Official Seller (ships to NL with EU IOSS VAT prepaid under €150):**
  - https://lectronz.com/products/faikout-alternative-wifi-air-con-controller
- **Exact options to select:**
  - **Quantity:** `2` *(triggers 2+ volume discount; ~€95 total incl. NL VAT — under €150 IOSS limit)*
  - **Variant:** `WiFi only`
  - **Case:** `White resin two part case` *(mounts inside indoor unit)*
  - **Cable:** **`Type B cable (2mm spaced JST PAP-05V-S connector)`** — plugs directly into the `FTXM20A5V1B` PCB **S21** header (no separate Daikin reducer kit needed).
- **Backup adapter cable (only if using a board *without* a Type-B cable):**
  - Official Daikin `EKRS21` S21 reducer cable (NL):
    - https://www.technim.nl/p/s21-connector-stylish-perfera/
    - https://www.aircovent.nl/product/daikin-s21-verloopkabel-voor-stylish-perfera-emura-7833063

### Phase 2 Integration Notes
- Connect both Faikout boards to the existing `mosquitto` broker on `ENERGY_REMOTE_HOST` (HA MQTT auto-discovery creates local `climate.*` entities).
- Disable Onecta schedules or unplug `BRP069C4x` (`S801` port) so cloud and S21 don't conflict.
- Point `KIDS_ROOM_AIRCO_CLIMATE` / `GUEST_ROOM_AIRCO_CLIMATE` in `config/site.env` to the local Faikout climate entities, set `airco_offset` to `0`, and feed local Tado (Kids Room) / Aranet4 (Guest Room) temperature to Faikout over MQTT.

---

## 5. Future Expansion Note — Living Room + Open Kitchen AC ROI (Analyzed 2026-12-20)

- **Cannot reuse existing `2MXM40A2V1B9` outdoor unit:** 2-port max (both occupied by Kids + Guest Room) and 4.2 kW nominal cap. Must be a **dedicated single-split** (also gives higher SCOP, zero mode conflict, and redundancy).
- **Space:** Open-plan `Woonkamer` + `Keuken`, ~47–48 m², `H = 2.46 m` (~116 m³), `12.58 m` L-shape.
- **Measured gas share:** ~60% of whole-house space heating (~0.284 m³/HDD18 overall) → **~375 m³/yr** at current `18.0–18.5 °C` habit (**~450 m³/yr** if heated to `19.5–20 °C`).
- **Best ROI option:** Dedicated **`Daikin Perfera FTXM35A`** (3.5 kW wall, SCOP 4.80, 19 dB(A), ~€2,600 installed in NL) → **~€350–€400/yr savings** at €1.64/m³ gas (~€290/yr at €1.35/m³) → **~6.5–9 yr payback** (**5.4–7.5 yr** at 20 °C comfort), plus post-salderen solar-powered summer cooling (Living/Kitchen hit 27.5–30.2 °C in Aug 2026). Alternatives: `FTXM50A` (~€3,150, stronger 12.6 m throw, 27 dB(A) min) or `FVXM35A` (~€3,200, floor console).
- **Placement note:** Mount on rear `Woonkamer` wall/side wall aiming down the left `12.58 m` axis toward `Keuken`; outdoor unit on rear garden facade (`<4 m` run + gravity drain, avoiding €200 condensate pump).
