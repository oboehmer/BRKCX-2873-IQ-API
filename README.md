# BRKCX-2873: Programming Network Resilience with Cisco IQ APIs

Code for the Cisco Live session *Outpace the Threat: Programming Network Resilience with Cisco IQ APIs*.
It has two parts:

- **`iq_api`**: a small Python client for the Cisco IQ REST APIs, with examples.
- **`demo/`**: the session demo. An IQ hardening finding is joined with a CMDB (NetBox) and turned into a
  network-as-code pull request.

Cisco IQ has no sandbox. Every call acts on your account's real data. The client and all examples here only read.

## Install

Needs Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

This installs `iq_api` in editable mode, together with the test tools.

## Configure

Create a `.env` file in the repository root (it is git-ignored):

```
IQ_TOKEN=<API key token, starts with iqb_>
IQ_REGION=US          # US | EMEA | APJC
IQ_HOST=https://iq.cisco.com   # optional
```

How to create the API key and which role to give it: [docs/getting-started.md](docs/getting-started.md).
Use a key with the Viewer role.

## Use the client

```python
from iq_api import IQClient, IQError

with IQClient() as iq:
    total = iq.count("/api/asset/v1/physicalAssets", filter='criticality.importance == "CRITICAL"')
    for asset in iq.paginate("/api/asset/v1/physicalAssets", max=100, select=["serial", "model"], limit=500):
        print(asset["serial"], asset["model"])
```

- `get/post/put/patch/delete(path, **query)` return parsed JSON.
- `paginate()` and `list()` follow the `Link: rel="next"` header. `limit` caps the number of items.
- Failures raise `IQError` with `.status`, `.codes`, `.problem` and `.trace_id`.
- Idempotent GETs are retried on 429, 502, 503 and 504, honouring `Retry-After`.

## Examples

| Script | What it does |
|---|---|
| [examples/quickstart.py](examples/quickstart.py) | First page, `select`, `count`, pagination and error handling |
| [examples/report_estate.py](examples/report_estate.py) | Summarize the estate and export a CSV, with server-side `--filter` |
| [examples/ai_review.py](examples/ai_review.py) | Ask the IQ AI API for a change, with an approval gate before anything happens |

```bash
uv run python examples/quickstart.py
uv run python examples/report_estate.py --filter 'criticality.importance == "CRITICAL"' --limit 500
uv run python examples/ai_review.py importance --propose-only
```

## Demo: from IQ finding to pull request

IQ reports devices that are vulnerable to IOS-XE Web UI advisories, where Cisco names one mitigation: disable the HTTP server. `demo/nac_pr.py` finds them,
looks up the owner and change freeze of each device in NetBox (matched by serial), picks the most
critical devices that may change now, edits the nac-iosxe YAML, and opens a pull request for the owners.
Nothing is pushed to a device.

```bash
demo/local/netbox_local.sh up                                  # NetBox in Docker (or use demo/terraform for AWS)
uv run python demo/seed_netbox.py --env demo/local/.env         # seed devices from your IQ data
uv run python demo/nac_pr.py --env demo/local/.env              # dry run: shows the pull request
```

Design, decisions and the AWS setup: [demo/DESIGN.md](demo/DESIGN.md).

## Test

```bash
uv run pytest
```

All tests run offline.

## Develop

```bash
uv run pre-commit install    # ruff, ruff format and mypy run before every commit
uv run pre-commit run --all-files
```

## Layout

```
iq_api/         the client
examples/       read-only example scripts
tests/          tests for the client and the examples
demo/           the session demo (NetBox seeding, pull request, Terraform for AWS)
docs/           API access, API keys, MCP server
specs/          IQ OpenAPI documents (not committed)
```
