import json

import httpx
import pytest

from audit_agent import tools
from audit_agent.tools import (
    assert_public_http_url,
    check_page_speed,
    get_business_profile,
    scrape_landing_page,
)

SITE = "https://acme.example/"
LANDING_PAGE = """<html><head><title>Acme Plumbing | Austin</title>
<meta name="viewport" content="width=device-width">
<script async src="https://www.googletagmanager.com/gtag/js?id=G-TEST123"></script></head>
<body><h1>Emergency plumbers in Austin</h1>
<a class="btn" href="/quote">Get a free quote</a> <a href="tel:+15125550100">Call us</a>
<form><input name="email"><input type="submit" value="Send"></form></body></html>"""


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://10.0.0.8/",
        "localhost:8000",
    ],
)
def test_ssrf_guard_rejects_non_public_targets(url):
    with pytest.raises(ValueError):
        assert_public_http_url(url)


def test_ssrf_guard_rejects_hostnames_resolving_to_private_ips(monkeypatch):
    monkeypatch.setattr(tools.socket, "getaddrinfo", lambda h, p: [(2, 1, 6, "", ("10.1.2.3", 0))])
    with pytest.raises(ValueError, match="private"):
        assert_public_http_url("https://intranet.example/")


def test_scrape_follows_redirects_and_extracts_funnel_signals(mock_http):
    mock_http[SITE] = lambda r: httpx.Response(301, headers={"location": "/home"})
    mock_http[SITE + "home"] = lambda r: httpx.Response(200, html=LANDING_PAGE)

    page = scrape_landing_page.invoke({"url": SITE})

    assert page["final_url"] == SITE + "home"
    assert page["title"] == "Acme Plumbing | Austin"
    assert page["h1"] == ["Emergency plumbers in Austin"]
    assert page["calls_to_action"] == ["Get a free quote", "Send"]
    assert page["click_to_call"] == ["tel:+15125550100"]
    assert page["forms"] == 1
    assert page["has_mobile_viewport"] is True
    assert page["meta_description"] is None
    assert page["tracking"] == ["Google Analytics 4"]


def test_scrape_blocks_redirects_to_internal_addresses(mock_http):
    metadata = "http://169.254.169.254/latest/meta-data/"
    mock_http[SITE] = lambda r: httpx.Response(302, headers={"location": metadata})

    assert "private address" in scrape_landing_page.invoke({"url": SITE})["error"]


def test_page_speed_summarises_lighthouse_and_keeps_key_out_of_url(
    mock_http, psi_payload, monkeypatch
):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    seen = []
    mock_http[tools.PAGESPEED_URL] = lambda r: (
        seen.append(r) or httpx.Response(200, json=psi_payload)
    )

    result = check_page_speed.invoke({"url": SITE})

    assert result["performance_score"] == 42
    assert result["lab_metrics"]["largest-contentful-paint"] == "5.1 s"
    assert result["field_overall"] == "SLOW"
    assert result["field_metrics"] == {"LARGEST_CONTENTFUL_PAINT_MS": "SLOW"}
    request = seen[0]
    assert request.url.params["strategy"] == "mobile"
    assert request.headers["x-goog-api-key"] == "test-key"
    assert "test-key" not in str(request.url)  # never leaks into error messages


def test_upstream_failures_are_returned_to_the_agent_not_raised(mock_http):
    mock_http[tools.PAGESPEED_URL] = lambda r: httpx.Response(500)

    assert "500" in check_page_speed.invoke({"url": SITE})["error"]


def test_business_profile_needs_api_key(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    assert "GOOGLE_API_KEY" in get_business_profile.invoke({"query": "Acme Plumbing"})["error"]


def test_business_profile_returns_best_match(mock_http, monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    seen = []
    place = {
        "displayName": {"text": "Acme Plumbing"},
        "rating": 3.8,
        "userRatingCount": 12,
        "websiteUri": "https://acme-plumbing.example/",
    }
    mock_http[tools.PLACES_URL] = lambda r: (
        seen.append(r) or httpx.Response(200, json={"places": [place]})
    )

    profile = get_business_profile.invoke({"query": "Acme Plumbing Austin"})

    assert profile["name"] == "Acme Plumbing"
    assert (profile["rating"], profile["review_count"]) == (3.8, 12)
    assert profile["hours"] is None
    assert json.loads(seen[0].content) == {"textQuery": "Acme Plumbing Austin"}
    assert seen[0].headers["x-goog-fieldmask"] == tools.PLACES_FIELD_MASK


def test_business_profile_reports_no_match(mock_http, monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    mock_http[tools.PLACES_URL] = lambda r: httpx.Response(200, json={})

    assert "No Google Business Profile" in get_business_profile.invoke({"query": "Nope"})["error"]
