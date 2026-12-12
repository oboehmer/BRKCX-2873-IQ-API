"""Devices that fail the IOS-XE Web UI advisories, with the fields the demo needs (read-only).

Each advisory is identified by the evaluationKey of its findings (the procedure ID), not by the finding text.
A failing finding means the vulnerable configuration (HTTP server) is present. For these advisories Cisco's
bulletin names one mitigation until the software is upgraded: disable the HTTP server feature.
"""

from iq_api import IQClient

FINDINGS = "/api/assessment/v1/findings"
ASSETS = "/api/asset/v1/physicalAssets"

# evaluationKey (procedure ID) -> Cisco advisory ID. All HIGH, all "no workarounds ... however, disabling the
# HTTP Server feature eliminates the attack vector" (`no ip http server`, `no ip http secure-server`).
ADVISORIES = {
    "eb575a6c-ec1b-412b-a40d-a5d8487bcfd6": "cisco-sa-ios-webui-priv-esc-K8zvEWM",
    "3b287164-7b59-4052-aabb-e1e750672e31": "cisco-sa-web-cmdinj2-fOnjk2LD",
    "70159427-c159-44ca-9448-0f066a666d5e": "cisco-sa-webui-PZgQxjfG",
    "ce3a839f-3aee-4bb3-9901-d2a4016fa402": "cisco-sa-iosxe-webui-rce-uk8BXcUD",
    "c8ab3620-9a6c-4806-a4a8-bbd670954905": "cisco-sa-web-cmdinj4-S2TmH7GA",
    "264a69e8-e8d3-4a8d-8ed3-78d0afb0e688": "cisco-sa-web-cmdinj3-44st5CcA",
    "c7842ee7-6ad1-4718-acd4-0df12e115d0f": "cisco-sa-webui-cmdinj-zM283Zdw",
}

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
    rules = ADVISORIES if rules is None else rules
    failing: dict = {}
    for key, advisory in rules.items():
        for asset_id in failing_asset_ids(iq, key):
            failing.setdefault(asset_id, []).append(advisory)
    devices = fetch_assets(iq, sorted(failing))
    for device in devices:
        device["advisories"] = sorted(failing[device["id"]])
    return sorted(devices, key=lambda a: (IMPORTANCE_ORDER.get(importance(a), 9), a["serial"]))
