#!/bin/bash
# Restores a backup into a throwaway database and checks it. Never touches the live database.
# Usage: AGE_IDENTITY=/path/to/private.key ./restore-test.sh backup.dump.age
# TEST_DSN: optional empty scratch database to use instead of a throwaway container.
set -euo pipefail
f=${1:?give a backup file}
: "${AGE_IDENTITY:?set AGE_IDENTITY to the age private key file}"
if [ -f "$f.sha256" ]; then ( cd "$(dirname "$f")" && sha256sum -c "$(basename "$f").sha256" ); fi
if [ -n "${TEST_DSN:-}" ]; then
  sql() { psql -X -v ON_ERROR_STOP=1 -At "$TEST_DSN" "$@"; }
  load() { pg_restore --no-owner --no-acl --exit-on-error -d "$TEST_DSN"; }
  [ "$(sql -c "SELECT count(*) FROM pg_tables WHERE schemaname='public'")" = 0 ] || { echo "TEST_DSN is not empty" >&2; exit 1; }
else
  c=lms-restore-test-$$
  trap 'docker rm -f "$c" >/dev/null 2>&1 || true' EXIT
  docker run -d --name "$c" --network none --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16 >/dev/null
  # TCP answers only after the image's first-time setup has finished
  for _ in $(seq 60); do docker exec "$c" pg_isready -q -h 127.0.0.1 -U postgres && break; sleep 1; done
  sql() { docker exec "$c" psql -X -v ON_ERROR_STOP=1 -At -U postgres "$@"; }
  load() { docker exec -i "$c" pg_restore --no-owner --no-acl --exit-on-error -U postgres -d postgres; }
fi
age -d -i "$AGE_IDENTITY" "$f" | load
[ "$(sql -c "SELECT count(*) FROM pg_trigger WHERE tgname='no_change'")" = 4 ] || { echo "FAILED: append-only triggers missing" >&2; exit 1; }
[ "$(sql -c "SELECT count(*) > 0 AND count(*) = max(id) FROM audit")" = t ] || { echo "FAILED: audit trail is empty or has gaps" >&2; exit 1; }
sql -c "SELECT 'users ' || (SELECT count(*) FROM users) || ', loans ' || (SELECT count(*) FROM loan) || ', entries ' || (SELECT count(*) FROM event) || ', last audit ' || (SELECT max(at) FROM audit)"
echo "Restore test passed. Compare the counts and last audit time with the live system."
