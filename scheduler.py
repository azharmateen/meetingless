"""
APScheduler-based scheduler for running daily digest generation.
"""

import asyncio
from datetime import datetime
from typing import Callable, Awaitable

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger


class DigestScheduler:
    def __init__(self):
        self.scheduler = AsyncIOScheduler()
        self._jobs: dict[str, str] = {}  # repo_key -> job_id

    def start(self):
        """Start the scheduler."""
        if not self.scheduler.running:
            self.scheduler.start()

    def stop(self):
        """Stop the scheduler."""
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    def schedule_digest(
        self,
        repo_key: str,
        schedule_time: str,
        callback: Callable[[str], Awaitable[None]],
    ):
        """
        Schedule a daily digest for a repository.

        Args:
            repo_key: "owner/repo" string
            schedule_time: "HH:MM" format (24-hour, UTC)
            callback: async function to call with repo_key
        """
        # Remove existing job if any
        self.remove_digest(repo_key)

        # Parse time
        try:
            parts = schedule_time.split(":")
            hour = int(parts[0])
            minute = int(parts[1]) if len(parts) > 1 else 0
        except (ValueError, IndexError):
            hour, minute = 9, 0

        # Create a wrapper that handles the async callback
        async def run_digest():
            try:
                await callback(repo_key)
            except Exception as e:
                print(f"[scheduler] Digest failed for {repo_key}: {e}")

        def sync_wrapper():
            loop = asyncio.get_event_loop()
            if loop.is_running():
                asyncio.ensure_future(run_digest())
            else:
                loop.run_until_complete(run_digest())

        job = self.scheduler.add_job(
            sync_wrapper,
            trigger=CronTrigger(hour=hour, minute=minute),
            id=f"digest_{repo_key}",
            name=f"Daily digest for {repo_key}",
            replace_existing=True,
        )

        self._jobs[repo_key] = job.id

    def remove_digest(self, repo_key: str):
        """Remove a scheduled digest."""
        job_id = self._jobs.pop(repo_key, None)
        if job_id:
            try:
                self.scheduler.remove_job(job_id)
            except Exception:
                pass

    def list_scheduled(self) -> list[dict]:
        """List all scheduled digests."""
        jobs = []
        for repo_key, job_id in self._jobs.items():
            job = self.scheduler.get_job(job_id)
            if job:
                jobs.append({
                    "repo": repo_key,
                    "job_id": job_id,
                    "next_run": str(job.next_run_time) if job.next_run_time else None,
                })
        return jobs
