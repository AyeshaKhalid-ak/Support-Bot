# Support-Bot — Asaar Medical AI Support Bot

Support bot by **Craftbent Solutions (CBS)** for Asaar Medical.

The bot lives in Slack and reads every incoming message. Using past Slack history, the SOPs and guides, and the ClickUp space, it:

- guides users to do things the right way, based on the guides;
- tells users the status of an issue, based on ClickUp;
- finds open issues and update requests that got missed in chat and creates them in ClickUp.

It also has a dashboard that shows the full data set from all sources, with inputs and outputs, so the work stays transparent and easy to manage.

![Architecture](asaar_bot_architecture.svg)

## Repository layout

| Path | What it is |
|---|---|
| `api/` | FastAPI backend (auth, bot, Slack, ClickUp, guides, sentinel, websockets) |
| `frontend/` | React + Vite + Tailwind dashboard |
| `lambda/` | AWS Lambda functions (ingestion, pipeline, dispatcher, feedback, keepalive) |
| `docker/` | Local dev stack: Postgres/pgvector, DynamoDB Local, MinIO, pgAdmin, API |
| `deploy/` | ECS task definition, CloudWatch alarms, secrets bootstrap |
| `scripts/` | AWS setup, migrations, golden replay, rclone sync |
| `guides/`, `files/`, `*.docx`, `*.pdf`, `*.xlsx` | SOPs, user guides, specs, plans and trackers |
| `.github/workflows/` | CI/CD: deploy to Lambda and ECS |

## Quick start (local, Docker)

Prerequisites: [Docker Desktop](https://www.docker.com/products/docker-desktop/), a Slack bot token (`xoxb-…`) with `channels:history`, and a ClickUp API key.

```bash
git clone https://github.com/AyeshaKhalid-ak/Support-Bot.git
cd Support-Bot/docker
cp .env.example .env      # then fill in your real values
docker compose up -d
docker compose logs -f
```

| Service | URL |
|---|---|
| React UI | http://localhost:5173 |
| FastAPI docs | http://localhost:8000/api/docs |
| DynamoDB Local | localhost:8001 |
| MinIO console | http://localhost:9001 |
| Postgres | localhost:5432 |
| pgAdmin | http://localhost:5050 |

Full step-by-step guide: [docker/SETUP.md](docker/SETUP.md).

## Running without Docker

**Backend**

```bash
cd api
python -m venv .venv
.venv\Scripts\activate        # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

**Frontend**

```bash
cd frontend
npm install
npm run dev
```

**Tests**

```bash
cd api
pytest
```

## Configuration

Copy `.env.example` (root) or `docker/.env.example` to `.env` and fill in:

| Variable | Where to get it |
|---|---|
| `SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET` | Slack app settings |
| `CLICKUP_API_KEY` | ClickUp → Profile → Apps |
| `ANTHROPIC_API_KEY` | Anthropic Console |
| `VOYAGE_API_KEY` | Voyage AI dashboard (embeddings) |
| `ASAAR_JWT_SECRET`, DB/MinIO passwords | Choose strong random values |

**Never commit `.env`.** It is already in `.gitignore`.

## Deployment (GitHub Actions)

The workflows in `.github/workflows/` deploy to AWS on every push to `main` (production) or `staging`. Before they can succeed, add these in **GitHub → Settings → Secrets and variables → Actions**:

- `AWS_ACCESS_KEY_ID`
- `AWS_SECRET_ACCESS_KEY`

For production secrets in AWS, see `deploy/secrets/bootstrap-secrets.sh` and `scripts/aws_setup.sh`.

## Notes

- Database dumps (`Claude outputs/db-backup-*.sql`) are kept out of git on purpose because they contain real customer messages.
- `CLAUDE.md` has project context for Claude Code.
