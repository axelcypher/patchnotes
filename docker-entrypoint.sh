#!/bin/sh
set -eu

# Migrations and the first import run once, before the workers start.
python -c "import app"

exec gunicorn --bind 0.0.0.0:8080 --workers 2 --threads 4 --worker-tmp /dev/shm --access-logfile - app:app
