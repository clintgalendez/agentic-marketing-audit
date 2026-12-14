"""Data-gathering tools that the agents execute through LLM function calling.

Tools never raise on upstream failures: they return {"error": ...} so the agent can report
the gap instead of aborting the whole audit.
"""

import ipaddress
import os
import socket
from typing import Literal
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from langchain.tools import tool

http = httpx.Client(timeout=90, headers={"User-Agent": "agentic-marketing-audit/0.1"})

PAGESPEED_URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
LAB_METRICS = (
    "first-contentful-paint",
    "largest-contentful-paint",
    "total-blocking-time",
    "cumulative-layout-shift",
    "speed-index",
)
PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
PLACES_FIELD_MASK = ",".join(
    f"places.{field}"
    for field in (
        "displayName",
        "formattedAddress",
        "nationalPhoneNumber",
        "websiteUri",
        "rating",
        "userRatingCount",
        "businessStatus",
        "primaryTypeDisplayName",
        "regularOpeningHours",
        "googleMapsUri",
    )
)
# Script signatures that reveal whether (and how) a site measures its funnel.
TRACKERS = {
    "Google Analytics 4": "googletagmanager.com/gtag/js?id=G-",
    "Google Tag Manager": "googletagmanager.com/gtm.js",
    "Meta Pixel": "connect.facebook.net",
    "LinkedIn Insight": "snap.licdn.com",
    "TikTok Pixel": "analytics.tiktok.com",
    "HubSpot": "js.hs-scripts.com",
    "Hotjar": "static.hotjar.com",
}
CTA_SELECTOR = "button, input[type=submit], [role=button], a.btn, a.button, a[class*=cta]"


def assert_public_http_url(url: str) -> None:
    """SSRF guard: only allow absolute http(s) URLs whose host resolves to public addresses."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Only absolute http(s) URLs can be fetched, got {url!r}")
    for *_, sockaddr in socket.getaddrinfo(parsed.hostname, None):
        if not ipaddress.ip_address(sockaddr[0]).is_global:
            raise ValueError(f"Refusing to fetch {parsed.hostname}: resolves to a private address")


def fetch_public(url: str, max_redirects: int = 5) -> httpx.Response:
    """GET a URL, re-checking the SSRF guard on every redirect hop."""
    # shortcut: httpx resolves DNS again after the check (rebinding window); route egress
    # through a proxy that pins resolved IPs before exposing this to untrusted tenants.
    for _ in range(max_redirects + 1):
        assert_public_http_url(url)
        response = http.get(url)
        if not response.is_redirect:
            response.raise_for_status()
            return response
        url = urljoin(url, response.headers["location"])
    raise ValueError(f"Too many redirects fetching {url}")


@tool
def check_page_speed(url: str, strategy: Literal["mobile", "desktop"] = "mobile") -> dict:
    """Run Google PageSpeed Insights (Lighthouse) on a URL.

    Returns the 0-100 performance score, lab Core Web Vitals and, when Google has enough
    traffic data, real-user (field) Core Web Vitals categories.
    """
    headers = {"X-Goog-Api-Key": key} if (key := os.getenv("GOOGLE_API_KEY")) else {}
    params = {"url": url, "strategy": strategy, "category": "performance"}
    try:
        response = http.get(PAGESPEED_URL, params=params, headers=headers)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        return {"error": f"PageSpeed Insights request failed: {exc}"}

    data = response.json()
    lighthouse = data["lighthouseResult"]
    score = lighthouse["categories"]["performance"]["score"]
    audits = lighthouse["audits"]
    field = data.get("loadingExperience", {})
    return {
        "url": url,
        "strategy": strategy,
        "performance_score": None if score is None else round(score * 100),
        "lab_metrics": {m: audits[m].get("displayValue") for m in LAB_METRICS if m in audits},
        "field_overall": field.get("overall_category"),
        "field_metrics": {
            name: metric.get("category") for name, metric in field.get("metrics", {}).items()
        },
    }


@tool
def get_business_profile(query: str) -> dict:
    """Look up a business's Google Business Profile by name and location.

    Example query: "Acme Plumbing Austin TX". Returns rating, review count, category, opening
    hours, phone, website and Maps link of the best match.
    """
    key = os.getenv("GOOGLE_API_KEY")
    if not key:
        return {
            "error": "GOOGLE_API_KEY is not set, so Google Business Profile data is unavailable."
        }
    try:
        response = http.post(
            PLACES_URL,
            json={"textQuery": query},
            headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": PLACES_FIELD_MASK},
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        return {"error": f"Places API request failed: {exc}"}

    places = response.json().get("places", [])
    if not places:
        return {"error": f"No Google Business Profile found for {query!r}"}
    place = places[0]
    return {
        "name": place.get("displayName", {}).get("text"),
        "category": place.get("primaryTypeDisplayName", {}).get("text"),
        "address": place.get("formattedAddress"),
        "phone": place.get("nationalPhoneNumber"),
        "website": place.get("websiteUri"),
        "rating": place.get("rating"),
        "review_count": place.get("userRatingCount", 0),
        "status": place.get("businessStatus"),
        "hours": place.get("regularOpeningHours", {}).get("weekdayDescriptions"),
        "maps_url": place.get("googleMapsUri"),
    }


@tool
def scrape_landing_page(url: str) -> dict:
    """Fetch a landing page and extract its conversion-funnel signals.

    Returns title, meta description, H1s, calls to action, form count, click-to-call links,
    mobile viewport tag and the analytics/ad tracking scripts installed.
    """
    try:
        response = fetch_public(url)
    except (httpx.HTTPError, ValueError, OSError) as exc:
        return {"error": f"Could not fetch {url}: {exc}"}

    html = response.text
    soup = BeautifulSoup(html, "html.parser")
    description = soup.find("meta", attrs={"name": "description"})
    ctas = (el.get_text(" ", strip=True) or el.get("value", "") for el in soup.select(CTA_SELECTOR))
    return {
        "final_url": str(response.url),
        "title": soup.title.get_text(strip=True) if soup.title else None,
        "meta_description": description.get("content") if description else None,
        "h1": [h.get_text(" ", strip=True) for h in soup.find_all("h1")],
        "calls_to_action": list(dict.fromkeys(filter(None, ctas)))[:15],
        "forms": len(soup.find_all("form")),
        "click_to_call": [a["href"] for a in soup.select('a[href^="tel:"]')][:5],
        "has_mobile_viewport": soup.find("meta", attrs={"name": "viewport"}) is not None,
        "tracking": [name for name, signature in TRACKERS.items() if signature in html],
        "word_count": len(soup.get_text(" ", strip=True).split()),
    }
