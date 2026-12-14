"""
S.E.R.A. OS — Macro Learning & Workflow Compilation
Compiles natural language into reusable Python automation scripts.
All execution is gated through the safety manager.
"""

from __future__ import annotations

import os
import ast
import asyncio
from loguru import logger
from backend.core.config import settings
from backend.core.ollama_client import get_ollama


# Modules that generated skills are allowed to import.
ALLOWED_SKILL_IMPORTS = frozenset({
    "pyautogui",
    "playwright",
    "asyncio",
    "time",
    "json",
    "re",
    "math",
    "datetime",
})

# Patterns that are never allowed in generated skills.
BLOCKED_SKILL_PATTERNS = (
    "os.system",
    "subprocess",
    "shutil.rmtree",
    "os.remove",
    "os.unlink",
    "open(",
    "socket",
    "urllib",
    "requests",
    "__import__",
    "eval(",
    "exec(",
)


def _check_skill_safety(code: str) -> str | None:
    """Return an error message if generated code is unsafe, else None."""
    tree = ast.parse(code)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            else:
                names = [node.module.split(".")[0]] if node.module else []
            for name in names:
                if name not in ALLOWED_SKILL_IMPORTS:
                    return f"Import '{name}' is not allowed in generated skills."
    lowered = code.lower()
    for pattern in BLOCKED_SKILL_PATTERNS:
        if pattern.lower() in lowered:
            return f"Blocked pattern '{pattern}' found in generated skill."
    return None


class SkillCompiler:
    """Compiles workflows into reusable python files."""

    SKILLS_DIR = "backend/skills"

    def __init__(self):
        os.makedirs(self.SKILLS_DIR, exist_ok=True)

    async def compile_skill(self, request: str, vision_context: str = "") -> str:
        """Use deepseek-coder to generate a robust PyAutoGUI/Playwright script."""
        ollama = get_ollama()
        if not await ollama.is_healthy():
            return "Cannot compile skill: Ollama is not running."

        prompt = f"""
You are an expert Python automation engineer.
Write a python function named `execute()` that fulfills the user's request.
Use `pyautogui` for desktop automation or `playwright` for web automation.

User Request: {request}
Vision Context / OCR Overlay: 
{vision_context}

CRITICAL ARCHITECTURAL RULES:
1. **Semantic Vision Targeting (Primary)**: Do NOT use hardcoded (X, Y) coordinates unless absolutely necessary.
   Instead, use PyAutoGUI's `locateOnScreen` or `locateCenterOnScreen` with confidence parameters, 
   or use PyAutoGUI to search for text derived from the OCR Overlay.
   Write code that adaptively finds the UI elements on the screen.
2. **Coordinate Fallback (Secondary)**: If semantic targeting is impossible, you may use calculated coordinates, but wrap them in robust `try/except` blocks.
3. Return ONLY valid Python code.
4. Do NOT use `os.system` for destructive or arbitrary commands.
5. Include `import pyautogui` or `import asyncio` at the top of the script.
6. Return the code wrapped in ```python ... ```.
"""
        response = await ollama.generate(
            prompt=prompt,
            model=settings.model_coding,  # Default to deepseek-coder
        )

        code = self._extract_code(response)
        if not code:
            return "Failed to generate valid Python code."

        # Validate syntax to prevent total garbage from executing
        try:
            ast.parse(code)
        except SyntaxError as e:
            return f"Generated code has syntax errors: {e}"

        safety_error = _check_skill_safety(code)
        if safety_error:
            logger.warning("Unsafe skill rejected: {}", safety_error)
            return f"Generated skill rejected by safety check: {safety_error}"

        # Generate a safe filename
        skill_name = request.lower().replace(" ", "_").replace("/", "")[:20]
        file_path = os.path.join(self.SKILLS_DIR, f"{skill_name}.py")

        with open(file_path, "w") as f:
            f.write(code)

        return f"Successfully compiled skill: {skill_name}\nSaved to {file_path}"

    async def execute_skill(self, skill_name: str, user_id: str = "system") -> str:
        """Dynamically load and execute a compiled skill (safety-gated)."""
        from backend.core.safety import approval_bypass_var, safety_manager

        # Reject path traversal in model-supplied skill names.
        safe_name = os.path.basename((skill_name or "").replace("\\", "/"))
        if not safe_name or safe_name != (skill_name or "") or ".." in safe_name:
            return f"Invalid skill name: {skill_name}"
        skill_name = safe_name

        file_path = os.path.join(self.SKILLS_DIR, f"{skill_name}.py")
        if not os.path.exists(file_path):
            return f"Skill not found: {skill_name}"

        # Safety gate: the tool registry creates the real, resumable
        # approval before calling us; approval_bypass_var is set when
        # re-running after the user approved. This is defence-in-depth
        # for direct calls.
        if safety_manager.requires_approval("execute_skill") and not approval_bypass_var.get():
            return f"⛔ Approval required to execute skill '{skill_name}'."

        try:
            with open(file_path) as f:
                code = f.read()
            safety_error = _check_skill_safety(code)
            if safety_error:
                logger.warning("Stored skill blocked: {}", safety_error)
                return f"Skill '{skill_name}' blocked by safety check: {safety_error}"

            safety_manager.log_execution(
                user_id=user_id,
                action_type="execute_skill",
                action_detail={"skill_name": skill_name},
            )

            import importlib.util
            spec = importlib.util.spec_from_file_location(skill_name, file_path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            if hasattr(module, "execute"):
                if asyncio.iscoroutinefunction(module.execute):
                    await asyncio.wait_for(module.execute(), timeout=60)
                else:
                    await asyncio.to_thread(module.execute)
                return f"Successfully executed skill: {skill_name}"
            else:
                return f"Skill {skill_name} is missing `execute()` function."
        except asyncio.TimeoutError:
            logger.error("Skill execution timed out: {}", skill_name)
            return f"Skill {skill_name} timed out after 60s."
        except Exception as e:
            logger.error("Skill execution error: {}", e)
            return f"Error executing skill {skill_name}: {e}"

    def _extract_code(self, text: str) -> str:
        """Extract code from markdown block."""
        import re
        match = re.search(r"```python(.*?)```", text, re.DOTALL)
        if match:
            return match.group(1).strip()
        
        # Fallback if no markdown
        if "def execute" in text:
            return text.strip()
            
        return ""

compiler = SkillCompiler()
