"""Decide which affected devices go into NetBox and give them invented CMDB values (pure, no network).

Everything except the serial, model and importance is made up for the demo, so nothing real is published.
"""

import random
import re
from dataclasses import asdict, dataclass

# Share of the seeded devices per IQ importance level (scaled down when IQ has fewer)
QUOTA = {"CRITICAL": 16, "HIGH": 12, "MEDIUM": 2, "LOW": 10}
UNKNOWN_TO_CMDB = 4  # affected devices that are deliberately left out of NetBox
FREEZE_COUNT = 6  # seeded devices tagged change-freeze

SITES = {"FRA": "Frankfurt", "AMS": "Amsterdam", "BER": "Berlin", "MUC": "Munich", "VIE": "Vienna"}
TEAMS = {  # team: (service, maintenance window)
    "Campus Core": ("Campus backbone", "Sat 02:00-04:00 UTC"),
    "Campus Access": ("Office connectivity", "Sun 01:00-03:00 UTC"),
    "Data Center": ("Data center fabric", "Sat 22:00-23:59 UTC"),
    "Branch WAN": ("Branch connectivity", "Wed 22:00-23:30 UTC"),
    "Wireless": ("Wi-Fi", "Sun 03:00-05:00 UTC"),
}


@dataclass
class PlannedDevice:
    serial: str
    model: str
    importance: str
    name: str
    site: str
    team: str
    service: str
    maintenance_window: str
    freeze: bool


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def pick(devices: list[dict], importance: str, count: int, rng: random.Random) -> list[dict]:
    pool = [d for d in devices if (d.get("criticality") or {}).get("importance") == importance]
    return rng.sample(pool, min(count, len(pool)))


def build_plan(devices: list[dict], seed: int = 2873) -> dict[str, list]:
    """Return {'seeded': [PlannedDevice...], 'unknown': [IQ asset...]} from the IQ devices."""
    rng = random.Random(seed)
    chosen = {imp: pick(devices, imp, n, rng) for imp, n in QUOTA.items()}

    # a few of the most critical affected devices stay unknown to the CMDB
    critical = chosen["CRITICAL"]
    unknown = critical[-UNKNOWN_TO_CMDB:] if len(critical) > UNKNOWN_TO_CMDB else []
    chosen["CRITICAL"] = critical[: len(critical) - len(unknown)]

    seeded_assets = [d for imp in QUOTA for d in chosen[imp]]
    sites, teams = list(SITES), list(TEAMS)
    planned = []
    for i, asset in enumerate(seeded_assets):
        site, team = sites[i % len(sites)], teams[(i * 3 + i // len(sites)) % len(teams)]
        service, window = TEAMS[team]
        planned.append(
            PlannedDevice(
                serial=asset["serial"],
                model=asset["model"],
                importance=(asset.get("criticality") or {}).get("importance") or "NONE",
                name=f"sw-{site.lower()}-{i + 1:02d}",
                site=site,
                team=team,
                service=service,
                maintenance_window=window,
                freeze=False,
            )
        )

    # freeze the first CRITICAL devices so the top of the ranking shows a hold-back
    for dev in [p for p in planned if p.importance == "CRITICAL"][: FREEZE_COUNT - 2]:
        dev.freeze = True
    for dev in [p for p in planned if p.importance == "HIGH"][:2]:
        dev.freeze = True
    return {"seeded": planned, "unknown": unknown}


def plan_to_dict(plan: dict[str, list]) -> dict:
    return {
        "seeded": [asdict(p) for p in plan["seeded"]],
        "unknown": [{"serial": u["serial"], "model": u["model"]} for u in plan["unknown"]],
    }


def reviewer_for(team: str, default: str | None) -> str | None:
    """Teams are invented, so every team's reviewer is the same real GitHub handle."""
    return default
