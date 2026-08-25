from decimal import Decimal

from paperless_export.build.totals import compute_totals, foreign_currency_docs

from .conftest import make_docs, make_raw

EUR = {5: "2025-03-01", 10: "EUR100.00", 11: "EUR19.00", 12: "EUR119.00"}
USD = {5: "2025-03-01", 10: "USD100.00", 11: "USD19.00", 12: "USD119.00"}


def test_summe_ueber_belege(cfg):
    docs = make_docs([make_raw(1, fields=EUR), make_raw(2, fields=EUR)])
    assert compute_totals(cfg, docs)["Netto"] == Decimal("200.00")


def test_fremdwaehrung_bleibt_aussen_vor(cfg):
    # EUR und USD zu addieren waere schlicht falsch
    docs = make_docs([make_raw(1, fields=EUR), make_raw(2, fields=USD)])
    assert compute_totals(cfg, docs)["Netto"] == Decimal("100.00")
    assert [d.id for d in foreign_currency_docs(cfg, docs)] == [2]


def test_fehlende_werte_zaehlen_als_null(cfg):
    docs = make_docs([make_raw(1, fields=EUR), make_raw(2, fields={5: "2025-03-01"})])
    assert compute_totals(cfg, docs)["Brutto"] == Decimal("119.00")


def test_nur_markierte_spalten(cfg):
    docs = make_docs([make_raw(1, fields=EUR)])
    assert set(compute_totals(cfg, docs)) == {"Netto", "USt", "Brutto"}
