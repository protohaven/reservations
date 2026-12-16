# Protohaven Reservations

A self-hosted scheduling system styled after [Booked Scheduler](https://www.bookedscheduler.com/).
It provides a Flask backend, a Svelte frontend, SQLite storage, OIDC sign-in,
Booked-compatible API endpoints for `api.protohaven.org`, and Airtable adapters.

## Features

- YAML configuration with `${ENV_VAR}` and `${ENV_VAR:-default}` substitution
- OIDC authorization-code login via the `~/protohaven_api/oidc_service` provider
- Admin privileges based on OIDC `roles` claims (`API_SERVER_ROLE` / `ADMIN_ROLES`)
- Booked Scheduler-compatible API for the endpoints used by `protohaven_api/integrations/booked.py`
- Add and cancel reservations by individual tool or by area (area creates a reservation for every tool in that area)
- Configurable per-user reservation limits
- Email reminders for upcoming reservations and cancellation notifications
- Airtable adapter to import tools and areas
- Month calendar and reservation list views

## Quick start (Docker)

```bash
docker compose up --build
```

Open `http://localhost:8000`. The default configuration uses `AUTH_DEV_MODE=true`,
so the frontend shows a development sign-in form.

## Local development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

cd frontend
npm install
npm run build
cd ..
mkdir -p backend/static
cp -r frontend/dist/* backend/static/
SQLITE_PATH=reservations.db AUTH_DEV_MODE=true .venv/bin/python -m backend
```

The Svelte dev server is available with:

```bash
cd frontend
npm run dev
```

Vite proxies `/api`, `/auth`, and `/health` to `http://localhost:8000`.

## Configuration

Copy the values from `.env.default` into your environment or an `.env.secret`
file. `config.yaml` is the source of truth for the application.

Important sections:

| Path | Purpose |
| --- | --- |
| `auth/dev_mode` | When true, enables `/auth/dev-login` and disables OIDC redirects |
| `auth/admin_roles` | OIDC `roles` claim values that grant admin access |
| `auth/api_server_role` | Single role value (typically `Admin`) that also grants admin access |
| `oidc/*` | OIDC relying-party client settings for `protohaven_api/oidc_service` |
| `booked/*` | Booked-compatible API credentials and custom attribute IDs |
| `reservations/limits/*` | Per-user reservation limits |
| `email/*` | Reminder/cancellation email delivery (`console`, `smtp`) |
| `airtable/*` | Airtable adapter settings |

### OIDC setup

Set `AUTH_DEV_MODE=false` and configure:

```yaml
auth:
  dev_mode: false
  admin_roles: ["Admin"]
  api_server_role: "Admin"

oidc:
  issuer: "https://oidc.protohaven.org"
  client_id: "reservations"
  client_secret: "..."
  redirect_uri: "https://reserve.protohaven.org/auth/callback"
  scopes: "openid profile email"
```

Then add the same `client_id`, `client_secret`, and `redirect_uri` to the OIDC
provider's `oidc/clients` configuration in `~/protohaven_api/config.yaml`.

The OIDC provider returns `roles` (Neon "API server role" values), `clearances`,
`member`, and, when scopes are requested, `name` and `email`. User information
is kept in the browser session only; it is not persisted to SQLite.

## Booked API compatibility

The following endpoints are implemented under the root path and protected by
`X-Booked-ApiId` / `X-Booked-ApiKey` (unless `auth/dev_mode=true`):

- `GET|POST /Resources/`
- `GET /Resources/Groups`
- `GET|POST|DELETE /Resources/<id>`
- `GET|POST /Reservations/`
- `GET|DELETE /Reservations/<referenceNumber>`
- `GET|POST /Users/` (compatibility stubs; user storage is disabled)
- `GET|POST|DELETE /Users/<id>` (compatibility stubs)
- `GET /Groups/<id>` (derived from cached resource areas)
- `POST /Groups/<id>/Permissions` (derived no-op)
- `POST /Groups/<id>/Users` (derived no-op)

These cover the calls made by `~/protohaven_api/protohaven_api/integrations/booked.py`.
Point the `booked/base_url`, `booked/id`, and `booked/key` values in
`protohaven_api/config.yaml` at this service, and keep the custom attribute IDs
(`area`, `tool_code`, `clearance_code`) aligned.

### Frontend session API

The Svelte app uses session-authenticated `/api/*` routes:

- `GET /api/me`
- `GET /api/config`
- `GET /api/resources`
- `GET /api/areas`
- `GET /api/reservations`
- `POST /api/reservations`
- `DELETE /api/reservations/<referenceNumber>`
- `POST /api/admin/resources/<id>/status`

## Airtable adapter

The adapter imports area and tool records into the in-memory resource cache.
When `airtable/enabled=true`, the server loads the cache at startup and refreshes
it in the background every `airtable/refresh_seconds` (default 300).

```bash
# dry-run
.venv/bin/python -m backend.adapters.airtable

# apply changes
.venv/bin/python -m backend.adapters.airtable --apply

# only certain tool codes
.venv/bin/python -m backend.adapters.airtable --apply --filter WELD1,GRIND1

# exclude areas
.venv/bin/python -m backend.adapters.airtable --apply --exclude-areas "3D Printing"
```

In Docker:

```bash
docker compose run --rm reservations python -m backend.adapters.airtable --apply
```

The adapter maps configured Airtable fields to Booked-style custom attributes,
creates missing resources, updates names/areas/status/colors, and derives area
resource groups from the cached resources. Each new reservation stamps a
resource snapshot into the reservations table, so cache refreshes do not alter
historical reservations.

## Email reminders and cancellations

A background thread runs every 60 seconds and sends reminders for upcoming
reservations when the configured `email/reminders/hours_before` window is
reached. Cancellation emails are sent immediately after a reservation is
cancelled. Use `EMAIL_BACKEND=console` for development and `smtp` for
production.

## Tests and pre-commit

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pre-commit install
.venv/bin/pre-commit run --all-files
.venv/bin/pytest -q backend/tests
```

## Project layout

```text
backend/
  app.py             Flask app factory and SPA fallback
  booked_api.py      Booked-compatible API
  api.py             Session-authenticated frontend API
  auth.py            OIDC login and dev login
  db.py              Reservations-only SQLite schema and helpers
  resource_cache.py  In-memory Airtable-backed resource cache
  services.py        Reservation validation and limits
  notifications.py   Reminder/cancellation email
  scheduler.py       Background reminder loop
  adapters/          Airtable adapter
frontend/
  src/App.svelte     Calendar, list, and reservation form UI
  src/lib/api.js     Small fetch client
config.yaml          YAML configuration
compose.yaml         Docker Compose stack
```
