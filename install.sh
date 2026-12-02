#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: install.sh [OPTIONS]

Install Antigravity 2.0 or Antigravity IDE into ~/.local.

Options:
  --mode <app|ide|agent>  App to install (prompted if omitted)
  --user                  Compatibility no-op (always installs to ~/.local)
  --url <url>             Override upstream tarball URL
  --dry-run               Preview actions without making changes
  -y, --yes               Accept prompts automatically
  --force                 Reinstall even if already up to date
  --defer-if-running      Skip if the app is currently running
  --no-timer              Skip enabling the systemd user update timer
  -h, --help              Show this help message and exit

Environment:
  ANTIGRAVITY_RELEASE_REPO      GitHub repo for releases (default: snaplyze/antigravity-fedora)
  ANTIGRAVITY_RELEASE_BASE_URL  Override release download base URL
EOF
}

DRY_RUN=0
skip_next=0
for arg in "$@"; do
    if [[ "$skip_next" -eq 1 ]]; then
        skip_next=0
        continue
    fi
    case "$arg" in
        -h|--help)
            usage
            exit 0
            ;;
        --dry-run)
            DRY_RUN=1
            ;;
        --mode|--url)
            skip_next=1
            ;;
        --)
            break
            ;;
    esac
done

if ! command -v python3 >/dev/null 2>&1; then
    echo "Error: python3 is required to run antigravity-update." >&2
    exit 1
fi

REPO="${ANTIGRAVITY_RELEASE_REPO:-snaplyze/antigravity-fedora}"
repo_re='^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$'
if [[ ! "$REPO" =~ $repo_re ]]; then
    echo "Error: Invalid ANTIGRAVITY_RELEASE_REPO '${REPO}'. Expected 'owner/repo'." >&2
    exit 1
fi
owner="${REPO%%/*}"
repo_name="${REPO#*/}"
if [[ "$owner" == "." || "$owner" == ".." || "$repo_name" == "." || "$repo_name" == ".." ]]; then
    echo "Error: Invalid ANTIGRAVITY_RELEASE_REPO '${REPO}'. Path traversal segments are not allowed." >&2
    exit 1
fi

BASE_URL=""
if [[ -n "${ANTIGRAVITY_RELEASE_BASE_URL:-}" ]]; then
    BASE_URL="${ANTIGRAVITY_RELEASE_BASE_URL}"
    while [[ "$BASE_URL" == */ ]]; do
        BASE_URL="${BASE_URL%/}"
    done
    base_url_re='^https://(\[[0-9A-Fa-f:]+\]|[^[:space:][:cntrl:]/?#@:]+)(:[0-9]+)?(/[^[:space:][:cntrl:]?#]*)?$'
    if [[ ! "$BASE_URL" =~ $base_url_re ]]; then
        echo "Error: ANTIGRAVITY_RELEASE_BASE_URL must be a valid https:// URL without spaces, query, or fragment." >&2
        exit 1
    fi
fi

