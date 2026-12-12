# Getting started: Cisco IQ API access

No official Python SDK is documented; the IQ APIs are plain HTTPS + JSON, so `iq_api` is a thin
wrapper (depends on `requests` and `python-dotenv`) that keeps HTTP details out of demo code.
Conventions come from the Cisco IQ docs (Getting Started, Authentication): https://iq.cisco.com/docs/saas/getting-started/index.html and https://iq.cisco.com/apidocs.

## Setup

`.env` (loaded automatically):

```
IQ_TOKEN=<API key "token" value returned when the key was created>
IQ_REGION=US          # US | EMEA | APJC (default US)
IQ_HOST=https://iq.cisco.com   # optional; default is the regional host of IQ_REGION
```

`IQ_TOKEN` must be an API key token (starts with `iqb_`), not the account ID. See
[Getting an API key](#getting-an-api-key) below.

`IQ_HOST` (or `IQClient(host=...)`) sets the base URL. Without it, requests go to the regional host
(`us-west-2`, `eu-central-1`, `ap-southeast-2` `.iq.cisco.com`). On the global host `iq.cisco.com`
the client adds the required `X-IQ-Region: <IQ_REGION>` header itself. Only `https` is accepted. A
key sent to the wrong region gets `401`.

## Getting an API key

`POST /api/iam/v1/apiKeys` needs a credential, so the first key is created from the console's
**Try it** button, which uses your signed-in browser session (IQ docs: Introduction):

1. Sign in at <https://iq.cisco.com>, open *API Reference → Identity and Access Management API →
   API Keys → `POST /apiKeys` → Try it*.
2. Body (the token is returned **once**; copy it immediately):

   ```json
   {
     "displayName": "BRKCX-2873 demo",
     "expiresAt": "2027-03-31T00:00:00Z",
     "keyType": "BEARER",
     "owner": "/iam/v1/users/<your-user-id>",
     "roleAssignment": { "role": "/iam/v1/roles/<viewer-role-id>", "resourceGroups": [] }
   }
   ```

   - `owner` is required in practice (despite the docs saying it defaults to the caller). Find your
     user ID with `GET /api/iam/v1/users?filter=email == "<you>"`.
   - Use the built-in **Viewer** role (read access + own-key self-service) for least privilege; find
     its ID with `GET /api/iam/v1/roles`.
   - The key's permissions are those of its owner/role. Revoke with
     `POST /api/iam/v1/apiKeys/{id}/revoke`.
3. Put the token in `.env` as `IQ_TOKEN`. `.env` is git-ignored; never commit or paste it.

Calling the API with `fetch`/`curl` from outside the console UI is not possible for this bootstrap
call: browser-session requests need the console's CSRF handling (`authn.browser_csrf_invalid`).

The console shows a banner on accounts that don't have the new API experience yet (rollout "before
Nov 17, 2026"; early access via `ciq-api-access@cisco.com` with the Account ID). The IAM API was
already enabled on this account when the key above was created.

## Driving the console from Chrome (optional, used to bootstrap the key)

An AI agent can do the console steps above through a Chrome DevTools MCP server attached to a
dedicated Chrome profile.

1. **Start Chrome with remote debugging** on a non-default profile (Chrome refuses the debug port
   on the default profile) and sign in to IQ in it:

   ```bash
   "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
     --remote-debugging-port=9223 --user-data-dir="$HOME/.chrome-mcp-profile"
   ```

   Check: `curl -s http://127.0.0.1:9223/json/version`. The port exposes full control of that
   browser (all tabs, cookies, signed-in sessions) to anything on localhost, so only run it in a
   dedicated profile and close it when done.
2. **MCP server config** (Claude Code, `~/.claude.json`):

   ```json
   "mcpServers": {
     "chrome-devtools": {
       "type": "stdio",
       "command": "npx",
       "args": ["-y", "chrome-devtools-mcp@latest", "--browser-url=http://127.0.0.1:9223"]
     }
   }
   ```

   `--browser-url` attaches to the running Chrome instead of launching a new one.
3. **Other agents** (e.g. Copilot in VS Code) that don't have this MCP server can still attach to the
   same Chrome over CDP, e.g. `playwright-core`'s `chromium.connectOverCDP('http://127.0.0.1:9223')`,
   and drive the console tab.

## Usage

```python
from iq_api import IQClient, IQError

with IQClient() as iq:
    page = iq.get("/api/asset/v1/physicalAssets", max=2, select=["hostname", "serial"])
    total = iq.count("/api/asset/v1/physicalAssets", filter='status == "LATEST_INSTALLED"')
    for asset in iq.paginate("/api/asset/v1/physicalAssets", max=50, limit=200):
        ...
    iq.post("/api/iam/v1/apiKeys", json={...})        # also put / patch / delete
```

- `get/post/put/patch/delete(path, **query)` return parsed JSON.
- `paginate()` / `list()` follow the `Link: rel="next"` header; `limit` caps total items.
- Failures raise `IQError` with `.status`, `.codes` (`errors[].code`), `.problem`, `.trace_id`.

## Files

- `iq_api/client.py` – the client
- `examples/quickstart.py` – read-only demo against `/api/asset/v1/physicalAssets`
- `tests/` – offline tests (`uv run pytest`)

Note: server URLs in `specs/*.yaml` (`us-east-1`, `eu-frankfurt-1`) differ from the docs'
regional hosts; this client follows the docs.

## MCP server (for the demo)

Cisco hosts the IQ MCP server; nothing runs locally. It is a client config only: Streamable HTTP at
`https://us-west-2.iq.cisco.com/mcp` with `Authorization: Bearer <IQ_TOKEN>` (same key as the REST
API). Tools: `discover`, `describe`, `query` (plus `mutate` if the key owner's role may change data;
the Viewer role does not get it). Verified against this account (`initialize` and `tools/list`
return `discover`, `describe`, `query`).

- **VS Code / Copilot:** [.vscode/mcp.json](.vscode/mcp.json). VS Code prompts for the key on first
  start and keeps it in secure storage (paste the `IQ_TOKEN` value once). The file holds no secret.
- **Claude Code:** [.mcp.json](.mcp.json) reads `${IQ_TOKEN}` from the environment, so start Claude
  Code with the variable set: `set -a; source .env; set +a; claude`. If unset, the server returns
  `401`. Don't use `claude mcp add --scope project` with a literal key (it writes the key into
  `.mcp.json`).
- Try: "List your tools", then "How many physical assets do we have?".

Security notes from the IQ docs: the key is a live credential, so never paste it into a prompt or a
file the agent reads, don't commit configs containing it, and don't let an agent create API keys
(refuse `mutate` calls for `iam.apiKey.create`). Use one key per client and a short lifetime for demo
keys. Client limits: no OAuth sign-in, and browser-based MCP clients are unsupported. Region/host
rules are the same as for the REST API (the config above uses the US regional host, so no
`X-IQ-Region` header is needed).
