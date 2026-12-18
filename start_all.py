import subprocess
import sys
import os
import shutil
import time
import socket
import urllib.request

def run_command(cmd, cwd=None, shell=False, background=False, env=None):
    print(f"Running: {' '.join(cmd) if isinstance(cmd, list) else cmd}")
    if background:
        return subprocess.Popen(cmd, cwd=cwd, shell=shell, env=env)
    else:
        result = subprocess.run(cmd, cwd=cwd, shell=shell, env=env)
        if result.returncode != 0:
            print(f"Command failed: {cmd}")
            sys.exit(result.returncode)


def port_has_listener(port: int) -> bool:
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            continue
    return False


def http_get_text(url: str, timeout: int = 3) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


def wait_for_http(url: str, timeout_seconds: int = 20, interval_seconds: float = 1.0) -> bool:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            http_get_text(url, timeout=3)
            return True
        except Exception:
            time.sleep(interval_seconds)
    return False

def main():
    root_dir = os.path.dirname(os.path.abspath(__file__))

    # 1. Start Docker services (prefer the `docker compose` plugin;
    # fall back to the legacy docker-compose binary if present)
    print("Starting Docker containers...")
    if shutil.which("docker"):
        compose_cmd = ["docker", "compose"]
    elif shutil.which("docker-compose"):
        compose_cmd = ["docker-compose"]
    else:
        sys.exit("Docker not found on PATH — install Docker Desktop or add docker-compose.")
    run_command(compose_cmd + ["up", "-d"])

    # 2. Check Ollama
    print("Checking Ollama...")
    try:
        text = http_get_text("http://localhost:11434")
        if "Ollama is running" in text:
            print("Ollama is running.")
        else:
            print("Ollama is not running or not reachable.")
    except Exception as e:
        print(f"Could not check Ollama: {e}")

    # 3. Start backend (venv preferred)
    backend_dir = os.path.join(root_dir, "backend")
    venv_python = os.path.join(backend_dir, ".venv", "bin", "python")
    if os.path.exists(venv_python):
        python_exec = venv_python
    else:
        python_exec = sys.executable
    print("Installing backend requirements...")
    run_command([python_exec, "-m", "pip", "install", "-r", "requirements.txt"], cwd=backend_dir)
    backend_port = int(os.getenv("DONNA_BACKEND_PORT", "8000"))
    backend_url = f"http://localhost:{backend_port}"
    health_url = f"{backend_url}/health"
    if port_has_listener(backend_port):
        if wait_for_http(health_url, timeout_seconds=5):
            print(f"Backend already running at {backend_url}.")
        else:
            print(
                f"Port {backend_port} is in use but backend is not responding. "
                "Stop the process using that port or set DONNA_BACKEND_PORT."
            )
            sys.exit(1)
    else:
        # Loopback by default (single-user local app). Override with
        # DONNA_BACKEND_HOST=0.0.0.0 only together with DONNA_API_TOKEN.
        backend_host = os.getenv("DONNA_BACKEND_HOST", "127.0.0.1")
        print(f"Starting backend server (uvicorn backend.main:app) on {backend_host}:{backend_port}...")
        run_command(
            [
                python_exec,
                "-m",
                "uvicorn",
                "backend.main:app",
                "--host",
                backend_host,
                "--port",
                str(backend_port),
            ],
            cwd=root_dir,
            background=True,
        )
        if not wait_for_http(health_url, timeout_seconds=30):
            print(f"Backend did not become ready at {health_url}.")
            sys.exit(1)

    # 4. Start frontend
    frontend_dir = os.path.join(root_dir, "frontend")
    print("Installing frontend dependencies...")
    run_command(["npm", "install"], cwd=frontend_dir)
    print("Starting frontend server...")
    preferred_frontend_ports = [3000, 3001, 3002, 3003, 3004, 3005]
    frontend_port = None
    for port in preferred_frontend_ports:
        if port_has_listener(port):
            try:
                # Try to check if it's already Donna
                text = http_get_text(f"http://localhost:{port}", timeout=2)
                if "Donna" in text or "donna" in text.lower():
                    print(f"Frontend already running at http://localhost:{port}.")
                    frontend_port = port
                    break
            except Exception:
                pass
            print(f"Port {port} is in use. Trying next port...")
            continue
        else:
            frontend_port = port
            break
    if frontend_port is None:
        print("No available frontend ports found (3000-3005). Stop existing processes and retry.")
        sys.exit(1)
    frontend_env = os.environ.copy()
    frontend_env["NEXT_PUBLIC_API_URL"] = backend_url
    frontend_env["PORT"] = str(frontend_port)  # For Next.js to pick up the correct port
    if not port_has_listener(frontend_port):
        run_command(
            ["npm", "run", "dev", "--", "-p", str(frontend_port)],
            cwd=frontend_dir,
            background=True,
            env=frontend_env,
        )
        if not wait_for_http(f"http://localhost:{frontend_port}", timeout_seconds=60):
            print(f"Frontend did not become ready at http://localhost:{frontend_port}.")
            sys.exit(1)

    print("\nAll services started!")
    print(f"Backend: {backend_url}")
    print(f"Frontend: http://localhost:{frontend_port}")
    print("Ollama: http://localhost:11434")
    print("Docker containers: Postgres, Redis, Qdrant")

if __name__ == "__main__":
    main()
