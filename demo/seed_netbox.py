"""Seed NetBox with the demo CMDB: devices matched to IQ by serial, with owner, service, window and freeze.

  uv run python demo/seed_netbox.py --dry-run                  # show the plan, touch nothing
  uv run python demo/seed_netbox.py                            # seed a local NetBox
  uv run python demo/seed_netbox.py --aws-secret brkcx-2873/netbox-admin --reviewer <github-handle>

Safe to run repeatedly: every object is looked up before it is created.
Needs IQ_TOKEN (see .env) to read the affected devices from IQ.
"""

import argparse
import json
import os
import secrets
import subprocess
from pathlib import Path

import iq_affected
import requests
import seed_plan

from iq_api import IQClient

FREEZE_TAG = "change-freeze"


class NetBox:
    """Small NetBox REST client with get-or-create."""

    def __init__(self, url: str, token: str):
        self.base = url.rstrip("/")
        self.http = requests.Session()
        scheme = "Bearer" if token.startswith("nbt_") else "Token"
        self.http.headers.update({"Authorization": f"{scheme} {token}", "Accept": "application/json"})

    def _check(self, response: requests.Response) -> dict:
        if not response.ok:
            raise SystemExit(
                f"NetBox {response.request.method} {response.url} -> {response.status_code}: {response.text[:300]}"
            )
        return response.json() if response.content else {}

    def get(self, path: str, **params) -> dict:
        return self._check(self.http.get(f"{self.base}/api/{path}/", params=params, timeout=30))

    def post(self, path: str, payload: dict) -> dict:
        return self._check(self.http.post(f"{self.base}/api/{path}/", json=payload, timeout=30))

    def patch(self, path: str, payload: dict) -> dict:
        return self._check(self.http.patch(f"{self.base}/api/{path}/", json=payload, timeout=30))

    def delete(self, path: str, object_id: int) -> None:
        self._check(self.http.delete(f"{self.base}/api/{path}/{object_id}/", timeout=30))

    def ensure(self, path: str, lookup: dict, payload: dict | None = None) -> dict:
        """Return the object matching lookup, creating it with lookup+payload when missing."""
        found = self.get(path, **lookup)["results"]
        if found:
            return found[0]
        return self.post(path, {**lookup, **(payload or {})})


def seed_schema(nb: NetBox, reviewer: str | None) -> dict:
    """Custom fields, tag, manufacturer, role, sites, tenants; returns the object ids by key."""
    nb.ensure(
        "extras/custom-fields",
        {"name": "service"},
        {"object_types": ["dcim.device"], "type": "text", "label": "Service"},
    )
    nb.ensure(
        "extras/custom-fields",
        {"name": "maintenance_window"},
        {"object_types": ["dcim.device"], "type": "text", "label": "Maintenance window"},
    )
    nb.ensure(
        "extras/custom-fields",
        {"name": "github_reviewer"},
        {"object_types": ["tenancy.tenant"], "type": "text", "label": "GitHub reviewer"},
    )
    nb.ensure("extras/tags", {"slug": FREEZE_TAG}, {"name": FREEZE_TAG, "color": "f44336"})
    ids = {
        "manufacturer": nb.ensure("dcim/manufacturers", {"slug": "cisco"}, {"name": "Cisco"})["id"],
        "role": nb.ensure("dcim/device-roles", {"slug": "switch"}, {"name": "Switch", "color": "2196f3"})["id"],
        "sites": {},
        "tenants": {},
    }
    for code, city in seed_plan.SITES.items():
        ids["sites"][code.lower()] = nb.ensure(
            "dcim/sites", {"slug": code.lower()}, {"name": city, "status": "active"}
        )["id"]
    for team in seed_plan.TEAMS:
        ids["tenants"][team] = nb.ensure(
            "tenancy/tenants",
            {"slug": seed_plan.slug(team)},
            {"name": team, "custom_fields": {"github_reviewer": reviewer}},
        )["id"]
    return ids


def seed_devices(nb: NetBox, plan: dict, ids: dict) -> int:
    types = {}
    for dev in plan["seeded"]:
        if dev.model not in types:
            types[dev.model] = nb.ensure(
                "dcim/device-types",
                {"slug": seed_plan.slug(dev.model)},
                {"manufacturer": ids["manufacturer"], "model": dev.model},
            )["id"]
        nb.ensure(
            "dcim/devices",
            {"serial": dev.serial},
            {
                "name": dev.name,
                "device_type": types[dev.model],
                "role": ids["role"],
                "site": ids["sites"][dev.site.lower()],
                "tenant": ids["tenants"][dev.team],
                "status": "active",
                "custom_fields": {"service": dev.service, "maintenance_window": dev.maintenance_window},
                "tags": [{"slug": FREEZE_TAG}] if dev.freeze else [],
            },
        )
    return len(plan["seeded"])


