#!/usr/bin/env bash
set -euo pipefail

# Ensure standard tools and uv are available under minimal environments (e.g., cron).
export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
export LANG="${LANG:-en_US.UTF-8}"
export LC_ALL="${LC_ALL:-en_US.UTF-8}"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd -P)"

SOURCE_FILE="${HOME}/Info/sur_en_precios/reports/evolution_latest.html"
TARGET_REL="docs/evolution/evolution_latest.html"
BRANCH="main"
REMOTE="origin"
DO_PUSH=true
REBUILD_INDEX=false
DRY_RUN=false
COMMIT_MSG=""

LIVE_URL="https://danielberns.github.io/sur_en_precios/evolution/evolution_latest.html"

usage() {
    cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Copies the local evolution_latest.html report into the repository's GitHub Pages
folder (${TARGET_REL}), commits the update, and pushes it so that:
  ${LIVE_URL}
is updated automatically.

Options:
  --source PATH       Source HTML report (default: ${SOURCE_FILE})
  --branch NAME       Required git branch (default: ${BRANCH})
  --remote NAME       Git remote to push to (default: ${REMOTE})
  --rebuild-index     Also regenerate docs/index.html via build_pages_index
  --no-push           Copy and commit locally without pushing
  --dry-run           Show planned actions without modifying files or git state
  -m, --message TEXT  Custom git commit message
  -h, --help          Show this help message
EOF
}

while (( $# > 0 )); do
    case "$1" in
        --source)
            [[ $# -ge 2 ]] || { echo "ERROR: --source requires a path" >&2; exit 2; }
            SOURCE_FILE="$2"
            shift 2
            ;;
        --source=*)
            SOURCE_FILE="${1#--source=}"
            shift
            ;;
        --branch)
            [[ $# -ge 2 ]] || { echo "ERROR: --branch requires a branch name" >&2; exit 2; }
            BRANCH="$2"
            shift 2
            ;;
        --branch=*)
            BRANCH="${1#--branch=}"
            shift
            ;;
        --remote)
            [[ $# -ge 2 ]] || { echo "ERROR: --remote requires a remote name" >&2; exit 2; }
            REMOTE="$2"
            shift 2
            ;;
        --remote=*)
            REMOTE="${1#--remote=}"
            shift
            ;;
        --rebuild-index)
            REBUILD_INDEX=true
            shift
            ;;
        --no-push)
            DO_PUSH=false
            shift
            ;;
        --dry-run)
            DRY_RUN=true
            shift
            ;;
        -m|--message)
            [[ $# -ge 2 ]] || { echo "ERROR: $1 requires a commit message" >&2; exit 2; }
            COMMIT_MSG="$2"
            shift 2
            ;;
        --message=*)
            COMMIT_MSG="${1#--message=}"
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "ERROR: Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

# Expand leading tilde if passed literally.
SOURCE_FILE="${SOURCE_FILE/#\~/${HOME}}"
TARGET_FILE="${REPO_ROOT}/${TARGET_REL}"

if [[ ! -f "${SOURCE_FILE}" ]]; then
    echo "ERROR: Source report not found: ${SOURCE_FILE}" >&2
    exit 1
fi
if [[ ! -s "${SOURCE_FILE}" ]]; then
    echo "ERROR: Source report is empty: ${SOURCE_FILE}" >&2
    exit 1
fi

if ! git -C "${REPO_ROOT}" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "ERROR: Not a git repository: ${REPO_ROOT}" >&2
    exit 1
fi

CURRENT_BRANCH="$(git -C "${REPO_ROOT}" rev-parse --abbrev-ref HEAD)"
if [[ "${CURRENT_BRANCH}" != "${BRANCH}" ]]; then
    echo "ERROR: Current branch is '${CURRENT_BRANCH}', expected '${BRANCH}'." >&2
    echo "Switch to '${BRANCH}' or pass --branch ${CURRENT_BRANCH}." >&2
    exit 1
fi

if ! git -C "${REPO_ROOT}" diff --cached --quiet; then
    echo "ERROR: You have pre-existing staged changes in ${REPO_ROOT}." >&2
    echo "Commit or unstage them before running this script so unrelated files are not pushed." >&2
    exit 1
fi

# Extract report end date from embedded JSON payload, falling back to file mtime.
REPORT_DATE="$(
    grep -oE '"date_range"[[:space:]]*:[[:space:]]*\[[^]]+\]' "${SOURCE_FILE}" \
        | head -n 1 \
        | grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}' \
        | tail -n 1 \
        || true
)"
if [[ -z "${REPORT_DATE}" ]]; then
    REPORT_DATE="$(date -r "${SOURCE_FILE}" +%Y-%m-%d)"
fi

if [[ -z "${COMMIT_MSG}" ]]; then
    COMMIT_MSG="chore(pages): update evolution_latest.html (${REPORT_DATE})"
fi

ALREADY_IDENTICAL=false
if [[ -f "${TARGET_FILE}" ]] && cmp -s "${SOURCE_FILE}" "${TARGET_FILE}"; then
    ALREADY_IDENTICAL=true
fi

if [[ "${ALREADY_IDENTICAL}" == true && "${REBUILD_INDEX}" == false ]]; then
    echo "Already up to date: ${TARGET_REL} matches ${SOURCE_FILE} (${REPORT_DATE})."
    exit 0
fi

if [[ "${DRY_RUN}" == true ]]; then
    echo "[dry-run] Repo root : ${REPO_ROOT} (branch: ${CURRENT_BRANCH})"
    echo "[dry-run] Source    : ${SOURCE_FILE}"
    echo "[dry-run] Target    : ${TARGET_FILE}"
    echo "[dry-run] Report dt : ${REPORT_DATE}"
    echo "[dry-run] Rebuild   : ${REBUILD_INDEX}"
    echo "[dry-run] Commit    : ${COMMIT_MSG}"
    if [[ "${DO_PUSH}" == true ]]; then
        echo "[dry-run] Push      : git push ${REMOTE} ${BRANCH}"
    else
        echo "[dry-run] Push      : skipped (--no-push)"
    fi
    exit 0
fi

mkdir -p "$(dirname -- "${TARGET_FILE}")"
cp -- "${SOURCE_FILE}" "${TARGET_FILE}"

FILES_TO_STAGE=("${TARGET_REL}")

if [[ "${REBUILD_INDEX}" == true ]]; then
    UV_BIN="$(command -v uv || true)"
    if [[ -z "${UV_BIN}" ]]; then
        echo "ERROR: --rebuild-index requires 'uv' in PATH." >&2
        exit 127
    fi
    (
        cd -- "${REPO_ROOT}/sur_en_precios"
        "${UV_BIN}" run python -m sur_en_precios.tools.build_pages_index \
            --repo-root "${REPO_ROOT}" \
            --no-root-redirect
    )
    FILES_TO_STAGE+=("docs/index.html")
fi

git -C "${REPO_ROOT}" add -- "${FILES_TO_STAGE[@]}"

if git -C "${REPO_ROOT}" diff --cached --quiet; then
    echo "No git changes detected after copying ${SOURCE_FILE}."
    exit 0
fi

git -C "${REPO_ROOT}" commit -m "${COMMIT_MSG}"

if [[ "${DO_PUSH}" == true ]]; then
    git -C "${REPO_ROOT}" push "${REMOTE}" "${BRANCH}"
    echo "Published! GitHub Pages will update shortly at:"
    echo "  ${LIVE_URL}"
else
    echo "Committed locally on '${BRANCH}' (push skipped via --no-push)."
fi
