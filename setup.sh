#!/bin/bash
# ═══════════════════════════════════════════════════════════════════════════════
# S.E.R.A. OS — One-Click Setup Script
# Installs all local dependencies: Ollama, models, Docker, Python venv, Node.js
# ═══════════════════════════════════════════════════════════════════════════════

set -e

echo ""
echo "═══════════════════════════════════════════════════════════════════"
echo "  S.E.R.A. OS — Local-First Setup"
echo "  Sovereign AI Operating System"
echo "═══════════════════════════════════════════════════════════════════"
echo ""

# ── Detect OS ────────────────────────────────────────────────────────────────
OS=$(uname -s)
ARCH=$(uname -m)
echo "🖥️  System: $OS $ARCH"

# ── Check Prerequisites ─────────────────────────────────────────────────────
check_command() {
    if command -v "$1" &>/dev/null; then
        echo "  ✅ $1 found"
        return 0
    else
        echo "  ❌ $1 not found"
        return 1
    fi
}

echo ""
echo "Checking prerequisites..."
check_command python3 || { echo "Install Python 3.12+: brew install python@3.12"; }
check_command node || { echo "Install Node.js 20+: brew install node"; }
check_command docker || { echo "Install Docker: https://docker.com/download"; }

# ── Install Ollama ───────────────────────────────────────────────────────────
echo ""
echo "═══ Step 1: Ollama ═══"
if command -v ollama &>/dev/null; then
    echo "✅ Ollama already installed"
else
    echo "📥 Installing Ollama..."
    if [ "$OS" = "Darwin" ]; then
        brew install ollama 2>/dev/null || curl -fsSL https://ollama.ai/install.sh | sh
    elif [ "$OS" = "Linux" ]; then
        curl -fsSL https://ollama.ai/install.sh | sh
    else
        echo "⚠️  Please install Ollama manually: https://ollama.ai/download"
    fi
fi

# Start Ollama in background
echo "🚀 Starting Ollama..."
ollama serve &>/dev/null &
sleep 2

# ── Pull Models ──────────────────────────────────────────────────────────────
echo ""
echo "═══ Step 2: Downloading AI Models ═══"
echo "This may take 10-30 minutes depending on your connection..."
echo ""

models=(
    "qwen2.5:7b"           # Primary reasoning (~4.7GB)
    "deepseek-coder:6.7b"  # Code generation (~3.8GB)
    "gemma:2b"             # Fast tasks (~1.4GB)
    "phi3:mini"            # Memory/summarization (~2.3GB)
    "nomic-embed-text"     # Local embeddings (~274MB)
    "minicpm-v"            # Vision / screen analysis (~5.5GB)
)

for model in "${models[@]}"; do
    echo "📥 Pulling $model..."
    ollama pull "$model" 2>&1 | tail -1
    echo ""
done

echo "✅ All models downloaded!"
echo ""
ollama list

# ── Docker Services ──────────────────────────────────────────────────────────
echo ""
echo "═══ Step 3: Docker Services ═══"
if command -v docker &>/dev/null; then
    echo "🐳 Starting PostgreSQL, Redis, Qdrant..."
    docker compose up -d 2>&1 || echo "⚠️ Docker Compose failed. Services will use fallbacks."

    # Wait for PostgreSQL
    echo "⏳ Waiting for PostgreSQL..."
    sleep 5
    docker compose ps
else
    echo "⚠️  Docker not found. Using in-memory fallbacks."
    echo "   Install Docker Desktop: https://docker.com/download"
fi

# ── Python Backend ───────────────────────────────────────────────────────────
echo ""
echo "═══ Step 4: Python Backend ═══"
cd backend

if [ ! -d ".venv" ]; then
    echo "🐍 Creating virtual environment..."
    python3 -m venv .venv
fi

source .venv/bin/activate
echo "📦 Installing dependencies..."
pip install --upgrade pip -q
pip install -r requirements.txt -q 2>&1 | tail -3

cd ..

# ── Frontend ─────────────────────────────────────────────────────────────────
echo ""
echo "═══ Step 5: Frontend ═══"
cd frontend
echo "📦 Installing Node.js dependencies..."
npm install --silent 2>&1 | tail -3
cd ..

# ── Environment ──────────────────────────────────────────────────────────────
echo ""
echo "═══ Step 6: Environment ═══"
if [ ! -f ".env" ]; then
    cp .env.example .env
    echo "✅ Created .env from template"
else
    echo "✅ .env already exists"
fi

# ── Summary ──────────────────────────────────────────────────────────────────
echo ""
echo "═══════════════════════════════════════════════════════════════════"
echo "  ✅ S.E.R.A. OS Setup Complete!"
echo "═══════════════════════════════════════════════════════════════════"
echo ""
echo "  Start the system:"
echo ""
echo "  Terminal 1 (Backend):"
echo "    cd backend && source .venv/bin/activate"
echo "    cd .. && uvicorn backend.main:app --reload --port 8000"
echo ""
echo "  Terminal 2 (Frontend):"
echo "    cd frontend && npm run dev"
echo ""
echo "  Then open: http://localhost:3000"
echo ""
echo "  All AI runs locally. Zero cloud costs. Zero data leaves your device."
echo "═══════════════════════════════════════════════════════════════════"
echo ""
