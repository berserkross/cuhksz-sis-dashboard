"""Start the local service if needed, and open only system Chrome on Windows."""
import hashlib
import http.client
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8716/"


def build_id():
    """Identify loaded server code, even if static assets have since changed."""
    digest = hashlib.sha256()
    for file in [ROOT / "app.py", *sorted((ROOT / "dashboard").glob("*.py"))]:
        if file.resolve() != file:
            raise ValueError("Unexpected application path.")
        digest.update(file.name.encode())
        digest.update(file.read_bytes())
    return {"service": "sis-dashboard", "build": digest.hexdigest()[:16]}


def running():
    conn = http.client.HTTPConnection("127.0.0.1", 8716, timeout=2)
    try:
        conn.request("GET", "/api/health")
        response = conn.getresponse()
        try:
            current = response.status == 200 and json.loads(response.read(512)) == build_id()
        except (ValueError, UnicodeError):
            current = False
        if not current:
            raise SystemExit("Port 8716 has an older dashboard or another service. Check it before restarting.")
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
