# Protohaven Reservations

Self-hosted scheduling for Protohaven tools and areas, with a Booked
Scheduler-compatible API for `api.protohaven.org`.

- Flask + SvelteKit + SQLite
- OIDC sign-in via `~/protohaven_api/oidc_service`
- Booked-compatible `/Resources`, `/Reservations`, and `/Groups` endpoints
- Tool and area reservations, per-user limits, email reminders/cancellations
- NocoDB/Airtable-backed in-memory resource cache (refreshed automatically)

## Booking form and timelines

The booking form picks tools from one filterable list. Each row carries the
tool's photo, colour state and `Status Message`, with the checkbox in the row
(tutorial and maintenance-history links live in the photo lightbox and the
Tools tab instead). Areas are listed at the bottom of the same menu: typing
an area name narrows the menu to it, and clicking it ticks all of that area's
reservable tools. Areas that hold only a single tool are left out, since that
tool is already right there in the list.

Below the date/time fields, a slim Gantt-style timeline plots the existing
reservations of the selected tools against vertical start and end anchors for
the reservation being created or edited. Hovering a bar names its tool (and
owner and times). Bars that overlap the new reservation are called out and
block submission until the time or tool selection changes.

The Reservations list shows one day at a time: a horizontal day scrubber spans
either side of the viewed day (click a day, or drag across the strip to scrub
left to right), with a larger version of the timeline above that day's
bookings and a current-time anchor on today. Hovering a bar, a row label or an
anchor highlights the matching reservation rows below. On a phone the strip is
hidden so the day keeps the width: the date field, `‹ Prev` / `Next ›` and
`Today` step through the days instead.

The day on screen is part of the URL (`#list/2026-02-14`), so a refresh or a
shared link reopens the same day. The URL query string holds the rest of the
view state: the top-level `area`/`tool` filters, the calendar month
(`month=YYYY-MM`, omitted for the current month) and the Tools tab sort
(`sort=name:asc`, omitted for the default order). In the Tools tab, clicking a
tool's Area cell sets the top-level filter to that area; the section headers
also open the reservations list for the area.

Colour indications are per area rather than per tool. Areas carry their colour
from Airtable (`GET /api/areas` reports it per area; areas without one fall
back to a stable palette colour picked from the area name), and the same area
colour fills the calendar blocks, the list rows' edge stripe and the timeline
bars, with a legend beside the calendar and the day's timeline. Other members'
bookings keep their area's hue but are slightly desaturated and lifted so the
signed-in member's own bookings stand out without hiding anyone else's.

Every signed-in member sees everyone's reservations on the calendar, in the
list and on the timelines, but only admins (and the owner) see who a booking
belongs to: for other members the API returns the booking's times and tools
with the owner's name, email and free-text title/description blanked out.

