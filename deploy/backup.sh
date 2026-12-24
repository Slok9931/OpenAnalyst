#!/usr/bin/env bash
# Save the database and the uploaded files to backups/, and keep the newest seven of each.
# These copies are on the same disk: copy them elsewhere as well.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p backups
stamp=$(date -u +%Y%m%d-%H%M%S)

# Written to a temporary name first, so a failed backup never looks like a good one.
docker compose exec -T db pg_dump -U openanalyst --clean --if-exists openanalyst | gzip > backups/partial
mv backups/partial "backups/database-$stamp.sql.gz"
docker compose exec -T backend tar -C /data -cf - uploads | gzip > backups/partial
mv backups/partial "backups/uploads-$stamp.tar.gz"

for kind in database uploads; do
  files=(backups/"$kind"-*) # In order of time, because the names hold it.
  for ((i = 0; i < ${#files[@]} - 7; i++)); do rm -- "${files[i]}"; done
done
echo "Saved backups/*-$stamp"
