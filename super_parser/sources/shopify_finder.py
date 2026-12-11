"""Worldwide Shopify / E-commerce store finder with live site & pixel verification."""

from __future__ import annotations

import asyncio
import re
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from ..enricher import USER_AGENT, enrich_leads_async
from ..models import Lead, normalize_domain, normalize_url

EXCLUDED_DOMAINS = {
    "shopify.com",
    "apps.shopify.com",
    "themes.shopify.com",
    "community.shopify.com",
    "help.shopify.com",
    "partners.shopify.com",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "youtube.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "pinterest.com",
    "reddit.com",
    "amazon.com",
    "ebay.com",
    "etsy.com",
    "walmart.com",
    "wikipedia.org",
    "duckduckgo.com",
    "google.com",
    "bing.com",
    "yahoo.com",
    "trustpilot.com",
    "yelp.com",
    "crunchbase.com",
    "github.com",
    "medium.com",
    "forbes.com",
}


def _is_candidate_store(url: str) -> bool:
    dom = normalize_domain(url)
    if not dom or "." not in dom:
        return False
    if dom in EXCLUDED_DOMAINS:
        return False
    if any(dom.endswith("." + ex) for ex in EXCLUDED_DOMAINS):
        return False
    return True


def _search_ddgs(queries: list[str], max_results: int) -> list[tuple[str, str]]:
    """Return list of (title, url) using ddgs if available."""
    results: list[tuple[str, str]] = []
    try:
        from ddgs import DDGS
    except Exception:
        return results

    try:
        with DDGS() as ddgs:
            for q in queries:
                try:
                    for r in ddgs.text(q, max_results=max_results):
                        href = r.get("href") or r.get("url") or ""
                        title = r.get("title") or ""
                        if href:
                            results.append((title, href))
                except Exception:
                    continue
    except Exception:
        pass
    return results


def _search_ddg_html(queries: list[str], max_results: int) -> list[tuple[str, str]]:
    """Fallback search via DuckDuckGo HTML endpoint using httpx."""
    results: list[tuple[str, str]] = []
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
    with httpx.Client(headers=headers, timeout=15.0, follow_redirects=True) as client:
        for q in queries:
            try:
                resp = client.post("https://html.duckduckgo.com/html/", data={"q": q})
                if resp.status_code != 200:
                    continue
                soup = BeautifulSoup(resp.text, "html.parser")
                for a in soup.select("a.result__a")[:max_results]:
                    href = a.get("href") or ""
                    if "uddg=" in href:
                        qs = parse_qs(urlparse(href).query)
                        href = unquote(qs.get("uddg", [""])[0])
                    title = a.get_text(" ", strip=True)
                    if href.startswith("http"):
                        results.append((title, href))
            except Exception:
                continue
    return results


def _brand_from_title_or_domain(title: str, domain: str) -> str:
    if title:
        clean = re.split(r"\s*[\|\-–—:]\s*", title)[0].strip()
        if 2 <= len(clean) <= 55:
            return clean
    base = domain.split(".")[0]
    return base.replace("-", " ").title()


def scrape_shopify_stores(
    niche: str,
    country: str = "",
    limit: int = 25,
    verify_shopify: bool = True,
) -> list[Lead]:
    """Find worldwide Shopify / e-commerce stores by niche & optional country, then enrich."""
    loc_part = f" {country.strip()}" if country.strip() else ""
    queries = [
        f'"powered by shopify" {niche}{loc_part}',
        f'site:myshopify.com {niche}{loc_part}',
        f'"cdn.shopify.com" {niche}{loc_part}',
        f'"{niche}" "add to cart" shopify{loc_part}',
    ]

    per_query = max(15, min(35, limit * 2))
    raw_hits = _search_ddgs(queries, max_results=per_query)
    if len(raw_hits) < limit:
        raw_hits.extend(_search_ddg_html(queries, max_results=per_query))

    candidates: list[Lead] = []
    seen_domains: set[str] = set()

    for title, raw_url in raw_hits:
        if not _is_candidate_store(raw_url):
            continue
        dom = normalize_domain(raw_url)
        if dom in seen_domains:
            continue
        seen_domains.add(dom)

        parsed = urlparse(normalize_url(raw_url))
        root_url = f"{parsed.scheme}://{parsed.netloc}"

        candidates.append(
            Lead(
                company_name=_brand_from_title_or_domain(title, dom),
                category=f"E-commerce / {niche.title()}",
                location=country or "Worldwide",
                country=country,
                website=root_url,
                source="Shopify Finder",
                source_url=raw_url,
            )
        )
        if len(candidates) >= limit * 2:
            break

    if not candidates:
        return []

    enriched = asyncio.run(enrich_leads_async(candidates, concurrency=10))

    if verify_shopify:
        verified: list[Lead] = []
        for lead in enriched:
            is_shopify = (
                "shopify" in (lead.tech_stack or "").lower()
                or "myshopify.com" in (lead.website or "").lower()
            )
            if is_shopify:
                verified.append(lead)
        # If strict verification filtered too aggressively, include reachable e-com sites
        if len(verified) >= min(3, limit):
            return verified[:limit]

    return enriched[:limit]