The same split applies to changes: a member can edit or cancel only their own
bookings, and `PATCH`/`DELETE /api/reservations/<reference>` answers `403`
otherwise. The UI does not offer what would be refused: only bookings the
signed-in member may change are clickable rows (with their tool names as
links) in the reservations list, and everybody else's are plain text.
Acting on somebody else's booking needs a role listed in
`auth/admin_roles` (`ADMIN_ROLES`, `Admin` by default) — add `Lead`, `Staff` or
whatever your provider sends if those roles should manage members' bookings.
That role also grants the admin powers above, so keep the list narrow.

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
- `email/*` — reminder/cancellation delivery (`console` or `gmail`; see [Email setup (Gmail API)](#email-setup-gmail-api))
- `airtable/*` — Airtable base/token/table/field mapping and refresh interval

Only tools marked reservable in the tools table (the
`airtable/fields/tools/reservable` field, `Reservable` by default) are loaded
into the resource cache. A tool that loses its reservable flag is removed from
the cache on the next refresh, and each tool's status is mirrored as its
red/green/yellow colour state. The booking form shows the tool's
`Status Message` field (`airtable/fields/tools/status_message`) instead of the
colour, falling back to the colour-state wording when it is blank. Tool
tutorial (`Docs`) links come from `airtable/fields/tools/tutorial` and, like
maintenance history links, appear in the tool photo lightbox and the Tools tab
rather than on the booking form's picker rows. The admin
Resources tab is read-only: it links
to `airtable/tools_url` (`AIRTABLE_TOOLS_URL`, derived from `airtable/base_id`
and `airtable/tables/tools`, falling back to `https://airtable.com/`) for
editing tools.

For production, set `AUTH_DEV_MODE=false` and configure `oidc/issuer`,
`oidc/client_id`, `oidc/client_secret`, and `oidc/redirect_uri`. Add the same
client/redirect URI to `~/protohaven_api/config.yaml` under `oidc/clients`.

`oidc/redirect_uri` must be this app's callback route,
`https://<host>/auth/callback`. The provider sends the browser back there with
`code` and `state`; if it points at any other path the app has no route for it
and the visitor gets a 404 instead of a session.

With dev mode off and OIDC configured there is no landing page: anonymous
visitors to `/` are redirected straight to the identity provider, and any
`401` from the API sends the browser to `/auth/login`. Signing out clears the
session and sends the browser to `auth/logout_redirect_url`
(`LOGOUT_REDIRECT_URL`, `http://protohaven.org` by default).

## Email setup (Gmail API)

Outgoing mail (reservation reminders and cancellation notices) defaults to the
`console` backend, which just logs the message to the application log:

```
EMAIL to=member@example.org subject=Upcoming reservation: Woodshop body=...
```

To deliver real email, switch to the `gmail` backend. It sends through the Gmail
API exactly the way `protohaven_api` does (see `send_email` in
`~/protohaven_api/protohaven_api/integrations/comms.py` and
`Connector.email`): a Google service account with domain-wide delegation
impersonates the `From` address and calls `gmail.users.messages.send`. No SMTP
host, password, or app password is involved.

### Settings

| Variable | `config.yaml` key | Default | Notes |
| --- | --- | --- | --- |
| `EMAIL_BACKEND` | `email/backend` | `console` | Set to `gmail` (alias `google`) to send via the Gmail API |
| `EMAIL_FROM` | `email/from` | `reservations@protohaven.org` | Mailbox the service account impersonates; must be in the delegated Workspace domain |
| `GMAIL_TOKEN_PATH` | `email/gmail/token_path` | `token.json` | Path to the service account JSON key |
| `GMAIL_SCOPES` | `email/gmail/scopes` | `https://www.googleapis.com/auth/gmail.send` | Comma-separated; must be scopes granted for domain-wide delegation |

Put the values in `.env.secret` next to `config.yaml`, or pass them as runtime
environment variables (preferred in Docker, since `.env.secret` baked into an
image is readable by anyone who can pull it):

```bash
EMAIL_BACKEND=gmail
EMAIL_FROM=reservations@protohaven.org
GMAIL_TOKEN_PATH=/app/token.json
GMAIL_SCOPES=https://www.googleapis.com/auth/gmail.send
```

### Prerequisites

The reservations service can reuse the same service account key that
`protohaven_api` already uses (`google/token_path` / `token.json` there). To set
it up from scratch:

1. Enable the **Gmail API** in a Google Cloud project and create a service
   account with a JSON key.
2. In the Google Admin console, grant that service account's client ID
   domain-wide delegation for `https://www.googleapis.com/auth/gmail.send` at
   <https://admin.google.com/ac/owl/domainwidedelegation>.
3. Make sure `EMAIL_FROM` is a user in the delegated Workspace domain, since the
   service account sends *as* that user.
4. Make the key file readable by the process running the service.

Delegation is scope-restricted: this service only requests `gmail.send`, because
that is all that is typically granted. Asking for `protohaven_api`'s broader
`google/scopes` (Drive, Calendar, Sheets) will fail with `unauthorized_client`
unless those scopes are also delegated.

With Docker Compose, bind-mount the key read-only and point `GMAIL_TOKEN_PATH` at
it (mounting beats baking the key into an image):

```yaml
    environment:
      EMAIL_BACKEND: gmail
      EMAIL_FROM: reservations@protohaven.org
      GMAIL_TOKEN_PATH: /app/token.json
    volumes:
      - /path/to/token.json:/app/token.json:ro
```

For `docker run`, the equivalent is `-v /path/to/token.json:/app/token.json:ro`.

### Staging and QA

Set `EMAIL_OVERRIDE=someone@protohaven.org` to redirect every outgoing message to
a single address instead of the real recipients, matching `protohaven_api`'s
behavior.

### Verifying delivery

Set the values above, restart the service (config and env are read at startup),
and watch the logs for `Sent email '...' to ...`. Failures log
`Failed to send email to <address>: <error>` and are swallowed, so mail problems
never break a reservation:

- Reminders are sent by the background scheduler; a failed send leaves the
  reservation unmarked, so it is retried on the next sweep (every 60s).
- Cancellation notices are sent inline while handling the cancel request; if
  sending fails, the cancellation still succeeds and only the mail is lost.

Reminders and cancellations are also gated separately by
`REMINDERS_ENABLED`/`REMINDER_HOURS_BEFORE` and
`CANCELLATION_EMAIL_ENABLED`/`CANCELLATION_INCLUDE_ADMINS`/
`CANCELLATION_ADMIN_EMAILS`; enable those too if you want mail to go out.

Common errors:

- `unauthorized_client` — domain-wide delegation isn't configured for the service
  account's client ID, or `GMAIL_SCOPES` requests a scope that wasn't delegated.
- `Delegation denied for <email>` — `EMAIL_FROM` isn't a user in the delegated
  Workspace domain.
- `FileNotFoundError` / `No such file or directory: 'token.json'` —
  `GMAIL_TOKEN_PATH` is wrong or the key file isn't mounted into the container.
- `invalid_grant` — the service account key was deleted or has expired; download
  a fresh JSON key.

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

Reservations are mirrored in both directions with a legacy Booked Scheduler
instance. Configure:

```yaml
booked:
  sync:
    enabled: true
    push_enabled: true   # false keeps the sync pull-only
    # Booked's REST API root (not the bare host, and no index.php).
    base_url: https://reserve.protohaven.org/Web/Services/
    interval_seconds: 1800
    jitter_seconds: 120
```

**Booked to here.** The background scheduler polls `Reservations/` from that
Booked API at startup and roughly every 30 minutes with a small random offset.
Imported reservations are stamped with `source=booked`, upserted by reference
number, and stale imported rows in the sync window are removed (a booking
deleted in Booked disappears here too). Booked's reservation payloads usually
carry only a `userId`, so the sync also reads `Users/` to turn those ids into
member names (refreshed at most every six hours, and skipped for the run if that
lookup fails).

**Here to Booked.** Creating, editing or cancelling a reservation in this app
is mirrored onto Booked immediately: new bookings are posted to `Reservations/`,
edits replace the remote booking (delete then create, since Booked's REST API
has no in-place update), and cancellations delete the remote reservation. Each
change is written to a local outbox first, so if Booked is unreachable the
booking still succeeds locally and the change is retried on the next sync run.
The reference number Booked assigns is stored on the reservation
(`bookedReference`), so a booking pushed from here is updated rather than
duplicated when Booked returns it on the next poll. Requests arriving through
the Booked-compatible `/Reservations/` endpoints are never pushed back out.

Booked issues its own reservation references (a random hex id such as
`39AC409E`); the `R00052572` ids this service generates are local only. A
reservation is only ever marked with a `bookedReference` that came from Booked:
if a create is answered without one, the booking is looked up in Booked by
resource and time and, failing that, stays queued with an error instead of
having our own id passed off as Booked's. Before creating, the outbox makes the
same lookup, so a booking Booked already holds is linked rather than booked a
second time.

The owner of a pushed booking is matched to Booked by email (`Users/`) because
Booked reads `userId` as its own integer id and rejects the reservation
(`InvalidReservationData`) when it cannot — our local ids are OIDC subjects. A
member with no Booked account is left off the payload, so Booked files the
booking under the API user. Booked holding a booking for approval is logged,
since Booked hides pending bookings from its calendar until an admin approves
them.

A link to the legacy scheduler (`https://reserve.protohaven.org`) sits beside
Sign out in the app header. Reservations that were mirrored to Booked carry a
`bookedReference`; editing one shows a "Synced to Booked" link in the modal
header that opens the matching reservation in Booked (`/Web/reservation/?rn=`,
the `rn` parameter being Booked's `QueryStringKeys::REFERENCE_NUMBER`). The
link is built from the web root read off
`booked/sync/base_url` (`…/Web/Services/` shares its host with the UI), and
`{reference}` is replaced with the remote reference number. A base URL outside
a `/Web/` path gives no web root: `/api/config` then reports no
`bookedReservationUrl` and the modal names the Booked reference without linking
it.

Bookings without a `bookedReference` instead show "Pending sync" in the same
spot, followed by what is holding them up: Booked sync or pushing is switched
off (`booked/sync/enabled`, `booked/sync/push_enabled`), the change is queued
for the next sync run, or the last push failed. `/api/config` reports the sync
flags as `bookedSync` (`enabled`, `pushEnabled`, `intervalSeconds`,
`nextSyncAt`, the wall-clock time the scheduler will next poll Booked, omitted
while no run is planned), and each reservation row carries its outbox state as
`bookedSync` (`action`, `attempts`, `lastError`, `updatedAt`) so the modal can
show how long a queued change has to wait ("queued for sync in 12 minutes"),
how many attempts failed, roughly how often the job retries, and the error
Booked returned.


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
