from paperless_export.checks.rules import run_checks, should_fail
from paperless_export.config import ReportConfig

from .conftest import BASE_CONFIG, make_docs, make_raw

VOLLSTAENDIG = {5: "2025-03-01", 10: "EUR100.00", 11: "EUR19.00", 12: "EUR119.00", 15: "invin"}


def findings_for(cfg, raws):
    return run_checks(cfg, make_docs(raws))


class TestPflichtfelder:
    def test_vollstaendiger_beleg_ohne_befund(self, cfg):
        assert findings_for(cfg, [make_raw(1, fields=VOLLSTAENDIG)]) == []

    def test_fehlendes_pflichtfeld(self, cfg):
        f = findings_for(cfg, [make_raw(1, fields={10: "EUR100.00"})])
        assert len(f) == 1 and f[0].level == "error"
        assert "Rechnungsdatum" in f[0].message

    def test_leerer_string_zaehlt_als_fehlend(self, cfg):
        f = findings_for(cfg, [make_raw(1, fields={**VOLLSTAENDIG, 5: ""})])
        assert any("Rechnungsdatum" in x.message for x in f)


class TestSummenpruefung:
    def test_stimmige_summe(self, cfg):
        assert findings_for(cfg, [make_raw(1, fields=VOLLSTAENDIG)]) == []

    def test_abweichung_wird_gemeldet(self, cfg):
        raw = make_raw(1, fields={**VOLLSTAENDIG, 12: "EUR120.00"})
        f = [x for x in findings_for(cfg, [raw]) if "Differenz" in x.message]
        assert len(f) == 1 and f[0].level == "error"

    def test_toleranz_wird_beachtet(self, cfg):
        # 1 Cent Rundungsdifferenz liegt in der Standardtoleranz von 0,02
        raw = make_raw(1, fields={**VOLLSTAENDIG, 12: "EUR119.01"})
        assert not [x for x in findings_for(cfg, [raw]) if "Differenz" in x.message]

    def test_ohne_werte_keine_summenmeldung(self, cfg):
        # Fehlende Betraege meldet bereits die Pflichtfeldpruefung
        raw = make_raw(1, fields={5: "2025-03-01", 15: "invin"})
        assert not [x for x in findings_for(cfg, [raw]) if "Differenz" in x.message]


class TestWaehrung:
    def test_fremdwaehrung_warnt(self, cfg):
        raw = make_raw(1, fields={5: "2025-03-01", 10: "USD100.00", 11: "USD19.00", 12: "USD119.00"})
        f = [x for x in findings_for(cfg, [raw]) if "Waehrung" in x.message]
        assert len(f) == 1 and f[0].level == "warning"

    def test_ohne_praefix_keine_warnung(self, cfg):
        raw = make_raw(1, fields={5: "2025-03-01", 10: "100.00", 11: "19.00", 12: "119.00"})
        assert not [x for x in findings_for(cfg, [raw]) if "Waehrung" in x.message]


class TestDubletten:
    def test_gleiche_nummer_und_sender(self, cfg):
        raws = [make_raw(i, fields={**VOLLSTAENDIG, 4: "R-1", 7: "Acme"}) for i in (1, 2)]
        f = [x for x in findings_for(cfg, raws) if "Dublette" in x.message]
        assert len(f) == 2  # beide Belege werden markiert

    def test_verschiedene_nummern(self, cfg):
        raws = [make_raw(1, fields={**VOLLSTAENDIG, 4: "R-1", 7: "Acme"}),
                make_raw(2, fields={**VOLLSTAENDIG, 4: "R-2", 7: "Acme"})]
        assert not [x for x in findings_for(cfg, raws) if "Dublette" in x.message]

    def test_beide_leer_ist_keine_dublette(self, cfg):
        raws = [make_raw(i, fields=VOLLSTAENDIG) for i in (1, 2)]
        assert not [x for x in findings_for(cfg, raws) if "Dublette" in x.message]


class TestZeitraum:
    def test_beleg_vor_zeitraum(self):
        raw_cfg = {**BASE_CONFIG,
                   "select": {"tags_all": ["Jahr2025"], "created_after": "2025-01-01",
                              "created_before": "2025-12-31"}}
        cfg = ReportConfig.parse(raw_cfg)
        f = findings_for(cfg, [make_raw(1, created="2024-12-30", fields=VOLLSTAENDIG)])
        assert any("vor dem Zeitraum" in x.message for x in f)

    def test_fehlendes_datum_warnt(self, cfg):
        raw = make_raw(1, fields=VOLLSTAENDIG)
        raw["created_date"] = None
        raw["created"] = None
        assert any("Kein Belegdatum" in x.message for x in findings_for(cfg, [raw]))


