#!/bin/sh
# Local-only routing smoke test. Never links a Vercel project or deploys.
set -eu
export VERCEL_TELEMETRY_DISABLED=1
base=http://127.0.0.1:39751
log=$(mktemp)
vercel dev --local --listen 127.0.0.1:39751 >"$log" 2>&1 &
pid=$!
finish() {
  result=$?
  kill "$pid" 2>/dev/null || true
  if [ "$result" != 0 ]; then tail -80 "$log"; fi
  rm -f "$log"
}
trap finish EXIT
for n in $(seq 1 60); do
  kill -0 "$pid"
  if curl -fs "$base/" >/dev/null; then break; fi
  sleep 1
done
curl -fsS "$base/" | grep -q 'href="/account"'
curl -fsS "$base/robots.txt" | grep -q 'Sitemap:'
curl -fsS "$base/sitemap.xml" | grep -q '<urlset'
curl -fsS "$base/og.png" >/dev/null
curl -fsS "$base/account" | grep -q 'id="login"'
curl -fsS "$base/account.js" | grep -q 'async function dashboard'
# A deployment without secrets must route to the function and fail closed.
curl -sS --max-time 120 -X POST "$base/api/account/me" -H 'Content-Type: application/json' -d '{}' \
    | grep -q 'Account service is not configured'
echo "Vercel account and function routes verified"
