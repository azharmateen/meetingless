"""
Digest generator: aggregates GitHub activity per contributor
and uses an LLM to produce a human-readable standup digest.
"""

from typing import Any
from openai import AsyncOpenAI


class DigestGenerator:
    def __init__(self, api_key: str = ""):
        self.api_key = api_key

    async def generate(self, owner: str, repo: str, activity: dict[str, Any]) -> str:
        """Generate a standup digest from GitHub activity data."""
        # Aggregate activity by contributor
        per_contributor = self._aggregate_by_contributor(activity)

        # Build the prompt
        prompt = self._build_prompt(owner, repo, activity, per_contributor)

        # Call LLM
        if not self.api_key:
            # Fallback: generate a simple text digest without LLM
            return self._generate_simple_digest(owner, repo, activity, per_contributor)

        client = AsyncOpenAI(api_key=self.api_key)

        response = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a concise technical writer generating async standup digests "
                        "from GitHub activity data. Every claim must link to the relevant "
                        "GitHub PR, issue, or commit. Use markdown formatting. "
                        "Organize by contributor. Be specific about what changed."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
            max_tokens=2000,
        )

        return response.choices[0].message.content

    def _aggregate_by_contributor(self, activity: dict[str, Any]) -> dict[str, dict]:
        """Group all activity by contributor."""
        contributors: dict[str, dict] = {}

        def ensure_contributor(name: str):
            if name not in contributors:
                contributors[name] = {
                    "merged_prs": [],
                    "open_prs": [],
                    "commits": [],
                    "issues_opened": [],
                    "reviews_given": [],
                }

        for pr in activity.get("merged_prs", []):
            user = pr.get("user", "unknown")
            ensure_contributor(user)
            contributors[user]["merged_prs"].append(pr)

        for pr in activity.get("open_prs", []):
            user = pr.get("user", "unknown")
            ensure_contributor(user)
            contributors[user]["open_prs"].append(pr)

        for commit in activity.get("commits", []):
            author = commit.get("author", "unknown")
            ensure_contributor(author)
            contributors[author]["commits"].append(commit)

        for issue in activity.get("new_issues", []):
            user = issue.get("user", "unknown")
            ensure_contributor(user)
            contributors[user]["issues_opened"].append(issue)

        for review in activity.get("reviews", []):
            reviewer = review.get("reviewer", "unknown")
            ensure_contributor(reviewer)
            contributors[reviewer]["reviews_given"].append(review)

        return contributors

    def _build_prompt(self, owner: str, repo: str, activity: dict, per_contributor: dict) -> str:
        """Build the LLM prompt from activity data."""
        lines = [
            f"Generate a daily standup digest for **{owner}/{repo}**.",
            f"Period: since {activity.get('since', 'last 24 hours')}",
            "",
            "For each contributor, produce three sections:",
            "1. **Done** - What was completed (merged PRs, closed issues)",
            "2. **In Progress** - What's being worked on (open PRs, recent commits)",
            "3. **Blockers/Risks** - Stale PRs, issues needing attention",
            "",
            "Every item MUST include a clickable link.",
            "",
            "---",
            "",
            "Activity data by contributor:",
            "",
        ]

        for contributor, data in per_contributor.items():
            lines.append(f"### {contributor}")

            if data["merged_prs"]:
                lines.append("Merged PRs:")
                for pr in data["merged_prs"]:
                    lines.append(f"  - #{pr['number']} {pr['title']} ({pr['url']})")

            if data["open_prs"]:
                lines.append("Open PRs:")
                for pr in data["open_prs"]:
                    draft = " [DRAFT]" if pr.get("draft") else ""
                    lines.append(f"  - #{pr['number']} {pr['title']}{draft} ({pr['url']})")

            if data["commits"]:
                lines.append(f"Commits ({len(data['commits'])} total):")
                for commit in data["commits"][:10]:
                    lines.append(f"  - {commit['sha']} {commit['message']} ({commit['url']})")

            if data["issues_opened"]:
                lines.append("Issues opened:")
                for issue in data["issues_opened"]:
                    lines.append(f"  - #{issue['number']} {issue['title']} [{issue['state']}] ({issue['url']})")

            if data["reviews_given"]:
                lines.append("Reviews given:")
                for review in data["reviews_given"]:
                    lines.append(f"  - PR #{review['pr_number']} ({review['state']})")

            lines.append("")

        return "\n".join(lines)

    def _generate_simple_digest(self, owner: str, repo: str, activity: dict, per_contributor: dict) -> str:
        """Generate a simple digest without an LLM (fallback)."""
        lines = [
            f"# Daily Digest: {owner}/{repo}",
            f"*Since {activity.get('since', 'last 24 hours')}*",
            "",
        ]

        stats = {
            "merged_prs": len(activity.get("merged_prs", [])),
            "open_prs": len(activity.get("open_prs", [])),
            "new_issues": len(activity.get("new_issues", [])),
            "commits": len(activity.get("commits", [])),
            "contributors": len(per_contributor),
        }

        lines.append(f"**{stats['contributors']}** contributors | "
                      f"**{stats['merged_prs']}** PRs merged | "
                      f"**{stats['open_prs']}** PRs open | "
                      f"**{stats['commits']}** commits | "
                      f"**{stats['new_issues']}** new issues")
        lines.append("")

        for contributor, data in per_contributor.items():
            lines.append(f"## {contributor}")
            lines.append("")

            if data["merged_prs"]:
                lines.append("**Done:**")
                for pr in data["merged_prs"]:
                    lines.append(f"- Merged [#{pr['number']} {pr['title']}]({pr['url']})")
                lines.append("")

            if data["open_prs"] or data["commits"]:
                lines.append("**In Progress:**")
                for pr in data["open_prs"]:
                    draft = " (draft)" if pr.get("draft") else ""
                    lines.append(f"- Working on [#{pr['number']} {pr['title']}]({pr['url']}){draft}")
                if data["commits"] and not data["open_prs"]:
                    lines.append(f"- {len(data['commits'])} commit(s) pushed")
                lines.append("")

            if data["issues_opened"]:
                lines.append("**Issues:**")
                for issue in data["issues_opened"]:
                    lines.append(f"- [{issue['state'].upper()}] [#{issue['number']} {issue['title']}]({issue['url']})")
                lines.append("")

        return "\n".join(lines)
