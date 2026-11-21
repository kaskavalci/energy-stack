# EMHASS Discharge Self-Consumption vs. Grid-Export Split Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Split EMHASS discharge handling in `script.sigen_apply_emhass_plan` so non-export discharge slots (`p_grid_forecast >= -threshold`) use native `Maximum Self-consumption (Default)` to cover real-time household load dynamically, while active grid-export slots (`p_grid_forecast < -threshold`) retain `Command Discharging`.

**Architecture:** `script.sigen_apply_emhass_plan` in `home-assistant/ha_sigen_ems.yaml` reads `sensor.p_grid_forecast` alongside `sensor.p_batt_forecast`. When EMHASS plans discharge (`p > threshold`) without meaningful planned grid export (`p_grid is none or p_grid >= -threshold`), it delegates to the existing confirmed `script.sigen_restore_native_control` transaction with `reason: self_consumption` instead of pinning the inverter to a fixed `Command Discharging` watt cap. When EMHASS plans active grid export (`p > threshold` and `p_grid < -threshold`), it keeps the existing `Command Discharging` branch with SOC headroom clamping.

**Tech Stack:** Home Assistant YAML templates/scripts (`home-assistant/ha_sigen_ems.yaml`), Python `unittest` structural regression suite (`scripts/tests/test_sigen_ems_package.py`), Bash/SSH deploy scripts (`scripts/deploy-home-assistant.sh`, `scripts/deploy-energy-stack.sh`).

## Global Constraints

- Laptop git repo is source of truth; deploy with `./scripts/deploy-home-assistant.sh` (requires `hass --script check_config` pass before container restart).
- Never commit secrets (`config/site.env`, `config/wud.env`, `secrets_emhass.yaml`, `emhass/share/config.json`).
- Keep `emhass_soc_floor_cutout` excluding `Maximum Self-consumption (Default)` and preempting limit writers before native restore.
- Keep `D2` phone alerts scoped strictly to control failure reasons (`stale_plan`, `bad_optim`); intentional reasons (`idle`, `self_consumption`, `soc_floor`, `master_off`, `startup_or_reconnect`, `recovery`) must never trigger D2 phone alerts.
- Only create git commits when explicitly requested by the user.

---

## File Structure

| File | Responsibility |
|---|---|
| `home-assistant/ha_sigen_ems.yaml` | Update `script.sigen_apply_emhass_plan` to read `sensor.p_grid_forecast` and split discharge into grid-export (`Command Discharging`) vs. self-consumption (`sigen_restore_native_control` with `reason: self_consumption`). |
| `scripts/tests/test_sigen_ems_package.py` | Update existing `sigen_apply_emhass_plan` structural assertions and add regression tests for the export vs. self-consumption discharge split, missing `p_grid_forecast` fail-safe, and intentional `self_consumption` restore reason. |
| `docs/superpowers/specs/2026-07-22-emhass-idle-self-consumption-design.md` | Amend the control-behavior table and implementation section to document the self-consumption discharge branch. |
| `memory-bank/activeContext.md` | Record deployed behavior and live verification results after deployment. |
| `config/site.env` *(gitignored, local)* | Set `EXPORT_PRICE_HAIRCUT_EUR_PER_KWH=0.00` for current 2026 Zonneplan dynamic contract terms. |

---

### Task 1: Add Failing Regression Tests and Implement the Discharge Split in `ha_sigen_ems.yaml`

**Files:**
- Modify: `scripts/tests/test_sigen_ems_package.py:240-247`, `scripts/tests/test_sigen_ems_package.py:714-739`
- Modify: `home-assistant/ha_sigen_ems.yaml:723-782`
- Test: `scripts/tests/test_sigen_ems_package.py`

**Interfaces:**
- Consumes: `sensor.p_grid_forecast` (EMHASS published grid power forecast in W; negative = export, positive = import), `sensor.p_batt_forecast` (positive = discharge, negative = charge), `input_number.emhass_power_threshold_w` (deadband threshold in W, default `500`), `script.sigen_restore_native_control(reason)`.
- Produces: `script.sigen_apply_emhass_plan` with 4 explicit `choose` branches (`charge`, `grid_export_discharge`, `self_consumption_discharge`, `idle_deadband`) plus `default` fallback (`reason: idle`).