class TestFailOn:
    def test_none_bricht_nie_ab(self, cfg):
        f = findings_for(cfg, [make_raw(1)])
        assert should_fail(cfg, f) is False

    def test_error_bricht_bei_fehler_ab(self):
        cfg = ReportConfig.parse({**BASE_CONFIG,
                                  "checks": {**BASE_CONFIG["checks"], "fail_on": "error"}})
        assert should_fail(cfg, findings_for(cfg, [make_raw(1)])) is True

    def test_warning_bricht_auch_bei_warnung_ab(self):
        cfg = ReportConfig.parse({**BASE_CONFIG,
                                  "checks": {**BASE_CONFIG["checks"], "fail_on": "warning"}})
        raw = make_raw(1, fields={5: "2025-03-01", 10: "USD1.00", 11: "USD0.00", 12: "USD1.00"})
        assert should_fail(cfg, findings_for(cfg, [raw])) is True


class TestDatumsabgleich:
    def cfg_mit(self, tolerance_days=0):
        return ReportConfig.parse({**BASE_CONFIG, "checks": {
            **BASE_CONFIG["checks"], "date_matches": {"field": "Rechnungsdatum",
                                                      "tolerance_days": tolerance_days}}})

    def test_identisches_datum_ohne_befund(self):
        cfg = self.cfg_mit()
        raw = make_raw(1, created="2024-03-01", fields={**VOLLSTAENDIG, 5: "2024-03-01"})
        assert not [x for x in findings_for(cfg, [raw]) if "Ausstellungsdatum" in x.message]

    def test_abweichung_im_selben_jahr_ist_warnung(self):
        cfg = self.cfg_mit()
        raw = make_raw(1, created="2024-08-24", fields={**VOLLSTAENDIG, 5: "2024-08-28"})
        f = [x for x in findings_for(cfg, [raw]) if "Ausstellungsdatum" in x.message]
        assert len(f) == 1 and f[0].level == "warning" and "+4 Tage" in f[0].message

    def test_anderes_jahr_ist_fehler(self):
        # 2004 statt 2024 -- klassischer Vertipper
        cfg = self.cfg_mit()
        raw = make_raw(1, created="2024-08-19", fields={**VOLLSTAENDIG, 5: "2004-08-19"})
        f = [x for x in findings_for(cfg, [raw]) if "anderes Jahr" in x.message]
        assert len(f) == 1 and f[0].level == "error"

    def test_toleranz_schweigt(self):
        cfg = self.cfg_mit(tolerance_days=5)
        raw = make_raw(1, created="2024-08-24", fields={**VOLLSTAENDIG, 5: "2024-08-28"})
        assert not [x for x in findings_for(cfg, [raw]) if "Ausstellungsdatum" in x.message]

    def test_toleranz_deckt_jahreswechsel_nicht_zu(self):
        # Auch innerhalb der Toleranz bleibt ein Jahressprung ein Fehler:
        # er verschiebt den Beleg in eine andere Steuerperiode
        cfg = self.cfg_mit(tolerance_days=5)
        raw = make_raw(1, created="2024-12-30", fields={**VOLLSTAENDIG, 5: "2025-01-02"})
        f = [x for x in findings_for(cfg, [raw]) if "anderes Jahr" in x.message]
        assert len(f) == 1 and f[0].level == "error"
        assert "Grenzfall" in f[0].message

    def test_grosser_jahresversatz_heisst_tippfehler(self):
        cfg = self.cfg_mit()
        raw = make_raw(1, created="2024-08-19", fields={**VOLLSTAENDIG, 5: "2004-08-19"})
        f = [x for x in findings_for(cfg, [raw]) if "anderes Jahr" in x.message]
        assert "Tippfehler" in f[0].message

    def test_ohne_feldwert_kein_befund(self):
        cfg = self.cfg_mit()
        raw = make_raw(1, created="2024-03-01", fields={10: "EUR1.00"})
        assert not [x for x in findings_for(cfg, [raw]) if "Ausstellungsdatum" in x.message]

    def test_kurzform_als_feldname(self):
        cfg = ReportConfig.parse({**BASE_CONFIG, "checks": {"date_matches": "Rechnungsdatum"}})
        assert cfg.checks.date_matches.field == "Rechnungsdatum"
        assert cfg.checks.date_matches.tolerance_days == 0


class TestKontrollreport:
    def kontrolle(self):
        return ReportConfig.parse({**BASE_CONFIG, "expect_empty": True,
                                   "checks": {"fail_on": "none"}})

    def test_leere_auswahl_besteht(self):
        cfg = self.kontrolle()
        assert run_checks(cfg, []) == []
        assert should_fail(cfg, []) is False

    def test_treffer_ist_fehler(self):
        cfg = self.kontrolle()
        f = run_checks(cfg, make_docs([make_raw(1), make_raw(2)]))
        treffer = [x for x in f if "Kontrolle fehlgeschlagen" in x.message]
        assert len(treffer) == 1 and treffer[0].level == "error"
        assert "2 Dokument(e)" in treffer[0].message

    def test_treffer_bricht_ab_trotz_fail_on_none(self):
        # Ein Kontrollreport ist eigens zum Anschlagen da
        cfg = self.kontrolle()
        assert should_fail(cfg, run_checks(cfg, make_docs([make_raw(1)]))) is True

    def test_ohne_expect_empty_keine_kontrolle(self, cfg):
        f = run_checks(cfg, make_docs([make_raw(1, fields=VOLLSTAENDIG)]))
        assert not [x for x in f if "Kontrolle" in x.message]
