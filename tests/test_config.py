import pytest

from paperless_export.config import ChecksConfig, Column, ConfigError, ReportConfig, Selection

from .conftest import BASE_CONFIG


class TestColumn:
    def test_custom_field_quelle(self):
        c = Column.parse({"header": "N", "source": "field:Netto", "type": "money"}, "x")
        assert c.custom_field == "Netto"

    def test_builtin_quelle(self):
        assert Column.parse({"header": "T", "source": "title"}, "x").custom_field is None

    def test_unbekannte_quelle(self):
        with pytest.raises(ConfigError, match="unbekannte Quelle"):
            Column.parse({"header": "X", "source": "gibtsnicht"}, "x")

    def test_unbekannter_typ(self):
        with pytest.raises(ConfigError, match="Spaltentyp"):
            Column.parse({"header": "X", "source": "title", "type": "quatsch"}, "x")

    def test_fehlender_schluessel(self):
        with pytest.raises(ConfigError, match="ohne Schluessel"):
            Column.parse({"source": "title"}, "x")


class TestSelection:
    def test_einzelwert_wird_liste(self):
        assert Selection.parse({"tags_all": "Jahr2025"}).tags_all == ["Jahr2025"]

    def test_leere_auswahl_abgelehnt(self):
        # Ohne Kriterium wuerde der Export die ganze Instanz ziehen
        with pytest.raises(ConfigError, match="kein einschraenkendes Kriterium"):
            Selection.parse({})

    def test_unbekannter_schluessel(self):
        with pytest.raises(ConfigError, match="unbekannte Schluessel"):
            Selection.parse({"tags_all": [1], "tagz": [2]})

    def test_datum_als_yaml_date(self):
        import datetime as dt
        sel = Selection.parse({"created_after": dt.date(2025, 1, 1)})
        assert sel.created_after == "2025-01-01"

    def test_ungueltiges_datum(self):
        with pytest.raises(ConfigError, match="kein Datum"):
            Selection.parse({"created_after": "01.01.2025"})


class TestChecks:
    def test_sum_check_true_nutzt_standardnamen(self):
        sc = ChecksConfig.parse({"sum_check": True}).sum_check
        assert (sc.netto, sc.tax, sc.gross) == ("Netto", "USt-Betrag", "Brutto")

    def test_sum_check_teilweise_ueberschrieben(self):
        sc = ChecksConfig.parse({"sum_check": {"gross": "Gesamt"}}).sum_check
        assert sc.netto == "Netto" and sc.gross == "Gesamt"

    def test_sum_check_aus(self):
        assert ChecksConfig.parse({}).sum_check is None

    def test_ungueltiges_fail_on(self):
        with pytest.raises(ConfigError, match="fail_on"):
            ChecksConfig.parse({"fail_on": "immer"})


class TestReportConfig:
    def test_referenzierte_felder_vollstaendig(self, cfg):
        # Spalten, Pflichtfelder, sum_check und duplicate_by zusammen
        assert set(cfg.custom_field_names) == {
            "Rechnungsdatum", "Belegart", "Netto", "USt-Betrag", "Brutto",
            "Rechnungsnummer", "Sender",
        }

    def test_slug_aus_name_abgeleitet(self):
        raw = {**BASE_CONFIG}
        raw.pop("slug")
        raw["name"] = "Übersicht 2025 – Belege"
        assert ReportConfig.parse(raw).slug == "uebersicht-2025-belege"

    def test_spalten_pflicht(self):
        raw = {**BASE_CONFIG, "columns": []}
        with pytest.raises(ConfigError, match="columns"):
            ReportConfig.parse(raw)

    def test_name_pflicht(self):
        raw = {k: v for k, v in BASE_CONFIG.items() if k != "name"}
        with pytest.raises(ConfigError, match="name"):
            ReportConfig.parse(raw)


class TestCustomFieldFilter:
    def parse(self, raw):
        return Selection.parse({"tags_all": ["X"], "custom_field": raw}).custom_field

    def test_kurzform_einzelwert(self):
        f = self.parse({"Währung": "USD"})
        assert len(f) == 1
        assert f[0].as_query() == ["Währung", "exact", "USD"]

    def test_kurzform_liste_wird_in(self):
        f = self.parse({"Währung": ["USD", "CHF"]})
        assert f[0].as_query() == ["Währung", "in", ["USD", "CHF"]]

    def test_langform_mit_vergleich(self):
        f = self.parse([{"field": "Netto", "op": "gt", "value": 100}])
        assert f[0].as_query() == ["Netto", "gt", 100]

    def test_unbekannter_vergleich(self):
        with pytest.raises(ConfigError, match="unbekannter Vergleich"):
            self.parse([{"field": "Netto", "op": "ungefaehr", "value": 1}])

    def test_feld_fehlt(self):
        with pytest.raises(ConfigError, match="'field' fehlt"):
            self.parse([{"op": "exact", "value": "USD"}])

    def test_custom_field_allein_genuegt_als_kriterium(self):
        sel = Selection.parse({"custom_field": {"Währung": "USD"}})
        assert sel.custom_field[0].field == "Währung"

    def test_feld_wird_gegen_die_instanz_validiert(self):
        from .conftest import BASE_CONFIG
        cfg = ReportConfig.parse({**BASE_CONFIG,
                                  "select": {"tags_all": ["X"], "custom_field": {"Währung": "USD"}}})
        assert "Währung" in cfg.custom_field_names
