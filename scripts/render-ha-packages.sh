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
