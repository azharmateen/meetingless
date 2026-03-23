"""
meetingless - GitHub activity to async standup generator.
Replaces daily standups with AI-generated digests from GitHub activity.
"""

import os
import json
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from github_client import GitHubClient
from digest_generator import DigestGenerator
from slack_poster import SlackPoster
from scheduler import DigestScheduler

load_dotenv()

app = FastAPI(title="meetingless", description="GitHub activity to async standup generator")

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

# In-memory store (swap for a database in production)
REPOS_STORE: dict[str, dict] = {}
DIGESTS_STORE: list[dict] = []

# Clients
github = GitHubClient(token=os.getenv("GITHUB_TOKEN", ""))
digest_gen = DigestGenerator(api_key=os.getenv("OPENAI_API_KEY", ""))
slack = SlackPoster(webhook_url=os.getenv("SLACK_WEBHOOK_URL", ""))
scheduler = DigestScheduler()


@app.on_event("startup")
async def startup():
    """Load saved repos and start the scheduler."""
    config_path = BASE_DIR / "repos.json"
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text())
            REPOS_STORE.update(data)
        except Exception:
            pass

    # Schedule digests for all repos
    for repo_key, repo_config in REPOS_STORE.items():
        schedule_time = repo_config.get("schedule_time", "09:00")
        scheduler.schedule_digest(repo_key, schedule_time, _run_digest)

    scheduler.start()


@app.on_event("shutdown")
async def shutdown():
    """Persist repos and stop the scheduler."""
    config_path = BASE_DIR / "repos.json"
    config_path.write_text(json.dumps(REPOS_STORE, indent=2))
    scheduler.stop()


# ─── Dashboard ───────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    """Main dashboard showing connected repos and recent digests."""
    return templates.TemplateResponse("index.html", {
        "request": request,
        "repos": REPOS_STORE,
        "digests": DIGESTS_STORE[-20:],
        "now": datetime.utcnow(),
    })


# ─── API: Connect a repository ───────────────────────────────────────

@app.post("/api/connect")
async def connect_repo(request: Request):
    """Connect a GitHub repository for digest generation."""
    body = await request.json()
    owner = body.get("owner", "").strip()
    repo = body.get("repo", "").strip()
    slack_channel = body.get("slack_channel", "").strip()
    schedule_time = body.get("schedule_time", "09:00").strip()

    if not owner or not repo:
        raise HTTPException(status_code=400, detail="owner and repo are required")

    # Verify repo exists
    try:
        await github.get_repo_info(owner, repo)
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Repository not found: {e}")

    repo_key = f"{owner}/{repo}"
    REPOS_STORE[repo_key] = {
        "owner": owner,
        "repo": repo,
        "slack_channel": slack_channel,
        "schedule_time": schedule_time,
        "connected_at": datetime.utcnow().isoformat(),
        "last_digest": None,
    }

    # Schedule daily digest
    scheduler.schedule_digest(repo_key, schedule_time, _run_digest)

    return {"status": "connected", "repo": repo_key}


@app.delete("/api/disconnect/{owner}/{repo}")
async def disconnect_repo(owner: str, repo: str):
    """Disconnect a repository."""
    repo_key = f"{owner}/{repo}"
    if repo_key in REPOS_STORE:
        del REPOS_STORE[repo_key]
        scheduler.remove_digest(repo_key)
        return {"status": "disconnected", "repo": repo_key}
    raise HTTPException(status_code=404, detail="Repo not connected")


# ─── API: Generate digest ────────────────────────────────────────────

