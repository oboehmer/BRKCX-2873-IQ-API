"""Devices that fail one IQ assessment rule, with the fields the demo needs (read-only).

The rule is identified by its evaluationKey (the procedure ID), not by the finding text.
"""

from iq_api import IQClient

FINDINGS = "/api/assessment/v1/findings"
ASSETS = "/api/asset/v1/physicalAssets"

# "Service Sequence Numbers" (IOS-XE hardening, severity LOW)
RULE_SEQUENCE_NUMBERS = "55d9bb20-1818-4d5b-aaab-64e640d055e6"

ASSET_FIELDS = ["serial", "model", "hostname", "criticality", "softwareVersion"]
IMPORTANCE_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
CHUNK = 20  # longer id filters are rejected by the gateway


def failing_asset_ids(iq: IQClient, rule: str = RULE_SEQUENCE_NUMBERS) -> list:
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


def affected_devices(iq: IQClient, rule: str = RULE_SEQUENCE_NUMBERS) -> list:
    """Failing devices, most critical first (stable order within an importance level)."""
    devices = fetch_assets(iq, failing_asset_ids(iq, rule))
    return sorted(devices, key=lambda a: (IMPORTANCE_ORDER.get(importance(a), 9), a["serial"]))
