#!/usr/bin/env bash
# deploy/smoke_test.sh <base_url>
#
# Post-deploy (or post-local-run) smoke test. Curls the core endpoints of a
# running dockmind instance and prints a pass/fail line for each. Exits
# non-zero if any "hard failure" occurred (connection failure, 5xx, or an
# unexpected status code).
#
# Special case: POST /api/ask is a clean 501 stub until Phase 4's Q&A module
# (agent/qa.py) lands behind it (see api/routes.py). A 501 there means
# "reachable, not yet implemented" and is treated as a PASS, not a failure.
# A connection failure or a 500 for that same endpoint IS a hard failure.
#
# Usage:
#   deploy/smoke_test.sh http://localhost:8000
#   deploy/smoke_test.sh https://<your-service>.onrender.com
#
# No secrets, no destructive operations -- GET/POST against read-mostly
# endpoints only (POST /api/ask with a harmless question).

set -u

BASE_URL="${1:-}"
if [ -z "$BASE_URL" ]; then
  echo "usage: $0 <base_url>" >&2
  exit 2
fi
# Strip a trailing slash so "$BASE_URL/health" never becomes "...//health".
BASE_URL="${BASE_URL%/}"

FAIL=0

# curl_status URL [curl extra args...]
# Prints "<http_code>" on stdout. On a connection failure (curl exit != 0),
# prints "000" instead so callers can distinguish "no response" from a real
# HTTP status.
curl_status() {
  local url="$1"
  shift
  local code
  code=$(curl -s -o /tmp/dockmind_smoke_body.$$ -w "%{http_code}" --max-time 10 "$url" "$@" 2>/dev/null)
  if [ -z "$code" ]; then
    code="000"
  fi
  echo "$code"
}

# check NAME URL [EXPECTED_CODE...] -- EXPECTED_CODE defaults to "200".
# Any code not in the expected list is a hard failure (prints FAIL, sets
# FAIL=1), except 000 (connection failure) which is always a hard failure.
check() {
  local name="$1" url="$2"
  shift 2
  local expected=("$@")
  if [ ${#expected[@]} -eq 0 ]; then
    expected=(200)
  fi
  local code
  code=$(curl_status "$url")
  local ok=0
  for e in "${expected[@]}"; do
    if [ "$code" = "$e" ]; then
      ok=1
      break
    fi
  done
  if [ "$ok" = "1" ]; then
    echo "PASS  $name -> $code"
  else
    echo "FAIL  $name -> $code (expected one of: ${expected[*]})"
    FAIL=1
  fi
}

echo "dockmind smoke test against: $BASE_URL"
echo "----------------------------------------"

check "GET  /health"       "$BASE_URL/health"
check "GET  /"             "$BASE_URL/"
check "GET  /api/alerts"   "$BASE_URL/api/alerts"
check "GET  /api/summary"  "$BASE_URL/api/summary"

# POST /api/ask: 200 (if P4-4 has landed) or 501 (clean "not implemented yet"
# stub) both count as reachable/pass. 000/500/other = hard failure.
ask_code=$(curl -s -o /tmp/dockmind_smoke_body.$$ -w "%{http_code}" --max-time 10 \
  -X POST "$BASE_URL/api/ask" \
  -H "Content-Type: application/json" \
  -d '{"question": "how many alerts today?"}' 2>/dev/null)
if [ -z "$ask_code" ]; then
  ask_code="000"
fi
if [ "$ask_code" = "200" ] || [ "$ask_code" = "501" ]; then
  echo "PASS  POST /api/ask -> $ask_code (200=implemented, 501=not built yet, both OK)"
else
  echo "FAIL  POST /api/ask -> $ask_code (expected 200 or 501)"
  FAIL=1
fi

rm -f /tmp/dockmind_smoke_body.$$

echo "----------------------------------------"
if [ "$FAIL" = "0" ]; then
  echo "SMOKE TEST: PASS"
  exit 0
else
  echo "SMOKE TEST: FAIL"
  exit 1
fi