- [ ] **Step 1: Write the failing regression tests in `scripts/tests/test_sigen_ems_package.py`**

Update `test_idle_apply_plan_restore_passes_idle_reason` (lines 240-247) so it validates every `sigen_restore_native_control` call inside `sigen_apply_emhass_plan` passes an intentional non-D2 reason (`self_consumption` or `idle`), and update/extend `SigenIdleSelfConsumptionTests` (lines 714-739) to test the `p_grid_forecast` discharge split:

```python
    def test_apply_plan_restores_pass_intentional_reasons(self) -> None:
        apply = self.package.split("  sigen_apply_emhass_plan:\n", 1)[1].split(
            "\nautomation:\n", 1
        )[0]
        reasons = re.findall(
            r"- service: script\.sigen_restore_native_control\n"
            r"\s+data:\n"
            r"\s+reason:\s*(\w+)",
            apply,
        )
        self.assertEqual(reasons, ["self_consumption", "idle", "idle"])
        for reason in reasons:
            self.assertNotIn(reason, D2_CONTROL_FAILURE_REASONS)
```

In `SigenIdleSelfConsumptionTests`, update `test_rejected_positive_discharge_restores_native` and add `test_discharge_splits_grid_export_vs_self_consumption`:

```python
    def test_discharge_splits_grid_export_vs_self_consumption(self) -> None:
        self.assertIn(
            'p_grid: "{{ states(\'sensor.p_grid_forecast\') | float(none) }}"',
            self.apply,
        )
        export_guard = (
            'value_template: "{{ p > threshold and p_grid is not none '
            'and p_grid < (0 - threshold) and discharge_limit >= threshold '
            'and soc > min_soc_frac * 100 }}"'
        )
        self_consumption_guard = (
            'value_template: "{{ p > threshold and (p_grid is none '
            'or p_grid >= (0 - threshold)) }}"'
        )
        self.assertIn(export_guard, self.apply)
        self.assertIn(self_consumption_guard, self.apply)

        export_branch = self.apply.split(export_guard, 1)[1].split(
            self_consumption_guard, 1
        )[0]
        self.assertIn("mode: discharge", export_branch)
        self.assertIn("service: script.sigen_apply_discharge_limits", export_branch)

        self_consumption_branch = self.apply.split(self_consumption_guard, 1)[1].split(
            'value_template: "{{ p >= (0 - threshold) and p <= threshold }}"', 1
        )[0]
        self.assertIn(
            "service: script.sigen_restore_native_control", self_consumption_branch
        )
        self.assertIn("reason: self_consumption", self_consumption_branch)
        self.assertNotIn(
            "service: script.sigen_apply_discharge_limits", self_consumption_branch
        )

    def test_rejected_positive_discharge_restores_native(self) -> None:
        export_guard = (
            'value_template: "{{ p > threshold and p_grid is not none '
            'and p_grid < (0 - threshold) and discharge_limit >= threshold '
            'and soc > min_soc_frac * 100 }}"'
        )
        native_guard = (
            'value_template: "{{ p >= (0 - threshold) '
            'and p <= threshold }}"'
        )
        self.assertIn(export_guard, self.apply)
        self.assertIn(native_guard, self.apply)
        native_branch = self.apply.split(native_guard, 1)[1].split(
            "        default:\n", 1
        )[0]
        self.assertNotIn("discharge_limit", native_branch)
        fallback = self.apply.split("        default:\n", 1)[1]
        self.assertIn("service: script.sigen_restore_native_control", fallback)
        self.assertNotIn("service: script.sigen_apply_idle_limits", fallback)
```

- [ ] **Step 2: Run the test suite to verify the new tests fail**

Run:
```bash
python3 -m unittest discover -s scripts/tests -p 'test_sigen_ems_package.py' -v
```
Expected: FAIL on `test_apply_plan_restores_pass_intentional_reasons`, `test_discharge_splits_grid_export_vs_self_consumption`, and `test_rejected_positive_discharge_restores_native`.

- [ ] **Step 3: Implement the discharge split in `home-assistant/ha_sigen_ems.yaml`**

