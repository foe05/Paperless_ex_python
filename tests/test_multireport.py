import textwrap

import pytest

from paperless_export.config import ConfigError, load_reports

from .conftest import BASE_CONFIG

SPALTEN = [{"header": "Nr.", "source": "index", "type": "int"}]


def schreibe(tmp_path, inhalt: str):
    p = tmp_path / "reports.yaml"
    p.write_text(textwrap.dedent(inhalt), encoding="utf-8")
    return p


class TestEinzelconfig:
    def test_datei_ohne_reports_bleibt_ein_report(self, tmp_path):
        import yaml
        p = tmp_path / "einer.yaml"
        p.write_text(yaml.safe_dump(BASE_CONFIG, allow_unicode=True), encoding="utf-8")
        reports = load_reports(p)
        assert len(reports) == 1 and reports[0].slug == "test"


class TestDefaultsVererbung:
    def test_spalten_kommen_aus_defaults(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              columns:
                - { header: "Nr.", source: index, type: int }
              select:
                tags_all: ["Jahr25"]
            reports:
              - { name: "A", select: { tags_all: ["Arzt"] } }
        """)
        r = load_reports(p)[0]
        assert [c.header for c in r.columns] == ["Nr."]

    def test_tags_werden_verundet(self, tmp_path):
        # Grundfilter aus defaults + eigener Tag des Reports
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
              select: { tags_all: ["Jahr25"] }
            reports:
              - { name: "A", select: { tags_all: ["Arzt"] } }
        """)
        assert load_reports(p)[0].select.tags_all == ["Jahr25", "Arzt"]

    def test_kein_duplikat_bei_gleichem_tag(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
              select: { tags_all: ["Jahr25"] }
            reports:
              - { name: "A", select: { tags_all: ["Jahr25", "Arzt"] } }
        """)
        assert load_reports(p)[0].select.tags_all == ["Jahr25", "Arzt"]

    def test_skalare_werden_ueberschrieben(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              currency: EUR
              columns: [{ header: "Nr.", source: index }]
              select: { tags_all: ["Jahr25"], ordering: created }
            reports:
              - { name: "A", currency: CHF, select: { tags_all: ["X"], ordering: title } }
        """)
        r = load_reports(p)[0]
        assert r.currency == "CHF" and r.select.ordering == "title"

    def test_report_ueberschreibt_checks(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
              select: { tags_all: ["Jahr25"] }
              checks: { sum_check: true, fail_on: error }
            reports:
              - { name: "A", select: { tags_all: ["X"] }, checks: { sum_check: false } }
        """)
        r = load_reports(p)[0]
        assert r.checks.sum_check is None
        assert r.checks.fail_on == "error"  # nicht ueberschriebenes bleibt erhalten


class TestForEach:
    def test_mapping_erzeugt_je_wert_einen_report(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
            reports:
              - name: "Monat {monat}"
                slug: "monat-{monat}"
                for_each: { monat: ["01", "02", "03"] }
                select: { tags_all: ["Monat-{monat}-25"] }
        """)
        reports = load_reports(p)
        assert [r.slug for r in reports] == ["monat-01", "monat-02", "monat-03"]
        assert reports[1].name == "Monat 02"
        assert reports[1].select.tags_all == ["Monat-02-25"]

    def test_mehrere_variablen_ergeben_kombinationen(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
            reports:
              - name: "{jahr} {q}"
                slug: "r-{jahr}-{q}"
                for_each: { jahr: ["24", "25"], q: ["Q1", "Q2"] }
                select: { tags_all: ["T-{q}{jahr}"] }
        """)
        assert [r.slug for r in load_reports(p)] == [
            "r-24-Q1", "r-24-Q2", "r-25-Q1", "r-25-Q2",
        ]

    def test_liste_erlaubt_gepaarte_werte(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
            reports:
              - name: "Quartal {q} ({zeitraum})"
                slug: "q-{q}"
                for_each:
                  - { q: "Q1", zeitraum: "Jan-Mär" }
                  - { q: "Q2", zeitraum: "Apr-Jun" }
                select: { tags_all: ["Quartal-{q}-25"] }
        """)
        reports = load_reports(p)
        assert reports[0].name == "Quartal Q1 (Jan-Mär)"
        assert reports[1].select.tags_all == ["Quartal-Q2-25"]

    def test_grundfilter_gilt_auch_in_der_schleife(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
              select: { tags_all: ["Jahr25"] }
            reports:
              - name: "M {m}"
                slug: "m-{m}"
                for_each: { m: ["01", "02"] }
                select: { tags_all: ["T-{m}"] }
        """)
        assert load_reports(p)[0].select.tags_all == ["Jahr25", "T-01"]

    def test_unbekannter_platzhalter(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
            reports:
              - name: "{jahr}"
                slug: "s-{monat}"
                for_each: { monat: ["01"] }
                select: { tags_all: ["X"] }
        """)
        with pytest.raises(ConfigError, match=r"\{jahr\}"):
            load_reports(p)

    def test_leeres_for_each(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
            reports:
              - { name: "A", for_each: {}, select: { tags_all: ["X"] } }
        """)
        with pytest.raises(ConfigError, match="for_each ist leer"):
            load_reports(p)

    def test_platzhalter_ohne_for_each_bleiben_literal(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Betrag {netto}", source: index }]
            reports:
              - { name: "A", slug: a, select: { tags_all: ["X"] } }
        """)
        assert load_reports(p)[0].columns[0].header == "Betrag {netto}"


