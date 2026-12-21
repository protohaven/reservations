# Protohaven Reservations

Self-hosted scheduling for Protohaven tools and areas, with a Booked
Scheduler-compatible API for `api.protohaven.org`.

- Flask + SvelteKit + SQLite
- OIDC sign-in via `~/protohaven_api/oidc_service`
- Booked-compatible `/Resources`, `/Reservations`, and `/Groups` endpoints
- Tool and area reservations, per-user limits, email reminders/cancellations
- NocoDB/Airtable-backed in-memory resource cache (refreshed automatically)

## Run with Docker

Start the shared Protohaven NocoDB stack first:

```bash
cd ~/protohaven_api
docker compose up -d nocodb_frontend nocodb_db
```

Then run this project:

```bash
docker compose up --build
```

The reservations service joins the external `protohaven_api_default` network and
reaches NocoDB at `http://nocodb_frontend:8080`. Open `http://localhost:8000`.
`AUTH_DEV_MODE=true` is the default, which shows the development sign-in form.

## Production image

`Dockerfile.prod` builds a production image from a specific release fetched
straight from the git repository, rather than from the local working tree.
`RELEASE` accepts a branch, a tag, or a commit SHA (short or full); pin an
immutable commit SHA for reproducible deploys:

```bash
docker build -f Dockerfile.prod \
  --build-arg RELEASE=5ae3217ea3d8a9b308e04835af79995173fdee1b \
  -t reservations:prod .
```

Optionally set `REPO_URL` to clone from a fork (`--build-arg REPO_URL=...`).
The resolved commit is written to `/app/REVISION` and exposed as `APP_RELEASE`.

A `.env.secret` placed next to `Dockerfile.prod` is folded into the image as
`/app/.env.secret` when present (the build succeeds without one). Runtime
environment variables still override anything in `.env.secret`, so the same
image can be configured per environment. Because image layers are readable by
anyone who can pull the image, prefer passing secrets as runtime environment
variables or a bind-mounted `/app/.env.secret` when the image is shared.

The image runs as the unprivileged `app` user, stores SQLite at
`/data/reservations.db` (declared volume), exposes port 8000, and healthchecks
`/health`:

```bash
docker run -d --name reservations -p 8000:8000 \
  -v reservations_data:/data \
  --network protohaven_api_default \
  -e AUTH_DEV_MODE=false \
  reservations:prod
```

`config.yaml` is baked in from the release; bind-mount a different one over
`/app/config.yaml` (or override the matching environment variables) to change
settings such as `oidc/*`, `booked/*`, and `airtable/*`.

## Local development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd frontend && npm install && npm run build && cd ..
cp -r frontend/build/* backend/static/
SQLITE_PATH=reservations.db AUTH_DEV_MODE=true .venv/bin/python -m backend
```

## Configuration

Copy values from `.env.default` into your environment or `.env.secret`.
`config.yaml` is the source of truth.

Key sections:

- `auth/*` — dev mode, OIDC roles, admin access
- `oidc/*` — OIDC client settings matching `protohaven_api/oidc_service`
- `booked/*` — Booked API credentials, custom attribute IDs, and optional Booked reservation polling
- `reservations/limits/*` — per-user limits
- `email/*` — reminder/cancellation delivery (`console` or `smtp`)
- `airtable/*` — Airtable base/token/table/field mapping and refresh interval

For production, set `AUTH_DEV_MODE=false` and configure `oidc/issuer`,
`oidc/client_id`, `oidc/client_secret`, and `oidc/redirect_uri`. Add the same
client/redirect URI to `~/protohaven_api/config.yaml` under `oidc/clients`.

## Booked API compatibility

These root-level routes are protected by `X-Booked-ApiId` / `X-Booked-ApiKey`
unless `auth/dev_mode=true`:

- `GET|POST /Resources/`
- `GET /Resources/Groups`
- `GET|POST|DELETE /Resources/<id>`
- `GET|POST /Reservations/`
- `GET|DELETE /Reservations/<referenceNumber>`
- `GET /Groups/<id>`
- `POST /Groups/<id>/Permissions`
- `POST /Groups/<id>/Users`

Groups are derived from cached resource areas; users are session-local. Point
`booked/base_url`, `booked/id`, and `booked/key` in `protohaven_api/config.yaml`
at this service, and keep the custom attribute IDs (`area`, `tool_code`,
`clearance_code`) aligned.

The SvelteKit frontend uses session-authenticated `/api/*` routes for auth,
resources, areas, and reservations.

## Booked reservation sync

To mirror reservations from a legacy Booked Scheduler instance, configure:

```yaml
booked:
  sync:
    enabled: true
    base_url: https://reserve.protohaven.org/Web/Services/
    interval_seconds: 1800
    jitter_seconds: 120
```

When enabled, the background scheduler polls `Reservations/` from that Booked
API at startup and roughly every 30 minutes with a small random offset. Imported
reservations are stamped with `source=booked`, upserted by reference number, and
stale imported rows in the sync window are removed. Local reservations are never
modified by the sync.

## Airtable resources

When `airtable/enabled=true`, the server loads tools and areas into the
in-memory resource cache at startup and refreshes it in the background every
`airtable/refresh_seconds` (default 300). Reservations store a resource
snapshot, so later cache refreshes do not change past reservations.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pre-commit run --all-files
.venv/bin/pytest -q backend/tests
cd frontend && npm run test:component && cd ..
```

Cypress component tests can also be run interactively with
`cd frontend && npm run test:component:open`. On a headless machine, use
`xvfb-run -a npm run test:component`.