Update `script.sigen_apply_emhass_plan` (`home-assistant/ha_sigen_ems.yaml:723-782`):

```yaml
  sigen_apply_emhass_plan:
    alias: Sigen apply EMHASS p_batt_forecast to limits
    description: >-
      Negative p_batt_forecast = charge; positive = discharge (EMHASS sign).
      Positive discharge with planned grid export (p_grid_forecast < -threshold)
      uses Command Discharging with SOC headroom clamp. Positive discharge for
      self-consumption (no grid export or p_grid_forecast unavailable) restores
      native Maximum Self-consumption so the inverter tracks real-time house load.
      Requires binary_sensor.emhass_control_allowed.
    mode: single
    sequence:
      - variables:
          threshold: "{{ states('input_number.emhass_power_threshold_w') | float(500) }}"
          p: "{{ states('sensor.p_batt_forecast') | float(0) }}"
          p_grid: "{{ states('sensor.p_grid_forecast') | float(none) }}"
          charge_w: "{{ states('sensor.emhass_batt_charge_power_w') | float(0) }}"
          discharge_w: "{{ states('sensor.emhass_batt_discharge_power_w') | float(0) }}"
          max_chg: "{{ states('input_number.emhass_max_charge_cap_w') | float(9000) }}"
          max_dis: "{{ states('input_number.emhass_max_discharge_cap_w') | float(9000) }}"
          soc: "{{ states('sensor.__SIGEN_PLANT_SLUG___plant_battery_soc') | float(50) }}"
          # SOC headroom clamp: max discharge watts that keep SOC above floor
          min_soc_frac: "{{ states('input_number.emhass_soc_min') | float(5) / 100 }}"
          capacity_wh: 19000
          eta_dis: 0.95
          step_h: 0.5
          headroom_wh: "{{ [0, (soc / 100 - min_soc_frac) * capacity_wh * eta_dis] | max }}"
          max_by_soc_w: "{{ (headroom_wh / step_h) | round(0) }}"
          charge_limit: "{{ [charge_w, max_chg] | min | round(0) }}"
          # Discharge capped by plan, user cap, AND SOC headroom
          discharge_limit: "{{ [discharge_w, max_dis, max_by_soc_w] | min | round(0) }}"
      - choose:
          - conditions:
              - condition: template
                value_template: "{{ p < (0 - threshold) and soc < 100 }}"
            sequence:
              - service: script.sigen_set_ems_mode
                data:
                  mode: charge
              - service: script.sigen_apply_charge_limits
                data:
                  watts: "{{ charge_limit }}"
          - conditions:
              - condition: template
                # Active grid-export arbitrage: Command Discharging capped by plan, cap, and SOC headroom
                value_template: "{{ p > threshold and p_grid is not none and p_grid < (0 - threshold) and discharge_limit >= threshold and soc > min_soc_frac * 100 }}"
            sequence:
              - service: script.sigen_set_ems_mode
                data:
                  mode: discharge
              - service: script.sigen_apply_discharge_limits
                data:
                  watts: "{{ discharge_limit }}"
          - conditions:
              - condition: template
                # Self-consumption discharge (no planned grid export): native mode tracks real-time house load
                value_template: "{{ p > threshold and (p_grid is none or p_grid >= (0 - threshold)) }}"
            sequence:
              - service: script.sigen_restore_native_control
                data:
                  reason: self_consumption
          - conditions:
              - condition: template
                value_template: "{{ p >= (0 - threshold) and p <= threshold }}"
            sequence:
              - service: script.sigen_restore_native_control
                data:
                  reason: idle
        default:
          - service: script.sigen_restore_native_control
            data:
              reason: idle
```

- [ ] **Step 4: Run the full repository test suite**

Run:
```bash
python3 -m unittest discover -s scripts/tests -v
```
Expected: All tests in `scripts/tests/` PASS (0 failures, 0 errors).

---

### Task 2: Update Design Spec and Documentation

**Files:**
- Modify: `docs/superpowers/specs/2026-07-22-emhass-idle-self-consumption-design.md:1-60`

