"""Async website enricher: extracts emails, phones, socials, tech stack, pixels & pain points."""

from __future__ import annotations

import asyncio
import os
import re
import time
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from .intelligence import (
    check_mx_domain,
    compute_lead_score,
    detect_deep_stack,
    detect_site_health,
    extract_decision_maker,
    generate_cold_opener,
)
from .models import Lead, is_valid_email, normalize_domain, normalize_url

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

EMAIL_TEXT_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
PHONE_TEXT_RE = re.compile(
    r"(?:\+?\d{1,3}[\s\-.]?)?(?:\(?\d{2,4}\)?[\s\-.]?)\d{3,4}[\s\-.]?\d{3,4}"
)

CONTACT_PATH_HINTS = (
    "contact",
    "about",
    "team",
    "imprint",
    "impressum",
    "privacy",
    "kontak",
    "o-nas",
)

BOOKING_DOMAINS = (
    "calendly.com",
    "acuityscheduling.com",
    "booksy.com",
    "zocdoc.com",
    "mindbodyonline.com",
    "squareup.com/appointments",
    "setmore.com",
    "fresha.com",
    "simplybook",
    "janeapp.com",
    "vagaro.com",
)

SOCIAL_IGNORE_PATTERNS = (
    "sharer.php",
    "share?",
    "intent/tweet",
    "facebook.com/tr",
    "facebook.com/plugins",
    "linkedin.com/sharearticle",
    "instagram.com/p/",
    "tiktok.com/embed",
)


