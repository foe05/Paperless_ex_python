import io

import openpyxl
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from paperless_export.build.excel import build_excel
from paperless_export.build.pdf import Entry, build_collection_pdf
from paperless_export.build.totals import compute_totals
from paperless_export.checks.rules import run_checks
from paperless_export.config import ReportConfig

from .conftest import BASE_CONFIG, make_docs, make_raw

EUR = {5: "2025-03-01", 10: "EUR100.00", 11: "EUR19.00", 12: "EUR119.00", 15: "invin"}


def pdf_mit_seiten(n: int) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for i in range(n):
        c.drawString(100, 700, f"Inhalt Seite {i + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


def entries_fuer(seitenzahlen, fields=EUR):
    docs = make_docs([make_raw(i, fields=fields) for i in range(1, len(seitenzahlen) + 1)])
    return [Entry(doc=d, pdf_bytes=pdf_mit_seiten(n)) for d, n in zip(docs, seitenzahlen)]


class TestSammelPdf:
    def test_seitenzahl_gesamt(self, cfg):
        # Deckblatt + 1 TOC-Seite + je Beleg (Trennblatt + Inhalt)
        entries = entries_fuer([2, 3])
        reader = PdfReader(io.BytesIO(build_collection_pdf(cfg, entries)))
        assert len(reader.pages) == 1 + 1 + (1 + 2) + (1 + 3)

    def test_startseiten_zeigen_auf_trennblaetter(self, cfg):
        entries = entries_fuer([2, 3, 1])
        build_collection_pdf(cfg, entries)
        assert [e.start_page for e in entries] == [3, 6, 10]

    def test_startseite_landet_am_dokument(self, cfg):
        entries = entries_fuer([2, 3, 1])
        build_collection_pdf(cfg, entries)
        assert [e.doc.start_page for e in entries] == [3, 6, 10]
        assert [e.doc.page_count for e in entries] == [2, 3, 1]

    def test_lesezeichen_je_beleg(self, cfg):
        entries = entries_fuer([1, 1])
        reader = PdfReader(io.BytesIO(build_collection_pdf(cfg, entries)))
        ziele = [reader.get_destination_page_number(o) + 1 for o in reader.outline]
        assert ziele == [3, 5]  # Beleg 1: Trennblatt S.3 + Inhalt S.4

    def test_ohne_vorspann(self):
        cfg = ReportConfig.parse({**BASE_CONFIG,
                                  "pdf": {"cover": False, "toc": False, "separators": False}})
        entries = entries_fuer([2, 3])
        reader = PdfReader(io.BytesIO(build_collection_pdf(cfg, entries)))
        assert len(reader.pages) == 5
        assert [e.start_page for e in entries] == [1, 3]

    def test_defektes_pdf_wird_platzhalter(self, cfg):
        entries = entries_fuer([2])
        entries[0].pdf_bytes = b"das ist kein PDF"
        reader = PdfReader(io.BytesIO(build_collection_pdf(cfg, entries)))
        assert entries[0].error is not None
        assert len(reader.pages) == 1 + 1 + 1 + 1  # Platzhalter belegt eine Seite
        assert "nicht eingebettet" in reader.pages[3].extract_text()

    def test_fehlender_download_kippt_den_lauf_nicht(self, cfg):
        entries = entries_fuer([1, 1])
        entries[0].pdf_bytes = None
        entries[0].error = "Download fehlgeschlagen"
        pdf = build_collection_pdf(cfg, entries)
        assert PdfReader(io.BytesIO(pdf)).pages  # gebaut, nicht abgebrochen
        assert entries[1].start_page == 5

    def test_seitenstempel(self, cfg):
        entries = entries_fuer([1])
        reader = PdfReader(io.BytesIO(build_collection_pdf(cfg, entries)))
        assert "Seite 1 von 4" in reader.pages[0].extract_text()

    def test_deckblatt_zeigt_summen(self, cfg):
        entries = entries_fuer([1, 1])
        totals = compute_totals(cfg, [e.doc for e in entries])
        reader = PdfReader(io.BytesIO(build_collection_pdf(cfg, entries, totals)))
        text = reader.pages[0].extract_text()
        assert "200.00 EUR" in text and "Seiten gesamt" in text


class TestExcel:
    def lade(self, data: bytes):
        return openpyxl.load_workbook(io.BytesIO(data))

    def test_blaetter(self, cfg):
        wb = self.lade(build_excel(cfg, make_docs([make_raw(1, fields=EUR)])))
        assert wb.sheetnames == ["Belege", "Auswertung", "Pruefungen", "Info"]

    def test_kopfzeile_und_zeilen(self, cfg):
        docs = make_docs([make_raw(i, fields=EUR) for i in (1, 2)])
        ws = self.lade(build_excel(cfg, docs))["Belege"]
        assert [c.value for c in ws[1]][:4] == ["Nr.", "Seite", "Datum", "Belegart"]
        assert ws.max_row == 4  # Kopf + 2 Belege + Summenzeile

    def test_select_als_label(self, cfg):
        ws = self.lade(build_excel(cfg, make_docs([make_raw(1, fields=EUR)])))["Belege"]
        assert ws.cell(row=2, column=4).value == "Eingangsrechnung"

    def test_betrag_ist_zahl_nicht_text(self, cfg):
        ws = self.lade(build_excel(cfg, make_docs([make_raw(1, fields=EUR)])))["Belege"]
        assert ws.cell(row=2, column=5).value == 100.0

    def test_summenzeile_ist_subtotal(self, cfg):
        docs = make_docs([make_raw(i, fields=EUR) for i in (1, 2)])
        ws = self.lade(build_excel(cfg, docs))["Belege"]
        assert ws.cell(row=4, column=5).value == "=SUBTOTAL(109,E2:E3)"

    def test_leere_zelle_bleibt_leer(self, cfg):
        ws = self.lade(build_excel(cfg, make_docs([make_raw(1)])))["Belege"]
        assert ws.cell(row=2, column=5).value is None

    def test_auswertung_gruppiert(self, cfg):
        docs = make_docs([make_raw(1, fields=EUR),
                          make_raw(2, fields={**EUR, 15: "invout"})])
        ws = self.lade(build_excel(cfg, docs))["Auswertung"]
        werte = {row[0]: row[1] for row in ws.iter_rows(min_row=2, values_only=True)}
        assert werte["Eingangsrechnung"] == 1 and werte["Ausgangsrechnung"] == 1

    def test_pruefprotokoll_uebernimmt_befunde(self, cfg):
        docs = make_docs([make_raw(1)])
        findings = run_checks(cfg, docs)
        ws = self.lade(build_excel(cfg, docs, findings))["Pruefungen"]
        assert ws.max_row == len(findings) + 1
        assert ws.cell(row=2, column=3).value == "error"

    def test_ohne_befunde_hinweiszeile(self, cfg):
        ws = self.lade(build_excel(cfg, make_docs([make_raw(1, fields=EUR)])))["Pruefungen"]
        assert "Keine Beanstandungen" in str(ws.cell(row=2, column=2).value)

    def test_fremdwaehrung_im_info_blatt(self, cfg):
        usd = {5: "2025-03-01", 10: "USD100.00", 11: "USD19.00", 12: "USD119.00"}
        wb = self.lade(build_excel(cfg, make_docs([make_raw(1, fields=usd)])))
        texte = [str(r[0]) for r in wb["Info"].iter_rows(values_only=True)]
        assert "Fremdwaehrung" in texte

    def test_leere_auswahl(self, cfg):
        wb = self.lade(build_excel(cfg, []))
        assert wb["Belege"].max_row == 1


class TestAuswertungOhneSummen:
    def test_zaehlung_je_gruppe_auch_ohne_summenspalten(self):
        import io, openpyxl
        from paperless_export.config import ReportConfig
        cfg = ReportConfig.parse({**BASE_CONFIG, "group_by": "field:Belegart", "columns": [
            {"header": "Nr.", "source": "index", "type": "int"},
            {"header": "Titel", "source": "title"},
        ]})
        docs = make_docs([make_raw(1, fields={15: "invin"}),
                          make_raw(2, fields={15: "invin"}),
                          make_raw(3, fields={15: "invout"})])
        wb = openpyxl.load_workbook(io.BytesIO(build_excel(cfg, docs)))
        assert "Auswertung" in wb.sheetnames
        werte = {r[0]: r[1] for r in wb["Auswertung"].iter_rows(min_row=2, values_only=True)}
        assert werte["Eingangsrechnung"] == 2
        assert werte["Ausgangsrechnung"] == 1
        assert werte["Summe"] == 3
