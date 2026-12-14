# S.E.R.A. OS — GPU Upgrade Path

## Overview

The S.E.R.A. OS Local-First architecture runs all AI inference locally via Ollama. While the Apple Silicon (M-series) chips are highly capable of running 7B-parameter models (`qwen2.5:7b`), scaling up to larger models (e.g., 30B+ parameters) or running multiple concurrent intensive tasks (e.g., simultaneous STT + Vision + LLM reasoning) may require dedicated GPU horsepower.

This document outlines the upgrade path for moving the **Inference Layer** to a remote GPU server while keeping the **Execution Layer** and **Data Layer** safely on your local machine.

## Architectural Split

To maintain data sovereignty, you should only outsource stateless computation (LLM inference, embeddings). All stateful data (PostgreSQL, Qdrant, Redis) MUST remain on the local machine.

```
┌─────────────────────────┐               ┌─────────────────────────┐
│     Local Machine       │               │    Remote GPU Server    │
│  (Laptop / Desktop)     │               │  (RunPod / Local Rig)   │
│                         │               │                         │
│ ┌─────────────────────┐ │  WireGuard /  │ ┌─────────────────────┐ │
│ │ Next.js Frontend    │ │    Tailscale  │ │ Ollama Container    │ │
│ └─────────────────────┘ │◄─────────────►│ │ (Port 11434)        │ │
│ ┌─────────────────────┐ │               │ └─────────────────────┘ │
│ │ FastAPI Backend     │ │               │                         │
│ └─────────────────────┘ │               │ ┌─────────────────────┐ │
│ ┌─────────────────────┐ │               │ │ kokoro-tts / whisper│ │
│ │ Postgres + Qdrant   │ │               │ │ API Container       │ │
│ └─────────────────────┘ │               │ └─────────────────────┘ │
└─────────────────────────┘               └─────────────────────────┘
```

## Step 1: Provision the GPU Server

You can use a local desktop with an RTX 4090/3090, or a cloud provider like RunPod, Lambda Labs, or AWS.

1. **OS**: Ubuntu 22.04 LTS
2. **GPU Drivers**: Install NVIDIA drivers and CUDA toolkit.
3. **Docker**: Install Docker and NVIDIA Container Toolkit.

## Step 2: Secure the Connection

**DO NOT** expose Ollama directly to the public internet without authentication.

### Option A: Tailscale (Recommended)
1. Install Tailscale on the GPU server.
2. Install Tailscale on your local machine.
3. Both machines are now on a secure private VPN. Use the GPU server's Tailscale IP (e.g., `100.x.y.z`).

### Option B: SSH Port Forwarding
1. `ssh -L 11434:localhost:11434 user@gpu_server_ip`
2. This maps the remote Ollama to your local `localhost:11434`.

## Step 3: Run Ollama on the GPU Server

```bash
docker run -d --gpus=all -v ollama:/root/.ollama -p 11434:11434 --name ollama ollama/ollama
```

Pull the required models:
```bash
docker exec -it ollama ollama pull qwen2.5:14b
docker exec -it ollama ollama pull deepseek-coder:33b
```

## Step 4: Update Local S.E.R.A. Config

On your local machine, update `.env`:

```env
# Point to the Tailscale IP or localhost if SSH forwarding
OLLAMA_BASE_URL=http://100.x.y.z:11434

# Upgrade your models in config
MODEL_REASONING=qwen2.5:14b
MODEL_CODING=deepseek-coder:33b
```

Restart your backend:
```bash
cd backend && uvicorn backend.main:app --reload --port 8000
```

## Step 5: Advanced Perception Offloading

Whisper and Kokoro-TTS can also be moved to the GPU server for massive latency improvements. 

1. Create a simple FastAPI wrapper around `faster-whisper` and `kokoro-onnx` on the GPU server.
2. Expose an `/stt` and `/tts` endpoint over the secure VPN.
3. Update `backend/perception/voice.py` to route HTTP requests to the GPU server instead of initializing local ONNX sessions.

## Summary

This hybrid architecture gives you the best of both worlds:
- **Zero Cloud Data Leakage**: Your PostgreSQL database, Vector DB, and Google Drive backups remain entirely on your local machine. The GPU server only sees transient prompt tokens.
- **Massive Performance**: Access to 33B+ parameter models and near-instant voice synthesis.
