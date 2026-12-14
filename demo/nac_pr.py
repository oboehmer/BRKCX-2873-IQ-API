"""IQ finding -> network-as-code pull request.

Finds the devices that fail the advisories of a remediation (see remediations.py) in Cisco IQ, joins them with the
NetBox CMDB by serial, and prepares wave 1 as a change to the nac-iosxe YAML: the mitigation the advisories name,
for each device. Default remediation: disable the HTTP server (IOS-XE Web UI advisories).

  # dry run: show the PR, change nothing
  uv run python demo/nac_pr.py --nac-repo ../nac-demo
  # also write the YAML files
  uv run python demo/nac_pr.py --nac-repo ../nac-demo --write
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
from remediations import DEFAULT, REMEDIATIONS, Remediation, apply_config, config_paths
from seed_netbox import FREEZE_TAG, NetBox, load_default_env, load_env

from iq_api import IQClient

WAVE_SIZE = 10
UNKNOWN_SHOWN = 10  # rows of the "not in the CMDB" table; the rest is counted
DATA_DIR = "data/devices"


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


def already_done(repo: Path | None, name: str, rem: Remediation) -> bool:
    if repo is None:
        return False
    path = repo / device_file(name)
    if not path.exists():
        return False
    text = path.read_text()
    return apply_config(text, name, rem.config) == text


def build_plan(
    affected: list, cmdb: dict, repo: Path | None, wave_size: int = WAVE_SIZE, rem: Remediation = DEFAULT
) -> Plan:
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
        dev.done = already_done(repo, dev.name, rem)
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


def pr_title(plan: Plan, rem: Remediation = DEFAULT) -> str:
    return f"{rem.action} on {len(plan.wave)} devices ({rem.title_scope}, wave 1)"


def pr_body(plan: Plan, total: int, rem: Remediation = DEFAULT) -> str:
    lines = [
        "## Why",
        f"Cisco IQ reports {total} devices that are vulnerable to "
        f"{len(rem.advisories)} {rem.advisory_group} advisories. {rem.mitigation} "
        f"This pull request applies it to wave 1, the {len(plan.wave)} most important devices that the CMDB says "
        "may change now.",
        "",
        "Advisories: " + ", ".join(sorted(rem.advisories.values())),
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
        "Each device gets " + " and ".join(f"`{path}`" for path in config_paths(rem.config)) + " in the nac-iosxe data "
        "model. CI validates the files against the nac-iosxe schema.",
        "",
        f"**Impact:** {rem.impact}",
        "",
        f"**Back-out:** {rem.backout}",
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
    lines += [f"- {item}" for item in rem.not_expressible]
    return "\n".join(lines) + "\n"


def write_files(plan: Plan, repo: Path, rem: Remediation = DEFAULT) -> list:
    paths = []
    for d in plan.wave:
        path = repo / device_file(d.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(apply_config(path.read_text() if path.exists() else None, d.name, rem.config))
        paths.append(device_file(d.name))
    return paths


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True)


def git_out(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False).stdout.strip()


def base_branch(repo: Path) -> str:
    """The default branch (origin/HEAD), main if unknown."""
    ref = git_out(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return ref.split("/", 1)[1] if "/" in ref else "main"


def sync_base(repo: Path) -> None:
    """Start from the up-to-date default branch, so merged waves count as done and open ones do not."""
    if git_out(repo, "status", "--porcelain", "--untracked-files=no"):
        raise SystemExit(f"{repo} has uncommitted changes; commit or discard them first")
    base = base_branch(repo)
    git(repo, "checkout", base)
    git(repo, "pull", "--ff-only", "-q")


def pr_state(existing_url: str, unchanged: bool) -> str:
    """What happens to the pull request: opened, updated (new commit or text) or unchanged (an open one is current)."""
    if not existing_url:
        return "opened"
    return "unchanged" if unchanged else "updated"


def open_pr(plan: Plan, total: int, repo: Path, paths: list, rem: Remediation = DEFAULT) -> str:
    """Open the pull request, or bring the open one for this remediation up to date. Returns its URL."""
    base = base_branch(repo)
    existing = subprocess.run(
        ["gh", "pr", "list", "--head", rem.branch, "--state", "open", "--json", "url", "-q", ".[0].url"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    git(repo, "fetch", "-q", "origin")
    git(repo, "checkout", "-B", rem.branch)
    git(repo, "add", "--", *paths)
    remote = f"origin/{rem.branch}"
    on_remote = bool(git_out(repo, "branch", "-r", "--list", remote))
    same = on_remote and subprocess.run(["git", "-C", str(repo), "diff", "--cached", "--quiet", remote]).returncode == 0
    if not same:
        git(repo, "commit", "-m", pr_title(plan, rem))
        git(repo, "push", "--force-with-lease", "-u", "origin", rem.branch)
    labels = owner_labels(plan)
    for label in labels:
        subprocess.run(["gh", "label", "create", label, "--force"], cwd=repo, check=True, capture_output=True)
    body = pr_body(plan, total, rem)
    if existing:
        edit = ["gh", "pr", "edit", existing, "--title", pr_title(plan, rem), "--body-file", "-"]
        for label in labels:
            edit += ["--add-label", label]
        subprocess.run(edit, cwd=repo, input=body, text=True, check=True, capture_output=True)
        url = existing
    else:
        cmd = ["gh", "pr", "create", "--title", pr_title(plan, rem), "--body-file", "-", "--head", rem.branch]
        for label in labels:
            cmd += ["--label", label]
        for who in reviewers(plan):
            cmd += ["--reviewer", who]
        url = (
            subprocess.run(cmd, cwd=repo, input=body, text=True, check=True, capture_output=True)
            .stdout.strip()
            .splitlines()[-1]
        )
    git(repo, "checkout", "-f", base)  # the branch is on GitHub now; leave the checkout on the default branch
    state = pr_state(existing, same)
    print(f"Pull request {state}: {url}")
    return url


def main() -> None:
    load_default_env()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", help="extra env file; .env and demo/local/.env load automatically")
    ap.add_argument("--nac-repo", help="local checkout of the network-as-code repository")
    ap.add_argument("--remediation", choices=sorted(REMEDIATIONS), default=DEFAULT.id)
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
    rem = REMEDIATIONS[args.remediation]

    if repo is not None and (args.write or args.pr):
        sync_base(repo)
    with IQClient() as iq:
        affected = iq_affected.affected_devices(iq, rem.advisories)
    cmdb = cmdb_index(NetBox(os.environ["NETBOX_URL"], os.environ["NETBOX_TOKEN"]))
    plan = build_plan(affected, cmdb, repo, args.wave_size, rem)

    print(f"IQ: {len(affected)} devices fail at least one of {len(rem.advisories)} {rem.advisory_group} advisories")
    print(
        f"wave {len(plan.wave)}, later {len(plan.later)}, frozen {len(plan.frozen)}, "
        f"no CMDB entry {len(plan.unknown)}, already done {len(plan.done)}\n"
    )
    if not plan.wave:
        print("Nothing to change.")
        return
    print(f"# {pr_title(plan, rem)}\nlabels: {', '.join(owner_labels(plan))}")
    print(f"reviewers: {', '.join(reviewers(plan))}\n")
    print(pr_body(plan, len(affected), rem))
    if args.write:
        assert repo is not None  # checked above
        paths = write_files(plan, repo, rem)
        print(f"wrote {len(paths)} files under {repo / DATA_DIR}")
        if args.pr:
            open_pr(plan, len(affected), repo, paths, rem)


if __name__ == "__main__":
    main()
