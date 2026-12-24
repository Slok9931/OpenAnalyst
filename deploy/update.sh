#!/usr/bin/env bash
# Move this server to a released version. If that version does not work, go back to the one before.
#   deploy/update.sh v1.2.0
# The database is saved first. Going back changes the code only: an older version runs on a newer
# database as long as that release says so, otherwise restore the backup.
set -euo pipefail
cd "$(dirname "$0")/.."
tag=${1:?Give a version, such as v1.2.0}
[[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-[a-z0-9.]+)?$ ]] || { echo "Not a version: $tag"; exit 1; }
[ -e .env ] || { echo "Run deploy/init-env.sh first"; exit 1; }

keep() { # Remember a setting in .env.
  if grep -q "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi
}
start() { docker compose pull -q backend frontend && docker compose up -d --no-build --wait --wait-timeout 300; }

commit=$(git rev-parse HEAD)
version=$(sed -n 's/^VERSION=//p' .env)
if [ -n "$(docker compose ps -q db)" ]; then ./deploy/backup.sh; fi

git fetch -q --depth 1 origin "refs/tags/$tag:refs/tags/$tag" --force
git checkout -q "$tag"
keep IMAGES "${IMAGES:-ghcr.io/slok9931/openanalyst}"
keep VERSION "${tag#v}"
if start; then
  docker image prune -f > /dev/null
  echo "Running $tag"
  exit 0
fi

docker compose logs --tail 50 backend || true
echo "$tag did not start. Going back."
git checkout -q "$commit"
if [ -n "$version" ]; then
  keep VERSION "$version"
  start
else
  sed -i '/^VERSION=/d; /^IMAGES=/d' .env
  docker compose up -d --build --wait --wait-timeout 300
fi
exit 1
