# Daikin Airco Room Heating Migration Plan (Kids Room & Guest Room)

**Date:** 2026-12-19  
**Status:** In progress — Step 1.1 complete (2026-12-20); Step 1.2 pending  
**Scope:** Move heating schedules for Kids Room and Guest Room from Tado (gas CV) to Home Assistant as the single brain, routing primarily to the existing Daikin Perfera aircos via Onecta (using Daikin's internal thermostat + configurable offset), with automatic fallback to Gas CV when cheaper or unavailable. Optional Phase 2 upgrades the Daikin units to 100% local MQTT control via Faikout.

---

## 1. Motivation & Baseline Measurements (Dec 12–19, 2026)

- **Room profile (Kids Room):** ~11.1 m² / ~26.9 m³ (main 2.53 m × 3.61 m × 2.49 m + dakkapel ~1.93 m × 1.0 m × 2.13 m).
- **Measured Kids Room Tado heating (7.67 days, avg outdoor temp 8.3 °C):**
  - Active **24.8 hours** (~3.2 h/day, 17 cycles) — more hours than the Living Room (16.3 h).
  - **15.0 hours at night (21:00–08:00)**, of which **12.8 hours** Kids Room was the *only* zone firing the central gas CV boiler.
  - Estimated Kids Room gas usage: **~5.7–5.8 m³** over 7.67 days (~0.75 m³/day, ~22–23% of total house gas / ~32% of space-heating gas).
- **Economics (Dec 2026 Zonneplan dynamic tariffs):**
  - Gas CV: ~€1.64/m³ ÷ 8.8 kWh/m³ (90% efficiency) ≈ **€0.186 / kWh heat**.
  - Daikin Perfera (`FTXM20A5V1B` on `2MXM40A2V1B9`) at COP 3.2–3.8: breaks even with gas up to **€0.55–€0.70/kWh** electricity (~€0.48/kWh near 0 °C). At typical night/battery-shifted electricity (€0.22–€0.28/kWh), airco heat costs **~€0.06–€0.09 / kWh** (~60% cheaper than gas).
  - Estimated savings for Kids Room alone: **~€140–€175 per heating season** (Nov–Mar) at €0 hardware cost.

---

## 2. Hardware & Integration Constraints

| Component | Model / Integration | Key Constraint / Note |
|---|---|---|
| Indoor units (×2) | Daikin Perfera `FTXM20A5V1B` (2.0 kW) | `min_temp: 18 °C`, `max_temp: 32 °C`, `fan_modes: [auto, quiet, 1..5]`. Ceiling sensor reads ~2–3 °C warmer than wall height. |
| Outdoor unit | Daikin `2MXM40A2V1B9` (4.0 kW multi-split) | Min heating output ~1.2–1.4 kW thermal with 1 indoor unit active. |
| Wi-Fi adapters (×2) | Daikin `BRP069C4x` | Cloud-only (Onecta API); **no local HTTP API**. |
| Onecta Cloud API | `daikin_onecta` (HA) | **200 requests/day per account** shared across both units + polling. Default polling consumes ~100/day; lengthen to 20–30 min to keep ~140–150 calls/day headroom. |
| Local Tado valves | HomeKit Controller (`climate.tado_*`) | 100% local, zero cloud limits. Use local HomeKit entities (not Tado Cloud) for Gas CV fallback control. |
| Battery / EMHASS | Sigenergy 19 kWh + EMHASS | Nighttime steady inverter load (~200–400 W) is easy to cover from cheap-hour battery charge; battery SOC acts as tie-breaker during short electricity price spikes. |

---

## 3. Phase 1 — Daikin Onecta Rollout (Internal Thermostat + Offset)

**Strategy decision:** Start with Daikin Onecta using **Daikin's own internal thermostat + a configurable offset** (no external thermostat bang-bang loop). This minimizes Onecta API calls (~2–4 calls/room/day), keeps continuous low-wattage inverter modulation (quietest & highest COP), and proves comfort/savings before spending money on local hardware.

### Step 1.1 — HA UI Cleanup & Entity Rename — DONE (2026-12-20)

Audit on 2026-12-19 confirmed **zero** YAML or Lovelace references to the old swapped Daikin entity IDs (`cocuk_odasi_*`, `misafir_odasi_*`, `cocuklar_*`, `misafir_climate*`), so renaming is safe.

1. **Physical verification (done):** Confirmed `çocuklar` is physically Kids Room and `misafir` is Guest Room; Tado HomeKit valves confirmed as `VA2516066560` (Kids Room) and `VA2634226432` (Guest Room).
2. **Rename devices & recreate entity IDs (done via HA API):**
   - Kids Room unit (+ `ClimateControl` / `Gateway` / `IndoorUnit` / `OutdoorUnit` sub-devices) → **`Kids Room Airco*`** (Area: `Kids Room`) → yielded `climate.kids_room_airco`, `sensor.kids_room_airco_*`.
   - Guest Room unit (+ sub-devices) → **`Guest Room Airco*`** (Area: `Guest Room`) → yielded `climate.guest_room_airco`, `sensor.guest_room_airco_*`.
3. **Increase Onecta polling interval (done via HA API):** `high_scan_interval` set to **25 min** (07:00–22:00), `low_scan_interval` **30 min** (22:00–07:00).
4. **Disable Tado schedules for these 2 rooms only:** In the Tado app, set **Kids Room** (and **Guest Room** when ready) schedule to `Off` / frost protection. Leave Living Room, Kitchen, Bedroom, and Attic unchanged on Tado.
5. **Add entity keys to gitignored `config/site.env` (done):** Also documented in `config/site.env.example` and `docs/ENTITY_CONTRACT.md`:
   - `KIDS_ROOM_AIRCO_CLIMATE` (e.g., `climate.kids_room_airco`)
   - `GUEST_ROOM_AIRCO_CLIMATE` (e.g., `climate.guest_room_airco`)
   - `KIDS_ROOM_AIRCO_OUTDOOR_TEMP_SENSOR`
   - `AIRCO_RATELIMIT_REMAINING_SENSOR`
   - `KIDS_ROOM_TADO_CLIMATE` (local HomeKit Tado climate entity for Kids Room)
   - `GUEST_ROOM_TADO_CLIMATE` (local HomeKit Tado climate entity for Guest Room)
   - `ZONNEPLAN_GAS_PRICE_SENSOR` (e.g., `sensor.zonneplan_current_tariff_gas`)

### Step 1.2 — Home Assistant Package (`home-assistant/ha_room_heating.yaml`)

Wire into `scripts/render-ha-packages.sh`, `scripts/lib/ha_config_merge.py` (additive merge), and unit tests under `scripts/tests/`.

#### Helpers (per room: `kids_room`, `guest_room`)
- `input_boolean.<room>_smart_heating` — master enable/disable for HA control of the room.
- `input_select.<room>_heat_source` — options: `Auto (Cheapest)`, `Airco Only`, `Gas Only`.
- `schedule.<room>_heating` — weekly HA schedule (editable from HA UI).
- `input_number.<room>_target_temp` — desired room temperature (`15.0–22.0 °C`, step `0.5`, default `17.0 °C` for Kids Room).
- `input_number.<room>_airco_offset` — ceiling-vs-room calibration offset (`0.0–5.0 °C`, step `0.5`, default `2.5 °C`).

#### Template Binary Sensor: `binary_sensor.daikin_cheaper_than_gas`
Evaluates whether heating with Daikin beats Gas CV right now:
- **Inputs:**
  - `elec_price`: `ZONNEPLAN_PRICE_SENSOR` (€/kWh)
  - `gas_price`: `ZONNEPLAN_GAS_PRICE_SENSOR` (€/m³)
  - `outdoor_temp`: `KIDS_ROOM_AIRCO_OUTDOOR_TEMP_SENSOR` (fallback to weather entity if unavailable)
  - `battery_soc`: `EMHASS_SOC_SENSOR` (%)
  - `ratelimit`: `AIRCO_RATELIMIT_REMAINING_SENSOR` (calls left today)
- **Estimated Perfera COP curve:**
  - `outdoor_temp >= 7 °C` → `COP = 3.8`
  - `2 °C <= outdoor_temp < 7 °C` → `COP = 3.2`
  - `-3 °C <= outdoor_temp < 2 °C` → `COP = 2.6`
  - `outdoor_temp < -3 °C` → force **Gas CV** (`false`, avoids heavy defrost cycles & low COP)
- **Profitability + SOC tie-breaker:**
  - `gas_heat_cost = gas_price / 8.8`
  - `airco_heat_cost = elec_price / COP`
  - `price_ok = (airco_heat_cost < gas_heat_cost) or (battery_soc >= 30 and (elec_price < gas_heat_cost * COP * 1.35))`
  - `daikin_cheaper_than_gas = (outdoor_temp >= -3) and (ratelimit >= 15) and price_ok`

#### Per-Room Routing Automation
- **Triggers:**
  - `schedule.<room>_heating` state change (ON / OFF)
  - `input_boolean.<room>_smart_heating`, `input_select.<room>_heat_source`, `input_number.<room>_target_temp`, `input_number.<room>_airco_offset` state change
  - `binary_sensor.daikin_cheaper_than_gas` state change (with `for: "00:15:00"` dwell to avoid flipping on brief noise)
  - Daikin entity becoming `unavailable` (`for: "00:05:00"`) → immediate fallback to Gas CV
  - Time boundary `20:00` / `08:00` (only when Daikin is already heating, to switch fan mode `quiet` ↔ `auto`)
- **Actions (when `input_boolean.<room>_smart_heating == on`):**
  1. **Schedule OFF:**
     - If Daikin != `off` → `climate.turn_off` (Daikin)
     - If HomeKit Tado != `off` → `climate.set_hvac_mode: off` (Tado)
  2. **Schedule ON + Route = Airco** (`source == 'Airco Only'` or (`source == 'Auto (Cheapest)'` and `daikin_cheaper_than_gas == on` and Daikin available)):
     - Ensure HomeKit Tado is `off` (radiator valve closed, boiler never fires).
     - Compute `daikin_setpoint = clamp((target_temp + airco_offset) | round(0), 18, 24)`.
     - Compute `desired_fan = 'quiet' if (now().hour >= 20 or now().hour < 8) else 'auto'`.
     - **Quota-saving guards:** Only call `climate.set_hvac_mode: heat`, `climate.set_temperature`, and `climate.set_fan_mode` when the target value actually differs from the current entity state/attribute.
  3. **Schedule ON + Route = Gas CV** (`source == 'Gas Only'`, or `daikin_cheaper_than_gas == off`, or Daikin unavailable):
     - If Daikin != `off` → `climate.turn_off` (Daikin).
     - Set HomeKit Tado to `heat` at `target_temp`.

### Step 1.3 — Rollout & 1-Week Verification
1. Deploy package via `./scripts/deploy-home-assistant.sh` (config check + restart).
2. Enable **Kids Room** only (`Auto (Cheapest)`) for 5–7 nights; leave Guest Room off until verified.
3. Verify:
   - `ratelimit_remaining_day` stays comfortably `> 50` each evening.
   - Room comfort & `quiet` fan noise are acceptable; tweak `input_number.kids_room_airco_offset` once if needed.
   - Nighttime P1 gas drops to ~0 m³ when Living Room is idle; Daikin daily heating kWh is ~1.5–2.5 kWh/day.
   - Test Gas CV fallback manually by switching `input_select.kids_room_heat_source` → `Gas Only` and confirming Daikin turns off and HomeKit Tado opens.
4. Enable **Guest Room** using the same flow.

---

## 4. Phase 2 — Optional Upgrade to 100% Local Control (Faikout)

If Phase 1 proves comfortable and profitable, upgrade both `FTXM20A5V1B` units to **Faikout** (RevK's ESP32-S3 successor to Faikin) to eliminate Onecta Cloud completely, remove the 200 calls/day limit, and unlock native MQTT external temperature feedback (using local Tado or an Aranet4 sensor so the inverter smoothly modulates down to exact `16.5 °C` / `17.5 °C` without fixed offsets).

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
