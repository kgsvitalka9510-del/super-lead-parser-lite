"""Deduplication and CSV / styled Excel export (FULL + anti-scam DEMO_20_ROWS)."""

from __future__ import annotations

import csv
import re
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import Lead, is_valid_email, mask_email


def deduplicate_leads(leads: list[Lead]) -> list[Lead]:
    """Deduplicate leads by normalized domain or company+location, keeping richest record."""
    by_key: dict[str, Lead] = {}
    for lead in leads:
        if lead.email and not is_valid_email(lead.email):
            lead.email = ""
        key = lead.dedup_key()
        existing = by_key.get(key)
        if existing is None or lead.enrichment_score() > existing.enrichment_score():
            by_key[key] = lead
    return list(by_key.values())


def _safe_slug(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_\-]+", "_", name.strip().lower())
    return slug.strip("_")[:50] or "leads"


def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    headers = list(rows[0].keys())
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)


def _write_xlsx(path: Path, rows: list[dict], sheet_name: str = "Leads") -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name

    if not rows:
        wb.save(path)
        return

    headers = list(rows[0].keys())
    ws.append(headers)

    header_fill = PatternFill(start_color="1F3864", end_color="1F3864", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_align = Alignment(horizontal="left", vertical="center")

    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = header_align

    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "A2"

    website_col = headers.index("Website") + 1 if "Website" in headers else None
    link_font = Font(name="Calibri", size=10, color="0563C1", underline="single")
    body_font = Font(name="Calibri", size=10)

    for row_idx, row_dict in enumerate(rows, start=2):
        values = [row_dict.get(h, "") for h in headers]
        ws.append(values)
        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.font = body_font
            if col_idx == website_col and isinstance(val, str) and val.startswith(("http://", "https://")):
                cell.hyperlink = val
                cell.font = link_font

    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"

    for col_idx, header in enumerate(headers, start=1):
        max_len = len(header)
        for row_idx in range(2, min(len(rows) + 2, 102)):
            val = str(ws.cell(row=row_idx, column=col_idx).value or "")
            if len(val) > max_len:
                max_len = len(val)
        width = min(max(max_len + 3, 12), 45)
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    wb.save(path)


def export_leads(
    leads: list[Lead],
    name_prefix: str,
    output_dir: Path,
) -> dict[str, Path | int]:
    """Export FULL and DEMO_20_ROWS (.csv & .xlsx) into output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)
    clean_leads = deduplicate_leads(leads)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = _safe_slug(name_prefix)
    base = f"{slug}_{ts}"

    full_rows = [lead.to_export_dict() for lead in clean_leads]

    # Select top 20 best-enriched rows for DEMO; keep first 5 emails open, mask rows 6-20
    ranked = sorted(clean_leads, key=lambda l: l.enrichment_score(), reverse=True)[:20]
    demo_rows: list[dict] = []
    for idx, lead in enumerate(ranked):
        if idx < 5:
            demo_rows.append(lead.to_export_dict())
        else:
            masked = mask_email(lead.email) if lead.email else ""
            demo_rows.append(lead.to_export_dict(email_override=masked))

    full_csv = output_dir / f"{base}_FULL.csv"
    full_xlsx = output_dir / f"{base}_FULL.xlsx"
    demo_csv = output_dir / f"{base}_DEMO_20_ROWS.csv"
    demo_xlsx = output_dir / f"{base}_DEMO_20_ROWS.xlsx"

    _write_csv(full_csv, full_rows)
    _write_xlsx(full_xlsx, full_rows, sheet_name="Full Leads")
    _write_csv(demo_csv, demo_rows)
    _write_xlsx(demo_xlsx, demo_rows, sheet_name="Demo 20 Rows")

    return {
        "count": len(clean_leads),
        "demo_count": len(demo_rows),
        "full_csv": full_csv,
        "full_xlsx": full_xlsx,
        "demo_csv": demo_csv,
        "demo_xlsx": demo_xlsx,
    }
