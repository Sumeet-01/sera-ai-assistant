"""
S.E.R.A. OS — File Automation
File search, read, create, and manage operations with safety controls.
"""

from __future__ import annotations

import os
import glob
from pathlib import Path
from typing import Optional

from loguru import logger

from backend.core.safety import safety_manager


async def read_file(path: str, max_lines: int = 200) -> str:
    """Read file contents with size limits."""
    try:
        p = Path(path).expanduser().resolve()

        if not p.exists():
            return f"File not found: {path}"
        if not p.is_file():
            return f"Not a file: {path}"
        if p.stat().st_size > 5 * 1024 * 1024:  # 5MB limit
            return f"File too large ({p.stat().st_size / 1024 / 1024:.1f}MB). Max: 5MB"

        # Safety: prevent reading sensitive files
        sensitive_patterns = [".env", ".ssh", ".gnupg", "credentials", "secrets"]
        if any(pat in str(p).lower() for pat in sensitive_patterns):
            return f"⚠️ Cannot read sensitive file: {path}"

        content = p.read_text(errors="replace")
        lines = content.split("\n")
        if len(lines) > max_lines:
            return "\n".join(lines[:max_lines]) + f"\n\n... ({len(lines) - max_lines} more lines)"
        return content

    except PermissionError:
        return f"Permission denied: {path}"
    except Exception as e:
        return f"Error reading file: {e}"


async def list_directory(path: str = ".", max_items: int = 100) -> str:
    """List directory contents."""
    try:
        p = Path(path).expanduser().resolve()

        if not p.exists():
            return f"Directory not found: {path}"
        if not p.is_dir():
            return f"Not a directory: {path}"

        items = sorted(p.iterdir())
        lines = []

        for item in items[:max_items]:
            if item.name.startswith("."):
                continue  # Skip hidden files
            if item.is_dir():
                child_count = sum(1 for _ in item.iterdir()) if item.is_dir() else 0
                lines.append(f"📁 {item.name}/ ({child_count} items)")
            else:
                size = item.stat().st_size
                if size < 1024:
                    size_str = f"{size}B"
                elif size < 1024 * 1024:
                    size_str = f"{size/1024:.1f}KB"
                else:
                    size_str = f"{size/1024/1024:.1f}MB"
                lines.append(f"📄 {item.name} ({size_str})")

        if len(items) > max_items:
            lines.append(f"\n... and {len(items) - max_items} more items")

        return f"📂 {p}\n\n" + "\n".join(lines) if lines else f"📂 {p} (empty)"

    except PermissionError:
        return f"Permission denied: {path}"
    except Exception as e:
        return f"Error listing directory: {e}"


async def search_files(
    query: str,
    path: str = ".",
    extensions: list[str] | None = None,
    max_results: int = 20,
) -> str:
    """Search for files by name pattern."""
    try:
        p = Path(path).expanduser().resolve()
        results = []

        for match in p.rglob(f"*{query}*"):
            if match.is_file():
                # Skip hidden and node_modules
                if any(part.startswith(".") or part == "node_modules" for part in match.parts):
                    continue
                if extensions and match.suffix not in extensions:
                    continue
                results.append(str(match.relative_to(p)))
                if len(results) >= max_results:
                    break

        if results:
            return f"Found {len(results)} files:\n" + "\n".join(f"  📄 {r}" for r in results)
        return f"No files matching '{query}' found in {path}"

    except Exception as e:
        return f"Search error: {e}"


async def create_file(path: str, content: str) -> str:
    """Create a new file with safety checks."""
    p = Path(path).expanduser().resolve()

    if p.exists():
        return f"⚠️ File already exists: {path}. Use modify_file to edit."

    # Safety check
    if safety_manager.requires_approval("create_file"):
        return f"⚠️ File creation requires approval: {path}"

    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        safety_manager.log_execution(
            user_id="system",
            action_type="create_file",
            action_detail={"path": str(p), "size": len(content)},
        )
        return f"✅ Created: {path} ({len(content)} bytes)"
    except Exception as e:
        return f"Error creating file: {e}"
