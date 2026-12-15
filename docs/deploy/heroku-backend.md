# Deploying the Backend to Heroku

This runbook covers shipping `src/backend` to the Heroku app that serves the API.
The frontend is separate: Vercel deploys `src/frontend` automatically from `main`,
so the backend should follow soon after any merge that changes the API.

Commands below use Bash syntax and these placeholders:

```bash
HEROKU_APP=<backend-app-name>        # heroku apps
API_URL=https://<backend-domain>     # public API base URL
```

## How the deploy works

- The Heroku app uses the container stack. `src/backend/heroku.yml` builds
  `src/backend/Dockerfile` and runs `alembic upgrade head` in the **release phase**.
- The repository root is not the app root. Each deploy pushes a
  `git subtree split` of `src/backend` to the app's Heroku Git remote.
- If the release command fails, Heroku does not promote the release. The previous
  release keeps serving traffic, and the database transaction is rolled back.
- `heroku rollback` only changes the running code. It never reverts migrations.
  Use a database backup to undo a migration.

## Prerequisites

- Heroku CLI, logged in (`heroku login`), with access to the app.
- A `psql` client, or Docker to run one from the `postgres` image.
- An up-to-date clone: `git fetch origin`.

## Required config vars

The backend refuses to start when these are wrong. Check names and non-secret values
with `heroku config -a "$HEROKU_APP"`; do not paste secret values into tickets or chat.

