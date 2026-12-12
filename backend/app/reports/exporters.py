"""CSV, Excel and PDF exporters (Arabic-aware: RTL sheets, shaped Arabic text in PDF via HarfBuzz)."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from app.reports.catalog import Col, ReportDef

FONTS = Path(__file__).parent / "fonts"


def _label(c: Col, loc: str) -> str:
    return c.ar if loc == "ar" else c.en


def _key(c: Col, loc: str, row: dict) -> str:
    # bilingual columns are stored as <name>_ar / <name>_en; pick the user's language
    if c.key.endswith("_ar") and loc == "en":
        alt = c.key[:-3] + "_en"
        if alt in row:
            return alt
    return c.key


VALUES_AR = {"active": "نشط", "completed": "مكتمل", "terminated": "منتهٍ", "open": "مفتوح", "closed": "مغلق", "done": "منجز",
             "in_progress": "قيد التنفيذ", "cancelled": "ملغى", "responded": "تم الرد", "implementing": "قيد التنفيذ",
             "escalated": "مصعّد", "planned": "مخطط", "on_hold": "متوقف", "payroll": "الرواتب", "operations": "التشغيل",
             "maintenance": "الصيانة", "capital": "رأسمالي", "programs": "البرامج", "administrative": "إدارية", "civil": "مدنية",
             "commercial": "تجارية", "labor": "عمالية", "municipal_violation_appeal": "اعتراض على مخالفة بلدية", "other": "أخرى"}


def _fmt(v, kind: str, loc: str) -> str:
    if v is None or v == "":
        return "–"
    if loc == "ar" and kind == "text" and isinstance(v, str) and v in VALUES_AR:
        return VALUES_AR[v]
    if kind == "pct":
        return f"{float(v) * 100:.1f}%"
    if kind == "money":
        return f"{Decimal(v):,.0f}"
    if kind == "int":
        return f"{int(v):,}"
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, date):
        return v.isoformat()
    return str(v)


def to_csv(r: ReportDef, rows: list[dict], loc: str) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([_label(c, loc) for c in r.columns])
    for row in rows:
        w.writerow([_fmt(row.get(_key(c, loc, row)), c.kind, loc) if c.kind in ("pct",) else
                    ("" if row.get(_key(c, loc, row)) is None else row.get(_key(c, loc, row))) for c in r.columns])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so Excel opens Arabic correctly


def to_xlsx(r: ReportDef, rows: list[dict], loc: str, meta: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = r.key[:31]
    ws.sheet_view.rightToLeft = loc == "ar"
    title = r.title_ar if loc == "ar" else r.title_en
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([meta.get("subtitle", "")])
    ws.append([])
    ws.append([_label(c, loc) for c in r.columns])
    head = ws.max_row
    for i in range(1, len(r.columns) + 1):
        cell = ws.cell(head, i)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E46")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for row in rows:
        vals = []
        for c in r.columns:
            v = row.get(_key(c, loc, row))
            if isinstance(v, Decimal):
                v = float(v)
            vals.append(v)
        ws.append(vals)
        for i, c in enumerate(r.columns, start=1):
            cell = ws.cell(ws.max_row, i)
            if c.kind == "pct":
                cell.number_format = "0.0%"
            elif c.kind == "money" or c.kind == "int":
                cell.number_format = "#,##0"
            elif c.kind == "date":
                cell.number_format = "yyyy-mm-dd"
    ws.freeze_panes = ws.cell(head + 1, 1)
    for i, c in enumerate(r.columns, start=1):
        width = max([len(_label(c, loc))] + [len(_fmt(row.get(_key(c, loc, row)), c.kind, loc)) for row in rows[:300]])
        ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, width + 2))
    ws.auto_filter.ref = f"A{head}:{get_column_letter(len(r.columns))}{ws.max_row}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(r: ReportDef, rows: list[dict], loc: str, meta: dict) -> bytes:
    from fpdf import FPDF
    from fpdf.enums import TableCellFillMode
    from fpdf.fonts import FontFace

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(True, margin=14)
    for style, name in (("", "Regular"), ("B", "SemiBold")):
        pdf.add_font("Plex", style, str(FONTS / f"IBMPlexSansArabic-arabic-{name}.ttf"))
        pdf.add_font("PlexLatin", style, str(FONTS / f"IBMPlexSansArabic-latin-{name}.ttf"))
    pdf.set_fallback_fonts(["PlexLatin"])
    pdf.set_text_shaping(use_shaping_engine=True, direction="rtl" if loc == "ar" else "ltr")
    pdf.add_page()
    align = "R" if loc == "ar" else "L"
    pdf.set_font("Plex", "B", 15)
    pdf.cell(0, 9, r.title_ar if loc == "ar" else r.title_en, new_x="LMARGIN", new_y="NEXT", align=align)
    pdf.set_font("Plex", "", 9)
    pdf.set_text_color(90, 90, 90)
    pdf.cell(0, 6, meta.get("subtitle", ""), new_x="LMARGIN", new_y="NEXT", align=align)
    if meta.get("demo"):
        pdf.set_text_color(170, 60, 20)
        pdf.cell(0, 6, "بيانات تجريبية لحكومة وهمية" if loc == "ar" else "Demo data for a fictional government",
                 new_x="LMARGIN", new_y="NEXT", align=align)
    pdf.set_text_color(0, 0, 0)
    pdf.ln(2)
    cols = list(reversed(r.columns)) if loc == "ar" else r.columns
    pdf.set_font("Plex", "", 8.5)
    with pdf.table(text_align=align, line_height=6, cell_fill_color=(240, 244, 243), cell_fill_mode=TableCellFillMode.ROWS,
                   headings_style=FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=(31, 78, 70)),
                   first_row_as_headings=True) as t:
        h = t.row()
        for c in cols:
            h.cell(_label(c, loc))
        for row in rows[:2000]:
            tr = t.row()
            for c in cols:
                tr.cell(_fmt(row.get(_key(c, loc, row)), c.kind, loc))
    if len(rows) > 2000:
        pdf.cell(0, 6, f"... {len(rows) - 2000} more rows (use Excel/CSV for the full list)", align=align)
    return bytes(pdf.output())


EXPORTERS = {"csv": ("text/csv; charset=utf-8", to_csv), "xlsx": (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", to_xlsx), "pdf": ("application/pdf", to_pdf)}


def render(r: ReportDef, rows: list[dict], fmt: str, loc: str, meta: dict) -> tuple[bytes, str]:
    ctype, fn = EXPORTERS[fmt]
    data = fn(r, rows, loc) if fmt == "csv" else fn(r, rows, loc, meta)
    return data, ctype
