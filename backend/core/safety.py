"""
S.E.R.A. OS — Safety System
Permission management, execution approval, rollback checkpoints, and risk assessment.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from enum import Enum
from typing import Any, Optional

from loguru import logger


class ExecutionMode(str, Enum):
    SUPERVISED = "supervised"    # All actions require confirmation
    AUTOPILOT = "autopilot"     # Low/medium risk auto-approved
    LOCKDOWN = "lockdown"       # No automated actions allowed


class RiskLevel(str, Enum):
    LOW = "low"           # Read-only, info retrieval
    MEDIUM = "medium"     # File creation, web search, memory write
    HIGH = "high"         # File modification, app install, system commands
    CRITICAL = "critical" # File deletion, system config, network changes


# Risk classification for action types
ACTION_RISK_MAP = {
    # Low risk — always allowed
    "web_search": RiskLevel.LOW,
    "read_memory": RiskLevel.LOW,
    "read_file": RiskLevel.LOW,
    "list_directory": RiskLevel.LOW,
    "get_time": RiskLevel.LOW,
    "screenshot": RiskLevel.LOW,
    "browser_read": RiskLevel.LOW,
    "analyze_screen": RiskLevel.LOW,

    # Medium risk — allowed in autopilot
    "write_memory": RiskLevel.MEDIUM,
    "delete_memory": RiskLevel.MEDIUM,
    "create_file": RiskLevel.MEDIUM,
    "open_browser": RiskLevel.MEDIUM,
    "navigate_url": RiskLevel.MEDIUM,
    "browser_navigate": RiskLevel.MEDIUM,
    "code_execute_sandboxed": RiskLevel.MEDIUM,
    "learn_workflow": RiskLevel.MEDIUM,
    "system_control": RiskLevel.MEDIUM,

    # High risk — requires confirmation in supervised mode
    "modify_file": RiskLevel.HIGH,
    "install_package": RiskLevel.HIGH,
    "terminal_command": RiskLevel.HIGH,
    "click_element": RiskLevel.HIGH,
    "browser_click": RiskLevel.HIGH,
    "type_text": RiskLevel.HIGH,
    "browser_type": RiskLevel.HIGH,
    "browser_automation": RiskLevel.HIGH,

    # Critical — ALWAYS requires confirmation
    "delete_file": RiskLevel.CRITICAL,
    "delete_directory": RiskLevel.CRITICAL,
    "system_command": RiskLevel.CRITICAL,
    "modify_system_config": RiskLevel.CRITICAL,
    "network_config": RiskLevel.CRITICAL,
    "code_execute_unsafe": RiskLevel.CRITICAL,
    "execute_skill": RiskLevel.CRITICAL,
}


class SafetyManager:
    """Manages execution permissions, approval flows, and rollback."""

    def __init__(self):
        self.mode: ExecutionMode = ExecutionMode.SUPERVISED
        self._pending_approvals: dict[str, dict] = {}
        self._execution_log: list[dict] = []
        self._rollback_checkpoints: dict[str, dict] = {}

    def set_mode(self, mode: ExecutionMode):
        """Set the execution mode."""
        logger.info("Safety mode changed: {} → {}", self.mode.value, mode.value)
        self.mode = mode

    def assess_risk(self, action_type: str) -> RiskLevel:
        """Assess the risk level of an action."""
        return ACTION_RISK_MAP.get(action_type, RiskLevel.HIGH)

    def requires_approval(self, action_type: str) -> bool:
        """Check if an action requires user approval in current mode."""
        risk = self.assess_risk(action_type)

        if self.mode == ExecutionMode.LOCKDOWN:
            return True  # Everything needs approval
        elif self.mode == ExecutionMode.SUPERVISED:
            return risk in (RiskLevel.HIGH, RiskLevel.CRITICAL)
        elif self.mode == ExecutionMode.AUTOPILOT:
            return risk == RiskLevel.CRITICAL  # Only critical needs approval
        return True

    def request_approval(
        self,
        action_type: str,
        action_detail: dict[str, Any],
        description: str,
    ) -> dict:
        """Create an approval request for a pending action."""
        request_id = str(uuid.uuid4())
        risk = self.assess_risk(action_type)

        approval = {
            "id": request_id,
            "action_type": action_type,
            "action_detail": action_detail,
            "description": description,
            "risk_level": risk.value,
            "status": "pending",
            "created_at": datetime.utcnow().isoformat(),
        }
        self._pending_approvals[request_id] = approval
        logger.info("Approval requested: {} [{}] — {}", action_type, risk.value, description[:100])
        return approval

    def approve(self, request_id: str) -> bool:
        """Approve a pending action."""
        if request_id in self._pending_approvals:
            self._pending_approvals[request_id]["status"] = "approved"
            self._pending_approvals[request_id]["approved_at"] = datetime.utcnow().isoformat()
            logger.info("Action approved: {}", request_id)
            return True
        return False

    def deny(self, request_id: str) -> bool:
        """Deny a pending action."""
        if request_id in self._pending_approvals:
            self._pending_approvals[request_id]["status"] = "denied"
            logger.info("Action denied: {}", request_id)
            return True
        return False

    def create_checkpoint(self, action_type: str, rollback_data: dict) -> str:
        """Create a rollback checkpoint before a destructive action."""
        checkpoint_id = str(uuid.uuid4())
        self._rollback_checkpoints[checkpoint_id] = {
            "id": checkpoint_id,
            "action_type": action_type,
            "rollback_data": rollback_data,
            "created_at": datetime.utcnow().isoformat(),
        }
        logger.debug("Checkpoint created: {} for {}", checkpoint_id[:8], action_type)
        return checkpoint_id

    def log_execution(
        self,
        user_id: str,
        action_type: str,
        action_detail: dict,
        status: str = "executed",
        risk_level: str | None = None,
        checkpoint_id: str | None = None,
    ):
        """Log an executed action for audit trail."""
        entry = {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "action_type": action_type,
            "action_detail": action_detail,
            "risk_level": risk_level or self.assess_risk(action_type).value,
            "status": status,
            "checkpoint_id": checkpoint_id,
            "created_at": datetime.utcnow().isoformat(),
        }
        self._execution_log.append(entry)

    def get_execution_log(self, limit: int = 50) -> list[dict]:
        """Get recent execution log entries."""
        return self._execution_log[-limit:]

    def get_pending_approvals(self) -> list[dict]:
        """Get all pending approval requests."""
        return [a for a in self._pending_approvals.values() if a["status"] == "pending"]


# Singleton
safety_manager = SafetyManager()
