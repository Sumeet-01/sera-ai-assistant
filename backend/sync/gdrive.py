"""
S.E.R.A. OS — Google Drive Sync
rclone-based file synchronization for cloud backups.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Optional

from loguru import logger

from backend.core.config import settings


# ── Sync paths ───────────────────────────────────────────────────────────────

SYNC_DIRS = {
    "memory_backups": "data/memory",
    "embeddings": "data/embeddings",
    "conversations": "data/conversations",
    "logs": "logs",
    "workflows": "data/workflows",
    "media": "data/media",
    "knowledge": "data/knowledge",
}


class GDriveSync:
    """Google Drive synchronization via rclone."""

    def __init__(self):
        self.remote_name = "sera_gdrive"
        self.remote_path = settings.gdrive_sync_path
        self._rclone_available = False
        self._check_rclone()

    def _check_rclone(self):
        """Check if rclone is installed and configured."""
        try:
            import shutil
            self._rclone_available = shutil.which("rclone") is not None
            if not self._rclone_available:
                logger.info("rclone not found. Google Drive sync disabled.")
                logger.info("Install: brew install rclone && rclone config")
        except Exception:
            self._rclone_available = False

    async def sync_to_cloud(self, local_dir: str, remote_subdir: str) -> str:
        """Sync a local directory to Google Drive."""
        if not self._rclone_available or not settings.gdrive_sync_enabled:
            return "Google Drive sync not configured."

        remote = f"{self.remote_name}:{self.remote_path}/{remote_subdir}"

        try:
            proc = await asyncio.create_subprocess_exec(
                "rclone", "sync", local_dir, remote,
                "--progress", "--transfers", "4",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=300)
            if proc.returncode == 0:
                logger.success("Synced {} → {}", local_dir, remote)
                return f"✅ Synced to Drive: {remote_subdir}"
            else:
                error = stderr.decode()
                logger.error("Sync failed: {}", error)
                return f"Sync error: {error[:200]}"
        except asyncio.TimeoutError:
            return "Sync timed out after 5 minutes"
        except Exception as e:
            return f"Sync error: {e}"

    async def sync_from_cloud(self, remote_subdir: str, local_dir: str) -> str:
        """Download from Google Drive to local."""
        if not self._rclone_available or not settings.gdrive_sync_enabled:
            return "Google Drive sync not configured."

        remote = f"{self.remote_name}:{self.remote_path}/{remote_subdir}"

        try:
            os.makedirs(local_dir, exist_ok=True)
            proc = await asyncio.create_subprocess_exec(
                "rclone", "sync", remote, local_dir,
                "--progress", "--transfers", "4",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=300)
            if proc.returncode == 0:
                logger.success("Downloaded {} → {}", remote, local_dir)
                return f"✅ Downloaded from Drive: {remote_subdir}"
            else:
                return f"Download error: {stderr.decode()[:200]}"
        except Exception as e:
            return f"Download error: {e}"

    async def full_backup(self) -> str:
        """Run a full backup of all sync directories."""
        results = []
        for remote_dir, local_dir in SYNC_DIRS.items():
            local_path = os.path.join(os.getcwd(), local_dir)
            if os.path.exists(local_path):
                result = await self.sync_to_cloud(local_path, remote_dir)
                results.append(result)
        return "\n".join(results) if results else "No directories to sync."

    @property
    def is_available(self) -> bool:
        return self._rclone_available and settings.gdrive_sync_enabled


# Singleton
_sync: GDriveSync | None = None


def get_gdrive_sync() -> GDriveSync:
    global _sync
    if _sync is None:
        _sync = GDriveSync()
    return _sync
