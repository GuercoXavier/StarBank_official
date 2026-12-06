#!/usr/bin/env bash
set -euo pipefail
BASE="${BASE_URL:-https://localhost:8443}"
LOGIN=$(curl -sk -X POST "$BASE/auth/login" -H 'Content-Type: application/json' -d '{"email":"alice@starbank.eu","password":"alice123"}')
TOKEN=$(python -c 'import json,sys; print(json.load(sys.stdin)["access_token"])' <<< "$LOGIN")
curl -sk "$BASE/me" -H "Authorization: Bearer $TOKEN"
printf '\n'
curl -sk "$BASE/audit/verify" -H "Authorization: Bearer $TOKEN"
printf '\n'
curl -sk "$BASE/integration/legacy/quote?amount=100" -H "Authorization: Bearer $TOKEN"
printf '\n'
