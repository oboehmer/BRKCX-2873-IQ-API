"""Offline tests for iq_api (no network): the HTTP layer is stubbed."""

import pytest
import requests

from iq_api import IQClient, IQError


def make_response(status=200, json_body=None, headers=None):
    response = requests.Response()
    response.status_code = status
    response._content = b"" if json_body is None else requests.compat.json.dumps(json_body).encode()
    response.headers.update(headers or {})
    return response


class Stub:
    """Replaces Session.request and records calls."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("IQ_REGION", raising=False)
    monkeypatch.delenv("IQ_HOST", raising=False)
    return IQClient(token="t0k3n")


def test_regional_host_and_auth_header(client):
    assert client.base_url == "https://us-west-2.iq.cisco.com"
    assert client.session.headers["Authorization"] == "Bearer t0k3n"
    assert "X-IQ-Region" not in client.session.headers


def test_global_host_sends_region_header(monkeypatch):
    monkeypatch.delenv("IQ_HOST", raising=False)
    iq = IQClient(region="us", token="x", host="https://iq.cisco.com/")
    assert iq.base_url == "https://iq.cisco.com"
    assert iq.session.headers["X-IQ-Region"] == "US"


def test_iq_host_env_is_used(monkeypatch):
    monkeypatch.setenv("IQ_HOST", "https://iq.cisco.com")
    monkeypatch.setenv("IQ_REGION", "EMEA")
    iq = IQClient(token="x")
    assert iq.base_url == "https://iq.cisco.com"
    assert iq.session.headers["X-IQ-Region"] == "EMEA"


def test_host_argument_beats_env_and_bare_host_gets_https(monkeypatch):
    monkeypatch.setenv("IQ_HOST", "https://iq.cisco.com")
    iq = IQClient(token="x", host="us-west-2.iq.cisco.com")
    assert iq.base_url == "https://us-west-2.iq.cisco.com"
    assert "X-IQ-Region" not in iq.session.headers


def test_plain_http_host_is_rejected():
    with pytest.raises(ValueError):
        IQClient(token="x", host="http://iq.cisco.com")


def test_invalid_region_and_missing_token(monkeypatch):
    with pytest.raises(ValueError):
        IQClient(region="MARS", token="x")
    monkeypatch.delenv("IQ_TOKEN", raising=False)
    with pytest.raises(IQError):
        IQClient(token=None)


def test_params_are_cleaned(client):
    client.session.request = Stub(make_response(json_body={"items": []}))
    client.get("/api/asset/v1/physicalAssets", select=["hostname", "serial"], count=True, max=2, filter=None)
    method, url, kwargs = client.session.request.calls[0]
    assert url == "https://us-west-2.iq.cisco.com/api/asset/v1/physicalAssets"
    assert kwargs["params"] == {"select": "hostname,serial", "count": "true", "max": 2}


def test_paginate_follows_link_header(client):
    page1 = make_response(json_body={"items": [{"id": 1}, {"id": 2}]},
                          headers={"Link": '</api/asset/v1/physicalAssets?max=2&after=abc>; rel="next"'})
    page2 = make_response(json_body={"items": [{"id": 3}]})
    client.session.request = Stub(page1, page2)

    items = client.list("/api/asset/v1/physicalAssets", max=2)

    assert [i["id"] for i in items] == [1, 2, 3]
    assert client.session.request.calls[1][1] == (
        "https://us-west-2.iq.cisco.com/api/asset/v1/physicalAssets?max=2&after=abc")


def test_paginate_limit_stops_early(client):
    page1 = make_response(json_body={"items": [{"id": 1}, {"id": 2}]},
                          headers={"Link": '</next>; rel="next"'})
    client.session.request = Stub(page1)
    assert len(client.list("/x", limit=1)) == 1
    assert len(client.session.request.calls) == 1


def test_count(client):
    client.session.request = Stub(make_response(json_body={"count": 7, "items": []}))
    assert client.count("/api/asset/v1/physicalAssets", filter='status == "LATEST_INSTALLED"') == 7


def test_problem_document_becomes_iqerror(client):
    problem = {"title": "Validation Failed", "detail": "bad", "errors": [{"code": "REQUIRED_FIELD"}]}
    client.session.request = Stub(make_response(
        422, problem, {"traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"}))
    with pytest.raises(IQError) as exc:
        client.get("/x")
    assert exc.value.status == 422
    assert exc.value.codes == ["REQUIRED_FIELD"]
    assert exc.value.trace_id == "4bf92f3577b34da6a3ce929d0e0e4736"


def test_region_signal_error(client):
    client.session.request = Stub(make_response(400, {"error": "Missing required region signal"}))
    with pytest.raises(IQError, match="Missing required region signal"):
        client.get("/x")

