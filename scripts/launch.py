"""Start the local service if needed, and open only system Chrome on Windows."""
import http.client
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8716/"


def running():
    conn = http.client.HTTPConnection("127.0.0.1", 8716, timeout=2)
    try:
        conn.request("GET", "/")
        response = conn.getresponse()
        if response.status != 200 or response.read(256000) != (ROOT / "web/index.html").read_bytes():
            raise SystemExit("Port 8716 is occupied by a different service.")
        return True
    except ConnectionRefusedError:
        return False
    finally:
        conn.close()


def main():
    child = None
    if not running():
        child = subprocess.Popen([sys.executable, "-B", "app.py"], cwd=ROOT)
        for _ in range(60):
            if child.poll() is not None:
                raise SystemExit("Service startup failed.")
            if running():
                break
            time.sleep(0.15)
        else:
            raise SystemExit("Timed out waiting for the dashboard.")
    chrome = Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe"
    if chrome.is_file():
        subprocess.Popen([str(chrome), URL])
    else:
        print("Open in Chrome:", URL)
    if child:
        print("Keep this window open. Ctrl+C stops the service.")
        try:
            child.wait()
        except KeyboardInterrupt:
            if child.poll() is None:
                child.terminate()
            child.wait()


if __name__ == "__main__":
    main()
