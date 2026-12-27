#!/bin/sh
set -eu

# Migrations and the first import run once, before the workers start.
python -c "import app"

# The common log format, but without the query string and the referrer: what somebody searches for stays out of the log.
exec gunicorn --bind 0.0.0.0:8080 --workers 2 --threads 4 --worker-tmp /dev/shm \
  --access-logfile - --access-logformat '%(h)s %(l)s %(u)s %(t)s "%(m)s %(U)s %(H)s" %(s)s %(b)s "-" "%(a)s"' app:app
