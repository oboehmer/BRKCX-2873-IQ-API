"""IQ finding -> network-as-code pull request.

Finds the devices that fail the IOS-XE Web UI security advisories in Cisco IQ, joins them with the NetBox CMDB by
serial, and prepares wave 1 as a change to the nac-iosxe YAML: the mitigation named in the advisories, the HTTP
server disabled (`system.http.server: false`, `secure_server: false`), for each device.

  # dry run: show the PR, change nothing
  uv run python demo/nac_pr.py --env demo/local/.env --nac-repo ../nac-demo
  # also write the YAML files
  uv run python demo/nac_pr.py --env demo/local/.env --nac-repo ../nac-demo --write
  # also branch, commit, push, open the PR
  uv run python demo/nac_pr.py ... --pr

Read-only towards IQ and NetBox. Without --write nothing is touched; without --pr nothing is pushed.
Needs IQ_TOKEN (see .env), NETBOX_URL and NETBOX_TOKEN.
"""

import argparse
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import iq_affected
from seed_netbox import FREEZE_TAG, NetBox, load_env

from iq_api import IQClient

WAVE_SIZE = 10
UNKNOWN_SHOWN = 10  # rows of the "not in the CMDB" table; the rest is counted
DATA_DIR = "data/devices"
BRANCH = "iq/disable-http-server"

# Findings without a configuration mitigation, or one the nac-iosxe data model cannot express: no pull request.
NOT_EXPRESSIBLE = [
    'Advisories that say "no workarounds": the fix is a software upgrade (privilege escalation, arbitrary code '
    "execution, digital signature bypass and others).",
    "SNMP denial of service: the mitigation (restrict SNMP access) needs manual verification "
    "and has no key in the data model.",
]


@dataclass
class Device:
    """One IQ-affected device, with what the CMDB knows about it (if anything)."""

    serial: str
    model: str
    importance: str
    name: str = ""
    site: str = ""
    team: str = ""
    service: str = ""
    window: str = ""
    reviewer: str = ""
    frozen: bool = False
    advisories: list = field(default_factory=list)
    in_cmdb: bool = False
    done: bool = False


@dataclass
class Plan:
    wave: list[Device] = field(default_factory=list)
    later: list[Device] = field(default_factory=list)  # eligible, but beyond the wave size
    frozen: list[Device] = field(default_factory=list)
    unknown: list[Device] = field(default_factory=list)  # no CMDB entry
    done: list[Device] = field(default_factory=list)  # YAML already enables it


def cmdb_index(nb: NetBox) -> dict:
    """Serial -> NetBox facts, with the owner's GitHub reviewer taken from the tenant."""
    reviewers = {
        t["id"]: (t.get("custom_fields") or {}).get("github_reviewer") or ""
        for t in nb.get("tenancy/tenants", limit=1000)["results"]
    }
    index = {}
    for d in nb.get("dcim/devices", limit=1000)["results"]:
        if not d.get("serial"):
            continue
        tenant = d.get("tenant") or {}
        cf = d.get("custom_fields") or {}
        index[d["serial"]] = {
            "name": d["name"],
            "site": (d.get("site") or {}).get("slug", ""),
            "team": tenant.get("name", ""),
            "service": cf.get("service") or "",
            "window": cf.get("maintenance_window") or "",
            "reviewer": reviewers.get(tenant.get("id"), ""),
            "frozen": any(t["slug"] == FREEZE_TAG for t in d.get("tags", [])),
        }
    return index


def device_file(name: str) -> str:
    return f"{DATA_DIR}/{name}.nac.yaml"


def render_yaml(name: str) -> str:
    return (
        "---\n"
        "iosxe:\n"
        "  devices:\n"
        f"    - name: {name}\n"
        "      configuration:\n"
        "        system:\n"
        "          http:\n"
        "            server: false\n"
        "            secure_server: false\n"
    )


def already_done(repo: Path | None, name: str) -> bool:
    if repo is None:
        return False
    path = repo / device_file(name)
    return path.exists() and "server: false" in path.read_text()


def build_plan(affected: list, cmdb: dict, repo: Path | None, wave_size: int = WAVE_SIZE) -> Plan:
    """Split IQ's affected devices (most critical first) into wave, later, frozen, unknown, done."""
    plan = Plan()
    for asset in affected:
        dev = Device(
            serial=asset["serial"],
            model=asset.get("model") or "",
            importance=iq_affected.importance(asset),
            advisories=asset.get("advisories", []),
        )
        facts = cmdb.get(dev.serial)
        if facts is None:
            plan.unknown.append(dev)
            continue
        dev.in_cmdb = True
        for key, value in facts.items():
            setattr(dev, key, value)
        dev.done = already_done(repo, dev.name)
        if dev.done:
            plan.done.append(dev)
        elif dev.frozen:
            plan.frozen.append(dev)
        elif len(plan.wave) < wave_size:
            plan.wave.append(dev)
        else:
            plan.later.append(dev)
    return plan


def owner_labels(plan: Plan) -> list:
    return sorted({"owner:" + d.team.lower().replace(" ", "-") for d in plan.wave if d.team})


def reviewers(plan: Plan) -> list:
    return sorted({d.reviewer for d in plan.wave if d.reviewer})


def pr_title(plan: Plan) -> str:
    return f"Disable the HTTP server on {len(plan.wave)} devices (IQ Web UI advisories, wave 1)"


