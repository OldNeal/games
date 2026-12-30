#!/bin/sh
set -e

if [ -d /app/logs ]; then
    chown -R botuser:botuser /app/logs
fi

exec gosu botuser "$@"
