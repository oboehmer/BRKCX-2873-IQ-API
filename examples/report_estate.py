"""BRKCX-2873: summarize the physical-asset estate and export it to CSV (read-only).

Run:  uv run python examples/report_estate.py [--filter 'criticality.importance == "CRITICAL"']
                                              [--limit N] [--out estate.csv]
"""

import argparse
import csv
from collections import Counter

from iq_api import IQClient

ASSETS = "/api/asset/v1/physicalAssets"
FIELDS = ["model", "serial", "status", "softwareVersion"]


def build_report(iq: IQClient, limit=None, filter=None):
    """Page through the assets (only the fields we need) and return (rows, per-status counts)."""
    rows = iq.list(ASSETS, limit=limit, select=FIELDS, filter=filter, max=1000)  # filter runs on the server
    return rows, Counter(r.get("status") for r in rows)


def write_csv(rows, path):
    with open(path, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["id"] + FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, help="stop after N assets (default: all)")
    ap.add_argument("--filter", help='server-side filter, e.g. criticality.importance == "CRITICAL"')
    ap.add_argument("--out", default="estate.csv")
    args = ap.parse_args()
    with IQClient() as iq:
        rows, by_status = build_report(iq, limit=args.limit, filter=args.filter)
    write_csv(rows, args.out)
    print(f"{len(rows)} assets -> {args.out}")
    for status, n in by_status.most_common():
        print(f"  {status or '-':<20} {n}")
