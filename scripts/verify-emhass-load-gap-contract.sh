#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${ROOT}/.venv/bin/python"
if [[ ! -x "${PYTHON}" ]]; then
  PYTHON=python3
fi

read_compose_fields() {
  "${PYTHON}" - "${ROOT}/docker-compose.yml" <<'PY'
import shlex
import sys
from pathlib import Path
from ruamel.yaml import YAML

compose_path = Path(sys.argv[1])
with compose_path.open(encoding="utf-8") as stream:
    compose = YAML(typ="safe").load(stream)

emhass = compose["services"]["emhass"]
image = emhass["image"]
hc_test = emhass["healthcheck"]["test"]
if isinstance(hc_test, list) and len(hc_test) >= 2 and hc_test[0] == "CMD-SHELL":
    hc_cmd = hc_test[1]
elif isinstance(hc_test, list) and len(hc_test) >= 2 and hc_test[0] == "CMD":
    hc_cmd = shlex.join(hc_test[1:])
elif isinstance(hc_test, str):
    hc_cmd = hc_test
else:
    raise SystemExit(f"Unsupported emhass healthcheck.test format: {hc_test!r}")

print(image)
print(hc_cmd)
PY
}

compose_fields=()
while IFS= read -r line; do
  compose_fields+=("${line}")
done < <(read_compose_fields)
compose_image="${compose_fields[0]}"
healthcheck_cmd="${compose_fields[1]}"

if [[ "${#}" -lt 1 ]]; then
  if [[ "${compose_image}" != *@sha256:* ]]; then
    echo "Compose EMHASS image is version-only (${compose_image})." >&2
    echo "Pass a candidate: $0 '<tag@sha256:digest>'" >&2
    exit 2
  fi
fi
image="${1:-${compose_image}}"

if [[ ! "${image}" =~ :[^@[:space:]]+@sha256:[0-9a-f]{64}$ ]]; then
  echo "Candidate must use repository:release@sha256:digest: ${image}" >&2
  exit 2
fi
if [[ "${image}" == *":latest@"* ]]; then
  echo "Candidate must not use :latest: ${image}" >&2
  exit 2
fi

docker pull "${image}" >/dev/null
docker run --rm \
  --entrypoint python3 \
  --volume "${ROOT}/scripts/emhass_load_gap_contract.py:/contract.py:ro" \
  "${image}" \
  /contract.py

# Runtime smoke test: boot the real container entrypoint and run the Compose healthcheck.
cid=""
cleanup() {
  if [[ -n "${cid}" ]]; then
    docker rm -f "${cid}" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

cid="$(
  docker run -d --rm \
    -e LOCAL_COSTFUN=profit \
    -e TZ=Europe/Amsterdam \
    -e LAT=52.0 \
    -e LON=5.0 \
    -e ALT=0 \
    -e TIME_ZONE=Europe/Amsterdam \
    "${image}"
)"

timeout_sec="${EMHASS_HEALTHCHECK_TIMEOUT_SEC:-60}"
deadline=$((SECONDS + timeout_sec))
last_err=""
while (( SECONDS < deadline )); do
  if [[ "$(docker inspect -f '{{.State.Running}}' "${cid}" 2>/dev/null || true)" != "true" ]]; then
    echo "EMHASS_HEALTHCHECK_CONTRACT_FAIL container exited prematurely" >&2
    docker logs --tail 50 "${cid}" >&2 || true
    exit 1
  fi
  if last_err="$(docker exec "${cid}" sh -c "${healthcheck_cmd}" 2>&1)"; then
    echo "EMHASS_HEALTHCHECK_CONTRACT_OK image=${image}"
    exit 0
  fi
  sleep 2
done

echo "EMHASS_HEALTHCHECK_CONTRACT_FAIL timeout=${timeout_sec}s image=${image}" >&2
echo "Last healthcheck output: ${last_err}" >&2
docker logs --tail 50 "${cid}" >&2 || true
exit 1
