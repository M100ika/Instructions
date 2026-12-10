#!/usr/bin/env bash
# Full local verification against isolated test containers (project ets-foundation-test).
# Never touches the ets-workspace Compose project, its volumes or real integrations.
#
#   scripts/check.sh          backend + migrations + lint + frontend build
#   scripts/check.sh --e2e    additionally: browser scenarios incl. the local Znuny fixture
#   scripts/check.sh --keep   leave test containers running afterwards
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
E2E=0
KEEP=0
for arg in "$@"; do
  case "$arg" in
    --e2e) E2E=1 ;;
    --keep) KEEP=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

TEST_PROJECT=ets-foundation-test
TEST_COMPOSE="$ROOT/infra/compose.test.yml"
export DATABASE_URL=postgresql+psycopg://ets_test:isolated_test_only@127.0.0.1:55439/ets_test
export ETS_TEST_DATABASE_URL="$DATABASE_URL" APP_ENV=test
export ZNUNY_ENABLED=false ZNUNY_AUTO_SYNC=false ZNUNY_WRITE_ENABLED=false TELEGRAM_ENABLED=false
export API_INTERNAL_URL=http://127.0.0.1:8000
LOGS="$(mktemp -d "${TMPDIR:-/tmp}/ets-check.XXXXXX")"
PIDS=()

step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
fail() { printf '\033[1;31m%s\033[0m\n' "$*" >&2; exit 1; }

cleanup() {
  local status=$?
  for pid in "${PIDS[@]}"; do
    # Each service runs in its own process group: stop uv/npm wrappers and their children.
    kill -TERM -- "-$pid" 2>/dev/null || true
  done
  if ((KEEP == 0)); then
    docker compose -p "$TEST_PROJECT" -f "$TEST_COMPOSE" down >/dev/null 2>&1 || true
  fi
  if ((status != 0)); then
    echo "Logs of background services: $LOGS" >&2
  else
    rm -rf "$LOGS"
  fi
}
trap cleanup EXIT

# Toolchain: uv from ~/.local/bin, Node >= 20.9 (Next.js), preferring the newest nvm install.
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || fail "uv not found (expected ~/.local/bin/uv)"
node_major() { node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0; }
if (($(node_major) < 20)); then
  latest="$(ls -d "$HOME"/.nvm/versions/node/v*/bin 2>/dev/null | sort -V | tail -1 || true)"
  [[ -n "$latest" ]] && export PATH="$latest:$PATH"
fi
(($(node_major) >= 20)) || fail "Node.js >= 20 is required for Next.js (found $(node -v 2>/dev/null || echo none))"

wait_http() {
  curl -s -o /dev/null --retry 90 --retry-connrefused --retry-all-errors --retry-delay 1 --fail "$1" ||
    fail "Service did not start: $1 (see $LOGS)"
}

start() {
  local name=$1
  shift
  setsid "$@" >"$LOGS/$name.log" 2>&1 &
  PIDS+=("$!")
}

step "Test PostgreSQL and Redis"
docker compose -p "$TEST_PROJECT" -f "$TEST_COMPOSE" up -d --wait >/dev/null
# Start from an empty schema even after a previous --keep run.
docker compose -p "$TEST_PROJECT" -f "$TEST_COMPOSE" exec -T db \
  psql -q -U ets_test -d ets_test -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;" >/dev/null

cd "$ROOT/backend"
step "Backend dependencies"
uv sync --frozen --quiet

step "Migrations: upgrade, full downgrade, upgrade, model drift"
uv run alembic upgrade head
uv run alembic downgrade base
uv run alembic upgrade head
uv run alembic check

step "API tests"
uv run pytest -q

step "Ruff"
uv run ruff check app tests migrations
uv run ruff format --check app tests migrations

cd "$ROOT/frontend"
step "Frontend dependencies"
if [[ ! -d node_modules || package-lock.json -nt node_modules/.package-lock.json ]]; then
  npm ci --no-audit --no-fund
fi

step "Prettier, TypeScript, production build"
npx prettier --check app components lib tests
npx tsc --noEmit
npm run build

if ((E2E)); then
  for port in 3000 8000 8097 8098; do
    if ss -ltnH "sport = :$port" | grep -q .; then
      fail "Port $port is busy; stop the process using it before the browser run"
    fi
  done
  step "Browser scenarios (local Znuny and Bot API fixtures, API, Celery, Telegram poller, Next.js)"
  export REDIS_URL=redis://127.0.0.1:56389/0 PUBLIC_ORIGIN=http://127.0.0.1:3000 COOKIE_SECURE=false
  export FILES_DIR="$LOGS/files"
  export ZNUNY_ENABLED=true ZNUNY_CONTRACT_CONFIRMED=true ZNUNY_ALLOW_HTTP=true
  export ZNUNY_BASE_URL=http://127.0.0.1:8097 ZNUNY_USERNAME=test ZNUNY_PASSWORD=fixture-test-only
  export ZNUNY_START_AT=2026-01-01T00:00:00+00:00 ZNUNY_LOCATION_FIELD=Room
  export ZNUNY_WRITE_ENABLED=true ZNUNY_WRITE_CONFIRMED=true
  export ZNUNY_AGENT_URL='https://znuny.example.invalid/index.pl?Action=AgentTicketZoom;TicketID={ticket_id}'
  export TELEGRAM_ENABLED=true TELEGRAM_BOT_TOKEN=123456:fixture-token-only-for-local-tests
  export TELEGRAM_BOT_USERNAME=ets_fixture_bot TELEGRAM_API_BASE=http://127.0.0.1:8098
  export TELEGRAM_ALLOW_HTTP=true TELEGRAM_POLL_TIMEOUT=1
  cd "$ROOT/backend"
  # API tests leave the database empty; the browser scenarios need only their administrator.
  PYTHONPATH=. uv run python tests/seed_browser.py
  start fixture uv run uvicorn znuny_fixture:app --app-dir tests --host 127.0.0.1 --port 8097 --no-access-log
  start bot-api uv run uvicorn telegram_fixture:app --app-dir tests --host 127.0.0.1 --port 8098 --no-access-log
  start telegram uv run python -m app.telegram
  start api uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
  start worker uv run celery -A app.jobs worker --beat --concurrency=1 --loglevel=warning \
    --schedule="$LOGS/celerybeat-schedule"
  cd "$ROOT/frontend"
  mkdir -p .next/standalone/.next
  cp -a .next/static .next/standalone/.next/
  start next env HOSTNAME=127.0.0.1 PORT=3000 node .next/standalone/server.js
  wait_http http://127.0.0.1:8097/docs
  wait_http http://127.0.0.1:8098/test/sent
  wait_http http://127.0.0.1:8000/api/ready
  wait_http http://127.0.0.1:3000/api/ready
  CHROME_PATH="${CHROME_PATH:-/opt/google/chrome/chrome}" ETS_TEST_ZNUNY=1 ETS_TEST_TELEGRAM=1 \
    npx playwright test --reporter=line
fi

step "All checks passed"
