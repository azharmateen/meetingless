"""
GitHub API client for fetching repository activity.
Fetches merged PRs, open PRs, new issues, review activity, and commits.
"""

from datetime import datetime
from typing import Any

import httpx


class GitHubClient:
    BASE_URL = "https://api.github.com"

    def __init__(self, token: str = ""):
        self.token = token
        self.headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if token:
            self.headers["Authorization"] = f"Bearer {token}"

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.BASE_URL,
            headers=self.headers,
            timeout=30.0,
        )

    async def get_repo_info(self, owner: str, repo: str) -> dict:
        """Verify a repo exists and return basic info."""
        async with self._client() as client:
            resp = await client.get(f"/repos/{owner}/{repo}")
            resp.raise_for_status()
            return resp.json()

    async def get_activity(self, owner: str, repo: str, since: datetime) -> dict[str, Any]:
        """Fetch all recent activity for a repository since the given time."""
        since_iso = since.strftime("%Y-%m-%dT%H:%M:%SZ")

        async with self._client() as client:
            # Fetch in parallel using gather-like pattern
            merged_prs = await self._get_merged_prs(client, owner, repo, since_iso)
            open_prs = await self._get_open_prs(client, owner, repo)
            new_issues = await self._get_new_issues(client, owner, repo, since_iso)
            commits = await self._get_commits(client, owner, repo, since_iso)
            reviews = await self._get_review_activity(client, owner, repo, merged_prs + open_prs)

        # Extract unique contributors
        contributors = set()
        for pr in merged_prs + open_prs:
            if pr.get("user"):
                contributors.add(pr["user"])
        for commit in commits:
            if commit.get("author"):
                contributors.add(commit["author"])
        for issue in new_issues:
            if issue.get("user"):
                contributors.add(issue["user"])

        has_activity = bool(merged_prs or open_prs or new_issues or commits)

        return {
            "merged_prs": merged_prs,
            "open_prs": open_prs,
            "new_issues": new_issues,
            "commits": commits,
            "reviews": reviews,
            "contributors": list(contributors),
            "has_activity": has_activity,
            "since": since_iso,
        }

    async def _get_merged_prs(self, client: httpx.AsyncClient, owner: str, repo: str, since: str) -> list[dict]:
        """Fetch recently merged pull requests."""
        try:
            resp = await client.get(
                f"/repos/{owner}/{repo}/pulls",
                params={"state": "closed", "sort": "updated", "direction": "desc", "per_page": 30},
            )
            resp.raise_for_status()
            prs = resp.json()

            merged = []
            for pr in prs:
                if pr.get("merged_at") and pr["merged_at"] >= since:
                    merged.append({
                        "number": pr["number"],
                        "title": pr["title"],
                        "user": pr["user"]["login"],
                        "merged_at": pr["merged_at"],
                        "url": pr["html_url"],
                        "body": (pr.get("body") or "")[:500],
                        "additions": pr.get("additions", 0),
                        "deletions": pr.get("deletions", 0),
                        "labels": [l["name"] for l in pr.get("labels", [])],
                    })
            return merged
        except Exception:
            return []

    async def _get_open_prs(self, client: httpx.AsyncClient, owner: str, repo: str) -> list[dict]:
        """Fetch currently open pull requests."""
        try:
            resp = await client.get(
                f"/repos/{owner}/{repo}/pulls",
                params={"state": "open", "sort": "updated", "direction": "desc", "per_page": 20},
            )
            resp.raise_for_status()
            prs = resp.json()

            return [
                {
                    "number": pr["number"],
                    "title": pr["title"],
                    "user": pr["user"]["login"],
                    "created_at": pr["created_at"],
                    "updated_at": pr["updated_at"],
                    "url": pr["html_url"],
                    "body": (pr.get("body") or "")[:500],
                    "draft": pr.get("draft", False),
                    "labels": [l["name"] for l in pr.get("labels", [])],
                    "review_status": "pending",
                }
                for pr in prs
            ]
        except Exception:
            return []

    async def _get_new_issues(self, client: httpx.AsyncClient, owner: str, repo: str, since: str) -> list[dict]:
        """Fetch issues created since the given time."""
        try:
            resp = await client.get(
                f"/repos/{owner}/{repo}/issues",
                params={"since": since, "state": "all", "sort": "created", "direction": "desc", "per_page": 30},
            )
            resp.raise_for_status()
            issues = resp.json()

            return [
                {
                    "number": issue["number"],
                    "title": issue["title"],
                    "user": issue["user"]["login"],
                    "state": issue["state"],
                    "created_at": issue["created_at"],
                    "url": issue["html_url"],
                    "body": (issue.get("body") or "")[:300],
                    "labels": [l["name"] for l in issue.get("labels", [])],
                }
                for issue in issues
                if "pull_request" not in issue  # Exclude PRs from issues endpoint
            ]
        except Exception:
            return []

    async def _get_commits(self, client: httpx.AsyncClient, owner: str, repo: str, since: str) -> list[dict]:
        """Fetch commits since the given time."""
        try:
            resp = await client.get(
                f"/repos/{owner}/{repo}/commits",
                params={"since": since, "per_page": 50},
            )
            resp.raise_for_status()
            commits = resp.json()

            return [
                {
                    "sha": commit["sha"][:7],
                    "message": commit["commit"]["message"].split("\n")[0],
                    "author": (commit.get("author") or {}).get("login", commit["commit"]["author"]["name"]),
                    "date": commit["commit"]["author"]["date"],
                    "url": commit["html_url"],
                }
                for commit in commits
            ]
        except Exception:
            return []

    async def _get_review_activity(self, client: httpx.AsyncClient, owner: str, repo: str, prs: list[dict]) -> list[dict]:
        """Fetch review activity for recent PRs."""
        reviews = []

        for pr in prs[:10]:  # Limit to avoid rate limits
            try:
                resp = await client.get(
                    f"/repos/{owner}/{repo}/pulls/{pr['number']}/reviews",
                    params={"per_page": 10},
                )
                if resp.status_code == 200:
                    for review in resp.json():
                        reviews.append({
                            "pr_number": pr["number"],
                            "pr_title": pr["title"],
                            "reviewer": review["user"]["login"],
                            "state": review["state"],
                            "submitted_at": review.get("submitted_at", ""),
                        })
            except Exception:
                continue

        return reviews
