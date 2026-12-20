#!/usr/bin/env bash
# Live deployment smoke check for Query Optimizer (strictly key-free by default).
# Usage:
#   ./scripts/smoke_deploy.sh
#   DEPLOY_URL=https://spectrim1010.vercel.app ./scripts/smoke_deploy.sh
#   TEST_KEY=... ./scripts/smoke_deploy.sh   # optional opt-in BYOK verify check
set -uo pipefail

DEPLOY_URL="${1:-${DEPLOY_URL:-https://spectrim1010.vercel.app}}"
DEPLOY_URL="${DEPLOY_URL%/}"
TEST_KEY="${TEST_KEY:-}"
LOG_FILE="docs/artifacts/vercel_smoke.log"

mkdir -p "$(dirname "$LOG_FILE")"

scrub_keys() {
  sed -E \
    -e 's/(AIza[0-9A-Za-z_-]{10,}|sk-ant-[0-9A-Za-z_-]+|sk-[0-9A-Za-z_-]{10,}|gsk_[0-9A-Za-z_-]+)/[REDACTED]/g' \
    -e 's/(Bearer[[:space:]]+)[^[:space:]"'"'"']+/\1[REDACTED]/g'
}

PASS_COUNT=0
FAIL_COUNT=0
ROWS=()

record() {
  local status="$1"
  local name="$2"
  local detail="$3"
  if [[ "$status" == "PASS" ]]; then
    PASS_COUNT=$((PASS_COUNT + 1))
  else
    FAIL_COUNT=$((FAIL_COUNT + 1))
  fi
  ROWS+=("$(printf "%-6s | %-36s | %s" "$status" "$name" "$detail")")
}

tmp_body="$(mktemp)"
tmp_hdr="$(mktemp)"
trap 'rm -f "$tmp_body" "$tmp_hdr"' EXIT

# 1. GET /healthz -> 200 OK
code=$(curl -sS -o "$tmp_body" -w "%{http_code}" "$DEPLOY_URL/healthz" || echo "000")
body=$(cat "$tmp_body")
if [[ "$code" == "200" && "$body" == *"OK"* ]]; then
  record "PASS" "GET /healthz" "HTTP $code ($body)"
else
  record "FAIL" "GET /healthz" "HTTP $code ($body)"
fi

# 2. GET / -> 307 redirect to /ui/
code=$(curl -sS -D "$tmp_hdr" -o /dev/null -w "%{http_code}" "$DEPLOY_URL/" || echo "000")
loc=$(grep -i '^location:' "$tmp_hdr" | tail -n 1 | tr -d '\r' | awk '{print $2}')
if [[ "$code" == "307" && "$loc" == "/ui/" ]]; then
  record "PASS" "GET / redirect" "HTTP $code -> $loc"
else
  record "FAIL" "GET / redirect" "HTTP $code -> ${loc:-none}"
fi

# 3. GET /ui -> 307 redirect to /ui/
code=$(curl -sS -D "$tmp_hdr" -o /dev/null -w "%{http_code}" "$DEPLOY_URL/ui" || echo "000")
loc=$(grep -i '^location:' "$tmp_hdr" | tail -n 1 | tr -d '\r' | awk '{print $2}')
if [[ "$code" == "307" && "$loc" == "/ui/" ]]; then
  record "PASS" "GET /ui redirect" "HTTP $code -> $loc"
else
  record "FAIL" "GET /ui redirect" "HTTP $code -> ${loc:-none}"
fi

# 4. GET /ui/ -> 200 HTML with ?v=wp31 & Cache-Control: no-cache
code=$(curl -sS -D "$tmp_hdr" -o "$tmp_body" -w "%{http_code}" "$DEPLOY_URL/ui/" || echo "000")
cc=$(grep -i '^cache-control:' "$tmp_hdr" | tr -d '\r' | tr '[:upper:]' '[:lower:]')
if [[ "$code" == "200" ]] && grep -q 'styles.css?v=wp31' "$tmp_body" && grep -q 'app.js?v=wp31' "$tmp_body" && [[ "$cc" == *"no-cache"* ]]; then
  record "PASS" "GET /ui/ HTML + cache-bust" "HTTP $code, ?v=wp31, no-cache"
