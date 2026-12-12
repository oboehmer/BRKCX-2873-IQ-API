"""Minimal Cisco IQ API client.

Follows the conventions in the IQ docs (Getting Started / Authentication):
  * API key sent as a bearer token; each request is stateless.
  * Requests go to the regional host of the account (US, EMEA, APJC), or to the
    global host with an ``X-IQ-Region`` header.
  * Collections return ``{"items": [...]}``; the next page is in the ``Link`` header.
  * Failures are ``application/problem+json``.

Configuration (arguments win over environment / .env):
  IQ_TOKEN   API key (the ``token`` returned when the key was created)
  IQ_REGION  US | EMEA | APJC  (default: US)
  IQ_HOST    Base URL, e.g. https://iq.cisco.com (default: the regional host of IQ_REGION).
             On the global host the client sends ``X-IQ-Region: <IQ_REGION>`` automatically.
"""

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from dotenv import find_dotenv, load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Load .env next to this module, else found from the cwd upward; real env vars take precedence
load_dotenv(Path(__file__).resolve().parent / ".env") or load_dotenv(find_dotenv(usecwd=True))

REGION_HOSTS = {
    "US": "us-west-2.iq.cisco.com",
    "EMEA": "eu-central-1.iq.cisco.com",
    "APJC": "ap-southeast-2.iq.cisco.com",
}
GLOBAL_HOST = "iq.cisco.com"


class IQError(Exception):
    """An IQ API call failed. Carries the parsed problem document where available."""

    def __init__(
        self, message: str, status: int | None = None, problem: dict | None = None, trace_id: str | None = None
    ):
        super().__init__(message)
        self.status = status
        self.problem = problem or {}
        self.trace_id = trace_id

    @property
    def codes(self) -> list[str]:
        """``errors[].code`` values; branch on these rather than on message text."""
        return [e.get("code") for e in self.problem.get("errors", []) if e.get("code")]


class IQClient:
    """Generic client: ``iq.get('/api/asset/v1/physicalAssets', max=5)``."""

    def __init__(
        self,
        region: str | None = None,
        token: str | None = None,
        host: str | None = None,
        timeout: float = 30,
    ):
        self.region = (region or os.getenv("IQ_REGION") or "US").upper()
        if self.region not in REGION_HOSTS:
            raise ValueError(f"region must be one of {sorted(REGION_HOSTS)}, got {self.region!r}")

        token = token or os.getenv("IQ_TOKEN")
        if not token:
            raise IQError("No API key: set IQ_TOKEN (e.g. in .env) or pass token=")

        host = host or os.getenv("IQ_HOST") or REGION_HOSTS[self.region]
        if "://" not in host:
            host = f"https://{host}"
        if urlparse(host).scheme != "https":
            raise ValueError(f"IQ host must use https, got {host!r}")

        self.timeout = timeout
        self.base_url = host.rstrip("/")
        self.session = requests.Session()
        # Retry idempotent reads on rate limits / transient errors, honouring Retry-After
        retry = Retry(
            total=3,
            backoff_factor=1,
            status_forcelist=(429, 502, 503, 504),
            allowed_methods=("GET",),
            respect_retry_after_header=True,
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self.session.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/json"})
        if urlparse(self.base_url).hostname == GLOBAL_HOST:
            self.session.headers["X-IQ-Region"] = self.region

    # -- low level -----------------------------------------------------------------------------

    @staticmethod
    def _clean_params(params: dict[str, Any]) -> dict[str, Any]:
        out = {}
        for key, value in params.items():
            if value is None:
                continue
            if isinstance(value, bool):
                value = str(value).lower()
            elif isinstance(value, (list, tuple)):
                value = ",".join(str(v) for v in value)
            out[key] = value
        return out

    def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: Any = None,
        headers: dict[str, str] | None = None,
    ) -> requests.Response:
        url = urljoin(self.base_url + "/", path.lstrip("/")) if not path.startswith("http") else path
        try:
            response = self.session.request(
                method.upper(),
                url,
                params=self._clean_params(params or {}),
                json=json,
                headers=headers,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise IQError(f"{method.upper()} {url} failed: {exc}") from exc

        if not response.ok:
            self._raise(response, method, url)
        return response

    @staticmethod
    def _raise(response: requests.Response, method: str, url: str) -> None:
        parts = (response.headers.get("traceparent") or "").split("-")
        trace_id = parts[1] if len(parts) > 1 else None
        try:
            problem = response.json()
        except ValueError:
            problem = {}
        if not isinstance(problem, dict):
            problem = {}
        detail = problem.get("detail") or problem.get("error") or problem.get("title") or response.text[:200]
        raise IQError(
            f"{method.upper()} {url} -> {response.status_code}: {detail}"
            + (f" (trace {trace_id})" if trace_id else ""),
            status=response.status_code,
            problem=problem,
            trace_id=trace_id,
        )

    # -- verbs ---------------------------------------------------------------------------------

    def get(self, path: str, **params: Any) -> Any:
        """GET; query parameters as keyword args (lists are comma-joined, None is dropped)."""
        return self._body(self.request("GET", path, params=params))

    def post(self, path: str, json: Any = None, **params: Any) -> Any:
        return self._body(self.request("POST", path, params=params, json=json))

    def put(self, path: str, json: Any = None, **params: Any) -> Any:
        return self._body(self.request("PUT", path, params=params, json=json))

    def patch(self, path: str, json: Any = None, **params: Any) -> Any:
        return self._body(self.request("PATCH", path, params=params, json=json))

    def delete(self, path: str, **params: Any) -> Any:
        return self._body(self.request("DELETE", path, params=params))

    @staticmethod
    def _body(response: requests.Response) -> Any:
        return response.json() if response.content else None

    # -- collections ---------------------------------------------------------------------------

    def paginate(self, path: str, limit: int | None = None, **params: Any) -> Iterator[dict]:
        """Yield items across pages by following the ``Link: rel="next"`` header.

        ``max`` is the page size; ``limit`` caps the total number of items yielded.
        Other parameters (``filter``, ``orderby``, ``select``...) apply to every page.
        """
        yielded = 0
        response = self.request("GET", path, params=params)
        while True:
            for item in response.json().get("items", []):
                yield item
                yielded += 1
                if limit is not None and yielded >= limit:
                    return
            next_link = response.links.get("next", {}).get("url")
            if not next_link:
                return
            response = self.request("GET", next_link)

    def list(self, path: str, limit: int | None = None, **params: Any) -> list[dict]:
        """Like :meth:`paginate` but returns a list."""
        return list(self.paginate(path, limit=limit, **params))

    def count(self, path: str, filter: str | None = None) -> int:
        """Number of records matching ``filter`` (uses ``count=true&max=0``)."""
        return self.get(path, filter=filter, count=True, max=0)["count"]

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> "IQClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
