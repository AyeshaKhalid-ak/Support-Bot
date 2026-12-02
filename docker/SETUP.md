# Asaar Platform — Local Dev Setup

Everything runs in Docker. **No AWS account needed** — DynamoDB Local replaces AWS DynamoDB.

| Service | URL | Purpose |
|---|---|---|
| React UI | http://localhost:5173 | Platform frontend |
| FastAPI | http://localhost:8000/api/docs | Swagger / API explorer |
| DynamoDB Local | localhost:8001 | Replaces AWS DynamoDB |
| MinIO | http://localhost:9001 | Local S3 |
| Postgres | localhost:5432 | pgvector / RAG |
| pgAdmin | http://localhost:5050 | Postgres UI |

---

## Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) installed and running
- A Slack bot token (`xoxb-...`) with **`channels:history`** scope
- A ClickUp API key

---

## Step 1 — Fill in your credentials

```bash
cd docker
cp .env.example .env
```

Open `.env` and replace these three values:

| Variable | Where to get it |
|---|---|
| `SLACK_BOT_TOKEN` | Slack app → OAuth & Permissions → Bot User OAuth Token |
| `SLACK_SIGNING_SECRET` | Slack app → Basic Information → Signing Secret |
| `CLICKUP_API_KEY` | ClickUp → Profile → Apps → API Token |

Everything else is pre-wired for local Docker and does not need to change.

---

## Step 2 — Start the stack

```bash
cd docker
docker compose up -d
```

First run takes 2–3 minutes (images download, npm installs, DB seeds).

Watch it come up:
```bash
docker compose logs -f
```

Ready when you see:
```
asaar-dynamo-init  | 🎉 Init complete.
asaar-platform-api | Application startup complete.
asaar-frontend     | Local:   http://localhost:5173/
```

---

## Step 3 — Open the app

Go to **http://localhost:5173**

**Login:**
- Email: `umair@craftbentsolutions.com`
- Password: `Asaar2024!`

---

## Daily workflow

```bash
# Start
docker compose up -d

# Stop (data preserved)
docker compose down

# Wipe everything and start fresh
docker compose down -v && docker compose up -d

# Follow specific service logs
docker compose logs -f platform-api
docker compose logs -f frontend
```

Code changes hot-reload — no rebuild needed.

---

## Change the admin password

```bash
docker compose exec platform-api python seed_users.py change_password umair@craftbentsolutions.com <new_password>
```

---

## How secrets work locally

`ASAAR_SECRETS_PROVIDER=local` (default in `.env`) means:

- The API reads `SLACK_BOT_TOKEN` and `CLICKUP_API_KEY` directly from env vars
- No AWS Secrets Manager is called
- Tokens are used at request time only — never stored in the database

When deploying to AWS later, flip `ASAAR_SECRETS_PROVIDER=aws` and store tokens in Secrets Manager. The code path switches automatically.

---

## File structure

```
docker/
├── docker-compose.yml      ← full local stack
├── .env.example            ← copy to .env and fill in tokens
├── .env                    ← your credentials (never commit)
├── Dockerfile.api          ← FastAPI container
├── SETUP.md                ← this file
├── init/
│   ├── 01_schema.sql       ← Postgres schema (runs automatically)
│   └── dynamo_init.py      ← creates DynamoDB table + seeds admin user
└── scripts/
    ├── upload_files.py     ← upload guides to MinIO
    └── embed_qa_pairs.py   ← generate RAG embeddings
```

---

## Architecture (local)

```
Browser
  └─► http://localhost:5173  (React / Vite dev server)
        └─► /api/* proxy ──► http://platform-api:8000  (FastAPI)
                                  ├─► DynamoDB Local  (users, tenants, bot toggle)
                                  ├─► Slack API       (read-only)
                                  └─► ClickUp API     (read-only)
```

---

## Security notes

- `.env` is in `.gitignore` — credentials never touch git
- Slack and ClickUp access is **read-only** — nothing is written to client workspaces
- MinIO buckets are private — no public access
- DynamoDB Local data is in-memory (`-inMemory` flag) — cleared on container restart
  - Change to `-dbPath /data` + add a volume if you want persistence across restarts
