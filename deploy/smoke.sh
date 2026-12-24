#!/usr/bin/env bash
# Check a running copy from the outside: pages, accounts, an upload and a query.
#   deploy/smoke.sh [address]
# It creates one test account with one dataset, and deletes both again.
set -euo pipefail
url=${1:-http://localhost}
api="$url/api/v1"
get() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }

has() { [[ "$1" == *"$2"* ]] || { echo "Expected \"$2\" in: ${1:0:300}"; exit 1; }; }

has "$(curl -fsS "$url/login")" OpenAnalyst
has "$(curl -fsS "$api/health")" ok
[ "$(curl -s -o /dev/null -w '%{http_code}' "$api/datasets")" = 401 ]

password=$(openssl rand -hex 12)
account="{\"email\":\"smoke-$(openssl rand -hex 6)@example.com\",\"password\":\"$password\"}"
token=$(curl -fsS "$api/auth/register" -H 'Content-Type: application/json' -d "$account" | get access_token)
auth="Authorization: Bearer $token"
file=$(mktemp)
trap 'rm -f "$file"' EXIT
printf 'city,amount\nParis,10\nRome,30\n' > "$file"
id=$(curl -fsS "$api/datasets" -H "$auth" -F "file=@$file;filename=smoke.csv;type=text/csv" | get id)
has "$(curl -fsS "$api/datasets/$id/query" -H "$auth" -H 'Content-Type: application/json' \
  -d '{"sql":"SELECT SUM(amount) AS total FROM dataset"}')" '"rows":[[40'

# A public server must not connect to addresses that visitors choose.
providers=$(curl -fsS "$api/providers" -H "$auth")
if [[ "$providers" == *ollama* ]]; then echo "Custom model addresses are on"; exit 1; fi
# The dataset goes with the account.
curl -fsS "$api/auth/delete-account" -H "$auth" -H 'Content-Type: application/json' -d "{\"password\":\"$password\"}"
[ "$(curl -s -o /dev/null -w '%{http_code}' "$api/datasets/$id/preview" -H "$auth")" = 401 ]
echo "All checks passed for $url"