def pr_body(plan: Plan, total: int) -> str:
    lines = [
        "## Why",
        f"Cisco IQ reports {total} devices that are vulnerable to "
        f"{len(iq_affected.ADVISORIES)} IOS-XE Web UI advisories "
        "(all HIGH). Cisco names one mitigation until the software is upgraded: disable the HTTP server feature. "
        f"This pull request applies it to wave 1, the {len(plan.wave)} most important devices that the CMDB says "
        "may change now.",
        "",
        "Advisories: " + ", ".join(sorted(iq_affected.ADVISORIES.values())),
        "",
        "## Wave 1",
        "| Device | Serial | Model | IQ importance | Advisories | Owner | Service | Deploy window |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for d in plan.wave:
        lines.append(
            f"| {d.name} | {d.serial} | {d.model} | {d.importance} | {len(d.advisories)} | {d.team} "
            f"| {d.service} | {d.window} |"
        )
    lines += [
        "",
        "Each device gets `system.http.server: false` and `system.http.secure_server: false` in the nac-iosxe data "
        "model. CI validates the files against the nac-iosxe schema.",
        "",
        "**Impact:** this also turns off the Web UI and everything that uses the HTTP(S) server, such as RESTCONF. "
        "Owners: confirm that nothing you run depends on it. The permanent fix is the software upgrade.",
        "",
    ]
    if plan.frozen:
        lines += [
            f"## Held back: change freeze ({len(plan.frozen)})",
            "| Device | Serial | IQ importance | Owner |",
            "|---|---|---|---|",
        ]
        lines += [f"| {d.name} | {d.serial} | {d.importance} | {d.team} |" for d in plan.frozen]
        lines.append("")
    if plan.unknown:
        by_level: dict[str, int] = {}
        for d in plan.unknown:
            by_level[d.importance] = by_level.get(d.importance, 0) + 1
        counts = ", ".join(
            f"{n} {lvl}"
            for lvl, n in sorted(by_level.items(), key=lambda kv: iq_affected.IMPORTANCE_ORDER.get(kv[0], 9))
        )
        lines += [
            f"## Not in the CMDB ({len(plan.unknown)}: {counts})",
            "IQ reports these devices, NetBox does not know them. No owner, no window: left out. Most important first:",
            "| Serial | Model | IQ importance |",
            "|---|---|---|",
        ]
        lines += [f"| {d.serial} | {d.model} | {d.importance} |" for d in plan.unknown[:UNKNOWN_SHOWN]]
        if len(plan.unknown) > UNKNOWN_SHOWN:
            lines.append(f"| ... {len(plan.unknown) - UNKNOWN_SHOWN} more | | |")
        lines.append("")
    if plan.later:
        lines += [f"## Later waves ({len(plan.later)})", "Eligible, not in this wave.", ""]
    lines += ["## Not expressible in the data model", "No pull request for these IQ findings, review them manually:"]
    lines += [f"- {item}" for item in NOT_EXPRESSIBLE]
    return "\n".join(lines) + "\n"


def write_files(plan: Plan, repo: Path) -> list:
    paths = []
    for d in plan.wave:
        path = repo / device_file(d.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_yaml(d.name))
        paths.append(device_file(d.name))
    return paths


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True)


def open_pr(plan: Plan, total: int, repo: Path, paths: list) -> None:
    git(repo, "checkout", "-B", BRANCH)
    git(repo, "add", "--", *paths)
    git(repo, "commit", "-m", pr_title(plan))
    git(repo, "push", "--force-with-lease", "-u", "origin", BRANCH)
    cmd = ["gh", "pr", "create", "--title", pr_title(plan), "--body-file", "-", "--head", BRANCH]
    for label in owner_labels(plan):
        subprocess.run(["gh", "label", "create", label, "--force"], cwd=repo, check=True, capture_output=True)
        cmd += ["--label", label]
    for who in reviewers(plan):
        cmd += ["--reviewer", who]
    subprocess.run(cmd, cwd=repo, input=pr_body(plan, total), text=True, check=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", help="env file with NETBOX_URL and NETBOX_TOKEN (and IQ_TOKEN)")
    ap.add_argument("--nac-repo", help="local checkout of the network-as-code repository")
    ap.add_argument("--wave-size", type=int, default=WAVE_SIZE)
    ap.add_argument("--write", action="store_true", help="write the YAML files into --nac-repo")
    ap.add_argument("--pr", action="store_true", help="also branch, commit, push and open the pull request")
    args = ap.parse_args()
    if args.env:
        load_env(args.env)
    if args.pr:
        args.write = True
    if args.write and not args.nac_repo:
        ap.error("--write and --pr need --nac-repo")
    repo = Path(args.nac_repo).resolve() if args.nac_repo else None

    with IQClient() as iq:
        affected = iq_affected.affected_devices(iq)
    cmdb = cmdb_index(NetBox(os.environ["NETBOX_URL"], os.environ["NETBOX_TOKEN"]))
    plan = build_plan(affected, cmdb, repo, args.wave_size)

    print(f"IQ: {len(affected)} devices fail at least one of {len(iq_affected.ADVISORIES)} Web UI advisories")
    print(
        f"wave {len(plan.wave)}, later {len(plan.later)}, frozen {len(plan.frozen)}, "
        f"no CMDB entry {len(plan.unknown)}, already done {len(plan.done)}\n"
    )
    if not plan.wave:
        print("Nothing to change.")
        return
    print(f"# {pr_title(plan)}\nlabels: {', '.join(owner_labels(plan))}\nreviewers: {', '.join(reviewers(plan))}\n")
    print(pr_body(plan, len(affected)))
    if args.write:
        assert repo is not None  # checked above
        paths = write_files(plan, repo)
        print(f"wrote {len(paths)} files under {repo / DATA_DIR}")
        if args.pr:
            open_pr(plan, len(affected), repo, paths)


if __name__ == "__main__":
    main()
