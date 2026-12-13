"""NetBox custom script: ask the integration service to open a remediation pull request.

Runs inside NetBox. Reads DEMO_SERVICE_URL and DEMO_SERVICE_KEY from the container environment.
"""

import json
import os
import urllib.error
import urllib.request

from extras.scripts import BooleanVar, IntegerVar, Script


class IQRemediation(Script):
    class Meta:
        name = "Cisco IQ: propose Web UI remediation"
        description = (
            "Finds devices that fail the IOS-XE Web UI advisories in Cisco IQ, ranks them by IQ importance, "
            "skips devices tagged change-freeze, and opens a pull request that disables the HTTP server."
        )
        commit_default = False
        scheduling_enabled = True

    wave_size = IntegerVar(description="Devices in this wave", default=10, min_value=1, max_value=50)
    dry_run = BooleanVar(description="Show the plan only, open no pull request", default=True, required=False)

    def run(self, data, commit):
        url = os.environ["DEMO_SERVICE_URL"].rstrip("/") + "/run"
        body = json.dumps({"wave_size": data["wave_size"], "dry_run": bool(data["dry_run"])}).encode()
        req = urllib.request.Request(  # noqa: S310
            url, body, {"Content-Type": "application/json", "X-Demo-Key": os.environ["DEMO_SERVICE_KEY"]}
        )
        try:
            with urllib.request.urlopen(req, timeout=600) as resp:  # noqa: S310
                result = json.load(resp)
        except urllib.error.HTTPError as exc:
            self.log_failure(f"Service returned HTTP {exc.code}: {exc.read().decode(errors='replace')[:300]}")
            return None
        except OSError as exc:
            self.log_failure(f"Cannot reach the integration service at {url}: {exc}")
            return None
        for line in result["output"].splitlines():
            if line.startswith(("IQ:", "wave ")):
                self.log_info(line)
        if result["pr_url"]:
            self.log_success(f"Pull request opened: {result['pr_url']}")
        elif result["ok"]:
            self.log_success("Dry run complete, no pull request opened.")
        else:
            self.log_failure("The integration failed.")
        return result["output"]
