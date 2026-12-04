"""Desktop entrypoint: local server inside a native Mac/Windows window."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

PORT = 8765
URL = f"http://127.0.0.1:{PORT}"


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _listener_pids(port: int) -> list[int]:
    """PIDs listening on TCP port (so we can replace a stale Video Blender server)."""
    pids: list[int] = []
    try:
        if sys.platform == "win32":
            out = subprocess.check_output(
                ["netstat", "-ano", "-p", "tcp"],
                text=True,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            needle = f":{port}"
            for line in out.splitlines():
                if "LISTENING" not in line.upper() or needle not in line:
                    continue
                parts = line.split()
                if not parts:
                    continue
                try:
                    pid = int(parts[-1])
                except ValueError:
                    continue
                # Prefer rows that bind local :port
                if f":{port}" in parts[1] if len(parts) > 1 else False:
                    pids.append(pid)
        else:
            out = subprocess.check_output(
                ["lsof", f"-tiTCP:{port}", "-sTCP:LISTEN"],
                text=True,
                stderr=subprocess.DEVNULL,
            )
            for tok in out.split():
                try:
                    pids.append(int(tok))
                except ValueError:
                    continue
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return []
    # Unique, never kill ourselves
    me = os.getpid()
    return sorted({p for p in pids if p > 0 and p != me})


def _free_port(port: int) -> None:
    """
    Stop whatever is already on PORT.

    Desktop used to reuse an existing listener — that left users on stale
    Python code after updates (e.g. Long still full-re-encoding with badge).
    """
    for pid in _listener_pids(port):
        try:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/F"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            else:
                os.kill(pid, signal.SIGTERM)
        except OSError:
            continue
    deadline = time.time() + 3.0
    while time.time() < deadline:
        if _port_free(port):
            return
        time.sleep(0.15)
    # Last resort
    for pid in _listener_pids(port):
        try:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/F"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            else:
                os.kill(pid, signal.SIGKILL)
        except OSError:
            continue
    time.sleep(0.2)


def _wait_health(url: str, seconds: float = 25.0) -> bool:
    import urllib.request

    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as res:
                if res.status == 200:
                    return True
        except Exception:  # noqa: BLE001
            time.sleep(0.2)
    return False


def _start_server() -> None:
    from backend.main import app
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


def _show_error(message: str) -> None:
    print(message, file=sys.stderr)
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, message, "Video Blender", 0x10)
            return
        except Exception:  # noqa: BLE001
            pass
    if sys.platform == "darwin":
        try:
            import subprocess

            safe = message.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.run(
                ["osascript", "-e", f'display alert "Video Blender" message "{safe}" as critical'],
                check=False,
            )
        except Exception:  # noqa: BLE001
            pass


def _open_browser_fallback() -> None:
    import webbrowser

    webbrowser.open(URL)


def _start_native_window() -> bool:
    """Return True if a native window was shown."""
    try:
        import webview
    except Exception as exc:  # noqa: BLE001
        print(f"pywebview unavailable: {exc}", file=sys.stderr)
        return False

    gui = None
    if sys.platform == "win32":
        gui = "edgechromium"
    try:
        webview.create_window(
            "Video Blender",
            URL,
            width=1280,
            height=860,
            min_size=(960, 640),
            background_color="#0b0f0d",
        )
        if gui:
            webview.start(gui=gui)
        else:
            webview.start()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"Native window failed: {exc}\n{traceback.format_exc()}", file=sys.stderr)
        return False


def main() -> int:
    # Always load current code — never attach to a leftover uvicorn on 8765.
    _free_port(PORT)
    threading.Thread(target=_start_server, daemon=True).start()
    if not _wait_health(f"{URL}/api/health"):
        _show_error("Video Blender server failed to start.")
        return 1

    if _start_native_window():
        return 0

    # Last resort: browser UI (file upload / drag-drop still work)
    _open_browser_fallback()
    if sys.platform == "win32":
        _show_error(
            "Opened Video Blender in your browser because the native window could not start.\n\n"
            "Install Microsoft Edge WebView2 Runtime, then reopen the app for a desktop window.\n\n"
            "File choose and drag-drop still work in the browser."
        )
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