TMP_DIR=""
STAGE_CLI=""
cleanup() {
    if [[ -n "$STAGE_CLI" ]]; then
        rm -f -- "$STAGE_CLI"
    fi
    if [[ -n "$TMP_DIR" && -d "$TMP_DIR" ]]; then
        rm -rf -- "$TMP_DIR"
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

is_trusted_local_cli() {
    local cli_path="$1"
    local dir_path="$2"
    local target=""
    local perm=""
    local other_perm=""
    [[ -n "$dir_path" && -d "$dir_path" && ! -L "$dir_path" && -O "$dir_path" ]] || return 1
    [[ -f "$cli_path" && ! -L "$cli_path" && -O "$cli_path" ]] || return 1
    command -v stat >/dev/null 2>&1 || return 1
    for target in "$dir_path" "$cli_path"; do
        perm="$(stat -c '%a' -- "$target" 2>/dev/null)" || return 1
        [[ "$perm" =~ ^[0-7]+$ ]] || return 1
        other_perm="${perm: -1}"
        [[ "$other_perm" != [2367] ]] || return 1
    done
    return 0
}

SCRIPT_DIR=""
if [[ -n "${BASH_SOURCE[0]:-}" ]]; then
    SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" 2>/dev/null && pwd || true)"
fi

SOURCE_CLI=""
if [[ -z "$BASE_URL" && -n "$SCRIPT_DIR" ]] && is_trusted_local_cli "$SCRIPT_DIR/antigravity-update" "$SCRIPT_DIR"; then
    SOURCE_CLI="$SCRIPT_DIR/antigravity-update"
else
    for tool in curl sha256sum; do
        if ! command -v "$tool" >/dev/null 2>&1; then
            echo "Error: Required tool '${tool}' is missing." >&2
            exit 1
        fi
    done

    curl_opts=(
        -fsSL
        --globoff
        --proto '=https'
        --proto-redir '=https'
        --tlsv1.2
        --connect-timeout 15
        --max-time 120
        --max-filesize 10485760
    )

    if [[ -z "$BASE_URL" ]]; then
        latest_url="https://github.com/${REPO}/releases/latest"
        effective_url="$(curl "${curl_opts[@]}" -o /dev/null -w '%{url_effective}' -- "$latest_url")"
        effective_url="${effective_url%%#*}"
        effective_url="${effective_url%%\?*}"
        while [[ "$effective_url" == */ ]]; do
            effective_url="${effective_url%/}"
        done
        tag_re='^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/releases/tag/([^[:space:][:cntrl:]/]+)$'
        if [[ ! "$effective_url" =~ $tag_re ]]; then
            echo "Error: Could not resolve latest release tag from ${latest_url} (got '${effective_url}')." >&2
            exit 1
        fi
        resolved_owner="${BASH_REMATCH[1]}"
        resolved_repo="${BASH_REMATCH[2]}"
        tag="${BASH_REMATCH[3]}"
        if [[ "${resolved_owner,,}/${resolved_repo,,}" != "${REPO,,}" ]]; then
            echo "Error: Release redirect target '${resolved_owner}/${resolved_repo}' does not match '${REPO}'." >&2
            exit 1
        fi
        if [[ "$tag" == "." || "$tag" == ".." ]]; then
            echo "Error: Resolved release tag '${tag}' is invalid." >&2
            exit 1
        fi
        BASE_URL="https://github.com/${resolved_owner}/${resolved_repo}/releases/download/${tag}"
    fi

    TMP_DIR="$(mktemp -d)"
    curl "${curl_opts[@]}" --fail-early \
        -o "$TMP_DIR/antigravity-update" \
        -o "$TMP_DIR/SHA256SUMS" \
        -- "${BASE_URL}/antigravity-update" "${BASE_URL}/SHA256SUMS"

    checksum_line="$(grep -E '^[0-9a-fA-F]{64}[[:space:]]+\*?antigravity-update$' -- "$TMP_DIR/SHA256SUMS" | head -n 1 || true)"
    if [[ -z "$checksum_line" ]]; then
        echo "Error: SHA256SUMS does not contain a valid entry for antigravity-update." >&2
        exit 1
    fi

    if ! printf '%s\n' "$checksum_line" | (cd -- "$TMP_DIR" && sha256sum -c --strict --status -); then
        echo "Error: SHA-256 verification failed for downloaded antigravity-update." >&2
        exit 1
    fi

    chmod 0755 -- "$TMP_DIR/antigravity-update"
    SOURCE_CLI="$TMP_DIR/antigravity-update"
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
    if [[ -x "$SOURCE_CLI" ]]; then
        "$SOURCE_CLI" install "$@"
    else
        python3 "$SOURCE_CLI" install "$@"
    fi
else
    TARGET_DIR="$HOME/.local/bin"
    TARGET_CLI="$TARGET_DIR/antigravity-update"
    mkdir -p -- "$TARGET_DIR"

    if [[ ! "$SOURCE_CLI" -ef "$TARGET_CLI" ]]; then
        STAGE_CLI="$(mktemp -- "$TARGET_DIR/.antigravity-update.tmp.XXXXXX")"
        cp -- "$SOURCE_CLI" "$STAGE_CLI"
        chmod 0755 -- "$STAGE_CLI"
        mv -fT -- "$STAGE_CLI" "$TARGET_CLI"
        STAGE_CLI=""
    fi

    "$TARGET_CLI" install "$@"
fi
