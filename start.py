"""One-command launcher for the entire AI Tech Consultant system (Tasks 1, 2, and 3)."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent


def _load_env_file(env_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    if not env_path.exists():
        return env
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    return env


def _stream_output(proc: subprocess.Popen[str], prefix: str) -> None:
    assert proc.stdout is not None
    for line in iter(proc.stdout.readline, ""):
        print(f"[{prefix}] {line}", end="", flush=True)


def _wait_for_health(url: str, timeout_seconds: float = 30.0) -> bool:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.5)
    return False


def _start_process(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
    prefix: str,
) -> subprocess.Popen[str]:
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    t = threading.Thread(target=_stream_output, args=(proc, prefix), daemon=True)
    t.start()
    return proc


def main() -> int:
    env = _load_env_file(ROOT_DIR / ".env")
    t1_port = env.get("TASK1_PORT", "8001")
    t2_port = env.get("TASK2_PORT", "3002")
    t3_port = env.get("TASK3_PORT", "8003")
    env.setdefault("TASK1_API_URL", f"http://127.0.0.1:{t1_port}")

    processes: list[tuple[str, subprocess.Popen[str]]] = []

    def shutdown(*_args: object) -> None:
        print("\nShutting down AI Tech Consultant services...", flush=True)
        for name, proc in reversed(processes):
            if proc.poll() is None:
                proc.terminate()
        for name, proc in reversed(processes):
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    print("Starting Task 1 — The Knowledge Brain...", flush=True)
    p1 = _start_process(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", t1_port],
        cwd=ROOT_DIR / "task-1-knowledge-brain",
        env=env,
        prefix="Task 1",
    )
    processes.append(("Task 1", p1))

    if _wait_for_health(f"http://127.0.0.1:{t1_port}/health", timeout_seconds=30.0):
        print(f"Task 1 is healthy on http://localhost:{t1_port}", flush=True)
    else:
        print("Warning: Task 1 did not respond to /health within 30s; starting Tasks 2 & 3 anyway.", flush=True)

    task2_dir = ROOT_DIR / "task-2-inbox-agent"
    dist_server = task2_dir / "dist" / "server.js"
    npx_cmd = "npx.cmd" if os.name == "nt" else "npx"
    t2_cmd = ["node", str(dist_server)] if dist_server.exists() else [npx_cmd, "tsx", "src/server.ts"]

    print("Starting Task 2 — The Inbox Agent...", flush=True)
    p2 = _start_process(t2_cmd, cwd=task2_dir, env=env, prefix="Task 2")
    processes.append(("Task 2", p2))

    print("Starting Task 3 — Meeting to Scope of Work...", flush=True)
    p3 = _start_process(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", t3_port],
        cwd=ROOT_DIR / "task-3-meeting-sow",
        env=env,
        prefix="Task 3",
    )
    processes.append(("Task 3", p3))

    print("\n" + "=" * 60)
    print("AI Tech Consultant is running! Open in your browser:")
    print(f"  Task 1 (Knowledge Brain): http://localhost:{t1_port}  (API docs: /docs)")
    print(f"  Task 2 (Inbox Agent):     http://localhost:{t2_port}")
    print(f"  Task 3 (Meeting -> SOW):  http://localhost:{t3_port}  (API docs: /docs)")
    print("Press Ctrl+C to stop all services.")
    print("=" * 60 + "\n", flush=True)

    while True:
        for name, proc in processes:
            code = proc.poll()
            if code is not None:
                print(f"{name} exited unexpectedly with code {code}. Stopping remaining services.", flush=True)
                shutdown()
        time.sleep(1.0)


if __name__ == "__main__":
    raise SystemExit(main())
