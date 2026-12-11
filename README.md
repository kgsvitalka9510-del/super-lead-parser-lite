# SuperLeadParser Lite — Free B2B Lead Scraper & MX-Verified Data Enrichment

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)
![No Paid APIs](https://img.shields.io/badge/Paid%20APIs-None%20Required-brightgreen.svg)

An open-source Python CLI for scraping worldwide B2B leads, verifying email deliverability (MX & provider detection), fingerprinting tech/ad-spend stacks, scoring buying intent (`0–100`), and exporting ready-to-use **CSV & styled Excel** datasets (including anti-scam 20-row client demo files).

![APEX Mission Control](assets/apex_dashboard.png)

---

## Features

- **Worldwide Local Business Scraper (`local`)** — Pulls dentists, clinics, lawyers, auto repair, beauty salons, plumbers, roofers, and more from OpenStreetMap Overpass API with **zero CAPTCHAs and zero API keys**.
- **Shopify / E-commerce Finder (`shopify`)** — Discovers niche Shopify stores worldwide and verifies live `Meta Pixel`, `TikTok Pixel`, and `Google Analytics` tags.
- **Actively Hiring Tech/SaaS Finder (`jobs`)** — Aggregates companies actively hiring on Remotive, Jobicy, and Arbeitnow (high buying intent).
- **Deep X-Ray Enrichment (`enrich`)**:
  - Crawls homepage + `/contact`, `/about`, `/team` asynchronously via `httpx`
  - Extracts & validates domain emails (filtering out `noreply@`, `example.com`, asset files, and tracking hashes)
  - Verifies **MX records** via DNS-over-HTTPS and tags provider (`Google Workspace`, `Microsoft 365`, `Zoho Mail`, etc.)
  - Detects **CRM & Ad-Tech stack** (`Google Ads`, `HubSpot`, `Salesforce`, `Klaviyo`, `Stripe`, `Hotjar`, etc.)
  - Flags missing online booking, outdated copyright years, and missing mobile viewport
  - Computes **Lead Score (0–100)** + **Tier (`HOT / WARM / COLD`)** and generates a personalized **Cold Email Opener**
- **Anti-Scam Demo Exporter** — Every run automatically generates both `*_FULL.csv`/`.xlsx` and `*_DEMO_20_ROWS.xlsx` (first 5 emails unmasked for verification, rows 6–20 masked as `jo***@domain.com`).

---

## Quick Start

```bash
git clone https://github.com/kgsvitalka9510-del/super-lead-parser-lite.git
cd super-lead-parser-lite
pip install -r requirements.txt
```

### Examples

```bash
# 1. Local businesses anywhere in the world
python run.py local --niche dentist --location "Austin, Texas" --limit 50

# 2. Shopify stores by niche
python run.py shopify --niche cosmetics --country USA --limit 25

# 3. Actively hiring tech companies
python run.py jobs --keyword Python --limit 40

# 4. Enrich your own CSV of websites
python run.py enrich path/to/websites.csv --url-column Website
```

All outputs are saved into `output/`.

---

## Hire Me / Custom Lead Lists & Support

Hi, I'm **Vitaly (31)** — originally from Russia, currently displaced with my family in Kyrgyzstan due to the war. I build custom Python scrapers, AI workflow automations, high-converting websites/landing pages, and clean B2B lead datasets.

I'm not asking for charity — I'm looking for honest remote work, custom scraping/automation projects, or freelance opportunities.

- **Custom B2B Lead Lists** (pre-built or scraped to your exact ICP)
- **Websites, Landing Pages & Online Booking Setup**
- **Python / AI Workflow Automation**

**Direct Contacts:**
- **Email:** `kgsvitalka9510@gmail.com`
- **WhatsApp:** `+996 998 907 117`

### Support This Open-Source Project (Crypto Tips)
If this tool saved you time or helped your business, tips are always appreciated:
- **USDT (TRC-20):** `TBL2g5F4eS6VXBrec3pc4ZVMk2os7Jx1fx`
- **USDT (BEP-20):** `0x4e5948c195bafbf0e9990bb72bd3dba8f7cb86f7`
- **USDT (TON):** `UQC9FJ3J28LQo-Tu0yx4T2uzRUpoPVNflLAk_2SqnuCUOCkB`
