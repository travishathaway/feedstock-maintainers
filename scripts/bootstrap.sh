#!/usr/bin/env bash
# Bootstrap every data file from scratch: a thin wrapper around `fsm run`, which runs the same
# steps as .github/workflows/update.yml, serially and in order, into data/ (see fsm.toml).
# Unlike a scheduled update it collects the two top-tier routines in full. See
# docs/bootstrapping.md; `pixi run fsm run --help` for every option.
set -euo pipefail

PLATFORMS=""
RUN_ARGS=()
WITH_SITE=0

usage() {
  cat <<USAGE
Usage: scripts/bootstrap.sh [options] [-- fsm run options]

Options:
  --platforms "A B"   conda-forge platforms for the repodata steps (default: fsm.toml's)
  --with-backfill     also run the one-off, slow history backfill
  --site              also write the site data and build the web app
  --force             pass --force to every step that takes it
  -h, --help          show this help

Anything after -- goes to \`fsm run\` as is (e.g. -- --dry-run).

Requires GITHUB_TOKEN. Set TEAM_READ_TOKEN to a token that can read the conda-forge
org's teams if you want team handles expanded into head counts.
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
    --platforms) PLATFORMS="$2"; shift 2 ;;
    --with-backfill) RUN_ARGS+=(--with-backfill); shift ;;
    --site) RUN_ARGS+=(--site); WITH_SITE=1; shift ;;
    --force) RUN_ARGS+=(--force); shift ;;
    --) shift; RUN_ARGS+=("$@"); break ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [ -z "${GITHUB_TOKEN:-}" ]; then
  echo "error: GITHUB_TOKEN is not set (see README, 'GitHub token')." >&2
  exit 1
fi

cd "$(dirname "$0")/.."

for p in $PLATFORMS; do RUN_ARGS+=(-p "$p"); done

pixi install
pixi run fsm run --since none \
  --full feedstock-activity --full feedstock-health-signals \
  "${RUN_ARGS[@]}"

if [ "$WITH_SITE" -eq 1 ]; then
  pixi run build-web
fi
