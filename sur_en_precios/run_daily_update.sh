#!/usr/bin/env bash
set -euo pipefail

# Ensure user-local toolchains (uv) and UTF-8 locale are available under crond's minimal environment.
export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
export LANG="${LANG:-en_US.UTF-8}"
export LC_ALL="${LC_ALL:-en_US.UTF-8}"
export PYTHONIOENCODING="utf-8"
export UV_NO_PROGRESS="1"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
DEFAULT_WORKDIR="${WORKING_DIRECTORY:-${HOME}/Info/sur_en_precios}"

# Resolve effective workdir (respecting --workdir if explicitly passed by caller).
WORKDIR="${DEFAULT_WORKDIR}"
HAS_WORKDIR_ARG=false
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
    case "${args[$i]}" in
        --workdir)
            HAS_WORKDIR_ARG=true
            if (( i + 1 < ${#args[@]} )); then
                WORKDIR="${args[$((i + 1))]}"
            fi
            ;;
        --workdir=*)
            HAS_WORKDIR_ARG=true
            WORKDIR="${args[$i]#--workdir=}"
            ;;
    esac
done

# Expand leading ~ if passed literally.
WORKDIR="${WORKDIR/#\~/${HOME}}"
mkdir -p "${WORKDIR}/logs"

UV_BIN="$(command -v uv || true)"
if [[ -z "${UV_BIN}" ]]; then
    echo "[$(date -Is)] ERROR: 'uv' executable not found in PATH (${PATH})" >&2
    exit 127
fi

# Prevent overlapping executions when triggered by crond or concurrent manual runs.
LOCK_FILE="${WORKDIR}/.run_daily_update.lock"
if command -v flock >/dev/null 2>&1; then
    exec 9>"${LOCK_FILE}"
    if ! flock -n 9; then
        echo "[$(date -Is)] SKIP: Another daily update is already running (lock: ${LOCK_FILE})."
        exit 0
    fi
fi

CMD=("${UV_BIN}" run python -m sur_en_precios.tools.run_daily_update)
if [[ "${HAS_WORKDIR_ARG}" == false ]]; then
    CMD+=(--workdir "${WORKDIR}")
fi
if (( $# > 0 )); then
    CMD+=("$@")
fi

START_TS="$(date +%s)"
echo "================================================================================"
echo "[$(date -Is)] START: Sur en Precios daily update (host=$(hostname -s), workdir=${WORKDIR})"
echo "[$(date -Is)] CMD: ${CMD[*]}"

cd "${SCRIPT_DIR}"
set +e
"${CMD[@]}"
EXIT_CODE=$?
set -e

PUBLISH_PAGES="${PUBLISH_EVOLUTION_PAGES:-1}"
PUBLISH_SCRIPT="$(cd -- "${SCRIPT_DIR}/.." && pwd -P)/scripts/publish_evolution_latest.sh"
EVOLUTION_REPORT="${WORKDIR}/reports/evolution_latest.html"

# Publish only a report this run regenerated, even if another step (e.g. web sync) failed.
REPORT_TS="$(stat -c %Y "${EVOLUTION_REPORT}" 2>/dev/null || echo 0)"

if [[ "${PUBLISH_PAGES}" == "0" || "${PUBLISH_PAGES}" == "false" ]]; then
    :
elif (( REPORT_TS < START_TS )); then
    echo "[$(date -Is)] PUBLISH: Skipped, this run did not generate a new report."
else
    if [[ -x "${PUBLISH_SCRIPT}" && -s "${EVOLUTION_REPORT}" ]]; then
        echo "[$(date -Is)] PUBLISH: Updating GitHub Pages evolution_latest.html from ${EVOLUTION_REPORT}"
        set +e
        "${PUBLISH_SCRIPT}" --source "${EVOLUTION_REPORT}"
        PUBLISH_EXIT=$?
        set -e
        if (( PUBLISH_EXIT != 0 )); then
            echo "[$(date -Is)] ERROR: publish_evolution_latest.sh failed (exit_code=${PUBLISH_EXIT})" >&2
            EXIT_CODE=${PUBLISH_EXIT}
        fi
    else
        echo "[$(date -Is)] WARN: Skipping GitHub Pages publish (script=${PUBLISH_SCRIPT}, report=${EVOLUTION_REPORT})" >&2
    fi
fi

ELAPSED=$(( $(date +%s) - START_TS ))
echo "[$(date -Is)] END: exit_code=${EXIT_CODE} duration=${ELAPSED}s"
exit "${EXIT_CODE}"
