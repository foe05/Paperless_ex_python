"""Excel-Report: eine Zeile je Beleg, Summen, Auswertung und Pruefprotokoll."""

from __future__ import annotations

import datetime as dt
import io
from collections import OrderedDict
from decimal import Decimal
from typing import Sequence

import xlsxwriter

from ..checks.rules import Finding
from ..config import Column, ReportConfig
from ..paperless.model import Document, Money
from .totals import compute_totals, foreign_currency_docs, numeric

MAX_SHEET_ROWS = 1_048_576


def _formats(wb: xlsxwriter.Workbook, currency: str) -> dict[str, object]:
    money_fmt = f'#,##0.00\\ "{currency}"'
    return {
        "header": wb.add_format(
            {"bold": True, "bg_color": "#F2F2F2", "border": 1, "align": "left", "valign": "vcenter", "text_wrap": True}
        ),
        "text": wb.add_format({"border": 1, "valign": "top"}),
        "date": wb.add_format({"border": 1, "num_format": "dd.mm.yyyy", "valign": "top"}),
        "money": wb.add_format({"border": 1, "num_format": money_fmt, "valign": "top"}),
        "number": wb.add_format({"border": 1, "num_format": "#,##0.00", "valign": "top"}),
        "int": wb.add_format({"border": 1, "num_format": "0", "valign": "top"}),
        "percent": wb.add_format({"border": 1, "num_format": "0.00\\%", "valign": "top"}),
        "bool": wb.add_format({"border": 1, "align": "center", "valign": "top"}),
        "link": wb.add_format({"border": 1, "font_color": "blue", "underline": 1, "valign": "top"}),
        "total_label": wb.add_format({"bold": True, "top": 2, "align": "right"}),
        "total_money": wb.add_format({"bold": True, "top": 2, "num_format": money_fmt}),
        "total_number": wb.add_format({"bold": True, "top": 2, "num_format": "#,##0.00"}),
        "title": wb.add_format({"bold": True, "font_size": 14}),
        "label": wb.add_format({"font_color": "#666666"}),
        "value": wb.add_format({"bold": True}),
        "warn": wb.add_format({"border": 1, "bg_color": "#FFF2CC", "valign": "top", "text_wrap": True}),
        "error": wb.add_format({"border": 1, "bg_color": "#F8CBAD", "valign": "top", "text_wrap": True}),
        "info": wb.add_format({"border": 1, "valign": "top", "text_wrap": True}),
    }


def _write_cell(ws, row: int, col_idx: int, column: Column, value, fmts: dict) -> None:
    if value is None or value == "":
        ws.write_blank(row, col_idx, None, fmts["text"])
        return

    if column.type == "link":
        text = str(value)
        ws.write_url(row, col_idx, text, fmts["link"], string="oeffnen")
        return
    if column.type == "date":
        if isinstance(value, dt.date):
            ws.write_datetime(row, col_idx, dt.datetime(value.year, value.month, value.day), fmts["date"])
        else:
            ws.write_string(row, col_idx, str(value), fmts["text"])
        return
    if column.type in ("money", "number", "percent", "int"):
        num = numeric(value)
        if num is None:
            ws.write_string(row, col_idx, str(value), fmts["text"])
        else:
            ws.write_number(row, col_idx, float(num), fmts[column.type])
        return
    if column.type == "bool":
        ws.write_string(row, col_idx, "ja" if value else "nein", fmts["bool"])
        return

    if isinstance(value, Money):
        value = f"{value.amount} {value.currency or ''}".strip()
    elif isinstance(value, dt.date):
        value = value.strftime("%d.%m.%Y")
    ws.write_string(row, col_idx, str(value), fmts["text"])


def _sheet_belege(wb, cfg: ReportConfig, docs: Sequence[Document], fmts: dict) -> None:
    ws = wb.add_worksheet("Belege")
    ws.freeze_panes(1, 0)

    for i, col in enumerate(cfg.columns):
        ws.set_column(i, i, col.width)
        ws.write_string(0, i, col.header, fmts["header"])

    for r, doc in enumerate(docs, start=1):
        for i, col in enumerate(cfg.columns):
            _write_cell(ws, r, i, col, doc.value(col.source), fmts)

    last_row = len(docs)
    if last_row:
        ws.autofilter(0, 0, last_row, len(cfg.columns) - 1)

    # Summenzeile: als SUBTOTAL, damit sie beim Filtern mitrechnet
    total_cols = [i for i, c in enumerate(cfg.columns) if c.total]
    if total_cols and last_row:
        trow = last_row + 1
        first_total = min(total_cols)
        if first_total > 1:
            ws.merge_range(trow, 0, trow, first_total - 1, "Summe", fmts["total_label"])
        elif first_total == 1:
            ws.write_string(trow, 0, "Summe", fmts["total_label"])
        for i in total_cols:
            letter = xlsxwriter.utility.xl_col_to_name(i)
            fmt = fmts["total_money"] if cfg.columns[i].type == "money" else fmts["total_number"]
            ws.write_formula(trow, i, f"=SUBTOTAL(109,{letter}2:{letter}{last_row + 1})", fmt)


