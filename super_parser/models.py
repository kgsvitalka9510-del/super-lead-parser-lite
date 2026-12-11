"""Data models and validation/normalization helpers for SuperLeadParser."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlparse


EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")

JUNK_EMAIL_DOMAINS = {
    "example.com",
    "example.org",
    "example.net",
    "sentry.io",
    "sentry.wixpress.com",
    "wixpress.com",
    "wix.com",
    "schema.org",
    "w3.org",
    "googleapis.com",
    "googleusercontent.com",
    "gstatic.com",
    "cloudflare.com",
    "squarespace.com",
    "shopify.com",
    "wordpress.org",
    "wordpress.com",
    "gravatar.com",
    "domain.com",
    "email.com",
    "yoursite.com",
    "yourdomain.com",
    "test.com",
    "mysite.com",
    "domaine.fr",
    "getsentry.com",
    "app.getsentry.com",
    "keen.io",
    "domaincapital.com",
    "mad4.us",
    "wixsite.com",
    "example.co.uk",
}

JUNK_EMAIL_PREFIXES = (
    "noreply@",
    "no-reply@",
    "donotreply@",
    "do-not-reply@",
    "mailer-daemon@",
    "postmaster@",
    "webmaster@",
    "abuse@",
    "privacy@",
    "legal@",
    "test@",
    "example@",
    "exemple@",
    "sample@",
    "demo@",
    "yourname@",
    "youremail@",
    "name@",
    "user@",
    "domain.privacy",
)

JUNK_EMAIL_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".ico",
    ".css",
    ".js",
    ".woff",
    ".woff2",
    ".ttf",
    ".mp4",
    ".pdf",
)


def normalize_domain(url: str) -> str:
    """Return lowercase bare domain without www. or scheme."""
    if not url:
        return ""
    raw = url.strip()
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    try:
        parsed = urlparse(raw)
        host = (parsed.netloc or parsed.path).lower().strip()
        host = host.split("@")[-1].split(":")[0]
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def normalize_url(url: str) -> str:
    """Ensure URL has an http/https scheme."""
    if not url:
        return ""
    raw = url.strip()
    if raw.startswith("//"):
        return "https:" + raw
    if not raw.startswith(("http://", "https://")):
        return "https://" + raw
    return raw


def is_valid_email(email: str) -> bool:
    """Validate email syntax and filter out asset/placeholder/noreply addresses."""
    if not email:
        return False
    cleaned = email.strip().lower()
    if len(cleaned) > 120 or len(cleaned) < 5:
        return False
    if any(cleaned.endswith(ext) for ext in JUNK_EMAIL_EXTENSIONS):
        return False
    if any(cleaned.startswith(prefix) for prefix in JUNK_EMAIL_PREFIXES):
        return False
    if not EMAIL_REGEX.match(cleaned):
        return False
    local, domain = cleaned.split("@", 1)
    if re.match(r"^[0-9a-f]{24,}$", local):
        return False
    if "sentry" in domain:
        return False
    if domain in JUNK_EMAIL_DOMAINS:
        return False
    if any(domain.endswith("." + junk) for junk in JUNK_EMAIL_DOMAINS):
        return False
    return True


def mask_email(email: str) -> str:
    """Mask email for anti-scam 20-row client previews (e.g. jo***@domain.com)."""
    if not email or "@" not in email:
        return email
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        masked_local = local[0] + "***"
    else:
        masked_local = local[:2] + "***"
    return f"{masked_local}@{domain}"


@dataclass
class Lead:
    """Normalized B2B lead ready for Google Sheets, Instantly, Smartlead, or CRM."""

    company_name: str
    category: str = ""
    location: str = ""
    country: str = ""
    website: str = ""
    email: str = ""
    all_emails: str = ""
    phone: str = ""
    rating: float | None = None
    reviews_count: int | None = None
    instagram: str = ""
    facebook: str = ""
    linkedin: str = ""
    tiktok: str = ""
    tech_stack: str = ""
    has_fb_pixel: bool = False
    has_tiktok_pixel: bool = False
    has_ga: bool = False
    has_booking: bool = False
    pain_points: str = ""
    decision_maker: str = ""
    email_mx_valid: bool = False
    email_provider: str = ""
    crm_ad_stack: str = ""
    lead_score: int = 0
    lead_tier: str = "COLD"
    cold_email_opener: str = ""
    job_title: str = ""
    source: str = ""
    source_url: str = ""
    scraped_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    )

    def dedup_key(self) -> str:
        """Return deduplication key preferring normalized domain, else name+location."""
        dom = normalize_domain(self.website)
        if dom:
            return f"dom:{dom}"
        name = re.sub(r"\s+", " ", (self.company_name or "").strip().lower())
        loc = re.sub(r"\s+", " ", (self.location or "").strip().lower())
        return f"name:{name}|{loc}"

    def enrichment_score(self) -> int:
        """Score lead completeness for selecting the best 20 rows for DEMO preview."""
        score = 0
        if self.email:
            score += 5
        if self.website:
            score += 3
        if self.phone:
            score += 2
        if self.instagram or self.linkedin or self.facebook:
            score += 2
        if self.pain_points:
            score += 2
        if self.tech_stack:
            score += 1
        if self.rating is not None:
            score += 1
        return score

    def to_export_dict(self, email_override: str | None = None) -> dict[str, str | int | float]:
        """Return ordered dict with clean English B2B column headers."""
        email_val = self.email if email_override is None else email_override
        all_emails_val = self.all_emails if email_override is None else email_override
        return {
            "Lead Score": self.lead_score,
            "Tier": self.lead_tier,
            "Company Name": self.company_name,
            "Category": self.category,
            "Location": self.location,
            "Country": self.country,
            "Website": self.website,
            "Email": email_val,
            "MX Valid": "Yes" if self.email_mx_valid else "No",
            "Email Provider": self.email_provider,
            "Decision Maker": self.decision_maker,
            "All Emails": all_emails_val,
            "Phone": self.phone,
            "Rating": self.rating if self.rating is not None else "",
            "Reviews Count": self.reviews_count if self.reviews_count is not None else "",
            "Instagram": self.instagram,
            "Facebook": self.facebook,
            "LinkedIn": self.linkedin,
            "TikTok": self.tiktok,
            "Tech Stack": self.tech_stack,
            "CRM & Ad Stack": self.crm_ad_stack,
            "FB Pixel": "Yes" if self.has_fb_pixel else "No",
            "TikTok Pixel": "Yes" if self.has_tiktok_pixel else "No",
            "Google Analytics": "Yes" if self.has_ga else "No",
            "Online Booking": "Yes" if self.has_booking else "No",
            "Pain Point / Personalization": self.pain_points,
            "Cold Email Opener": self.cold_email_opener,
            "Job Title": self.job_title,
            "Source": self.source,
            "Source URL": self.source_url,
            "Scraped At": self.scraped_at,
        }