class TestFehlerfaelle:
    def test_doppelter_slug(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
            reports:
              - { name: "A", slug: gleich, select: { tags_all: ["X"] } }
              - { name: "B", slug: gleich, select: { tags_all: ["Y"] } }
        """)
        with pytest.raises(ConfigError, match="denselben slug"):
            load_reports(p)

    def test_slug_kollision_aus_for_each(self, tmp_path):
        # Ohne Platzhalter im slug wuerden sich alle Durchlaeufe ueberschreiben
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
            reports:
              - name: "M {m}"
                slug: fest
                for_each: { m: ["01", "02"] }
                select: { tags_all: ["T-{m}"] }
        """)
        with pytest.raises(ConfigError, match="denselben slug"):
            load_reports(p)

    def test_streuschluessel_auf_oberster_ebene(self, tmp_path):
        p = schreibe(tmp_path, """
            currency: EUR
            defaults:
              columns: [{ header: "Nr.", source: index }]
            reports:
              - { name: "A", select: { tags_all: ["X"] } }
        """)
        with pytest.raises(ConfigError, match="defaults"):
            load_reports(p)

    def test_leere_reportliste(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults: { columns: [{ header: "Nr.", source: index }] }
            reports: []
        """)
        with pytest.raises(ConfigError, match="nicht-leere Liste"):
            load_reports(p)

    def test_fehler_nennt_den_report(self, tmp_path):
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
            reports:
              - { name: "A", select: {} }
        """)
        with pytest.raises(ConfigError, match="kein einschraenkendes Kriterium"):
            load_reports(p)

    def test_datei_fehlt(self, tmp_path):
        with pytest.raises(ConfigError, match="nicht gefunden"):
            load_reports(tmp_path / "gibtsnicht.yaml")


class TestLoadEinzeln:
    def test_load_lehnt_mehrfachdatei_ab(self, tmp_path):
        from paperless_export.config import ReportConfig
        p = schreibe(tmp_path, """
            defaults:
              columns: [{ header: "Nr.", source: index }]
            reports:
              - { name: "A", slug: a, select: { tags_all: ["X"] } }
              - { name: "B", slug: b, select: { tags_all: ["Y"] } }
        """)
        with pytest.raises(ConfigError, match="2 Reports"):
            ReportConfig.load(p)


class TestBausteine:
    def test_unterstrich_schluessel_erlaubt_anker(self, tmp_path):
        p = schreibe(tmp_path, """
            _bausteine:
              spalten: &spalten
                - { header: "Nr.",   source: index, type: int }
                - { header: "Titel", source: title }
              knapp: &knapp
                - { header: "Nr.", source: index, type: int }
            defaults:
              columns: *spalten
              select: { tags_all: ["Jahr2025"] }
            reports:
              - { name: "A", slug: a, select: { tags_all: ["X"] } }
              - { name: "B", slug: b, columns: *knapp, select: { tags_all: ["Y"] } }
        """)
        a, b = load_reports(p)
        assert [c.header for c in a.columns] == ["Nr.", "Titel"]
        assert [c.header for c in b.columns] == ["Nr."]

    def test_streuschluessel_ohne_unterstrich_weiter_abgelehnt(self, tmp_path):
        p = schreibe(tmp_path, """
            bausteine: {}
            defaults: { columns: [{ header: "Nr.", source: index }] }
            reports:
              - { name: "A", slug: a, select: { tags_all: ["X"] } }
        """)
        with pytest.raises(ConfigError, match="bausteine"):
            load_reports(p)


class TestMehrereDateien:
    def basis(self, name, slug):
        return f"""
            defaults:
              columns: [{{ header: "Nr.", source: index }}]
            reports:
              - {{ name: "{name}", slug: {slug}, select: {{ tags_all: ["X"] }} }}
        """

    def test_mehrere_dateien(self, tmp_path):
        from paperless_export.config import load_report_files
        import textwrap
        (tmp_path / "a.yaml").write_text(textwrap.dedent(self.basis("A", "a")), encoding="utf-8")
        (tmp_path / "b.yaml").write_text(textwrap.dedent(self.basis("B", "b")), encoding="utf-8")
        reports = load_report_files([tmp_path / "a.yaml", tmp_path / "b.yaml"])
        assert [r.slug for r in reports] == ["a", "b"]

    def test_verzeichnis_alphabetisch(self, tmp_path):
        from paperless_export.config import load_report_files
        import textwrap
        (tmp_path / "zweitens.yaml").write_text(textwrap.dedent(self.basis("Z", "z")), encoding="utf-8")
        (tmp_path / "erstens.yaml").write_text(textwrap.dedent(self.basis("E", "e")), encoding="utf-8")
        (tmp_path / "notiz.txt").write_text("kein YAML", encoding="utf-8")
        assert [r.slug for r in load_report_files([tmp_path])] == ["e", "z"]

    def test_slug_kollision_zwischen_dateien(self, tmp_path):
        from paperless_export.config import load_report_files
        import textwrap
        (tmp_path / "a.yaml").write_text(textwrap.dedent(self.basis("A", "gleich")), encoding="utf-8")
        (tmp_path / "b.yaml").write_text(textwrap.dedent(self.basis("B", "gleich")), encoding="utf-8")
        with pytest.raises(ConfigError, match="kommt in .* und in"):
            load_report_files([tmp_path])

    def test_leeres_verzeichnis(self, tmp_path):
        from paperless_export.config import load_report_files
        (tmp_path / "leer").mkdir()
        with pytest.raises(ConfigError, match="keine .yaml"):
            load_report_files([tmp_path / "leer"])
