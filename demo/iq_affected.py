"""Devices that fail a set of Cisco IQ advisories, with the fields the demo needs (read-only).

Each advisory is identified by the evaluationKey of its findings (the procedure ID), not by the finding text.
A failing finding means the vulnerable configuration is present. The advisory sets live in remediations.py.
"""

from remediations import DEFAULT

from iq_api import IQClient

FINDINGS = "/api/assessment/v1/findings"
ASSETS = "/api/asset/v1/physicalAssets"

ASSET_FIELDS = ["id", "serial", "model", "hostname", "criticality", "softwareVersion"]
IMPORTANCE_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
CHUNK = 20  # longer id filters are rejected by the gateway


def failing_asset_ids(iq: IQClient, rule: str) -> list:
    """IDs of the assets with a failing finding for the rule."""
    flt = f'result == "FAIL" && evaluationKey == "{rule}"'
    refs = (item["asset"] for item in iq.paginate(FINDINGS, filter=flt, max=500, select=["asset"]))
    return sorted({ref.rsplit("/", 1)[1] for ref in refs})


def fetch_assets(iq: IQClient, ids: list) -> list:
    """Asset records for the IDs, fetched in small filter chunks."""
    assets = []
    for i in range(0, len(ids), CHUNK):
        flt = " || ".join(f'id == "{x}"' for x in ids[i : i + CHUNK])
        assets += iq.list(ASSETS, filter=flt, max=100, select=ASSET_FIELDS)
    return assets


def importance(asset: dict) -> str:
    return (asset.get("criticality") or {}).get("importance") or "NONE"


def affected_devices(iq: IQClient, rules: dict | None = None) -> list:
    """Devices failing at least one advisory, most critical first (stable within an importance level).

    Each device gets an "advisories" list with the advisory IDs it fails.
    """
    rules = DEFAULT.advisories if rules is None else rules
    failing: dict = {}
    for key, advisory in rules.items():
        for asset_id in failing_asset_ids(iq, key):
            failing.setdefault(asset_id, []).append(advisory)
    devices = fetch_assets(iq, sorted(failing))
    for device in devices:
        device["advisories"] = sorted(failing[device["id"]])
    return sorted(devices, key=lambda a: (IMPORTANCE_ORDER.get(importance(a), 9), a["serial"]))
