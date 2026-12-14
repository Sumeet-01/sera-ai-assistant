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

from backend.core.safety import safety_manager, RiskLevel


# Commands that are always blocked
BLOCKED_COMMANDS = {
    "rm -rf /", "rm -rf /*", "mkfs", "dd if=",
    "chmod -R 777 /", "chown -R", ":(){:|:&};:",
    "shutdown", "reboot", "halt", "init 0", "init 6",
}

# Commands that are always safe (read-only)
SAFE_COMMANDS = {
    "ls", "pwd", "whoami", "date", "uptime", "df", "free",
    "cat", "head", "tail", "wc", "grep", "find", "which",
    "echo", "env", "printenv", "uname", "hostname",
    "ollama list", "ollama ps", "docker ps",
    "git status", "git log", "git diff", "git branch",
    "pip list", "npm list", "node --version", "python --version",
}


def is_command_safe(command: str) -> bool:
    """Check if a command is safe to execute without approval."""
    cmd_lower = command.strip().lower()

    # Check blocked list
    for blocked in BLOCKED_COMMANDS:
        if blocked in cmd_lower:
            return False

    # Check if starts with a safe command
    first_word = cmd_lower.split()[0] if cmd_lower.split() else ""
    return first_word in SAFE_COMMANDS or any(cmd_lower.startswith(s) for s in SAFE_COMMANDS)


async def execute_command(
    command: str,
    cwd: str | None = None,
    timeout: int = 30,
    env: dict | None = None,
) -> str:
    """Execute a shell command and return output."""
    command = command.strip()

    if not command:
        return "Error: Empty command"

    # Block dangerous commands
    for blocked in BLOCKED_COMMANDS:
        if blocked in command.lower():
            return f"⛔ Blocked: This command is not allowed for safety reasons."

    # Package manager safety assessment
    cmd_lower = command.strip().lower()
    is_package_manager = False
    if "brew " in cmd_lower or "apt " in cmd_lower or "apt-get " in cmd_lower or "npm install" in cmd_lower:
        is_package_manager = True

    # Safety check
    if not is_command_safe(command):
        if is_package_manager or safety_manager.requires_approval("terminal_command"):
            # Package installations are always HIGH risk
            risk = RiskLevel.HIGH if is_package_manager else safety_manager.assess_risk('terminal_command')
            return (
                f"⚠️ This command requires approval:\n```\n{command}\n```\n"
                f"Risk level: {risk.value}\n"
                f"Type 'approve' to execute."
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
    
    # Needs approval
    if safety_manager.requires_approval("system_control"):
        return f"⚠️ System control requires approval: {action} {target}"

    if action == "launch":
        if sys_name == "Darwin":
            return await execute_command(f"open -a '{target}'")
        elif sys_name == "Windows":
            return await execute_command(f"start {target}")
        elif sys_name == "Linux":
            # Very basic assumption for linux desktop
            return await execute_command(f"xdg-open '{target}'")
    
    elif action == "sleep":
        if sys_name == "Darwin":
            return await execute_command("pmset sleepnow")
        elif sys_name == "Windows":
            return await execute_command("rundll32.exe powrprof.dll,SetSuspendState 0,1,0")
        elif sys_name == "Linux":
            return await execute_command("systemctl suspend")

    elif action == "volume":
        # target should be 0-100
        try:
            vol = int(target)
            if sys_name == "Darwin":
                return await execute_command(f"osascript -e 'set volume output volume {vol}'")
            elif sys_name == "Windows":
                # Volume control on windows via cmd is tricky without nircmd, returning not supported
                return "Volume control natively via cmd not supported on Windows without 3rd party tools."
            elif sys_name == "Linux":
                return await execute_command(f"amixer -D pulse sset Master {vol}%")
        except ValueError:
            return "Volume target must be a number from 0-100"

    return f"Unsupported system control action: {action} on {sys_name}"
