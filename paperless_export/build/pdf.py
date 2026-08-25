"""Baut aus den Einzelbelegen ein Sammel-PDF mit Deckblatt, Verzeichnis und Trennblaettern."""

from __future__ import annotations

import datetime as dt
import io
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable, Sequence

from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from ..config import ReportConfig
from ..paperless.model import Document, Money

log = logging.getLogger(__name__)

PAGE_W, PAGE_H = A4
MARGIN = 20 * mm
TOC_ROWS_PER_PAGE = 32


@dataclass
class Entry:
    """Ein Beleg im Sammel-PDF, mit seiner Position im fertigen Dokument."""

    doc: Document
    pdf_bytes: bytes | None = None
    error: str | None = None
    body_pages: int = 0        # Seiten des Belegs selbst (bzw. 1 Platzhalter)
    sep_pages: int = 0         # 1 bei Trennblatt, sonst 0
    start_page: int = 0        # absolute Startseite (Trennblatt, sonst erste Belegseite)

    @property
    def total_pages(self) -> int:
        return self.sep_pages + self.body_pages


# -- Zeichen-Helfer ---------------------------------------------------------


def _fit(text: str, font: str, size: float, max_width: float) -> str:
    """Kuerzt Text mit Ellipse, bis er in max_width passt."""
    text = str(text or "")
    if stringWidth(text, font, size) <= max_width:
        return text
    ell = "…"
    while text and stringWidth(text + ell, font, size) > max_width:
        text = text[:-1]
    return text + ell


def _fmt(value) -> str:
    if value is None:
        return ""
    if isinstance(value, Money):
        return f"{value.amount:,.2f}".replace(",", " ")
    if isinstance(value, dt.date):
        return value.strftime("%d.%m.%Y")
    if isinstance(value, bool):
        return "ja" if value else "nein"
    return str(value)


# -- Seitengeneratoren ------------------------------------------------------


def _cover_page(
    cfg: ReportConfig,
    entries: Sequence[Entry],
    totals: dict[str, Decimal],
    total_pages: int,
) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = PAGE_H - MARGIN - 30 * mm

    c.setFont("Helvetica-Bold", 24)
    c.drawString(MARGIN, y, _fit(cfg.name, "Helvetica-Bold", 24, PAGE_W - 2 * MARGIN))
    y -= 12 * mm

    c.setStrokeColorRGB(0.2, 0.2, 0.2)
    c.setLineWidth(1)
    c.line(MARGIN, y, PAGE_W - MARGIN, y)
    y -= 14 * mm

    dates = [e.doc.created for e in entries if e.doc.created]
    rows: list[tuple[str, str]] = [("Belege", str(len(entries)))]
    if dates:
        rows.append(("Zeitraum", f"{min(dates):%d.%m.%Y} – {max(dates):%d.%m.%Y}"))
    rows.append(("Belegseiten", str(sum(e.body_pages for e in entries))))
    rows.append(("Seiten gesamt", str(total_pages)))
    for label, amount in totals.items():
        rows.append((label, f"{amount:,.2f} {cfg.currency}".replace(",", " ")))
    rows.append(("Erstellt am", dt.datetime.now().strftime("%d.%m.%Y %H:%M")))

    for label, value in rows:
        c.setFont("Helvetica", 11)
        c.setFillColorRGB(0.35, 0.35, 0.35)
        c.drawString(MARGIN, y, label)
        c.setFont("Helvetica-Bold", 11)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(MARGIN + 45 * mm, y, value)
        y -= 8 * mm

    errors = [e for e in entries if e.error]
    if errors:
        y -= 6 * mm
        c.setFont("Helvetica-Bold", 10)
        c.setFillColorRGB(0.7, 0.1, 0.1)
        c.drawString(MARGIN, y, f"{len(errors)} Beleg(e) konnten nicht eingebettet werden -- siehe Platzhalterseiten")
        c.setFillColorRGB(0, 0, 0)

    c.showPage()
    c.save()
    return buf.getvalue()


