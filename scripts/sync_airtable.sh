#!/usr/bin/env sh
set -eu
# Sync tools and areas from Airtable into the reservation system.
# Usage: scripts/sync_airtable.sh [--apply] [--filter CODE1,CODE2] [--exclude-areas AREA1,AREA2]
exec python -m backend.adapters.airtable "$@"
