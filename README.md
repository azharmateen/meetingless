# meetingless

[![Built with Claude Code](https://img.shields.io/badge/Built%20with-Claude%20Code-blue?logo=anthropic&logoColor=white)](https://claude.ai/code)


**GitHub activity to async standup generator.** Kill your daily standup meetings. Get AI-generated digests posted to Slack instead.

```
Your GitHub activity → AI-powered standup digest → Slack (or dashboard)
```

Every claim backed by a direct link. Zero hallucination. Zero meetings.

---

## Demo

```
Daily Digest: acme/backend
Since 2026-03-23T09:00:00Z

## @sarah
**Done:**
- Merged #412 Add rate limiting middleware (github.com/acme/backend/pull/412)
- Merged #408 Fix N+1 query in user list endpoint (github.com/acme/backend/pull/408)

**In Progress:**
- Working on #415 Migrate auth to OAuth2 (draft) (github.com/acme/backend/pull/415)

## @mike
**Done:**
- Merged #410 Add Stripe webhook handler (github.com/acme/backend/pull/410)

**Blockers:**
- PR #405 has been open for 5 days with no reviews
```

---

## Quickstart

```bash
# Clone and install
git clone https://github.com/yourname/meetingless.git
cd meetingless
pip install -r requirements.txt

# Configure
cp .env.example .env
# Edit .env with your GitHub token, OpenAI key, and Slack webhook

# Run
python app.py

# Open dashboard
open http://localhost:8000
```

---

## Features

- **AI-powered digests** -- turns raw GitHub activity into a structured standup format (Done / In Progress / Blockers)
- **Every claim linked** -- no hallucination; every line references a real PR, issue, or commit
- **Slack integration** -- posts formatted digests via incoming webhook
- **Scheduled delivery** -- APScheduler runs digests daily at your configured time (UTC)
- **GitHub webhooks** -- receives push/PR/issue events for real-time awareness
- **Web dashboard** -- connect repos, view digests, trigger manual generation
- **Fallback mode** -- works without OpenAI key using rule-based digest generation
- **Per-contributor breakdown** -- activity grouped by team member automatically

---

## Architecture

```
GitHub API ──> [github_client.py] ──> Raw Activity Data
                                            │
                                            v
                                   [digest_generator.py]
                                     Aggregate by contributor
                                     Call LLM with activity data
                                            │
                                            v
                                      Standup Digest
                                     /             \
                            [Slack Webhook]    [Web Dashboard]
                                               (FastAPI + Jinja2)

[scheduler.py] ── APScheduler cron ── triggers daily at configured time
[app.py] ── FastAPI routes ── /api/connect, /api/digest, /api/webhook/github
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/` | Dashboard |
| `POST` | `/api/connect` | Connect a repo `{owner, repo, slack_channel, schedule_time}` |
| `DELETE` | `/api/disconnect/{owner}/{repo}` | Disconnect a repo |
| `GET` | `/api/digest/{owner}/{repo}?hours=24` | Generate digest (JSON) |
| `GET` | `/api/digest/{owner}/{repo}/view` | Generate digest (HTML) |
| `POST` | `/api/digest/{owner}/{repo}/slack` | Generate + post to Slack |
| `GET` | `/api/digests?repo=&limit=20` | List recent digests |
| `POST` | `/api/webhook/github` | GitHub webhook receiver |

---

## Configuration

Environment variables (`.env`):

| Variable | Required | Description |
|----------|----------|-------------|
| `GITHUB_TOKEN` | Yes | GitHub personal access token (repo scope) |
| `OPENAI_API_KEY` | No | OpenAI key for AI digests (falls back to simple format) |
| `SLACK_WEBHOOK_URL` | No | Slack incoming webhook for posting digests |
| `PORT` | No | Server port (default: 8000) |

---

## License

MIT License. See [LICENSE](./LICENSE).