| Variable | Value on Heroku | Why |
| --- | --- | --- |
| `REDLINE_ENVIRONMENT` | `production` (or `staging`) | Local values are rejected when `DYNO` is set, so the public development auth secret can never run on Heroku. |
| `REDLINE_AUTH_SECRET` | Random, at least 32 characters | Signs session tokens. Generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. |
| `REDLINE_CORS_ORIGINS` | Exact HTTPS frontend origin(s), comma-separated | Cookie authentication needs an exact allowlist; regexes are rejected outside local development. |
| `REDLINE_UPLOAD_STORAGE_BACKEND` | `object` | Dyno filesystems are ephemeral. Also set the `REDLINE_OBJECT_STORAGE_*` variables. |
| `REDLINE_TRUSTED_PROXY_HOPS` | `1` | Heroku's router appends the client IP to `X-Forwarded-For`. With `0`, every request appears to come from the router, so per-IP rate limits are shared by all users. |
| `REDLINE_AUTH_COOKIE_SAMESITE` | `lax` or `none` | See [Cookies across domains](#cookies-across-domains). |
| `REDLINE_RAG_EMBEDDING_DIMENSIONS` | Unset or `3072` | Must match the `halfvec(3072)` column. |
| `REDLINE_DATABASE_URL` | Unset (uses Heroku's `DATABASE_URL`) | When `REDLINE_DATABASE_URL` is unset, the app reads Heroku's `DATABASE_URL` and normalises `postgres://` or `postgresql://` to `postgresql+psycopg://`, so a credential rotation is picked up on the next dyno restart. Set `REDLINE_DATABASE_URL` only to point at a database that is not the attached Heroku Postgres add-on. |

### Cookies across domains

Browsers send `SameSite=Lax` cookies only on requests between pages of the same
site (same registrable domain).

- Frontend `https://www.example.com` and API `https://api.example.com` are the same
  site: keep `REDLINE_AUTH_COOKIE_SAMESITE=lax`.
- Frontend `https://<app>.vercel.app` and API `https://<app>.herokuapp.com` are
  different sites: set `REDLINE_AUTH_COOKIE_SAMESITE=none` and
  `REDLINE_AUTH_COOKIE_SECURE=true`, or sign-in will appear to succeed and then every
  request will be unauthenticated.

### Moving an existing app off the copied URL

If an existing Heroku app still has a manually copied `REDLINE_DATABASE_URL`, remove it
in this order without printing either URL:

1. Deploy this code first (follow [Deploy steps](#deploy-steps)) and verify the new
   release is healthy.
2. Confirm that `DATABASE_URL` and `REDLINE_DATABASE_URL` point at the same host, port,
   and database name (never print either value or paste it into tickets or chat):

   ```bash
   DATABASE_URL="$(heroku config:get DATABASE_URL -a "$HEROKU_APP")" \
   REDLINE_DATABASE_URL="$(heroku config:get REDLINE_DATABASE_URL -a "$HEROKU_APP")" \
     python -c 'import os, urllib.parse as u; a, b = (u.urlparse(os.environ[k]) for k in ("DATABASE_URL", "REDLINE_DATABASE_URL")); print("same target:", (a.hostname, a.port or 5432, a.path) == (b.hostname, b.port or 5432, b.path))'
   ```

   Only continue if this prints `same target: True`.
3. Remove the copied variable (this restarts the dynos):

   ```bash
   heroku config:unset REDLINE_DATABASE_URL -a "$HEROKU_APP"
   ```

4. Verify the database readiness check returns `200`:

   ```bash
   curl -i -s "$API_URL/ready"
   ```

## Deploy steps

### 1. See what is running

```bash
heroku releases -a "$HEROKU_APP" -n 5
```

The latest `Deploy <sha>` line is the subtree commit currently deployed. To find the
matching repository commit, compare it with
`git subtree split --prefix src/backend <candidate-commit>`.

### 2. Review the migrations you are about to ship

```bash
DEPLOYED=<repository commit from step 1>
git diff --stat "$DEPLOYED" origin/main -- src/backend/alembic/versions
(cd src/backend && alembic heads)
```

Read every new migration. Note anything that rewrites large tables, builds indexes,
changes column types, or deletes data. Changes to a migration that production has
already applied will never run there; ship a new migration instead.

### 3. Run the read-only preflight

```bash
heroku pg:psql -a "$HEROKU_APP" < docs/deploy/heroku-preflight.sql
```

Without a local `psql`:

```bash
DATABASE_URL="$(heroku config:get DATABASE_URL -a "$HEROKU_APP")" \
  docker run --rm -i -e DATABASE_URL postgres:17 \
  sh -c 'PGSSLMODE=require psql "$DATABASE_URL" -v ON_ERROR_STOP=1' \
  < docs/deploy/heroku-preflight.sql
```

Check that:

- `halfvec_ok` is `t`.
- The Alembic revision is the one you expect for the deployed commit.
- `non_finite` is `0`, and section 10 returns no rows.
- The database size leaves room under the plan limit for new indexes.

For risky migrations, also restore a recent backup into a local
`pgvector/pgvector` container and run `alembic upgrade head` against it first.

### 4. Back up the database

```bash
heroku pg:backups:capture -a "$HEROKU_APP"
heroku pg:backups -a "$HEROKU_APP"
```

Note the backup ID (for example `b001`).

### 5. Push the backend subtree

```bash
SPLIT="$(git subtree split --prefix src/backend origin/main)"
git push "https://git.heroku.com/$HEROKU_APP.git" "$SPLIT:refs/heads/main"
```

The push should be a fast-forward. If Git rejects it as non-fast-forward, stop and
find out what was deployed instead of forcing the push.

Heroku Git authenticates with your Heroku API key. If the push asks for credentials,
enter any username and the output of `heroku auth:token` as the password. To avoid
storing the token, pass it through a one-off credential helper:

```bash
git -c credential.helper= \
  -c 'credential.helper=!f() { test "$1" = get && echo username=heroku && echo "password=$(heroku auth:token)"; }; f' \
  push "https://git.heroku.com/$HEROKU_APP.git" "$SPLIT:refs/heads/main"
```

### 6. Watch the release

```bash
heroku releases -a "$HEROKU_APP" -n 2
heroku releases:output -a "$HEROKU_APP"
heroku logs -a "$HEROKU_APP" --tail
```

The release output should show each `Running upgrade <from> -> <to>` line and end
with `Process exited with status 0`, followed by the web dyno starting.

### 7. Verify

```bash
curl -s "$API_URL/health"
curl -s "$API_URL/openapi.json" | python -c "import json,sys; print(len(json.load(sys.stdin)['paths']), 'paths')"
```

- Re-run the preflight. The Alembic revision should equal `alembic heads` on the
  deployed commit.
- Scan `heroku logs -a "$HEROKU_APP" -n 300` for `status=5`, `Traceback`, `H1x`, or
  `R1x` errors since the release.
- In the frontend, sign in and exercise the features the deploy changed.

## Rolling back

1. If only the code is wrong and the schema is compatible:
   `heroku rollback -a "$HEROKU_APP" v<previous>`.
2. If a migration must be undone, put the app in maintenance mode, restore the
   backup, then roll back the code:

   ```bash
   heroku maintenance:on -a "$HEROKU_APP"
   heroku pg:backups:restore <backup-id> DATABASE_URL -a "$HEROKU_APP"
   heroku rollback -a "$HEROKU_APP" v<previous>
   heroku maintenance:off -a "$HEROKU_APP"
   ```

   Restoring discards every write made after the backup.
