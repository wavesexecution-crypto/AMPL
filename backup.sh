#!/bin/bash
# Nightly encrypted backup. Needs: age on the host and AGE_RECIPIENT (public key, age1...).
# BACKUP_DIR (default /var/backups/ampl-lms), KEEP_DAYS (35).
# BACKUP_DSN: set only when PostgreSQL is not the compose "db" service (uses pg_dump on this host).
set -euo pipefail
umask 077
cd "$(dirname "$0")"
: "${AGE_RECIPIENT:?set AGE_RECIPIENT to the age public key}"
dir=${BACKUP_DIR:-/var/backups/ampl-lms}
mkdir -p "$dir"
out="$dir/lms-$(date -u +%Y%m%dT%H%M%SZ).dump.age"
trap 'rm -f "$out.part"' EXIT
dump() {
  if [ -n "${BACKUP_DSN:-}" ]; then pg_dump -Fc "$BACKUP_DSN"
  else docker compose exec -T db pg_dump -U postgres -Fc lms; fi
}
dump | age -r "$AGE_RECIPIENT" -o "$out.part"
mv "$out.part" "$out"
( cd "$dir" && sha256sum "$(basename "$out")" > "$(basename "$out").sha256" )
find "$dir" -maxdepth 1 -name 'lms-*.dump.age*' -mtime +"${KEEP_DAYS:-35}" -delete
echo "Backup written: $out"
