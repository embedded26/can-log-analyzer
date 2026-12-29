"""Upload the demo DBC and synthetic log through the running API.

Usage: API_URL=http://localhost:8003 API_KEY=... python3 scripts/seed_demo.py
Only uses the Python standard library so it runs anywhere.
"""

from __future__ import annotations

import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
API_URL = os.environ.get("API_URL", "http://localhost:8003")
API_KEY = os.environ.get("API_KEY", "")


def _multipart_request(url: str, fields: dict[str, str], files: dict[str, tuple[str, bytes]]):
    boundary = uuid.uuid4().hex
    body = bytearray()
    for name, value in fields.items():
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        body += f"{value}\r\n".encode()
    for name, (filename, content) in files.items():
        ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        body += f"--{boundary}\r\n".encode()
        body += (
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
        ).encode()
        body += f"Content-Type: {ctype}\r\n\r\n".encode()
        body += content
        body += b"\r\n"
    body += f"--{boundary}--\r\n".encode()

    req = urllib.request.Request(url, data=bytes(body), method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    req.add_header("X-API-Key", API_KEY)
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        print(f"error {exc.code}: {exc.read().decode()}", file=sys.stderr)
        raise


def _get(url: str):
    req = urllib.request.Request(url, headers={"X-API-Key": API_KEY})
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


def main() -> None:
    dbc_bytes = (HERE / "sample_vehicle.dbc").read_bytes()
    print(f"Uploading DBC to {API_URL} ...")
    dbc = _multipart_request(
        f"{API_URL}/api/v1/dbc",
        fields={},
        files={"file": ("sample_vehicle.dbc", dbc_bytes)},
    )
    print(f"  dbc id={dbc['id']} messages={dbc['message_count']}")

    log_path = HERE / "generated" / "demo.candump.log"
    if not log_path.exists():
        print("Generating synthetic log (none found under scripts/generated/) ...")
        sys.path.insert(0, str(HERE))
        from generate_synthetic_log import generate, to_candump

        frames = generate()
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(to_candump(frames))

    print("Uploading log and running analysis ...")
    run = _multipart_request(
        f"{API_URL}/api/v1/runs",
        fields={"dbc_id": str(dbc["id"]), "name": "seed demo run", "log_format": "candump"},
        files={"log_file": ("demo.candump.log", log_path.read_bytes())},
    )
    while run["status"] in ("pending", "running"):
        time.sleep(1)
        run = _get(f"{API_URL}/api/v1/runs/{run['id']}")
    if run["status"] != "completed":
        sys.exit(f"analysis failed: {run['error']}")
    print(f"  run id={run['id']} frames={run['total_frames']} status={run['status']}")
    print(f"\nSummary:   {API_URL}/api/v1/runs/{run['id']}/summary")
    print(f"Findings:  {API_URL}/api/v1/runs/{run['id']}/findings")
    print(f"Bus load:  {API_URL}/api/v1/runs/{run['id']}/bus-load")


if __name__ == "__main__":
    main()