# Columns of the device list for the demo: owner and maintenance window next to the serial (the match key)
DEVICE_COLUMNS = [
    "name",
    "status",
    "tenant",
    "site",
    "device_type",
    "serial",
    "cf_service",
    "cf_maintenance_window",
    "tags",
]


def table_preferences(nb: NetBox) -> None:
    """Show the demo columns in the device list of the user that owns the token."""
    nb.patch("users/config", {"tables": {"DeviceTable": {"columns": DEVICE_COLUMNS, "ordering": ["name"]}}})


READ_OBJECTS = [
    "dcim.device",
    "dcim.devicetype",
    "dcim.site",
    "dcim.manufacturer",
    "dcim.devicerole",
    "tenancy.tenant",
    "extras.tag",
]


def readonly_token(nb: NetBox) -> str:
    """A token that can only read what the pipeline needs. Replaces any earlier one (the secret is shown once)."""
    user = nb.ensure(
        "users/users", {"username": "pipeline-ro"}, {"password": secrets.token_urlsafe(24), "is_active": True}
    )
    nb.ensure(
        "users/permissions",
        {"name": "pipeline read-only"},
        {"enabled": True, "actions": ["view"], "object_types": READ_OBJECTS, "users": [user["id"]]},
    )
    for old in nb.get("users/tokens", user_id=user["id"])["results"]:
        nb.delete("users/tokens", old["id"])
    token = nb.post(
        "users/tokens", {"user": user["id"], "write_enabled": False, "description": "demo pipeline (read-only)"}
    )
    return f"nbt_{token['key']}.{token['token']}"


def aws_secret(secret_id: str, region: str) -> dict:
    out = subprocess.run(
        [
            "aws",
            "secretsmanager",
            "get-secret-value",
            "--region",
            region,
            "--secret-id",
            secret_id,
            "--query",
            "SecretString",
            "--output",
            "text",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)


def store_secret(secret_id: str, region: str, value: dict) -> None:
    subprocess.run(
        [
            "aws",
            "secretsmanager",
            "put-secret-value",
            "--region",
            region,
            "--secret-id",
            secret_id,
            "--secret-string",
            "file:///dev/stdin",
        ],
        input=json.dumps(value),
        text=True,
        check=True,
        capture_output=True,
    )


def load_env(path: str) -> None:
    for line in Path(path).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


def load_default_env() -> None:
    """Load .env (repo root) and demo/local/.env if present; variables already set win."""
    here = Path(__file__).resolve().parent
    for path in (here.parent / ".env", here / "local" / ".env"):
        if path.is_file():
            load_env(str(path))


def main() -> None:
    load_default_env()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="print the plan and exit")
    ap.add_argument("--env", help="extra env file; .env and demo/local/.env load automatically")
    ap.add_argument("--aws-secret", help="Secrets Manager id holding {url, token}, for example brkcx-2873/netbox-admin")
    ap.add_argument("--readonly-secret", help="store a read-only token in this Secrets Manager id")
    ap.add_argument("--region", default=os.getenv("AWS_REGION", "eu-central-1"))
    ap.add_argument(
        "--reviewer", default=os.getenv("GITHUB_REVIEWER"), help="GitHub handle that reviews every team's pull requests"
    )
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "seed" / "seed.json"))
    args = ap.parse_args()

    with IQClient() as iq:
        devices = iq_affected.affected_devices(iq)
    plan = seed_plan.build_plan(devices)
    print(
        f"IQ: {len(devices)} affected devices; seeding {len(plan['seeded'])}, "
        f"leaving {len(plan['unknown'])} unknown to NetBox, "
        f"{sum(p.freeze for p in plan['seeded'])} in a freeze"
    )
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(seed_plan.plan_to_dict(plan), indent=2))
    print(f"plan written to {args.out} (not committed: it holds real serial numbers)")
    if args.dry_run:
        return

    if args.env:
        load_env(args.env)
    if args.aws_secret:
        secret = aws_secret(args.aws_secret, args.region)
        url, token = secret["url"], secret["token"]
    else:
        url, token = os.getenv("NETBOX_URL"), os.getenv("NETBOX_TOKEN")
    if not url or not token:
        raise SystemExit("No NetBox: pass --env or --aws-secret, or set NETBOX_URL and NETBOX_TOKEN")

    nb = NetBox(url, token)
    ids = seed_schema(nb, args.reviewer)
    print(f"NetBox: seeded {seed_devices(nb, plan, ids)} devices at {url}")
    table_preferences(nb)
    if args.readonly_secret:
        store_secret(args.readonly_secret, args.region, {"url": url, "token": readonly_token(nb)})
        print(f"read-only token stored in {args.readonly_secret}")


if __name__ == "__main__":
    main()
