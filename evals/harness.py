"""Starts a real server on a free port with a throwaway database (shared by tests and evals)."""
import os, socket, subprocess, sys, tempfile, time
from contextlib import contextmanager
from pathlib import Path
import httpx

BACKEND = Path(__file__).resolve().parents[1] / "backend"


@contextmanager
def server(**extra):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "PORT": str(port), "DATABASE_URL": f"sqlite:///{tmp}/t.db",
               "SECRET_KEY": "test-only-secret-" * 3, **extra}
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port),
                                 "--log-level", "warning"], cwd=BACKEND, env=env)
        base = f"http://127.0.0.1:{port}"
        try:
            for _ in range(100):
                try:
                    httpx.get(base + "/health", timeout=1)
                    break
                except httpx.HTTPError:
                    time.sleep(0.2)
            yield base, f"{tmp}/t.db"
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()  # a frozen server ignores SIGTERM
