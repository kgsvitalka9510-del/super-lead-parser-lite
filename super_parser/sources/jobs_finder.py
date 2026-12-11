"""Worldwide actively-hiring IT/SaaS companies scraper via public JSON job APIs."""

from __future__ import annotations

import asyncio
import re

import httpx

from ..enricher import USER_AGENT, enrich_leads_async
from ..models import Lead, normalize_domain, normalize_url

REMOTIVE_API = "https://remotive.com/api/remote-jobs"
ARBEITNOW_API = "https://www.arbeitnow.com/api/job-board-api"
JOBICY_API = "https://jobicy.com/api/v2/remote-jobs"


def _guess_domain_from_company(company_name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]", "", company_name.lower())
    if len(slug) >= 3:
        return f"https://{slug}.com"
    return ""


async def _resolve_websites_from_job_pages(leads: list[Lead]) -> None:
    """For leads without a company website, check job URL or guessed .com domain."""
    headers = {"User-Agent": USER_AGENT}
    sem = asyncio.Semaphore(8)

    async def _check(client: httpx.AsyncClient, lead: Lead) -> None:
        if lead.website:
            return
        guess = _guess_domain_from_company(lead.company_name)
        if not guess:
            return
        async with sem:
            try:
                resp = await client.head(guess, timeout=5.0)
                if resp.status_code < 400:
                    lead.website = str(resp.url)
            except Exception:
                pass

    async with httpx.AsyncClient(follow_redirects=True, headers=headers, verify=False) as client:
        await asyncio.gather(*[_check(client, l) for l in leads], return_exceptions=True)


def scrape_hiring_companies(keyword: str = "Python", limit: int = 40) -> list[Lead]:
    """Fetch actively hiring companies worldwide from Remotive, Arbeitnow & Jobicy."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    kw_low = keyword.strip().lower()
    leads: list[Lead] = []
    seen_companies: set[str] = set()

    with httpx.Client(headers=headers, timeout=20.0, follow_redirects=True) as client:
        # 1. Remotive API
        try:
            resp = client.get(REMOTIVE_API, params={"search": keyword, "limit": max(limit, 50)})
            if resp.status_code == 200:
                for job in resp.json().get("jobs", []):
                    comp = (job.get("company_name") or "").strip()
                    if not comp or comp.lower() in seen_companies:
                        continue
                    seen_companies.add(comp.lower())
                    leads.append(
                        Lead(
                            company_name=comp,
                            category=job.get("category") or "Tech / Remote",
                            location=job.get("candidate_required_location") or "Worldwide",
                            website="",
                            job_title=job.get("title") or "",
                            source="Remotive Jobs",
                            source_url=job.get("url") or "",
                        )
                    )
        except Exception:
            pass

        # 2. Jobicy API
        try:
            resp = client.get(JOBICY_API, params={"count": 50, "tag": kw_low})
            if resp.status_code == 200:
                for job in resp.json().get("jobs", []):
                    comp = (job.get("companyName") or "").strip()
                    if not comp or comp.lower() in seen_companies:
                        continue
                    seen_companies.add(comp.lower())
                    industry = job.get("jobIndustry")
                    cat = industry[0] if isinstance(industry, list) and industry else "Tech / Remote"
                    leads.append(
                        Lead(
                            company_name=comp,
                            category=str(cat),
                            location=job.get("jobGeo") or "Worldwide",
                            website="",
                            job_title=job.get("jobTitle") or "",
                            source="Jobicy Jobs",
                            source_url=job.get("url") or "",
                        )
                    )
        except Exception:
            pass

        # 3. Arbeitnow API (European & global tech jobs)
        try:
            resp = client.get(ARBEITNOW_API)
            if resp.status_code == 200:
                for job in resp.json().get("data", []):
                    title = (job.get("title") or "").strip()
                    tags = " ".join(job.get("tags") or []).lower()
                    desc = (job.get("description") or "").lower()
                    if kw_low and kw_low not in title.lower() and kw_low not in tags and kw_low not in desc[:600]:
                        continue
                    comp = (job.get("company_name") or "").strip()
                    if not comp or comp.lower() in seen_companies:
                        continue
                    seen_companies.add(comp.lower())
                    leads.append(
                        Lead(
                            company_name=comp,
                            category="Tech / Hiring",
                            location=job.get("location") or "Europe / Remote",
                            website="",
                            job_title=title,
                            source="Arbeitnow Jobs",
                            source_url=job.get("url") or "",
                        )
                    )
        except Exception:
            pass

    selected = leads[:limit]
    if selected:
        asyncio.run(_resolve_websites_from_job_pages(selected))
        asyncio.run(enrich_leads_async(selected, concurrency=10))
        for lead in selected:
            if lead.pain_points:
                lead.pain_points = f"Actively hiring ({lead.job_title}); {lead.pain_points}"
            else:
                lead.pain_points = f"Actively hiring ({lead.job_title})"
            if lead.website:
                lead.website = normalize_url(lead.website)
                if not lead.country and normalize_domain(lead.website).endswith(".de"):
                    lead.country = "Germany"

    return selected
