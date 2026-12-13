"""Write a sample nac-iosxe baseline for every NetBox device into the network-as-code repository.

So that the remediation pull request shows only the configuration it adds, not whole new files:

  uv run python demo/seed_nac_repo.py --nac-repo ../BRKCX-2873-nac-demo

Needs NETBOX_URL and NETBOX_TOKEN (see demo/local/.env, loaded automatically). Existing files are left alone.
"""

import argparse
import os
from pathlib import Path

from nac_pr import DATA_DIR, cmdb_index, device_file
from remediations import apply_config
from seed_netbox import NetBox, load_default_env, load_env


def baseline(name: str) -> dict:
    """Plausible existing configuration for a device."""
    return {
        "system": {
            "hostname": name,
            "ip_domain_name": "demo.example.net",
            "ip_domain_lookup": False,
            "login_on_failure_log": True,
            "login_on_success_log": True,
        }
    }


def main() -> None:
    load_default_env()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", help="extra env file; .env and demo/local/.env load automatically")
    ap.add_argument("--nac-repo", required=True, help="local checkout of the network-as-code repository")
    args = ap.parse_args()
    if args.env:
        load_env(args.env)
    repo = Path(args.nac_repo).resolve()
    names = sorted(f["name"] for f in cmdb_index(NetBox(os.environ["NETBOX_URL"], os.environ["NETBOX_TOKEN"])).values())
    written = 0
    for name in names:
        path = repo / device_file(name)
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(apply_config(None, name, baseline(name)))
        written += 1
    print(f"wrote {written} baseline files under {repo / DATA_DIR} ({len(names) - written} already there)")


if __name__ == "__main__":
    main()
