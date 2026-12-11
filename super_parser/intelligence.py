"""Deep X-Ray Intelligence Engine: MX checks, founder hunting, CRM/ad stack, scoring & cold openers."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

from .models import Lead

_MX_CACHE: dict[str, tuple[bool, str]] = {}

PERSON_ROLE_RE = re.compile(
    r"\b([A-Z][a-z]{1,20}\s+[A-Z][a-z]{1,20})\s*[,\-–|]\s*"
    r"(Founder|Co-Founder|CEO|Owner|Managing Partner|Director|President|Principal|MD|DDS|DMD)\b"
)
DR_NAME_RE = re.compile(r"\b(Dr\.\s+[A-Z][a-z]{1,20}\s+[A-Z][a-z]{1,20})\b")
COPYRIGHT_YEAR_RE = re.compile(r"(?:©|&copy;|copyright)\s*(20\d{2})", re.IGNORECASE)
DM_NOISE_WORDS = {"founder", "ceo", "owner", "director", "co", "inc", "llc", "team", "admin", "support", "sales"}


def is_clean_decision_maker(name: str) -> bool:
    if not name or len(name) < 4:
        return False
    base = name.split("(")[0].strip()
    tokens = {re.sub(r"[^a-zA-Z]", "", t).lower() for t in base.split()}
    if tokens & DM_NOISE_WORDS:
        return False
    return True


def classify_mx_provider(mx_records: list[str]) -> str:
    joined = " ".join(mx_records).lower()
    if not joined:
        return "No MX"
    if "google.com" in joined or "googlemail.com" in joined or "aspmx.l.google" in joined:
        return "Google Workspace"
    if "outlook.com" in joined or "protection.outlook.com" in joined:
        return "Microsoft 365"
    if "zoho." in joined:
        return "Zoho Mail"
    if "protonmail" in joined or "proton.ch" in joined:
        return "ProtonMail"
    if "mimecast" in joined or "pphosted.com" in joined:
        return "Mimecast/Proofpoint"
    if "secureserver.net" in joined:
        return "GoDaddy Mail"
    if "privateemail.com" in joined or "registrar-servers.com" in joined:
        return "Namecheap Mail"
    return "Custom / Self-Hosted"


async def check_mx_domain(client: httpx.AsyncClient, email: str) -> tuple[bool, str]:
    """Verify domain MX records via Google DNS-over-HTTPS and identify email provider."""
    if not email or "@" not in email:
        return False, ""
    domain = email.split("@", 1)[1].strip().lower()
    if domain in _MX_CACHE:
        return _MX_CACHE[domain]

    try:
        resp = await client.get(
            "https://dns.google/resolve",
            params={"name": domain, "type": "MX"},
            timeout=6.0,
        )
        if resp.status_code == 200:
            data = resp.json()
            answers = data.get("Answer") or []
            mx_hosts = [str(a.get("data", "")) for a in answers if a.get("type") == 15]
            if mx_hosts:
                result = (True, classify_mx_provider(mx_hosts))
            else:
                result = (False, "Invalid / No MX")
            _MX_CACHE[domain] = result
            return result
    except Exception:
        pass
    return False, "Unknown"


def extract_decision_maker(soups: list[BeautifulSoup], raw_htmls: list[str]) -> str:
    """Hunt for Founder / CEO / Owner / Dr. names from JSON-LD and /about or /team pages."""
    # 1. JSON-LD Person / founder
    for soup in soups:
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                raw_json = script.string or ""
                if not raw_json.strip():
                    continue
                obj = json.loads(raw_json)
                items = obj if isinstance(obj, list) else [obj]
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    if item.get("@type") == "Person" and item.get("name"):
                        cand = str(item["name"]).strip()[:60]
                        if is_clean_decision_maker(cand):
                            return cand
                    founder = item.get("founder")
                    if isinstance(founder, dict) and founder.get("name"):
                        cand = str(founder["name"]).strip()[:60]
                        if is_clean_decision_maker(cand):
                            return cand
                    if isinstance(founder, list) and founder and isinstance(founder[0], dict) and founder[0].get("name"):
                        cand = str(founder[0]["name"]).strip()[:60]
                        if is_clean_decision_maker(cand):
                            return cand
            except Exception:
                continue

    # 2. Visible text patterns ("John Smith, Founder" or "Dr. Jane Doe")
    for soup in soups:
        text = soup.get_text(" ", strip=True)[:15000]
        m = PERSON_ROLE_RE.search(text)
        if m and is_clean_decision_maker(m.group(1)):
            return f"{m.group(1)} ({m.group(2)})"[:60]
        m_dr = DR_NAME_RE.search(text)
        if m_dr and is_clean_decision_maker(m_dr.group(1)):
            return m_dr.group(1)[:60]

    return ""


def detect_deep_stack(combined_html: str) -> str:
    """Fingerprint paid ad tags, CRMs, email marketing, live chat & payment processors."""
    low = combined_html.lower()
    markers = [
        ("Google Ads", ("aw-", "googleadservices.com")),
        ("LinkedIn Insight", ("snap.licdn.com", "_linkedin_partner_id")),
        ("Pinterest Tag", ("pintrk(", "s.pinimg.com")),
        ("Hotjar", ("static.hotjar.com", "hj(")),
        ("MS Clarity", ("clarity.ms/tag",)),
        ("HubSpot", ("js.hs-scripts.com", "hs-analytics.net", "hubspot")),
        ("Salesforce", ("force.com", "pardot.com")),
        ("Klaviyo", ("static.klaviyo.com", "klaviyo")),
        ("Mailchimp", ("chimpstatic.com", "list-manage.com")),
        ("Intercom", ("widget.intercom.io", "intercomsettings")),
        ("Drift", ("js.driftt.com",)),
        ("Zendesk", ("static.zdassets.com",)),
        ("Crisp Chat", ("client.crisp.chat",)),
        ("Stripe", ("js.stripe.com",)),
        ("PayPal", ("paypal.com/sdk", "paypalobjects.com")),
    ]
    found: list[str] = []
    for label, patterns in markers:
        if any(p in low for p in patterns):
            found.append(label)
    return ", ".join(found)


def detect_site_health(soup: BeautifulSoup, raw_html: str, response_time_ms: float) -> list[str]:
    """Detect outdated copyright, missing mobile viewport, and slow response time."""
    signals: list[str] = []
    text = soup.get_text(" ", strip=True)
    years = [int(y) for y in COPYRIGHT_YEAR_RE.findall(text[-4000:] if len(text) > 4000 else text)]
    if years:
        latest = max(years)
        if 2005 <= latest <= 2023:
            signals.append(f"Outdated site (© {latest})")

    viewport = soup.find("meta", attrs={"name": re.compile(r"^viewport$", re.I)})
    if viewport is None:
        signals.append("Not mobile-friendly")

    if response_time_ms > 3500:
        signals.append(f"Slow site ({response_time_ms / 1000:.1f}s)")

    return signals


def compute_lead_score(lead: Lead) -> tuple[int, str]:
    """Compute 0-100 B2B buying-intent & quality score and tier (HOT/WARM/COLD)."""
    score = 0
    if lead.email:
        score += 20
    if lead.email_mx_valid:
        score += 10
    if lead.decision_maker:
        score += 15
    if lead.phone:
        score += 10
    if lead.website:
        score += 10
    if lead.job_title or "hiring" in (lead.source or "").lower():
        score += 20
    if lead.instagram or lead.linkedin or lead.facebook:
        score += 5
    if lead.crm_ad_stack or lead.tech_stack:
        score += 5
    pains_low = (lead.pain_points or "").lower()
    if any(k in pains_low for k in ("no facebook/meta pixel", "no online booking", "outdated site", "no google analytics")):
        score += 10

    score = min(100, max(0, score))
    if score >= 70:
        tier = "HOT"
    elif score >= 40:
        tier = "WARM"
    else:
        tier = "COLD"
    return score, tier


def generate_cold_opener(lead: Lead) -> str:
    """Generate a personalized 1-sentence English cold-email opener from X-Ray signals."""
    greeting = f"Hi {lead.decision_maker.split('(')[0].strip()}," if lead.decision_maker else f"Hi {lead.company_name} team,"
    pains = [p.strip() for p in (lead.pain_points or "").split(";") if p.strip()]
    loc = lead.location.split(",")[0].strip() if lead.location else "your area"

    if lead.job_title:
        return (
            f"{greeting} noticed {lead.company_name} is actively hiring for {lead.job_title} — "
            f"congrats on the growth, quick question on how you're scaling outbound/pipeline right now."
        )
    if any("outdated site" in p.lower() for p in pains):
        return (
            f"{greeting} saw {lead.company_name} in {loc} and noticed your site footer/mobile layout "
            f"looks ready for a modern refresh to convert more local traffic."
        )
    if any("no online booking" in p.lower() for p in pains):
        return (
            f"{greeting} checked {lead.company_name} in {loc} and noticed visitors can't book online yet — "
            f"adding instant scheduling typically lifts bookings by 20-30%."
        )
    if any("no facebook/meta pixel" in p.lower() for p in pains):
        return (
            f"{greeting} noticed {lead.company_name} has strong local presence in {loc} "
            f"but isn't running a Meta retargeting pixel on your site yet."
        )
    if not lead.website:
        return (
            f"{greeting} noticed {lead.company_name} in {loc} doesn't have a dedicated website listed yet — "
            f"happy to share a quick mockup that captures local search traffic."
        )
    return (
        f"{greeting} came across {lead.company_name} in {loc} and spotted a couple of quick conversion wins "
        f"on your site worth sharing."
    )


def xray_database(db_path: Path, limit: int = 0, concurrency: int = 20) -> dict:
    """Retroactively run Deep X-Ray on existing leads in WORLD_MASTER_DB.sqlite."""
    from .db import WorldDatabase
    from .enricher import enrich_leads

    db = WorldDatabase(db_path)
    leads_with_region = db.get_leads_needing_xray(limit=limit)
    if not leads_with_region:
        db.export_mega_bases(db_path.parent / "WORLD_MEGA_BASES")
        return db.get_stats()

    leads = [item[0] for item in leads_with_region]
    regions = [item[1] for item in leads_with_region]

    enriched = enrich_leads(leads, concurrency=concurrency)
    for lead, region in zip(enriched, regions):
        db.upsert_leads([lead], region=region, force_update=True)

    db.export_mega_bases(db_path.parent / "WORLD_MEGA_BASES")
    return db.get_stats()