@app.get("/api/digest/{owner}/{repo}")
async def generate_digest(owner: str, repo: str, hours: int = 24):
    """Generate a digest for a repository's recent activity."""
    since = datetime.utcnow() - timedelta(hours=hours)

    try:
        activity = await github.get_activity(owner, repo, since)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"GitHub API error: {e}")

    if not activity["has_activity"]:
        return {
            "repo": f"{owner}/{repo}",
            "period_hours": hours,
            "digest": "No activity in this period.",
            "activity_summary": activity,
        }

    try:
        digest = await digest_gen.generate(owner, repo, activity)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"LLM error: {e}")

    digest_entry = {
        "repo": f"{owner}/{repo}",
        "generated_at": datetime.utcnow().isoformat(),
        "period_hours": hours,
        "digest_text": digest,
        "stats": {
            "merged_prs": len(activity.get("merged_prs", [])),
            "open_prs": len(activity.get("open_prs", [])),
            "new_issues": len(activity.get("new_issues", [])),
            "commits": len(activity.get("commits", [])),
            "contributors": len(activity.get("contributors", set())),
        },
    }
    DIGESTS_STORE.append(digest_entry)

    # Update last digest time
    repo_key = f"{owner}/{repo}"
    if repo_key in REPOS_STORE:
        REPOS_STORE[repo_key]["last_digest"] = datetime.utcnow().isoformat()

    return digest_entry


@app.get("/api/digest/{owner}/{repo}/view", response_class=HTMLResponse)
async def view_digest(request: Request, owner: str, repo: str, hours: int = 24):
    """View the digest in a pretty HTML format."""
    result = await generate_digest(owner, repo, hours)

    return templates.TemplateResponse("digest.html", {
        "request": request,
        "digest": result,
        "repo": f"{owner}/{repo}",
    })


# ─── API: Post to Slack ─────────────────────────────────────────────

@app.post("/api/digest/{owner}/{repo}/slack")
async def post_digest_to_slack(owner: str, repo: str, hours: int = 24):
    """Generate a digest and post it to Slack."""
    result = await generate_digest(owner, repo, hours)

    if not slack.is_configured():
        raise HTTPException(status_code=400, detail="Slack webhook not configured. Set SLACK_WEBHOOK_URL.")

    try:
        await slack.post_digest(f"{owner}/{repo}", result["digest_text"], result.get("stats", {}))
        return {"status": "posted", "repo": f"{owner}/{repo}"}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Slack error: {e}")


# ─── Webhook: GitHub push events ─────────────────────────────────────

@app.post("/api/webhook/github")
async def github_webhook(request: Request, background_tasks: BackgroundTasks):
    """Receive GitHub webhook events.
    Currently handles: push, pull_request, issues.
    Triggers an immediate mini-digest for the event.
    """
    event_type = request.headers.get("X-GitHub-Event", "unknown")
    body = await request.json()

    repo_full_name = body.get("repository", {}).get("full_name", "")

    if repo_full_name not in REPOS_STORE:
        return {"status": "ignored", "reason": "repo not connected"}

    # For significant events, queue a background digest update
    significant_events = {"push", "pull_request", "issues"}
    if event_type in significant_events:
        background_tasks.add_task(_log_webhook_event, event_type, repo_full_name, body)

    return {"status": "received", "event": event_type, "repo": repo_full_name}


# ─── API: List digests ───────────────────────────────────────────────

@app.get("/api/digests")
async def list_digests(repo: str = None, limit: int = 20):
    """List recent digests, optionally filtered by repo."""
    results = DIGESTS_STORE
    if repo:
        results = [d for d in results if d["repo"] == repo]
    return results[-limit:]


# ─── Internal helpers ─────────────────────────────────────────────────

async def _run_digest(repo_key: str):
    """Background task: generate and post a digest."""
    parts = repo_key.split("/")
    if len(parts) != 2:
        return

    owner, repo = parts
    try:
        result = await generate_digest(owner, repo)
        if slack.is_configured():
            await slack.post_digest(repo_key, result.get("digest_text", ""), result.get("stats", {}))
    except Exception as e:
        print(f"[meetingless] Digest failed for {repo_key}: {e}")


async def _log_webhook_event(event_type: str, repo: str, body: dict):
    """Log a webhook event for potential real-time digest updates."""
    timestamp = datetime.utcnow().isoformat()
    print(f"[meetingless] {timestamp} webhook: {event_type} on {repo}")


# ─── Entry point ─────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("app:app", host="0.0.0.0", port=port, reload=True)
