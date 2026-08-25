"""Die maschinenlesbare Zusammenfassung -- Grundlage jeder Automatisierung."""

import datetime as dt
from decimal import Decimal

import pytest

from paperless_export.checks.rules import Finding
from paperless_export.config import ReportConfig
from paperless_export.jsonout import (
    STATUS_FEHLER, STATUS_KONTROLLE_OK, STATUS_KONTROLLE_ROT, STATUS_LEER, STATUS_OK,
    report_payload, run_payload, status_of,
)
from paperless_export.run import RunResult

from .conftest import BASE_CONFIG, make_docs, make_raw


def kontrolle():
    return ReportConfig.parse({**BASE_CONFIG, "slug": "kontrolle", "expect_empty": True})


class TestStatus:
    def test_ok_bei_treffern(self, cfg):
        assert status_of(cfg, RunResult(documents=make_docs([make_raw(1)]))) == STATUS_OK

    def test_leer_ohne_treffer(self, cfg):
        assert status_of(cfg, RunResult()) == STATUS_LEER

    def test_kontrolle_bestanden(self):
        assert status_of(kontrolle(), RunResult()) == STATUS_KONTROLLE_OK

    def test_kontrolle_fehlgeschlagen(self):
        r = RunResult(documents=make_docs([make_raw(1)]))
        assert status_of(kontrolle(), r) == STATUS_KONTROLLE_ROT

    def test_fehler_ohne_ergebnis(self, cfg):
        assert status_of(cfg, None) == STATUS_FEHLER


class TestReportPayload:
    def test_grundfelder(self, cfg):
        p = report_payload(cfg, RunResult(documents=make_docs([make_raw(7)])))
        assert p["slug"] == cfg.slug and p["name"] == cfg.name
        assert p["documents"] == 1 and p["document_ids"] == [7]
        assert p["is_control"] is False

    def test_decimal_wird_float(self, cfg):
        p = report_payload(cfg, RunResult(totals={"Netto": Decimal("123.45")}))
        assert p["totals"]["Netto"] == 123.45
        assert isinstance(p["totals"]["Netto"], float)

    def test_befunde_gezaehlt_und_ausgefuehrt(self, cfg):
        fs = [Finding(1, 10, "error", "A", "kaputt"), Finding(2, 11, "warning", "B", "schief")]
        p = report_payload(cfg, RunResult(findings=fs))
        assert p["findings"] == {"error": 1, "warning": 1}
        assert p["findings_detail"][0]["document_id"] == 10
        assert p["findings_detail"][0]["level"] == "error"

    def test_fehlende_tags_dedupliziert(self, cfg):
        p = report_payload(cfg, RunResult(missing_tags=["B", "A", "B"]))
        assert p["missing_tags"] == ["A", "B"]

    def test_fehlerfall(self, cfg):
        p = report_payload(cfg, None, fehler="Netz weg")
        assert p["status"] == STATUS_FEHLER and p["error"] == "Netz weg"
        assert p["documents"] == 0

    def test_dateigroessen_nur_wenn_gebaut(self, cfg):
        p = report_payload(cfg, RunResult(pdf=b"%PDF-1234", excel=None))
        assert p["pdf_bytes"] == 9 and "excel_bytes" not in p

    def test_ist_json_serialisierbar(self, cfg):
        import json
        p = report_payload(cfg, RunResult(documents=make_docs([make_raw(1)]),
                                          totals={"Netto": Decimal("1.5")}))
        json.loads(json.dumps(p))


class TestRunPayload:
    def bau(self, eintraege, code=0):
        from pathlib import Path
        return run_payload(command="export", config_paths=[Path("config/2025")],
                           eintraege=eintraege, exit_code=code,
                           started=dt.datetime(2026, 8, 25, 10, 0, 0), sink="nextcloud:/Steuer")

    def test_summen_ueber_alle_reports(self, cfg):
        e = [report_payload(cfg, RunResult(documents=make_docs([make_raw(1), make_raw(2)]),
                                           findings=[Finding(1, 1, "error", "A", "x")])),
             report_payload(cfg, RunResult(documents=make_docs([make_raw(3)]),
                                           findings=[Finding(1, 3, "warning", "B", "y")]))]
        s = self.bau(e)["summary"]
        assert s["reports"] == 2 and s["documents"] == 3
        assert s["errors"] == 1 and s["warnings"] == 1

    def test_kontrollen_werden_gezaehlt(self, cfg):
        e = [report_payload(kontrolle(), RunResult()),
             report_payload(kontrolle(), RunResult(documents=make_docs([make_raw(1)]))),
             report_payload(cfg, RunResult(documents=make_docs([make_raw(2)])))]
        s = self.bau(e)["summary"]
        assert s["controls"] == 2 and s["controls_failed"] == 1

    def test_ok_folgt_dem_exit_code(self, cfg):
        assert self.bau([], 0)["ok"] is True
        assert self.bau([], 2)["ok"] is False

    def test_dateien_gezaehlt(self, cfg):
        e = [report_payload(cfg, RunResult(documents=make_docs([make_raw(1)]),
                                           uploaded=["a/b.pdf", "a/c.xlsx"]))]
        assert self.bau(e)["summary"]["files"] == 2

    def test_kopfdaten(self, cfg):
        d = self.bau([])
        assert d["schema_version"] == 1 and d["command"] == "export"
        assert d["config"] == ["config/2025"] and d["sink"] == "nextcloud:/Steuer"
        assert d["started_at"].startswith("2026-08-25T10:00")

    def test_gesamtdokument_serialisierbar(self, cfg):
        import json
        e = [report_payload(cfg, RunResult(documents=make_docs([make_raw(1)]),
                                           totals={"Netto": Decimal("9.99")}))]
        wieder = json.loads(json.dumps(self.bau(e), ensure_ascii=False))
        assert wieder["reports"][0]["totals"]["Netto"] == 9.99
