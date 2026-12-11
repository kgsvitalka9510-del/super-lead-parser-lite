"""Clean CLI for SuperLeadParser Lite (local, shopify, jobs, enrich)."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from .enricher import enrich_leads
from .exporter import export_leads
from .models import Lead, normalize_url
from .sources.jobs_finder import scrape_hiring_companies
from .sources.maps_osm import scrape_osm_businesses
from .sources.shopify_finder import scrape_shopify_stores

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

console = Console()
app = typer.Typer(
    name="superlead",
    help="SuperLeadParser Lite — Free B2B Lead Scraping & MX-Verified Enrichment CLI.",
)

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "output"


def _print_summary(res: dict, leads: list[Lead]) -> None:
    with_email = sum(1 for l in leads if l.email)
    with_site = sum(1 for l in leads if l.website)
    table = Table(title="Export Summary", show_header=True, header_style="bold cyan")
    table.add_column("Metric", style="bold")
    table.add_column("Value")
    table.add_row("Unique Leads (FULL)", str(res["count"]))
    table.add_row("With Working Website", str(with_site))
    table.add_row("With Valid Email", str(with_email))
    table.add_row("Demo Sample (DEMO_20_ROWS)", f"{res['demo_count']} rows (5 unmasked + 15 masked)")
    table.add_row("FULL CSV", str(res["full_csv"]))
    table.add_row("FULL Excel (.xlsx)", str(res["full_xlsx"]))
    table.add_row("DEMO CSV", str(res["demo_csv"]))
    table.add_row("DEMO Excel (.xlsx)", str(res["demo_xlsx"]))
    console.print(table)


@app.command()
def local(
    niche: str = typer.Option(..., "--niche", "-n", help="Business niche (e.g. dentist, lawyer, car_repair)"),
    location: str = typer.Option(..., "--location", "-l", help="Any city/region/country worldwide"),
    limit: int = typer.Option(50, "--limit", help="Max number of leads to collect"),
    no_enrich: bool = typer.Option(False, "--no-enrich", help="Skip website email/MX/pixel enrichment"),
) -> None:
    """Scrape local businesses worldwide (OpenStreetMap) + enrich websites & MX."""
    console.print(f"[bold cyan]Scraping local businesses:[/bold cyan] {niche} | {location} | limit={limit}")
    leads = scrape_osm_businesses(niche=niche, location=location, limit=limit)
    console.print(f"[green]Raw leads found:[/green] {len(leads)}")
    if leads and not no_enrich:
        console.print("[cyan]Enriching websites (emails, MX, socials, pixels, lead score)...[/cyan]")
        leads = enrich_leads(leads, concurrency=15)
    res = export_leads(leads, f"local_{niche}_{location}", OUTPUT_DIR)
    _print_summary(res, leads)


@app.command()
def shopify(
    niche: str = typer.Option(..., "--niche", "-n", help="Store niche (e.g. cosmetics, skincare, home decor)"),
    country: str = typer.Option("", "--country", "-c", help="Optional target country (e.g. USA, UK)"),
    limit: int = typer.Option(25, "--limit", help="Max number of stores"),
) -> None:
    """Find worldwide Shopify / e-commerce stores + verify pixels, Instagram & MX emails."""
    console.print(f"[bold cyan]Searching Shopify stores:[/bold cyan] {niche} | country={country or 'Worldwide'} | limit={limit}")
    leads = scrape_shopify_stores(niche=niche, country=country, limit=limit)
    console.print(f"[green]Verified stores:[/green] {len(leads)}")
    res = export_leads(leads, f"shopify_{niche}_{country or 'world'}", OUTPUT_DIR)
    _print_summary(res, leads)


@app.command()
def jobs(
    keyword: str = typer.Option("Python", "--keyword", "-k", help="Skill or role keyword (e.g. Python, React, Sales)"),
    limit: int = typer.Option(40, "--limit", help="Max number of hiring companies"),
) -> None:
    """Scrape actively hiring IT/SaaS companies worldwide + enrich direct contacts."""
    console.print(f"[bold cyan]Searching hiring companies:[/bold cyan] {keyword} | limit={limit}")
    leads = scrape_hiring_companies(keyword=keyword, limit=limit)
    console.print(f"[green]Hiring companies found:[/green] {len(leads)}")
    res = export_leads(leads, f"hiring_{keyword}", OUTPUT_DIR)
    _print_summary(res, leads)


@app.command()
def enrich(
    input_csv: Path = typer.Argument(..., exists=True, help="Path to CSV file with company websites"),
    url_column: str = typer.Option("Website", "--url-column", "-u", help="Column name containing website URLs"),
) -> None:
    """Enrich an existing CSV of websites with emails, MX, socials, pixels & lead score."""
    leads: list[Lead] = []
    with input_csv.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw_url = (row.get(url_column) or "").strip()
            if not raw_url:
                continue
            name = (row.get("Company Name") or row.get("Name") or row.get("company") or raw_url).strip()
            leads.append(
                Lead(
                    company_name=name,
                    category=(row.get("Category") or "").strip(),
                    location=(row.get("Location") or "").strip(),
                    website=normalize_url(raw_url),
                    email=(row.get("Email") or "").strip(),
                    phone=(row.get("Phone") or "").strip(),
                    source="CSV Enrich",
                )
            )
    console.print(f"[cyan]Loaded {len(leads)} websites from {input_csv.name}. Enriching...[/cyan]")
    leads = enrich_leads(leads, concurrency=15)
    res = export_leads(leads, f"enriched_{input_csv.stem}", OUTPUT_DIR)
    _print_summary(res, leads)
