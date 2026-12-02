#!/usr/bin/env bash
set -euo pipefail

profile_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
catalog_root=${JOBSCREENER_CATALOG_DIR:-"$HOME/cs239/CS239_JobScreener_YanziLi"}
screening_root=${1:-"$profile_root"}
python=${JOBSCREENER_PYTHON:-"$HOME/.local/share/jobscreener/venv/bin/python"}
if [[ ! -f "$screening_root/src/web_demo.py" ]]; then
    printf 'Could not find the screening application in %s\n' "$screening_root" >&2
    exit 2
fi
if [[ ! -f "$catalog_root/.env.postgres" ]]; then
    printf 'Configure PostgreSQL in %s before running the profile demo.\n' "$catalog_root" >&2
    exit 2
fi

docker compose --project-directory "$catalog_root" --env-file "$catalog_root/.env.postgres" up -d --wait
set -a
source "$catalog_root/.env.postgres"
set +a
unset JOBSCREENER_DB_ADMIN_PASSWORD
source "$HOME/.config/jobscreener/groq.env"
if [[ -z "${SILICONFLOW_API_KEY:-}" ]]; then
    read -rsp 'Groq API key: ' SILICONFLOW_API_KEY
    printf '\n'
fi
if [[ -z "$SILICONFLOW_API_KEY" ]]; then
    printf 'A Groq API key is required.\n' >&2
    exit 2
fi
export SILICONFLOW_API_KEY
export PATH="$HOME/cs239/CS239-Phase2/.venv/bin:$PATH"
export PYTHONPATH="$screening_root:$profile_root${PYTHONPATH:+:$PYTHONPATH}"

cd -- "$screening_root"
exec "$python" -m profile_match