def _extract_emails_from_html(soup: BeautifulSoup, raw_html: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("mailto:"):
            candidate = href[7:].split("?", 1)[0].strip().lower()
            if is_valid_email(candidate) and candidate not in seen:
                seen.add(candidate)
                found.append(candidate)

    for match in EMAIL_TEXT_RE.findall(raw_html):
        candidate = match.strip().lower()
        if is_valid_email(candidate) and candidate not in seen:
            seen.add(candidate)
            found.append(candidate)

    return found


def _extract_socials(soup: BeautifulSoup) -> dict[str, str]:
    socials = {"instagram": "", "facebook": "", "linkedin": "", "tiktok": ""}
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        low = href.lower()
        if not low.startswith(("http://", "https://", "//")):
            continue
        if any(pat in low for pat in SOCIAL_IGNORE_PATTERNS):
            continue
        full = normalize_url(href)
        if "instagram.com/" in low and not socials["instagram"]:
            socials["instagram"] = full
        elif ("facebook.com/" in low or "fb.com/" in low) and not socials["facebook"]:
            socials["facebook"] = full
        elif "linkedin.com/" in low and not socials["linkedin"]:
            socials["linkedin"] = full
        elif "tiktok.com/" in low and not socials["tiktok"]:
            socials["tiktok"] = full
    return socials


def _extract_phone(soup: BeautifulSoup) -> str:
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("tel:"):
            tel = href[4:].split("?", 1)[0].strip()
            digits = re.sub(r"\D", "", tel)
            if 7 <= len(digits) <= 15:
                return tel
    text = soup.get_text(" ", strip=True)
    for m in PHONE_TEXT_RE.findall(text[:8000]):
        digits = re.sub(r"\D", "", m)
        if 10 <= len(digits) <= 15:
            return m.strip()
    return ""


def _detect_tech_and_pixels(raw_html: str) -> tuple[str, bool, bool, bool, bool]:
    low = raw_html.lower()
    stacks: list[str] = []
    if "cdn.shopify.com" in low or "shopify.theme" in low or "myshopify.com" in low:
        stacks.append("Shopify")
    if "woocommerce" in low or "wc-ajax" in low:
        stacks.append("WooCommerce")
    if "wp-content" in low or "wp-includes" in low:
        stacks.append("WordPress")
    if "wixstatic.com" in low or "wix.com" in low:
        stacks.append("Wix")
    if "squarespace.com" in low or "sqsp.net" in low:
        stacks.append("Squarespace")
    if "webflow.com" in low or "website-files.com" in low:
        stacks.append("Webflow")

    has_fb_pixel = ("fbq(" in low) or ("connect.facebook.net" in low)
    has_tiktok_pixel = ("analytics.tiktok.com" in low) or ("ttq.load" in low)
    has_ga = ("googletagmanager.com" in low) or ("gtag(" in low) or ("google-analytics.com" in low)
    has_booking = any(b in low for b in BOOKING_DOMAINS)

    return ", ".join(stacks), has_fb_pixel, has_tiktok_pixel, has_ga, has_booking


def _discover_contact_urls(soup: BeautifulSoup, base_url: str) -> list[str]:
    base_dom = normalize_domain(base_url)
    candidates: list[str] = []
    seen: set[str] = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        full = urljoin(base_url, href)
        parsed = urlparse(full)
        if parsed.scheme not in ("http", "https"):
            continue
        if normalize_domain(full) != base_dom:
            continue
        path_low = parsed.path.lower()
        text_low = a.get_text(" ", strip=True).lower()
        if any(hint in path_low or hint in text_low for hint in CONTACT_PATH_HINTS):
            clean = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
            if clean not in seen and clean.rstrip("/") != base_url.rstrip("/"):
                seen.add(clean)
                candidates.append(clean)
        if len(candidates) >= 2:
            break
    return candidates


def compute_pain_points(lead: Lead, site_reachable: bool = True) -> str:
    """Generate rule-based B2B pain points & personalization hooks (no API key needed)."""
    pains: list[str] = []
    if not lead.website:
        pains.append("No website")
    else:
        if lead.website.lower().startswith("http://"):
            pains.append("No HTTPS/SSL")
        if not site_reachable:
            pains.append("Website unreachable/slow")
        else:
            if not lead.has_fb_pixel:
                pains.append("No Facebook/Meta Pixel")
            if not lead.has_tiktok_pixel:
                pains.append("No TikTok Pixel")
            if not lead.has_ga:
                pains.append("No Google Analytics")
            if not lead.has_booking and any(
                k in (lead.category or "").lower()
                for k in ("dent", "clinic", "doctor", "salon", "beauty", "spa", "auto", "repair", "law", "consult")
            ):
                pains.append("No online booking")
            if not lead.email:
                pains.append("No public email on website")

    if lead.rating is not None and lead.rating < 4.3:
        pains.append(f"Low rating ({lead.rating})")
    if lead.reviews_count is not None and lead.reviews_count < 30:
        pains.append(f"Few reviews ({lead.reviews_count})")

    return "; ".join(pains)


async def enrich_with_llm(client: httpx.AsyncClient, lead: Lead, page_text: str) -> str:
    """Optional LLM personalization hook using local Ollama or Gemini Flash if configured."""
    ollama_model = os.getenv("OLLAMA_MODEL", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not ollama_model and not gemini_key:
        return ""

    snippet = re.sub(r"\s+", " ", page_text).strip()[:1200]
    prompt = (
        f"Company: {lead.company_name} ({lead.category or 'Business'})\n"
        f"Website: {lead.website}\n"
        f"Rule-based gaps: {lead.pain_points}\n"
        f"Website text snippet: {snippet}\n\n"
        "Write ONE concise cold-email personalization sentence (max 18 words, English) "
        "pointing out a specific growth opportunity or missing funnel element."
    )

    if ollama_model:
        try:
            resp = await client.post(
                "http://localhost:11434/api/generate",
                json={"model": ollama_model, "prompt": prompt, "stream": False},
                timeout=20.0,
            )
            if resp.status_code == 200:
                text = (resp.json().get("response") or "").strip()
                if text:
                    return text.replace("\n", " ")[:180]
        except Exception:
            pass

    if gemini_key:
        try:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"gemini-2.0-flash:generateContent?key={gemini_key}"
            )
            resp = await client.post(
                url,
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=20.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                text = (
                    data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                    .strip()
                )
                if text:
                    return text.replace("\n", " ")[:180]
        except Exception:
            pass

    return ""


async def _enrich_single(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    lead: Lead,
) -> Lead:
    if not lead.website:
        if lead.email:
            mx_ok, prov = await check_mx_domain(client, lead.email)
            lead.email_mx_valid = mx_ok
            lead.email_provider = prov
        lead.pain_points = compute_pain_points(lead, site_reachable=False)
        lead.lead_score, lead.lead_tier = compute_lead_score(lead)
        lead.cold_email_opener = generate_cold_opener(lead)
        return lead

    lead.website = normalize_url(lead.website)
    site_dom = normalize_domain(lead.website)

    async with sem:
        html_pages: list[str] = []
        soups: list[BeautifulSoup] = []
        site_reachable = False
        response_ms = 0.0

        try:
            t0 = time.perf_counter()
            resp = await client.get(lead.website)
            response_ms = (time.perf_counter() - t0) * 1000.0
            if resp.status_code < 400 and resp.text:
                site_reachable = True
                lead.website = str(resp.url)
                html_pages.append(resp.text)
                home_soup = BeautifulSoup(resp.text, "html.parser")
                soups.append(home_soup)

                sub_urls = _discover_contact_urls(home_soup, str(resp.url))
                for sub_url in sub_urls:
                    try:
                        sub_resp = await client.get(sub_url)
                        if sub_resp.status_code < 400 and sub_resp.text:
                            html_pages.append(sub_resp.text)
                            soups.append(BeautifulSoup(sub_resp.text, "html.parser"))
                    except Exception:
                        continue
        except Exception:
            site_reachable = False

        if site_reachable and soups:
            all_emails: list[str] = []
            seen_emails: set[str] = set()
            if lead.email and is_valid_email(lead.email):
                seen_emails.add(lead.email.lower())
                all_emails.append(lead.email.lower())

            for soup, raw in zip(soups, html_pages):
                for em in _extract_emails_from_html(soup, raw):
                    if em not in seen_emails:
                        seen_emails.add(em)
                        all_emails.append(em)

            # Prefer domain-matching email as primary
            domain_emails = [e for e in all_emails if site_dom and e.endswith("@" + site_dom)]
            if domain_emails:
                lead.email = domain_emails[0]
            elif all_emails and not lead.email:
                lead.email = all_emails[0]
            lead.all_emails = ", ".join(all_emails[:10])

            for soup in soups:
                socials = _extract_socials(soup)
                if socials["instagram"] and not lead.instagram:
                    lead.instagram = socials["instagram"]
                if socials["facebook"] and not lead.facebook:
                    lead.facebook = socials["facebook"]
                if socials["linkedin"] and not lead.linkedin:
                    lead.linkedin = socials["linkedin"]
                if socials["tiktok"] and not lead.tiktok:
                    lead.tiktok = socials["tiktok"]
                if not lead.phone:
                    lead.phone = _extract_phone(soup)

            combined_html = "\n".join(html_pages)
            tech, fb_px, tt_px, ga, booking = _detect_tech_and_pixels(combined_html)
            if tech:
                lead.tech_stack = tech
            lead.has_fb_pixel = fb_px
            lead.has_tiktok_pixel = tt_px
            lead.has_ga = ga
            lead.has_booking = booking

            # Deep X-Ray Intelligence
            if not lead.decision_maker:
                lead.decision_maker = extract_decision_maker(soups, html_pages)
            lead.crm_ad_stack = detect_deep_stack(combined_html)
            health_signals = detect_site_health(soups[0], html_pages[0], response_ms)
            base_pain = compute_pain_points(lead, site_reachable=True)
            all_pains = [p for p in [base_pain, *health_signals] if p]
            lead.pain_points = "; ".join(all_pains)

            if lead.email:
                mx_ok, prov = await check_mx_domain(client, lead.email)
                lead.email_mx_valid = mx_ok
                lead.email_provider = prov

            ai_note = await enrich_with_llm(client, lead, soups[0].get_text(" ", strip=True))
            if ai_note:
                lead.pain_points = f"{lead.pain_points} | AI: {ai_note}" if lead.pain_points else f"AI: {ai_note}"
        else:
            lead.pain_points = compute_pain_points(lead, site_reachable=False)
            if lead.email:
                mx_ok, prov = await check_mx_domain(client, lead.email)
                lead.email_mx_valid = mx_ok
                lead.email_provider = prov

        lead.lead_score, lead.lead_tier = compute_lead_score(lead)
        lead.cold_email_opener = generate_cold_opener(lead)

    return lead


async def enrich_leads_async(leads: list[Lead], concurrency: int = 15) -> list[Lead]:
    """Enrich a list of Leads concurrently using httpx."""
    if not leads:
        return leads

    sem = asyncio.Semaphore(concurrency)
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
    limits = httpx.Limits(max_connections=concurrency + 5, max_keepalive_connections=concurrency)

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=10.0,
        headers=headers,
        limits=limits,
        verify=False,
    ) as client:
        tasks = [_enrich_single(client, sem, lead) for lead in leads]
        await asyncio.gather(*tasks, return_exceptions=True)

    return leads


def enrich_leads(leads: list[Lead], concurrency: int = 15) -> list[Lead]:
    """Synchronous wrapper for enrich_leads_async."""
    return asyncio.run(enrich_leads_async(leads, concurrency=concurrency))
