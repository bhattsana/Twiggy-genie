"""Starts a real server on a free port with a throwaway database (shared by tests and evals)."""
import os, socket, subprocess, sys, tempfile, time, warnings
from contextlib import contextmanager
from pathlib import Path
import httpx

BACKEND = Path(__file__).resolve().parents[1] / "backend"


def stop(proc):
    """Stop the server and, on Windows, its children: a venv's python.exe only launches the real interpreter."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()  # a frozen server ignores SIGTERM
        proc.wait(timeout=10)


def remove_database_dir(folder: Path, timeout: float = 10.0):
    """Delete the database files, then their folder. Windows can hold a file open briefly after a process exits."""
    deadline = time.monotonic() + timeout
    while folder.exists():
        try:
            for file in folder.iterdir():
                file.unlink(missing_ok=True)
            folder.rmdir()
        except OSError as error:
            if time.monotonic() > deadline:
                warnings.warn(f"Left temporary files in {folder}: {error}")
                return
            time.sleep(0.1)


@contextmanager
def server(**extra):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    tmp = Path(tempfile.mkdtemp())
    proc = None
    try:
        env = {**os.environ, "PORT": str(port), "DATABASE_URL": f"sqlite:///{tmp}/t.db",
               "SECRET_KEY": "test-only-secret-" * 3, **extra}
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port),
                                 "--log-level", "warning"], cwd=BACKEND, env=env)
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                httpx.get(base + "/health", timeout=1)
                break
            except httpx.HTTPError:
                time.sleep(0.2)
        yield base, f"{tmp}/t.db"
    finally:
        if proc:
            stop(proc)
        remove_database_dir(tmp)
