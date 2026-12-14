"""NetBox custom script: ask the integration service to open a remediation pull request.

Runs inside NetBox. Reads DEMO_SERVICE_URL and DEMO_SERVICE_KEY from the container environment.
"""

import json
import os
import urllib.error
import urllib.request

from extras.scripts import BooleanVar, ChoiceVar, IntegerVar, Script

# Keep in sync with REMEDIATIONS in demo/remediations.py (this script runs inside NetBox and cannot import it).
REMEDIATIONS = [
    ("iosxe-web-ui-http-server", "IOS-XE Web UI advisories: disable the HTTP server"),
]


class IQRemediation(Script):
    class Meta:
        name = "Cisco IQ: propose remediation"
        description = (
            "Finds devices that fail the Cisco IQ advisories of the chosen remediation, ranks them by IQ "
            "importance, skips devices tagged change-freeze, and opens a pull request with the configuration "
            "change in the network-as-code repository."
        )
        commit_default = False
        scheduling_enabled = False

    remediation = ChoiceVar(choices=REMEDIATIONS, description="Which advisories and which fix")
    wave_size = IntegerVar(description="Devices in this wave", default=10, min_value=1, max_value=50)
    dry_run = BooleanVar(description="Show the plan only, open no pull request", default=True, required=False)

    def run(self, data, commit):
        url = os.environ["DEMO_SERVICE_URL"].rstrip("/") + "/run"
        body = json.dumps(
            {"remediation": data["remediation"], "wave_size": data["wave_size"], "dry_run": bool(data["dry_run"])}
        ).encode()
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
            state = result.get("pr_state") or "opened"
            note = {"unchanged": " (already open and up to date, nothing duplicated)", "updated": " (open PR updated)"}
            self.log_success(f"Pull request {state}: {result['pr_url']}{note.get(state, '')}")
        elif result["ok"]:
            self.log_success("Dry run complete, no pull request opened.")
        else:
            self.log_failure("The integration failed.")
        return result["output"]
