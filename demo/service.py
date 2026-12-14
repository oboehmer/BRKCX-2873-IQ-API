"""Small HTTP service that runs the IQ -> pull request integration on request.

NetBox (a custom script, or an event rule) calls it; it runs demo/nac_pr.py and returns the
output and the pull request URL. Stdlib only. Run it on the laptop:

  uv run python demo/service.py --nac-repo ../BRKCX-2873-nac-demo

  POST /run   {"remediation": "<id>", "wave_size": 10, "dry_run": true}   header X-Demo-Key: <DEMO_SERVICE_KEY>
"""

import argparse
import hmac
import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from remediations import DEFAULT, REMEDIATIONS
from seed_netbox import load_default_env, load_env

HERE = Path(__file__).resolve().parent
LOCK = threading.Lock()  # one run at a time: runs share the nac repo checkout
PR_LINE = re.compile(r"^Pull request (opened|updated|unchanged): (https://\S+)$", re.MULTILINE)


def run_integration(cfg: argparse.Namespace, remediation: str, wave_size: int, dry_run: bool) -> dict:
    cmd = [sys.executable, str(HERE / "nac_pr.py"), "--nac-repo", cfg.nac_repo]
    if cfg.env:
        cmd += ["--env", cfg.env]
    cmd += ["--remediation", remediation, "--wave-size", str(wave_size)] + ([] if dry_run else ["--pr"])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, check=False)
    output = proc.stdout + proc.stderr
    match = None if dry_run else PR_LINE.search(proc.stdout)
    return {
        "ok": proc.returncode == 0,
        "dry_run": dry_run,
        "output": output,
        "pr_state": match.group(1) if match else None,
        "pr_url": match.group(2) if match else None,
    }


def make_handler(cfg: argparse.Namespace, key: str) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            if self.path != "/run":
                return self._send(404, {"error": "not found"})
            if not hmac.compare_digest(self.headers.get("X-Demo-Key", ""), key):
                return self._send(401, {"error": "bad key"})
            try:
                length = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(length) or b"{}")
                remediation = str(req.get("remediation", DEFAULT.id))
                wave_size = int(req.get("wave_size", 10))
                dry_run = bool(req.get("dry_run", True))
            except (ValueError, TypeError):
                return self._send(400, {"error": "bad request"})
            if remediation not in REMEDIATIONS:
                return self._send(400, {"error": f"unknown remediation {remediation}"})
            if not LOCK.acquire(blocking=False):
                return self._send(409, {"error": "a run is already in progress"})
            try:
                self._send(200, run_integration(cfg, remediation, wave_size, dry_run))
            except subprocess.TimeoutExpired:
                self._send(504, {"error": "timed out"})
            finally:
                LOCK.release()

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", help="extra env file; .env and demo/local/.env load automatically")
    ap.add_argument("--nac-repo", required=True)
    ap.add_argument("--port", type=int, default=8090)
    cfg = ap.parse_args()
    load_default_env()
    if cfg.env:
        load_env(cfg.env)
    key = os.environ.get("DEMO_SERVICE_KEY", "")
    if not key:
        ap.error("DEMO_SERVICE_KEY missing in the env file")
    # 0.0.0.0 so the NetBox containers can reach it through host.docker.internal; the key protects it
    server = ThreadingHTTPServer(("0.0.0.0", cfg.port), make_handler(cfg, key))  # noqa: S104
    print(f"listening on :{cfg.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