def _sheet_auswertung(wb, cfg: ReportConfig, docs: Sequence[Document], fmts: dict) -> None:
    """Summen je Gruppe (z. B. je Kategorie oder je Konto)."""
    if not cfg.group_by:
        return
    # Ohne Summenspalten bleibt die Zaehlung je Gruppe -- die ist fuer sich
    # nuetzlich, etwa bei einem Report ohne addierbare Betraege.
    value_cols = [c for c in cfg.columns if c.total]

    groups: "OrderedDict[str, list[Document]]" = OrderedDict()
    for d in docs:
        key = d.value(cfg.group_by)
        if isinstance(key, Money):
            key = str(key)
        elif isinstance(key, dt.date):
            key = key.strftime("%d.%m.%Y")
        groups.setdefault(str(key) if key not in (None, "") else "(ohne Angabe)", []).append(d)

    ws = wb.add_worksheet("Auswertung")
    label = cfg.group_by[len("field:") :] if cfg.group_by.startswith("field:") else cfg.group_by
    ws.set_column(0, 0, 34)
    ws.write_string(0, 0, label, fmts["header"])
    ws.write_string(0, 1, "Belege", fmts["header"])
    for i, col in enumerate(value_cols):
        ws.set_column(2 + i, 2 + i, max(col.width, 14))
        ws.write_string(0, 2 + i, col.header, fmts["header"])

    foreign = {id(d) for d in foreign_currency_docs(cfg, docs)}
    for r, (key, members) in enumerate(sorted(groups.items()), start=1):
        ws.write_string(r, 0, key, fmts["text"])
        ws.write_number(r, 1, len(members), fmts["int"])
        for i, col in enumerate(value_cols):
            acc = Decimal("0")
            for d in members:
                if id(d) in foreign:
                    continue
                num = numeric(d.value(col.source))
                if num is not None:
                    acc += num
            ws.write_number(r, 2 + i, float(acc), fmts["money"] if col.type == "money" else fmts["number"])

    trow = len(groups) + 1
    ws.write_string(trow, 0, "Summe", fmts["total_label"])
    ws.write_number(trow, 1, len(docs), fmts["total_number"])
    totals = compute_totals(cfg, docs)
    for i, col in enumerate(value_cols):
        fmt = fmts["total_money"] if col.type == "money" else fmts["total_number"]
        ws.write_number(trow, 2 + i, float(totals.get(col.header, 0)), fmt)


def _sheet_pruefungen(wb, findings: Sequence[Finding], fmts: dict) -> None:
    ws = wb.add_worksheet("Pruefungen")
    ws.set_column(0, 0, 8)
    ws.set_column(1, 1, 10)
    ws.set_column(2, 2, 12)
    ws.set_column(3, 3, 34)
    ws.set_column(4, 4, 70)
    for i, head in enumerate(["Nr.", "Doc-ID", "Schwere", "Beleg", "Befund"]):
        ws.write_string(0, i, head, fmts["header"])

    if not findings:
        ws.write_string(1, 0, "", fmts["text"])
        ws.merge_range(1, 1, 1, 4, "Keine Beanstandungen.", fmts["info"])
        return

    for r, f in enumerate(findings, start=1):
        fmt = fmts["error"] if f.level == "error" else fmts["warn"]
        ws.write_number(r, 0, f.index, fmts["int"])
        ws.write_number(r, 1, f.doc_id, fmts["int"])
        ws.write_string(r, 2, f.level, fmt)
        ws.write_string(r, 3, f.title, fmts["text"])
        ws.write_string(r, 4, f.message, fmt)
    ws.autofilter(0, 0, len(findings), 4)


def _sheet_info(wb, cfg: ReportConfig, docs: Sequence[Document], findings, fmts: dict) -> None:
    ws = wb.add_worksheet("Info")
    ws.set_column(0, 0, 26)
    ws.set_column(1, 1, 60)
    ws.write_string(0, 0, cfg.name, fmts["title"])

    dates = [d.created for d in docs if d.created]
    foreign = foreign_currency_docs(cfg, docs)
    rows = [
        ("Report", cfg.name),
        ("Slug", cfg.slug),
        ("Waehrung", cfg.currency),
        ("Belege", str(len(docs))),
        ("Zeitraum", f"{min(dates):%d.%m.%Y} – {max(dates):%d.%m.%Y}" if dates else "-"),
        ("Erstellt am", dt.datetime.now().strftime("%d.%m.%Y %H:%M")),
        ("Config", str(cfg.source_path) if cfg.source_path else "-"),
        ("Hinweise", f"{sum(1 for f in findings if f.level == 'warning')} Warnungen, "
                     f"{sum(1 for f in findings if f.level == 'error')} Fehler"),
    ]
    if foreign:
        rows.append((
            "Fremdwaehrung",
            f"{len(foreign)} Beleg(e) nicht in {cfg.currency} -- aus allen Summen ausgenommen "
            f"(IDs: {', '.join(str(d.id) for d in foreign[:20])}{' …' if len(foreign) > 20 else ''})",
        ))

    for r, (label, value) in enumerate(rows, start=2):
        ws.write_string(r, 0, label, fmts["label"])
        ws.write_string(r, 1, value, fmts["value"])


def build_excel(
    cfg: ReportConfig,
    docs: Sequence[Document],
    findings: Sequence[Finding] = (),
) -> bytes:
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True, "default_date_format": "dd.mm.yyyy"})
    wb.set_properties({"title": cfg.name, "comments": "Erzeugt mit paperless-export"})
    fmts = _formats(wb, cfg.currency)

    _sheet_belege(wb, cfg, docs, fmts)
    _sheet_auswertung(wb, cfg, docs, fmts)
    _sheet_pruefungen(wb, findings, fmts)
    _sheet_info(wb, cfg, docs, findings, fmts)

    wb.close()
    return buf.getvalue()