**Interfaces:**
- Consumes: Finalized branch conditions and `reason: self_consumption` from Task 1.
- Produces: Up-to-date control-behavior specification matching `home-assistant/ha_sigen_ems.yaml`.

- [ ] **Step 1: Amend `docs/superpowers/specs/2026-07-22-emhass-idle-self-consumption-design.md`**

Update the `Amended:` date to include `2026-11-21` and split the "discharge command outside deadband" row in the Control Behavior table into two rows:

```markdown
| Healthy plan, discharge with planned grid export (`p_grid_forecast < -threshold`) | Existing command-discharge path with SOC headroom clamp |
| Healthy plan, discharge for self-consumption (`p_grid_forecast >= -threshold` or unavailable) | Native maximum self-consumption (`reason: self_consumption`) with restored, confirmed device-valid limits |
```

Add a brief paragraph under `## Implementation` noting that `p_grid_forecast` distinguishes active grid-export arbitrage from self-consumption discharge so real-time household load spikes are covered by the battery without fixed-wattage grid import.

- [ ] **Step 2: Verify no broken YAML/tests after doc update**

Run:
```bash
python3 -m unittest discover -s scripts/tests -p 'test_sigen_ems_package.py' -v
```
Expected: PASS.

---

### Task 3: Update Export Haircut (Local Config), Deploy, and Verify Live

**Files:**
- Modify: `config/site.env:41` *(gitignored)*
- Modify: `memory-bank/activeContext.md` *(after live verification)*

**Interfaces:**
- Consumes: `scripts/deploy-home-assistant.sh`, `scripts/deploy-energy-stack.sh`, live HA REST API via `emhass-cron`.
- Produces: Verified live Home Assistant package and energy-stack container config.

- [ ] **Step 1: Update `EXPORT_PRICE_HAIRCUT_EUR_PER_KWH` in gitignored `config/site.env`**

Change line 41 of `config/site.env` from:
```bash
EXPORT_PRICE_HAIRCUT_EUR_PER_KWH=0.04
```
to:
```bash
EXPORT_PRICE_HAIRCUT_EUR_PER_KWH=0.00
```

- [ ] **Step 2: Deploy energy host (for `EXPORT_PRICE_HAIRCUT_EUR_PER_KWH=0.00`)**

Run:
```bash
./scripts/deploy-energy-stack.sh
```
Expected: `emhass-cron` and `energy-monitor` rebuild cleanly; `docker ps --filter name=emhass` shows all containers `Up`.

- [ ] **Step 3: Deploy Home Assistant package (for the discharge split)**

Run:
```bash
./scripts/deploy-home-assistant.sh
```
Expected: HA package rendered from `config/site.env`, backup created, `hass --script check_config` exits `0`, and `homeassistant` container restarts cleanly.

- [ ] **Step 4: Run a manual MPC dry-run and live MPC, then verify HA states**

Run on `ENERGY_REMOTE_HOST` (after sourcing `config/site.env`):
```bash
ssh "${ENERGY_REMOTE_HOST}" 'docker exec emhass-cron python3 /app/fetch_prices_emhass.py --action mpc -v'
```
Verify:
1. `data_load_cost_forecast.csv` and `data_prod_price_forecast.csv` have identical prices (`haircut = 0.00`).
2. `binary_sensor.emhass_mpc_fresh` is `on`, `binary_sensor.emhass_control_allowed` is `on` (if SOC ≥ 5%).
3. During a discharge slot where `p_batt_forecast > 500` and `p_grid_forecast >= -500`, `select.sigen_0_plant_remote_ems_control_mode` reports `Maximum Self-consumption (Default)` and discharge limit is restored to device max (`9.0 kW`).
4. During a discharge slot where `p_batt_forecast > 500` and `p_grid_forecast < -500`, `select.sigen_0_plant_remote_ems_control_mode` reports `Command Discharging (Output power from the battery first)`.

- [ ] **Step 5: Update `memory-bank/activeContext.md`**

Add an entry documenting the discharge self-consumption split, the `EXPORT_PRICE_HAIRCUT_EUR_PER_KWH=0.00` update (with a Jan 1, 2027 post-saldering reminder), test counts, HA backup path, and live verification output.
