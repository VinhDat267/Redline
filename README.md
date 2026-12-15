<img src="src/frontend/public/brand/redline-tile.svg" alt="" width="56" height="56">

# Redline

**AI-assisted contract review: compare drafts at the clause level, review every change, and ask grounded questions with cited sources.**

[![CI](https://github.com/VinhDat267/Redline/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/VinhDat267/Redline/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-009688)
![React 19](https://img.shields.io/badge/React-19-61DAFB)
![PostgreSQL + pgvector](https://img.shields.io/badge/PostgreSQL%2017-pgvector-4169E1)

**Live app:** [www.redlineai.me](https://www.redlineai.me)

![Redline's compare view. The old clause is on the left, with deleted words struck through in red; the new clause is on the right, with inserted words underlined in blue. The change queue is on the left and the AI review panel on the right.](docs/assets/readme/compare-view.png)

*Two drafts of a services agreement, compared clause by clause. In this change the deadline for notifying the customer of a security incident moves from 72 hours to ten business days. The contract is sample data.*

Redline is a full-stack web application for reviewing revisions of commercial
contracts. You upload two drafts of a contract, and Redline:

1. Parses them into structured blocks.
2. Finds every added, removed, and modified clause with a deterministic diff.
3. Drafts AI review notes for each change, using retrieval-augmented generation (RAG).
4. Answers questions about the contract, citing the exact source clauses.

A person always makes the final review decision. AI output stays a suggestion
and never overwrites parsed text, compare results, or decisions a reviewer has
made.

Redline is a personal project. I designed, built, and run it myself, from the
parser and diff engine to the React client and the production deployment.

## See it in action

[![A 10-second clip from the Redline film: the red pass rewrites clause 7.2, the change "twelve (12)" to "six (6)" months fills the frame, the change queue opens, and an AI draft note flags the lower liability cap.](docs/assets/readme/redline-film-preview.gif)](https://www.redlineai.me/film/redline.mp4)

[Watch the full 36-second film](https://www.redlineai.me/film/redline.mp4) (sound on). Music: "Slow Dive" by Alejandro Magaña, [Mixkit free licence](https://mixkit.co/license/#musicFree).

## Contents

- [Highlights](#highlights)
- [How it works](#how-it-works)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Testing and quality](#testing-and-quality)
- [Deployment](#deployment)
- [Project structure](#project-structure)
- [Troubleshooting](#troubleshooting)
- [Documentation](#documentation)
- [Author](#author)
- [License](#license)

## Highlights

| Area | What it does |
| --- | --- |
| Document parsing | Reads the body, headers, footers, footnotes, endnotes, and tables of DOCX files. Reads text from PDFs, and falls back to Tesseract OCR (English and Vietnamese) for scanned pages. |
| Clause-level compare | Shows added, removed, and modified clauses between two parsed drafts. The diff is deterministic, so the same drafts always give the same result. |
| AI review | Drafts review notes and risk levels for each change, one at a time or in background batches. Notes are grounded in RAG context from the contract. |
| Contract Q&A | Streaming chat over a single draft or a compare run. Every answer cites its sources and opens an evidence panel. Answers can be cancelled and retried. |
| Traceability | Links requirements and test cases to clauses, works out which tests a change affects, and suggests links with AI. |
| Reports | AI summaries, plus Markdown and DOCX export of compare and review results. |
| Collaboration | Projects with five member roles, invitation links that expire, an activity log, and live project updates over server-sent events. |
| Analytics | Metrics for each project and charts of review status. |

### Security

- Sessions use HttpOnly cookies with CSRF protection.
- Sign-in endpoints only accept JSON, and reject requests from browser origins that are not allowed.
- Login attempts and AI calls are rate-limited. The limits are stored in the database.
- Every project route checks the caller's role on the server. People outside a project get `404`, so the API does not reveal that the project exists.
- Avatars are only served to signed-in users. Stored upload paths are checked so they cannot point outside the upload folder.
- The backend container runs as a non-root user.
- In production, the interactive API docs (`/docs` and `/redoc`) are turned off.

## How it works

```text
Project -> Contract -> Upload drafts -> Parse -> Compare
        -> AI review -> Human review -> Contract Q&A
        -> Summary / Export -> Analytics
```

1. Create a project, then a contract inside it.
2. Upload two DOCX or PDF drafts of the contract.
3. Parse each draft into structured blocks.
4. Compare the two drafts to find added, removed, and modified clauses.
5. Generate AI review notes for the changes.
6. Review each change: set its status and add comments.
7. Ask questions about one draft, or about a compare run.
8. Export a summary report and check the project analytics.

### Where AI fits

Redline keeps facts from the documents separate from AI output:

| Source | Status |
| --- | --- |
| Parser output | Fact. Structured blocks read from the uploaded file. |
| Compare result | Fact. A deterministic list of clause changes. |
| AI review note | Suggestion only. |
| Human review | Final decision. Status and comments a reviewer has confirmed. |
| Contract Q&A answer | Generated text. It must cite parsed blocks or compare changes. |

AI never overwrites parser output, compare results, or a reviewer's decisions.

### Project roles

Each member of a project has one role. Each role in the table below can do
everything the roles above it can do. The backend enforces these roles.
Members whose role is too low get `403`.

| Role | Adds these permissions |
| --- | --- |
| `viewer` | Read contracts, drafts, compare results, obligations, compliance checks, and activity. Export compare reports. |
| `reviewer` | Set review status, comment on changes, generate AI review notes and summaries, and use contract chat. |
| `editor` | Create, edit, and delete contracts, drafts, obligations, compliance checks, and their links. Parse drafts and start compares. |
| `admin` | Invite and remove members, change their roles, and manage invitation links. Edit project details. |
| `owner` | Delete the project, and grant, change, or remove the `owner` role. A project always keeps at least one owner. |

New invitations give the `reviewer` role by default. They expire after 7 days.
To change this, set `REDLINE_INVITATION_TTL_DAYS`.

## Architecture

```mermaid
flowchart LR
    Browser["React + Vite client"] -- "cookie auth, CSRF, JSON / SSE" --> API["FastAPI backend"]
    API --> DB[("PostgreSQL 17 + pgvector")]
    API --> Storage["Upload storage<br/>local disk or S3-compatible"]
    API --> Parser["Parsers<br/>python-docx, PyMuPDF, Tesseract"]
    API --> AI["AI and RAG<br/>Gemini or OpenAI-compatible LLM<br/>embeddings + pgvector retrieval"]
```

- **PostgreSQL + pgvector** stores users, projects, contracts, drafts, parse
  and compare runs, review notes, chat sessions, and embeddings. Embeddings use
  a `halfvec(3072)` column with an HNSW cosine index.
- **Upload storage** is local disk during development. In production it is an
  S3-compatible bucket, because the hosting filesystem is wiped when the app
  restarts.
- **AI and RAG** call Gemini directly, or any OpenAI-compatible provider, and
  can fall back to a second provider. When no embedding API is configured,
  embeddings fall back to a local hash.

## Tech stack

| Layer | Tools |
| --- | --- |
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2, Alembic, Gunicorn + Uvicorn |
| Database | PostgreSQL 17, pgvector |
| Parsing | python-docx, PyMuPDF, pytesseract, Tesseract OCR |
| Frontend | React 19, React Router 7, Vite 7, Tailwind CSS 4, Recharts, lucide-react |
| AI | Gemini, OpenAI-compatible providers, Gemini embeddings |
| Storage | Local disk, Docker volume, S3-compatible object storage |
| Quality | Pytest, Vitest, Ruff, GitHub Actions |
| Hosting | Vercel (frontend), Heroku container stack (backend) |

## Getting started

### Run with Docker

This is the quickest way to run Redline. One command starts PostgreSQL, the
backend, and the frontend.

**You need:**

- Docker Desktop and Git.
- Optional: a Gemini API key, for the AI features.
- Optional: a Google OAuth Web Client ID, for Google sign-in.

**1. Create the env files.** Run this from the repository root:

```powershell
Copy-Item src/backend/.env.example src/backend/.env
Copy-Item src/frontend/.env.example src/frontend/.env
```

Parsing, compare, and review work without any API keys. The AI features need
`REDLINE_AI_GEMINI_API_KEY`.

**2. Start the stack:**

```powershell
docker compose up --build
```

| Service | URL |
| --- | --- |
| Frontend | `http://localhost:5173` |
| API docs (Swagger UI) | `http://localhost:8000/docs` |
| Health check | `http://localhost:8000/health` |

**3. Add demo accounts.** Run this in a second terminal:

```powershell
docker compose exec backend python -m app.seed
```

Sign in as `vinh@example.com` with the password `redline123`, or create a new
account from the sign-up page. To see the other demo accounts, open
`src/backend/app/seed.py`.

### Run for development

Run the backend and frontend on your machine, with only PostgreSQL in Docker.

**Backend:**

```powershell
docker compose up -d postgres
cd src/backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .[dev]
Copy-Item .env.example .env
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m app.seed
.\.venv\Scripts\python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**Frontend:**

```powershell
cd src/frontend
npm install
npm run dev
```

### Sample contracts

A script builds realistic sample contracts to try Redline with: MSA and SOW
drafts in two versions, and a security addendum PDF for testing OCR.

```powershell
.\src\backend\.venv\Scripts\python docs/demo/full-system-demo/scripts/build_full_demo_fixtures.py
```

The files are written to `output/full-system-demo/fixtures/`. Git ignores this
folder. For a full walkthrough, see `docs/demo/full-system-demo/README.md`.

## Configuration

### Backend

The backend reads its settings from `src/backend/.env`. Every variable starts
with `REDLINE_`. The full list, with comments, is in
`src/backend/.env.example`. These are the main ones:

| Variable | When it is needed | Notes |
| --- | --- | --- |
| `REDLINE_DATABASE_URL` | Unless `DATABASE_URL` is set | PostgreSQL URL; Docker Compose sets it for the containers. When unset, the backend falls back to `DATABASE_URL` (such as Heroku Postgres) and normalises `postgres://` or `postgresql://` to `postgresql+psycopg://`. |
| `REDLINE_ENVIRONMENT` | Always | `local` for development. `production` or `staging` when deployed. Local values are rejected on hosting platforms, for example when Heroku sets `DYNO`. |
| `REDLINE_AUTH_SECRET` | Outside local development | A random value of 32 or more characters. |
| `REDLINE_CORS_ORIGINS` | Always | The exact browser origins that may call the API with cookies. |
| `REDLINE_UPLOAD_STORAGE_BACKEND` | Always | `local`, `persistent-local`, `ephemeral-demo`, or `object`. |
| `REDLINE_OBJECT_STORAGE_*` | When storage is `object` | Endpoint, bucket, region, and access keys for the S3-compatible bucket. |
| `REDLINE_AUTH_COOKIE_SAMESITE` | Optional | `lax` by default. Use `none`, together with `REDLINE_AUTH_COOKIE_SECURE=true`, only when the frontend and the API are on different sites. |
| `REDLINE_TRUSTED_PROXY_HOPS` | When deployed | Set to `1` on Heroku, so rate limits see the real client IP. Defaults to `0`. |
| `REDLINE_GOOGLE_CLIENT_ID` | Optional | Turns on Google sign-in. |
| `REDLINE_AI_GEMINI_API_KEY` | Optional | Turns on AI review, AI summaries, AI link suggestions, and the LLM-written chat answers. |
| `REDLINE_AI_GEMINI_MODEL` | Optional | Defaults to `gemini-3.1-flash-lite`. |
| `REDLINE_AI_FALLBACK_PROVIDER` | Optional | `gemini`, `openai`, or `openai_fallback`. Empty, the default, turns the fallback off. |
| `REDLINE_RAG_EMBEDDING_PROVIDER` | Optional | `openai_compatible` calls the embedding API (Gemini in the template). When the variable is unset, the code uses `local-hash`, which makes no network calls. |
| `REDLINE_INVITATION_TTL_DAYS` | Optional | How many days an invitation link stays valid. Defaults to `7`. |

To generate an auth secret:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### Frontend

The frontend reads its settings from `src/frontend/.env`. The template is
`src/frontend/.env.example`.

| Variable | Notes |
| --- | --- |
| `VITE_API_BASE_URL` | The backend URL. For local development: `http://127.0.0.1:8000`. |
| `VITE_GOOGLE_CLIENT_ID` | Must match `REDLINE_GOOGLE_CLIENT_ID` for Google sign-in to work. |
| `VITE_CONTRACT_CHAT_STREAMING_ENABLED` | Set to `false` to send Contract Q&A answers as plain JSON instead of streaming them. |

## Testing and quality

GitHub Actions runs these checks on every push and pull request. Changes are
merged only after all four jobs pass.

| Job | What it checks |
| --- | --- |
| Backend tests | Ruff lint and the full Pytest suite on SQLite. |
| Backend tests (Postgres) | The same Pytest suite on PostgreSQL 17 + pgvector. |
| Postgres migration smoke | Runs every Alembic migration on a fresh PostgreSQL + pgvector database, then checks RAG health. |
| Frontend tests and build | The full Vitest suite and the production build. |

To run the same checks on your machine:

```powershell
# Backend: lint and tests (SQLite)
cd src/backend
.\.venv\Scripts\python -m ruff check app tests
.\.venv\Scripts\python -m pytest tests -q

# Backend tests on PostgreSQL. Each test uses its own temporary schema.
$env:REDLINE_TEST_DATABASE_URL = "postgresql+psycopg://redline:redline@127.0.0.1:5432/redline"
.\.venv\Scripts\python -m pytest tests -q
Remove-Item Env:REDLINE_TEST_DATABASE_URL

# Check that the models and the migrations match
.\.venv\Scripts\python -m alembic check

# Frontend: tests and production build
cd ../frontend
npm run test -- --run
npm run build
npm audit --omit=dev
```

With the Docker stack running, these commands check its health:

```powershell
Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/health
docker compose exec backend python -m app.parser_admin pdf-ocr-health --strict
docker compose exec backend python -m app.rag_admin health --strict
```

## Deployment

The live app is deployed like this:

| Part | Host | How it is deployed |
| --- | --- | --- |
| Frontend | Vercel | Built from `src/frontend` on every push to `main`. |
| Backend | Heroku, container stack | A `git subtree split` of `src/backend` is pushed to Heroku. The release phase runs `alembic upgrade head`. |
| Database | Heroku Postgres with pgvector | Back it up before any release that includes a migration. |
| Uploads | S3-compatible object storage | Use `REDLINE_UPLOAD_STORAGE_BACKEND=object`. |

`docs/deploy/heroku-backend.md` is the backend runbook: preflight checks,
backup, release, checks after the release, and rollback.

Production settings to check:

- `REDLINE_ENVIRONMENT=production`. Use a unique `REDLINE_AUTH_SECRET`.
- `REDLINE_CORS_ORIGINS` must be the exact HTTPS origin of the frontend. Do not
  use a wildcard origin, because the API uses cookie auth.
- `REDLINE_TRUSTED_PROXY_HOPS=1` on Heroku.
- Keep `REDLINE_AUTH_COOKIE_SAMESITE=lax` when the frontend and the API share
  a registrable domain (for example `www.example.com` and `api.example.com`).
  If they are on different sites (for example `*.vercel.app` and
  `*.herokuapp.com`), set `REDLINE_AUTH_COOKIE_SAMESITE=none` and
  `REDLINE_AUTH_COOKIE_SECURE=true`.
- On Vercel, set `VITE_API_BASE_URL` to the public API URL. Set
  `VITE_GOOGLE_CLIENT_ID` only if Google sign-in is on.

## Project structure

```text
.
|-- compose.yml                 # Local stack: PostgreSQL + backend + frontend
|-- .github/workflows/ci.yml    # CI pipeline
|-- docs/
|   |-- deploy/                 # Backend deploy runbook and preflight SQL
|   |-- demo/full-system-demo/  # Sample contracts and walkthrough
|   `-- testing/                # Test plans and regression guides
`-- src/
    |-- backend/                # FastAPI app, Alembic migrations, tests, Dockerfile
    `-- frontend/               # React client, Vitest tests, Dockerfile
```

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| The frontend shows `Failed to fetch` | The backend is not running, `VITE_API_BASE_URL` is wrong, or the origin is not in `REDLINE_CORS_ORIGINS` | Check `/health` and the frontend `.env`. |
| The Google sign-in button says it is unavailable | A Google client ID is missing | Set both `VITE_GOOGLE_CLIENT_ID` and `REDLINE_GOOGLE_CLIENT_ID`. |
| Google rejects the token | The origin is not allowed for the OAuth client | Add your frontend origin in Google Cloud Console. |
| AI features return a provider error | The Gemini API key is missing or invalid, or its quota is used up | Check `REDLINE_AI_GEMINI_API_KEY` and the provider quota. |
| PDF OCR fails | Tesseract or its language packs are missing | Use Docker, or install the `eng` and `vie` language packs. |
| Uploaded files are gone after a restart | The host filesystem is wiped on restart | Use `REDLINE_UPLOAD_STORAGE_BACKEND=object`. |
| Sign-in works, but the next request returns `401` | The frontend and the API are on different sites while the cookie uses `SameSite=Lax` | Set `REDLINE_AUTH_COOKIE_SAMESITE=none` and `REDLINE_AUTH_COOKIE_SECURE=true`. |
| The backend exits with `REDLINE_ENVIRONMENT=local is only for local development` | The app was deployed without setting the environment | Set `REDLINE_ENVIRONMENT=production` on the host. |
| An Alembic migration fails on your machine | PostgreSQL is not running | Run `docker compose up -d postgres`, then run the migration again. |

## Documentation

| Document | What it covers |
| --- | --- |
| `docs/deploy/heroku-backend.md` | Backend deploy runbook, with `heroku-preflight.sql` |
| `docs/demo/full-system-demo/README.md` | Sample contracts and a full walkthrough of the app |
| `docs/testing/README.md` | Index of the testing guides |
| `docs/testing/tutorial-redline-e2e-full-pass.md` | A manual test of the whole app, step by step |
| `docs/testing/reference-system-map.md` | Ports, commands, routes, and test files |
| `docs/testing/how-to-run-full-regression.md` | How to run the automated and manual regression tests |
| `docs/testing/explanation-testing-model-and-truth-boundaries.md` | How the tests keep document facts separate from AI output |

## Author

Redline is built and maintained by **Nguyễn Đạt Vinh**
([@VinhDat267](https://github.com/VinhDat267)).

Bug reports and suggestions are welcome as
[GitHub issues](https://github.com/VinhDat267/Redline/issues).

## License

This repository has no open-source license. All rights are reserved. To use
the code beyond viewing it on GitHub, contact the author.