else
  record "FAIL" "GET /ui/ HTML + cache-bust" "HTTP $code, cc='$cc'"
fi

# 5. GET /ui/api/config -> 200 JSON with auth_mode == byok & allow_server_key == false
code=$(curl -sS -o "$tmp_body" -w "%{http_code}" "$DEPLOY_URL/ui/api/config" || echo "000")
cfg_ok=$(python -c "
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding='utf-8'))
    ok = d.get('auth_mode') == 'byok' and d.get('allow_server_key') is False
    print('1' if ok else '0', d.get('auth_mode'), d.get('allow_server_key'))
except Exception as e:
    print('0', 'err', str(e))
" "$tmp_body" 2>/dev/null || echo "0 parse_err")
if [[ "$code" == "200" && "$cfg_ok" == 1* ]]; then
  record "PASS" "GET /ui/api/config" "HTTP $code (auth_mode=byok, allow_server_key=false)"
else
  record "FAIL" "GET /ui/api/config" "HTTP $code ($cfg_ok)"
fi

# 6. POST /v1/optimize -> 200 deterministic compaction (no key required)
code=$(curl -sS -o "$tmp_body" -w "%{http_code}" \
  -X POST "$DEPLOY_URL/v1/optimize" \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Summarize this API contract cleanly."}]}' || echo "000")
if [[ "$code" == "200" ]] && grep -q '"messages"' "$tmp_body"; then
  record "PASS" "POST /v1/optimize (key-free)" "HTTP $code deterministic compaction"
else
  record "FAIL" "POST /v1/optimize (key-free)" "HTTP $code"
fi

# 7. POST /speech/lint (80+ char transcript, no key) -> 401 when ALLOW_SERVER_KEY=false
code=$(curl -sS -o "$tmp_body" -w "%{http_code}" \
  -X POST "$DEPLOY_URL/speech/lint" \
  -H "Content-Type: application/json" \
  -d '{"transcript":"We need a habit tracker web app with daily streaks, email reminders, and CSV export for all user entries."}' || echo "000")
if [[ "$code" == "401" ]]; then
  record "PASS" "POST /speech/lint (no key)" "HTTP 401 missing_api_key"
else
  record "FAIL" "POST /speech/lint (no key)" "expected 401, got HTTP $code"
fi

# 8. POST /mcp Streamable HTTP initialize -> 200
code=$(curl -sS -o "$tmp_body" -w "%{http_code}" \
  -X POST "$DEPLOY_URL/mcp" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"smoke-deploy","version":"0.1"}}}' || echo "000")
if [[ "$code" == "200" ]] && grep -q 'query-optimizer' "$tmp_body"; then
  record "PASS" "POST /mcp initialize" "HTTP $code (query-optimizer)"
else
  record "FAIL" "POST /mcp initialize" "HTTP $code"
fi

# 9. Optional opt-in BYOK check
if [[ -n "$TEST_KEY" ]]; then
  code=$(curl -sS -o "$tmp_body" -w "%{http_code}" \
    -X POST "$DEPLOY_URL/v1/keys/verify" \
    -H "Content-Type: application/json" \
    -H "x-provider-api-key: $TEST_KEY" \
    -d '{"model":"gemini/gemini-3.5-flash-lite"}' || echo "000")
  if [[ "$code" == "200" ]] && grep -q '"ok":true' "$tmp_body"; then
    record "PASS" "POST /v1/keys/verify (TEST_KEY)" "HTTP $code"
  else
    record "FAIL" "POST /v1/keys/verify (TEST_KEY)" "HTTP $code"
  fi
fi

{
  echo "=== Query Optimizer Live Deployment Smoke Check ==="
  echo "Target: $DEPLOY_URL"
  echo "Timestamp (UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo ""
  printf "%-6s | %-36s | %s\n" "STATUS" "CHECK" "DETAIL"
  printf "%-6s-+-%-36s-+-%s\n" "------" "------------------------------------" "------------------------------"
  for r in "${ROWS[@]}"; do
    echo "$r"
  done
  echo ""
  echo "Summary: $PASS_COUNT passed, $FAIL_COUNT failed"
} | scrub_keys | tee "$LOG_FILE"

[[ "$FAIL_COUNT" -eq 0 ]]
