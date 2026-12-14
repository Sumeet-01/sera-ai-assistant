"""
S.E.R.A — First-time Setup & Model Download Script
Run once after installing requirements to pull all needed AI models.
"""

import subprocess
import sys
import os

OLLAMA_MODELS = [
    "deepseek-r1:8b",       # Primary reasoning model
    "qwen2.5:7b",           # Fast fallback model
    "qwen2.5-coder:7b",     # Code execution tasks
]

def run(cmd: str) -> None:
    print(f"\n>>> {cmd}")
    subprocess.run(cmd, shell=True, check=False)

def main():
    print("=" * 60)
    print("  S.E.R.A — Setup Script")
    print("=" * 60)

    # 1. Copy .env
    if not os.path.exists(".env"):
        if os.path.exists(".env.example"):
            import shutil
            shutil.copy(".env.example", ".env")
            print("\n✅ .env created from .env.example (edit it before running)")
        else:
            print("\n⚠  No .env.example found — create .env manually")

    # 2. Create required directories
    for d in ["data", "memory", "frontend/public/models"]:
        os.makedirs(d, exist_ok=True)
    print("\n✅ Directories created")

    # 3. Install Playwright browser
    print("\n📥 Installing Playwright Chromium…")
    run(f"{sys.executable} -m playwright install chromium")

    # 4. Pull Ollama models
    print("\n📥 Pulling Ollama models (this may take a while)…")
    for model in OLLAMA_MODELS:
        run(f"ollama pull {model}")

    # 5. Docker services
    print("\n🐳 Starting Docker services (Ollama/SearXNG/Redis)…")
    run("docker compose up -d")

    print("\n" + "=" * 60)
    print("  Setup complete!")
    print("  Start backend:  python -m uvicorn backend.main:app --reload")
    print("  Start frontend: cd frontend && npm install && npm run dev")
    print("=" * 60)

if __name__ == "__main__":
    main()
