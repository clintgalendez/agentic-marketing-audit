import ipaddress

import httpx
import pytest

from audit_agent import tools


@pytest.fixture
def mock_http(monkeypatch):
    """Serve the tools' HTTP calls from a dict of "scheme://host/path" -> handler(request)."""
    routes = {}

    def handler(request: httpx.Request) -> httpx.Response:
        url = f"{request.url.scheme}://{request.url.host}{request.url.path}"
        if url not in routes:
            raise AssertionError(f"Unexpected request to {url}")
        return routes[url](request)

    def fake_dns(host, port):
        try:
            ip = str(ipaddress.ip_address(host))  # IP literals resolve to themselves
        except ValueError:
            ip = "93.184.215.14"  # every hostname resolves to a public address
        return [(2, 1, 6, "", (ip, 0))]

    monkeypatch.setattr(tools, "http", httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(tools.socket, "getaddrinfo", fake_dns)
    return routes


@pytest.fixture
def psi_payload():
    """Trimmed PageSpeed Insights v5 response."""
    return {
        "lighthouseResult": {
            "categories": {"performance": {"score": 0.42}},
            "audits": {
                "largest-contentful-paint": {"displayValue": "5.1 s"},
                "total-blocking-time": {"displayValue": "870 ms"},
                "cumulative-layout-shift": {"displayValue": "0.02"},
            },
        },
        "loadingExperience": {
            "overall_category": "SLOW",
            "metrics": {"LARGEST_CONTENTFUL_PAINT_MS": {"percentile": 4900, "category": "SLOW"}},
        },
    }