def _toc_pages(entries: Sequence[Entry], page_count: int) -> bytes:
    """Inhaltsverzeichnis ueber page_count Seiten (Anzahl vorab berechnet)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)

    col_nr = MARGIN
    col_date = MARGIN + 14 * mm
    col_title = MARGIN + 38 * mm
    col_page = PAGE_W - MARGIN
    title_width = col_page - col_title - 24 * mm

    for page_idx in range(page_count):
        chunk = entries[page_idx * TOC_ROWS_PER_PAGE : (page_idx + 1) * TOC_ROWS_PER_PAGE]
        y = PAGE_H - MARGIN

        c.setFont("Helvetica-Bold", 14)
        heading = "Belegverzeichnis" if page_idx == 0 else f"Belegverzeichnis (Fortsetzung {page_idx + 1})"
        c.drawString(MARGIN, y, heading)
        y -= 9 * mm

        c.setFont("Helvetica-Bold", 8)
        c.setFillColorRGB(0.35, 0.35, 0.35)
        c.drawString(col_nr, y, "Nr.")
        c.drawString(col_date, y, "Datum")
        c.drawString(col_title, y, "Beleg")
        c.drawRightString(col_page, y, "Seite")
        c.setFillColorRGB(0, 0, 0)
        y -= 2 * mm
        c.setLineWidth(0.5)
        c.line(MARGIN, y, PAGE_W - MARGIN, y)
        y -= 5 * mm

        for e in chunk:
            c.setFont("Helvetica", 9)
            c.drawString(col_nr, y, str(e.doc.index))
            c.drawString(col_date, y, _fmt(e.doc.created))
            label = e.doc.title
            if e.doc.correspondent:
                label = f"{e.doc.correspondent} – {label}"
            c.drawString(col_title, y, _fit(label, "Helvetica", 9, title_width))
            c.drawRightString(col_page, y, str(e.start_page))
            y -= 5.5 * mm

        c.showPage()

    c.save()
    return buf.getvalue()


def _separator_page(cfg: ReportConfig, entry: Entry) -> bytes:
    doc = entry.doc
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)

    y = PAGE_H - MARGIN - 20 * mm
    c.setFont("Helvetica-Bold", 40)
    c.setFillColorRGB(0.85, 0.85, 0.85)
    c.drawRightString(PAGE_W - MARGIN, y + 6 * mm, f"#{doc.index}")

    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(MARGIN, y, _fit(doc.title, "Helvetica-Bold", 16, PAGE_W - 2 * MARGIN - 30 * mm))
    y -= 8 * mm
    c.setLineWidth(1)
    c.line(MARGIN, y, PAGE_W - MARGIN, y)
    y -= 12 * mm

    rows: list[tuple[str, str]] = []
    if doc.correspondent:
        rows.append(("Korrespondent", doc.correspondent))
    if doc.document_type:
        rows.append(("Dokumenttyp", doc.document_type))
    if doc.created:
        rows.append(("Datum", _fmt(doc.created)))

    # Die im Report konfigurierten Custom Fields auch auf dem Trennblatt zeigen --
    # so ist jeder Beleg fuer sich lesbar.
    for col in cfg.columns:
        name = col.custom_field
        if not name:
            continue
        value = doc.field(name)
        if value is None:
            continue
        text = _fmt(value)
        if isinstance(value, Money) and value.currency:
            text = f"{text} {value.currency}"
        rows.append((name, text))

    for label, value in rows[:18]:
        c.setFont("Helvetica", 10)
        c.setFillColorRGB(0.35, 0.35, 0.35)
        c.drawString(MARGIN, y, _fit(label, "Helvetica", 10, 42 * mm))
        c.setFont("Helvetica-Bold", 10)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(MARGIN + 45 * mm, y, _fit(value, "Helvetica-Bold", 10, PAGE_W - MARGIN - (MARGIN + 45 * mm)))
        y -= 6.5 * mm

    c.setFont("Helvetica", 8)
    c.setFillColorRGB(0.4, 0.4, 0.4)
    c.drawString(MARGIN, MARGIN, f"Paperless-ID {doc.id}")
    c.linkURL(doc.link, (MARGIN, MARGIN - 2, MARGIN + 60 * mm, MARGIN + 10), relative=0)
    c.drawRightString(PAGE_W - MARGIN, MARGIN, _fit(doc.link, "Helvetica", 8, 90 * mm))

    if entry.error:
        c.setFillColorRGB(0.7, 0.1, 0.1)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(MARGIN, MARGIN + 8 * mm, f"Beleg nicht eingebettet: {entry.error}")

    c.showPage()
    c.save()
    return buf.getvalue()


def _placeholder_page(entry: Entry) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica-Bold", 14)
    c.setFillColorRGB(0.7, 0.1, 0.1)
    c.drawCentredString(PAGE_W / 2, PAGE_H / 2 + 10 * mm, "Beleg konnte nicht eingebettet werden")
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica", 10)
    c.drawCentredString(PAGE_W / 2, PAGE_H / 2, _fit(entry.error or "unbekannter Fehler", "Helvetica", 10, PAGE_W - 2 * MARGIN))
    c.drawCentredString(PAGE_W / 2, PAGE_H / 2 - 8 * mm, f"#{entry.doc.index} – Paperless-ID {entry.doc.id}")
    c.showPage()
    c.save()
    return buf.getvalue()


def _stamp(text: str, width: float, height: float) -> "PdfReader":
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(width, height))
    c.setFont("Helvetica", 8)
    c.setFillColorRGB(0.45, 0.45, 0.45)
    c.drawRightString(width - 10 * mm, 8 * mm, text)
    c.showPage()
    c.save()
    buf.seek(0)
    return PdfReader(buf)


# -- Aufbau -----------------------------------------------------------------


def _read(pdf_bytes: bytes) -> PdfReader:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    if reader.is_encrypted:
        # Paperless liefert gelegentlich passwortgeschuetzte Originale durch.
        if reader.decrypt("") == 0:
            raise ValueError("PDF ist passwortgeschuetzt")
    return reader


def build_collection_pdf(
    cfg: ReportConfig,
    entries: list[Entry],
    totals: dict[str, Decimal] | None = None,
) -> bytes:
    """Setzt das Sammel-PDF zusammen und traegt Startseiten in die Entries ein."""
    totals = totals or {}

    # 1. Durchgang: Seitenzahlen der Belege ermitteln
    for e in entries:
        if e.pdf_bytes and not e.error:
            try:
                e.body_pages = len(_read(e.pdf_bytes).pages)
            except Exception as exc:  # defektes PDF soll den Lauf nicht kippen
                e.error = f"{type(exc).__name__}: {exc}"
                log.warning("Beleg %s (ID %s) nicht lesbar: %s", e.doc.index, e.doc.id, exc)
        if e.error or not e.pdf_bytes:
            e.body_pages = 1  # Platzhalterseite
        e.sep_pages = 1 if cfg.pdf.separators else 0

    # 2. Vorspann-Umfang steht damit fest -> absolute Startseiten berechnen
    toc_count = 0
    if cfg.pdf.toc and entries:
        toc_count = -(-len(entries) // TOC_ROWS_PER_PAGE)  # aufrunden
    front = (1 if cfg.pdf.cover else 0) + toc_count

    cursor = front + 1
    for e in entries:
        e.start_page = cursor
        e.doc.start_page = cursor
        e.doc.page_count = e.body_pages
        cursor += e.total_pages

    # 3. Zusammensetzen
    writer = PdfWriter()

    total_pages = front + sum(e.total_pages for e in entries)
    if cfg.pdf.cover:
        for p in _read(_cover_page(cfg, entries, totals, total_pages)).pages:
            writer.add_page(p)
    if toc_count:
        for p in _read(_toc_pages(entries, toc_count)).pages:
            writer.add_page(p)

    for e in entries:
        first_page_index = len(writer.pages)
        if cfg.pdf.separators:
            for p in _read(_separator_page(cfg, e)).pages:
                writer.add_page(p)
        if e.pdf_bytes and not e.error:
            try:
                for p in _read(e.pdf_bytes).pages:
                    writer.add_page(p)
            except Exception as exc:
                e.error = f"{type(exc).__name__}: {exc}"
                for p in _read(_placeholder_page(e)).pages:
                    writer.add_page(p)
        else:
            for p in _read(_placeholder_page(e)).pages:
                writer.add_page(p)

        if cfg.pdf.bookmarks:
            label = f"{e.doc.index:>3}. {e.doc.title}"
            writer.add_outline_item(label[:120], first_page_index)

    if cfg.pdf.stamp_page_numbers:
        total = len(writer.pages)
        for i, page in enumerate(writer.pages, start=1):
            box = page.mediabox
            overlay = _stamp(f"Seite {i} von {total}", float(box.width), float(box.height))
            page.merge_page(overlay.pages[0])

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
