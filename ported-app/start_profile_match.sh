#!/usr/bin/env bash
set -euo pipefail

profile_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
catalog_root=${JOBSCREENER_CATALOG_DIR:-"$profile_root"}
db_env=${JOBSCREENER_ENV_FILE:-"$catalog_root/.env.postgres"}
if [[ ! -f "$db_env" && -z "${JOBSCREENER_ENV_FILE:-}" ]]; then
    db_env="$HOME/cs239/CS239_JobScreener_YanziLi/.env.postgres"
fi
screening_root=${1:-"$profile_root"}
python=${JOBSCREENER_PYTHON:-"$HOME/.local/share/jobscreener/venv/bin/python"}
if [[ ! -f "$screening_root/src/web_demo.py" ]]; then
    printf 'Could not find the screening application in %s\n' "$screening_root" >&2
    exit 2
fi
if [[ ! -f "$db_env" ]]; then
    printf 'Set JOBSCREENER_ENV_FILE to your private PostgreSQL configuration.\n' >&2
    exit 2
fi

docker compose --project-directory "$catalog_root" --env-file "$db_env" up -d --wait
set -a
source "$db_env"
set +a
unset JOBSCREENER_DB_ADMIN_PASSWORD
if [[ -r "$HOME/.config/jobscreener/groq.env" ]]; then
    source "$HOME/.config/jobscreener/groq.env"
fi
if [[ -z "${SILICONFLOW_API_KEY:-}" && -t 0 ]]; then
    read -rsp 'Groq API key (Enter for manual browsing): ' SILICONFLOW_API_KEY || true
    printf '\n'
fi
if [[ -z "${SILICONFLOW_API_KEY:-}" ]]; then
    printf 'Manual browsing is available. Add a Groq API key for free-text extraction and specialist assessments.\n' >&2
fi
export SILICONFLOW_API_KEY
export PATH="$HOME/cs239/CS239-Phase2/.venv/bin:$PATH"
export PYTHONPATH="$screening_root:$profile_root${PYTHONPATH:+:$PYTHONPATH}"

cd -- "$screening_root"
exec "$python" -m profile_match
