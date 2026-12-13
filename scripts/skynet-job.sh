#!/usr/bin/env bash
# Run long Ragmur jobs inside WSL on Skynet, in tmux, so a laptop restart does not stop them.
#
# Usage (from the laptop):
#   scripts/skynet-job.sh sync                 # copy HEAD (git archive) and run uv sync in WSL
#   scripts/skynet-job.sh data <path>...       # copy paths under ~/.local/share/ragmur or the repo
#   scripts/skynet-job.sh start <name> -- <command...>
#   scripts/skynet-job.sh status               # tmux sessions and the last log lines
#   scripts/skynet-job.sh log <name> [lines]
#   scripts/skynet-job.sh fetch <repo-path>... # copy results from WSL back into the repo
#
# The Windows shell on Skynet does not quote, so every remote script goes through stdin.
set -euo pipefail

HOST="${SKYNET_HOST:-skynet-ts}"
DISTRO="${SKYNET_DISTRO:-Ubuntu}"
REMOTE_REPO="/home/timur/Projects/ragmur"
REMOTE_DATA="/home/timur/.local/share/ragmur"
LOCAL_DATA="$HOME/.local/share/ragmur"
REPO_ROOT="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"

wsl_script() {
    ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "wsl -d $DISTRO -- bash -s"
}

wsl_exec() {
    ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "wsl -d $DISTRO -- $*"
}

valid_name() {
    [[ "$1" =~ ^[a-z0-9][a-z0-9-]{0,40}$ ]] || { echo "invalid job name: $1" >&2; exit 2; }
}

cmd="${1:-}"
shift || true
case "$cmd" in
sync)
    if [[ -n "$(git -C "$REPO_ROOT" status --porcelain)" ]]; then
        echo "the work tree has uncommitted changes: commit them first" >&2
        exit 2
    fi
    head="$(git -C "$REPO_ROOT" rev-parse HEAD)"
    wsl_exec mkdir -p "$REMOTE_REPO"
    git -C "$REPO_ROOT" archive --format=tar HEAD | wsl_exec tar -x -C "$REMOTE_REPO"
    printf 'cd %s && echo %s > .synced-commit && ~/.local/bin/uv sync --quiet && echo synced %s\n' \
        "$REMOTE_REPO" "$head" "$head" | wsl_script
    ;;
data)
    [[ $# -ge 1 ]] || { echo "usage: data <path>..." >&2; exit 2; }
    for path in "$@"; do
        if [[ "$path" == "$LOCAL_DATA"/* ]]; then
            rel="${path#"$LOCAL_DATA"/}"
            wsl_exec mkdir -p "$REMOTE_DATA"
            tar -c -C "$LOCAL_DATA" "$rel" | wsl_exec tar -x -C "$REMOTE_DATA"
        else
            rel="$(realpath --relative-to="$REPO_ROOT" "$path")"
            [[ "$rel" != ..* ]] || { echo "path outside repo and data dir: $path" >&2; exit 2; }
            tar -c -C "$REPO_ROOT" "$rel" | wsl_exec tar -x -C "$REMOTE_REPO"
        fi
        echo "copied $path"
    done
    ;;
start)
    name="${1:-}"
    valid_name "$name"
    shift
    [[ "${1:-}" == "--" ]] || { echo "usage: start <name> -- <command...>" >&2; exit 2; }
    shift
    [[ $# -ge 1 ]] || { echo "missing command" >&2; exit 2; }
    command="$(printf '%q ' "$@")"
    wsl_script <<EOF
set -euo pipefail
mkdir -p ~/jobs
if tmux has-session -t '$name' 2>/dev/null; then echo "job $name already running" >&2; exit 2; fi
cat > ~/jobs/$name.sh <<'JOB'
cd $REMOTE_REPO
export PATH="\$HOME/.local/bin:\$PATH"
echo "start \$(date -Is) commit \$(cat .synced-commit 2>/dev/null)"
$command
echo "EXIT=\$? \$(date -Is)"
JOB
tmux new-session -d -s '$name' "bash ~/jobs/$name.sh 2>&1 | tee ~/jobs/$name.log"
echo "started $name"
EOF
    ;;
status)
    wsl_script <<'EOF'
tmux ls 2>/dev/null || echo "no tmux sessions"
for log in ~/jobs/*.log; do
    [[ -e "$log" ]] || continue
    echo "== $(basename "$log" .log): $(tail -n 1 "$log")"
done
EOF
    ;;
log)
    name="${1:-}"
    valid_name "$name"
    lines="${2:-40}"
    [[ "$lines" =~ ^[0-9]+$ ]] || { echo "invalid line count" >&2; exit 2; }
    wsl_exec tail -n "$lines" "/home/timur/jobs/$name.log"
    ;;
fetch)
    [[ $# -ge 1 ]] || { echo "usage: fetch <repo-path>..." >&2; exit 2; }
    for rel in "$@"; do
        [[ "$rel" != /* && "$rel" != *..* ]] || { echo "use a relative repo path: $rel" >&2; exit 2; }
        wsl_exec tar -c -C "$REMOTE_REPO" "$rel" | tar -x -C "$REPO_ROOT"
        echo "fetched $rel"
    done
    ;;
*)
    sed -n '2,12p' "$0"
    exit 2
    ;;
esac
