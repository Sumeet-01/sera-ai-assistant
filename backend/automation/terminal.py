"""
S.E.R.A. OS — Terminal Automation
Execute shell commands with safety controls and output capture.
"""

from __future__ import annotations

import asyncio
import os
import shlex
from typing import Optional

from loguru import logger

from backend.core.safety import approval_bypass_var, safety_manager, RiskLevel


# Commands that are always blocked
BLOCKED_COMMANDS = {
    "rm -rf /", "rm -rf /*", "mkfs", "dd if=",
    "chmod -R 777 /", "chown -R", ":(){:|:&};:",
    "shutdown", "reboot", "halt", "init 0", "init 6",
}

# Commands that are read-only (note: env/printenv intentionally absent —
# they would leak API keys into the model context)
SAFE_COMMANDS = {
    "ls", "pwd", "whoami", "date", "uptime", "df", "free",
    "cat", "head", "tail", "wc", "grep", "find", "which",
    "echo", "uname", "hostname",
    "ollama list", "ollama ps", "docker ps",
    "git status", "git log", "git diff", "git branch",
    "pip list", "npm list", "node --version", "python --version",
}

# Shell metacharacters: a "safe" prefix followed by these chains into
# arbitrary commands (e.g. `ls; rm -rf ~`), so the command is not safe.
SHELL_METACHARS = (";", "|", "&", "`", "$(", ">", "<", "\n")

# Paths/words that must never be read via a "safe" command (e.g. cat).
SENSITIVE_SUBSTRINGS = (".env", ".ssh", ".aws", "credentials", "secrets", ".gnupg")


def is_command_safe(command: str) -> bool:
    """Check if a command is safe to execute without approval."""
    cmd_lower = command.strip().lower()

    # Check blocked list
    for blocked in BLOCKED_COMMANDS:
        if blocked in cmd_lower:
            return False

    if any(meta in cmd_lower for meta in SHELL_METACHARS):
        return False
    if any(sensitive in cmd_lower for sensitive in SENSITIVE_SUBSTRINGS):
        return False

    # Check if starts with a safe command
    first_word = cmd_lower.split()[0] if cmd_lower.split() else ""
    return first_word in SAFE_COMMANDS or any(cmd_lower.startswith(s) for s in SAFE_COMMANDS)


async def execute_command(
    command: str,
    cwd: str | None = None,
    timeout: int = 30,
    env: dict | None = None,
    skip_safety_check: bool = False,
) -> str:
    """``skip_safety_check`` is only for commands S.E.R.A. itself
    constructs (system_control), whose fixed templates + sanitized
    arguments have already passed the system_control gate. The
    absolute BLOCKED list above always applies."""
    """Execute a shell command and return output."""
    command = command.strip()

    if not command:
        return "Error: Empty command"

    # Block dangerous commands
    for blocked in BLOCKED_COMMANDS:
        if blocked in command.lower():
            return f"⛔ Blocked: This command is not allowed for safety reasons."

    # Safety check. The authoritative gate is the tool registry (which
    # creates a real, resumable approval); this is defence-in-depth for
    # direct calls. When the user already approved this exact call the
    # registry sets approval_bypass_var — honour it instead of
    # re-prompting with dead-end "type approve" text. The BLOCKED list
    # above stays absolute even after approval.
    if not is_command_safe(command) and not skip_safety_check:
        if safety_manager.requires_approval("terminal_command") and not approval_bypass_var.get():
            risk = safety_manager.assess_risk("terminal_command")
            return (
                f"⛔ Approval required before running this command ({risk.value}):\n"
                f"```\n{command}\n```"
            )

    # Log execution
    safety_manager.log_execution(
        user_id="system",
        action_type="terminal_command",
        action_detail={"command": command, "cwd": cwd},
    )

    try:
        process = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd or os.path.expanduser("~"),
            env={**os.environ, **(env or {})},
        )

        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(), timeout=timeout
            )
        except asyncio.TimeoutError:
            process.kill()
            return f"⏱️ Command timed out after {timeout}s:\n```\n{command}\n```"

        output = stdout.decode("utf-8", errors="replace").strip()
        errors = stderr.decode("utf-8", errors="replace").strip()

        result = ""
        if output:
            result += output
        if errors:
            result += f"\n[stderr]: {errors}"
        if process.returncode != 0:
            result += f"\n[exit code: {process.returncode}]"

        return result[:5000] or "(no output)"

    except Exception as e:
        logger.error("Command execution error: {}", e)
        return f"Error executing command: {e}"

async def system_control(action: str, target: str = "") -> str:
    """Execute high-level system controls across platforms."""
    import platform
    sys_name = platform.system()
    
    # Needs approval (registry gate is authoritative; bypass honoured
    # for calls the user already approved)
    if safety_manager.requires_approval("system_control") and not approval_bypass_var.get():
        return f"⛔ Approval required for system control: {action} {target}"

    # Sanitize the app/path target before interpolating into a shell string
    import re as _re
    safe_target = _re.sub(r"['\"`$;|&<>\\\n\r]", "", target or "").strip()

    if action == "launch":
        if sys_name == "Darwin":
            return await execute_command(f"open -a '{safe_target}'", skip_safety_check=True)
        elif sys_name == "Windows":
            return await execute_command(f"start {safe_target}", skip_safety_check=True)
        elif sys_name == "Linux":
            # Very basic assumption for linux desktop
            return await execute_command(f"xdg-open '{safe_target}'", skip_safety_check=True)

    elif action == "sleep":
        if sys_name == "Darwin":
            return await execute_command("pmset sleepnow", skip_safety_check=True)
        elif sys_name == "Windows":
            return await execute_command("rundll32.exe powrprof.dll,SetSuspendState 0,1,0", skip_safety_check=True)
        elif sys_name == "Linux":
            return await execute_command("systemctl suspend", skip_safety_check=True)

    elif action == "volume":
        # target should be 0-100
        try:
            vol = int(target)
            if sys_name == "Darwin":
                return await execute_command(f"osascript -e 'set volume output volume {vol}'", skip_safety_check=True)
            elif sys_name == "Windows":
                # Volume control on windows via cmd is tricky without nircmd, returning not supported
                return "Volume control natively via cmd not supported on Windows without 3rd party tools."
            elif sys_name == "Linux":
                return await execute_command(f"amixer -D pulse sset Master {vol}%", skip_safety_check=True)
        except ValueError:
            return "Volume target must be a number from 0-100"

    return f"Unsupported system control action: {action} on {sys_name}"
