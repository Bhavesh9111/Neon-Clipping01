#!/usr/bin/env bash
# Start Neon Clipping. Creates a virtual environment on first run.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  python3 -m venv .venv
  ./.venv/bin/pip install --upgrade pip
  ./.venv/bin/pip install -r requirements.txt
fi

if [ ! -f .env ]; then
  echo "No .env file found. Copying .env.example -> .env (edit it before production use)."
  cp .env.example .env
fi

exec ./.venv/bin/python -m neon.main
