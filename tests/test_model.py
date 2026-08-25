import datetime as dt
from decimal import Decimal

from paperless_export.paperless.model import Money, parse_date, parse_money

from .conftest import make_docs, make_raw


class TestParseMoney:
    def test_mit_waehrungspraefix(self):
        m = parse_money("EUR123.45")
        assert m == Money(Decimal("123.45"), "EUR")

    def test_ohne_waehrungspraefix(self):
        # Paperless liefert Betraege je nach Herkunft auch nackt
        assert parse_money("45.79") == Money(Decimal("45.79"), None)

    def test_fremdwaehrung(self):
        assert parse_money("USD9.92").currency == "USD"

    def test_deutsches_format(self):
        assert parse_money("1.234,56").amount == Decimal("1234.56")

    def test_englisches_format(self):
        assert parse_money("1,234.56").amount == Decimal("1234.56")

    def test_negativ(self):
        assert parse_money("-12,50").amount == Decimal("-12.50")

    def test_zahl(self):
        assert parse_money(3.5).amount == Decimal("3.5")

    def test_leer(self):
        assert parse_money("") is None
        assert parse_money(None) is None

    def test_unparsbar(self):
        assert parse_money("keine Zahl") is None


class TestParseDate:
    def test_iso_datum(self):
        assert parse_date("2025-12-31") == dt.date(2025, 12, 31)

    def test_zeitstempel_mit_zone(self):
        assert parse_date("2026-08-20T12:03:31.981854+02:00") == dt.date(2026, 8, 20)

    def test_leer(self):
        assert parse_date(None) is None


class TestDocument:
    def test_select_wird_zu_label(self):
        doc = make_docs([make_raw(1, fields={15: "invin"})])[0]
        assert doc.field("Belegart") == "Eingangsrechnung"

    def test_unbekannte_select_id_bleibt_roh(self):
        doc = make_docs([make_raw(1, fields={15: "xyz"})])[0]
        assert doc.field("Belegart") == "xyz"

    def test_stammdaten_aufgeloest(self):
        doc = make_docs([make_raw(1)])[0]
        assert doc.correspondent == "Lieferant GmbH"
        assert doc.document_type == "Rechnung"
        assert doc.tags == ["Jahr2025"]

    def test_link(self):
        doc = make_docs([make_raw(7)])[0]
        assert doc.link == "https://paperless.example.org/documents/7/details"

    def test_index_wird_vergeben(self):
        docs = make_docs([make_raw(1), make_raw(2), make_raw(3)])
        assert [d.index for d in docs] == [1, 2, 3]

    def test_waehrung_aus_monetary_feld(self):
        doc = make_docs([make_raw(1, fields={10: "USD9.92"})])[0]
        assert doc.currency == "USD"

    def test_waehrung_none_ohne_praefix(self):
        doc = make_docs([make_raw(1, fields={10: "9.92"})])[0]
        assert doc.currency is None

    def test_has_field_bei_leerem_wert(self):
        doc = make_docs([make_raw(1, fields={4: ""})])[0]
        assert doc.has_field("Rechnungsnummer") is False

    def test_unbekanntes_feld(self):
        doc = make_docs([make_raw(1)])[0]
        assert doc.field("Gibt Es Nicht") is None

    def test_value_builtin_und_field(self):
        doc = make_docs([make_raw(1, title="Miete", fields={10: "EUR10.00"})])[0]
        assert doc.value("title") == "Miete"
        assert doc.value("field:Netto").amount == Decimal("10.00")
