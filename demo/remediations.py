"""The remediations the integration can propose.

A remediation ties a set of Cisco IQ advisories (by the evaluationKey of their findings) to the configuration
change in the nac-iosxe data model that mitigates them. To offer another one, add an entry to REMEDIATIONS (and its
id and label to the choices in demo/netbox_scripts/iq_remediation.py).
"""

import io
from dataclasses import dataclass, field

from ruamel.yaml import YAML


@dataclass(frozen=True)
class Remediation:
    id: str
    label: str  # shown in the NetBox script form
    action: str  # imperative phrase for the PR title, for example "Disable the HTTP server"
    advisory_group: str  # for example "IOS-XE Web UI"
    advisories: dict  # evaluationKey (procedure ID) -> Cisco advisory ID
    config: dict  # nac-iosxe device configuration written into each device file
    mitigation: str  # what the advisories say, for the PR text
    impact: str
    backout: str  # how to undo it (the 'what if' of the change)
    branch: str
    not_expressible: list = field(default_factory=list)  # IQ findings that get no pull request

    @property
    def title_scope(self) -> str:
        return f"IQ {self.advisory_group} advisories"


WEB_UI = Remediation(
    id="iosxe-web-ui-http-server",
    label="IOS-XE Web UI advisories: disable the HTTP server",
    action="Disable the HTTP server",
    advisory_group="IOS-XE Web UI",
    # All HIGH, all "no workarounds ... however, disabling the HTTP Server feature eliminates the attack vector"
    # (`no ip http server`, `no ip http secure-server`).
    advisories={
        "eb575a6c-ec1b-412b-a40d-a5d8487bcfd6": "cisco-sa-ios-webui-priv-esc-K8zvEWM",
        "3b287164-7b59-4052-aabb-e1e750672e31": "cisco-sa-web-cmdinj2-fOnjk2LD",
        "70159427-c159-44ca-9448-0f066a666d5e": "cisco-sa-webui-PZgQxjfG",
        "ce3a839f-3aee-4bb3-9901-d2a4016fa402": "cisco-sa-iosxe-webui-rce-uk8BXcUD",
        "c8ab3620-9a6c-4806-a4a8-bbd670954905": "cisco-sa-web-cmdinj4-S2TmH7GA",
        "264a69e8-e8d3-4a8d-8ed3-78d0afb0e688": "cisco-sa-web-cmdinj3-44st5CcA",
        "c7842ee7-6ad1-4718-acd4-0df12e115d0f": "cisco-sa-webui-cmdinj-zM283Zdw",
    },
    config={"system": {"http": {"server": False, "secure_server": False}}},
    mitigation="Cisco names one mitigation until the software is upgraded: disable the HTTP server feature.",
    impact=(
        "this also turns off the Web UI and everything that uses the HTTP(S) server, such as RESTCONF. "
        "Owners: confirm that nothing you run depends on it. The permanent fix is the software upgrade."
    ),
    backout=(
        "revert this pull request and deploy again; the next apply turns the HTTP server back on. "
        "In an emergency, `ip http server` and `ip http secure-server` on the device do the same, but the next "
        "apply removes them again."
    ),
    branch="iq/disable-http-server",
    not_expressible=[
        'Advisories that say "no workarounds": the fix is a software upgrade (privilege escalation, arbitrary code '
        "execution, digital signature bypass and others).",
        "SNMP denial of service: the mitigation (restrict SNMP access) needs manual verification "
        "and has no key in the data model.",
    ],
)

REMEDIATIONS = {r.id: r for r in (WEB_UI,)}
DEFAULT = WEB_UI


def _yaml() -> YAML:
    yml = YAML()  # round-trip: keeps comments and key order, so a merge shows up as only the added lines
    yml.explicit_start = True
    yml.indent(mapping=2, sequence=4, offset=2)
    return yml


def _merge(target: dict, config: dict) -> None:
    for key, value in config.items():
        if isinstance(value, dict):
            if not isinstance(target.get(key), dict):
                target[key] = {}
            _merge(target[key], value)
        else:
            target[key] = value


def apply_config(existing: str | None, name: str, config: dict) -> str:
    """The device file with the configuration merged into the named device; created if there is no file."""
    yml = _yaml()
    doc = yml.load(existing) if existing else None
    if not isinstance(doc, dict):
        doc = {}
    devices = doc.setdefault("iosxe", {}).setdefault("devices", [])
    device = next((d for d in devices if d.get("name") == name), None)
    if device is None:
        device = {"name": name}
        devices.append(device)
    _merge(device.setdefault("configuration", {}), config)
    out = io.StringIO()
    yml.dump(doc, out)
    return out.getvalue()


def config_paths(config: dict, prefix: str = "") -> list:
    """Dotted paths of the leaf settings, for example system.http.server."""
    out: list = []
    for key, value in config.items():
        path = f"{prefix}{key}"
        out += config_paths(value, path + ".") if isinstance(value, dict) else [path]
    return out
