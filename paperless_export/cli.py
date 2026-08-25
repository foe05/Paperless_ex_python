"""Kommandozeile fuer den Paperless-Export."""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import sys
from pathlib import Path

import click

from .checks.rules import Finding
from .config import ConfigError, ReportConfig, load_report_files
from .jsonout import report_payload, run_payload
from .paperless.client import PaperlessClient, PaperlessError
from .run import RunResult, failed, fetch_documents, run_export
from .settings import Settings
from .sinks.base import SinkError
from .sinks.local import LocalSink
from .sinks.nextcloud import NextcloudSink

CONFIG_OPTION = click.option(
    "-c", "--config", "config_paths",
    required=True, multiple=True,
    type=click.Path(exists=True, path_type=Path),
    help="Report-Konfiguration: YAML-Datei oder Verzeichnis. Mehrfach angebbar.",
)


def _client() -> PaperlessClient:
    s = Settings.load()
    return PaperlessClient(s.paperless_url, s.paperless_token)


JSON_OPTION = click.option(
    "--json", "als_json", is_flag=True,
    help="Ergebnis als JSON auf stdout; die uebrige Ausgabe geht nach stderr.",
)

ONLY_OPTION = click.option(
    "--only", "only", multiple=True, metavar="SLUG",
    help="Nur die Reports mit diesen Slugs (mehrfach angebbar).",
)


def _load(config_paths: tuple[Path, ...], only: tuple[str, ...] = ()) -> list[ReportConfig]:
    reports = load_report_files(config_paths)
    if only:
        bekannt = {r.slug for r in reports}
        unbekannt = [s for s in only if s not in bekannt]
        if unbekannt:
            raise ConfigError(
                f"Unbekannte Slugs: {', '.join(unbekannt)}. "
                f"Vorhanden: {', '.join(sorted(bekannt))}"
            )
        reports = [r for r in reports if r.slug in only]

    if len(reports) == 1:
        cfg = reports[0]
        click.echo(f"Report: {cfg.name}  (slug: {cfg.slug}, Waehrung: {cfg.currency})")
    else:
        quelle = ", ".join(str(p) for p in config_paths)
        click.echo(f"{len(reports)} Reports aus {quelle}:")
        for r in reports:
            marke = "  [Kontrolle]" if r.expect_empty else ""
            click.echo(f"  - {r.slug}: {r.name}{marke}")
    return reports


def _echo_findings(findings: list[Finding], limit: int = 25) -> None:
    if not findings:
        click.secho("Pruefungen: keine Beanstandungen.", fg="green")
        return
    errors = [f for f in findings if f.level == "error"]
    warnings = [f for f in findings if f.level == "warning"]
    click.secho(f"\nPruefungen: {len(errors)} Fehler, {len(warnings)} Warnungen",
                fg="red" if errors else "yellow")
    for f in findings[:limit]:
        click.secho(f"  {f}", fg="red" if f.level == "error" else "yellow")
    if len(findings) > limit:
        click.echo(f"  ... {len(findings) - limit} weitere -- vollstaendig im Blatt 'Pruefungen'")


def _summary(cfg: ReportConfig, result: RunResult) -> None:
    click.echo(f"\nBelege: {len(result.documents)}")
    for label, amount in result.totals.items():
        click.echo(f"  {label}: {amount:,.2f} {cfg.currency}".replace(",", " "))


@click.group()
@click.option("-v", "--verbose", is_flag=True, help="Debug-Ausgaben einschalten.")
def cli(verbose: bool) -> None:
    """Export von Paperless-ngx-Belegen als Sammel-PDF und Excel-Report."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )


@cli.command()
def discover() -> None:
    """Zeigt Tags, Custom Fields und Dokumenttypen der Instanz -- Basis fuer die Report-Config."""
    client = _client()

    info = client.status()
    click.echo(f"Paperless {info['version']} (API {info['api_version']}), angemeldet als {info['user']}")

    fields = client.custom_fields()
    click.echo(f"\nCustom Fields ({len(fields)}):")
    for f in sorted(fields, key=lambda x: x.name.lower()):
        line = f"  [{f.id:>3}] {f.name}  ({f.data_type})"
        if f.data_type == "select":
            line += "  -> " + ", ".join(f.select_options.values())
        click.echo(line)

    tags = client.tags()
    click.echo(f"\nTags ({len(tags)}):")
    for t in sorted(tags, key=lambda x: x["name"].lower()):
        click.echo(f"  [{t['id']:>3}] {t['name']}  ({t.get('document_count', '?')} Dokumente)")

    types = client.document_types()
    click.echo(f"\nDokumenttypen ({len(types)}):")
    for t in sorted(types, key=lambda x: x["name"].lower()):
        click.echo(f"  [{t['id']:>3}] {t['name']}  ({t.get('document_count', '?')} Dokumente)")


@cli.command()
@CONFIG_OPTION
@ONLY_OPTION
@click.option("--offline", is_flag=True, help="Nur die YAML-Syntax pruefen, ohne Paperless zu fragen.")
def validate(config_paths: tuple[Path, ...], only: tuple[str, ...], offline: bool) -> None:
    """Prueft eine Report-Config -- Syntax, Spalten und Verweise auf die Instanz."""
    reports = _load(config_paths, only)

    if offline:
        for cfg in reports:
            click.echo(f"  {cfg.slug}: {len(cfg.columns)} Spalten, "
                       f"{len(cfg.custom_field_names)} Custom Fields")
        click.secho("Config ist syntaktisch in Ordnung (offline geprueft).", fg="green")
        return

    client = _client()
    known = {d.name for d in client.custom_fields()}
    from .run import build_filters

    for cfg in reports:
        missing = [n for n in cfg.custom_field_names if n not in known]
        if missing:
            raise PaperlessError(f"{cfg.slug}: unbekannte Custom Fields: " + ", ".join(missing))
        params = build_filters(cfg, client)
        click.echo(f"  {cfg.slug}: {params}")
    click.secho(f"{len(reports)} Report(s) gueltig und passend zur Instanz.", fg="green")


@cli.command()
@CONFIG_OPTION
@ONLY_OPTION
@JSON_OPTION
def check(config_paths: tuple[Path, ...], only: tuple[str, ...], als_json: bool) -> None:
    """Fuehrt nur die Plausibilitaetspruefungen aus -- ohne PDF, Excel oder Upload."""
    from .build.totals import compute_totals
    from .checks.rules import run_checks, should_fail

    start = dt.datetime.now()
    eintraege: list[dict] = []
    # Im JSON-Modus darf auf stdout nur das JSON stehen.
    umleitung = contextlib.redirect_stdout(sys.stderr) if als_json else contextlib.nullcontext()

    with umleitung:
        reports = _load(config_paths, only)
        client = _client()
        abbruch = False

        for cfg in reports:
            click.secho(f"\n=== {cfg.name} ({cfg.slug}) ===", bold=True)
            fehlende: list[str] = []
            docs = fetch_documents(cfg, client, fehlende)
            if fehlende:
                click.secho(f"  Tag(s) nicht vorhanden: {', '.join(sorted(set(fehlende)))}",
                            fg="yellow")
            click.echo(f"{len(docs)} Beleg(e) ausgewaehlt.")

            findings = run_checks(cfg, docs) if docs else []
            ergebnis = RunResult(documents=docs, findings=findings,
                                 totals=compute_totals(cfg, docs) if docs else {},
                                 missing_tags=fehlende)
            if docs:
                _summary(cfg, ergebnis)
                _echo_findings(findings)
            eintraege.append(report_payload(cfg, ergebnis))
            abbruch = abbruch or should_fail(cfg, findings)

    code = 2 if abbruch else 0
    if als_json:
        click.echo(json.dumps(run_payload(command="check", config_paths=config_paths,
                                          eintraege=eintraege, exit_code=code, started=start),
                              ensure_ascii=False, indent=2))
    if code:
        raise SystemExit(code)


@cli.command()
@CONFIG_OPTION
@ONLY_OPTION
@click.option("-o", "--out", type=click.Path(file_okay=False, path_type=Path),
              help="Lokales Zielverzeichnis (Standard: ./out).")
@click.option("--nextcloud", is_flag=True, help="Nach Nextcloud hochladen statt lokal abzulegen.")
@click.option("--limit", type=int, help="Nur die ersten N Belege je Report verarbeiten (Probelauf).")
@click.option("--no-pdf", is_flag=True, help="Kein Sammel-PDF bauen.")
@click.option("--no-excel", is_flag=True, help="Keinen Excel-Report bauen.")
@click.option("--yes", is_flag=True, help="Upload ohne Rueckfrage bestaetigen.")
@click.option("--continue-on-error", is_flag=True,
              help="Bei einem Fehler mit dem naechsten Report weitermachen.")
@JSON_OPTION
def export(config_paths: tuple[Path, ...], only: tuple[str, ...], out: Path | None, nextcloud: bool,
           limit: int | None, no_pdf: bool, no_excel: bool, yes: bool,
           continue_on_error: bool, als_json: bool) -> None:
    """Baut je Report ein Sammel-PDF und einen Excel-Report und legt beides ab."""
    if no_pdf and no_excel:
        raise click.UsageError("--no-pdf und --no-excel zusammen ergeben keinen Export.")
    if als_json and nextcloud and not yes:
        raise click.UsageError("--json mit --nextcloud braucht --yes: eine Rueckfrage "
                               "laesst sich nicht automatisiert beantworten.")

    start = dt.datetime.now()
    eintraege: list[dict] = []
    umleitung = contextlib.redirect_stdout(sys.stderr) if als_json else contextlib.nullcontext()
    stack = umleitung.__enter__()
    try:
        code = _export_lauf(config_paths, only, out, nextcloud, limit, no_pdf, no_excel,
                            yes, continue_on_error, eintraege)
    finally:
        umleitung.__exit__(None, None, None)

    if als_json:
        ziel = f"nextcloud:{Settings.load().nextcloud_base_path}" if nextcloud else str(out or Path("out"))
        click.echo(json.dumps(run_payload(command="export", config_paths=config_paths,
                                          eintraege=eintraege, exit_code=code, started=start,
                                          sink=ziel),
                              ensure_ascii=False, indent=2))
    if code:
        raise SystemExit(code)


def _export_lauf(config_paths, only, out, nextcloud, limit, no_pdf, no_excel,
                 yes, continue_on_error, eintraege: list[dict]) -> int:
    """Der eigentliche Lauf; liefert den Exit-Code und fuellt eintraege."""
    reports = _load(config_paths, only)
    client = _client()

    if nextcloud:
        s = Settings.load()
        sink = NextcloudSink(s.nextcloud_url, s.nextcloud_user, s.nextcloud_password, s.nextcloud_base_path)
        click.echo(f"Ziel: {sink.describe()}")
        frage = (f"{len(reports)} Report(s) nach {sink.describe()} hochladen?"
                 if len(reports) > 1 else f"Dateien nach {sink.describe()} hochladen?")
        if not yes and not click.confirm(frage, default=True):
            raise click.Abort()
        sink.check()
    else:
        sink = LocalSink(out or Path("out"))
        click.echo(f"Ziel: {sink.describe()}")

    def progress(label: str, done: int, total: int) -> None:
        if total and done == 0:
            click.echo(f"  {label} ...")

    uebersicht: list[tuple[ReportConfig, RunResult | None, str]] = []
    abbruch = False

    for cfg in reports:
        if len(reports) > 1:
            click.secho(f"\n=== {cfg.name} ({cfg.slug}) ===", bold=True)
        try:
            result = run_export(cfg, client, sink, with_pdf=not no_pdf,
                                with_excel=not no_excel, limit=limit, progress=progress)
        except Exception as exc:
            if not continue_on_error:
                raise
            click.secho(f"  Fehlgeschlagen: {exc}", fg="red", err=True)
            uebersicht.append((cfg, None, "Fehler"))
            eintraege.append(report_payload(cfg, None, fehler=str(exc)))
            abbruch = True
            continue

        if result.missing_tags:
            click.secho(f"  Tag(s) nicht vorhanden: {', '.join(sorted(set(result.missing_tags)))}",
                        fg="yellow")

        if not result.documents:
            if cfg.expect_empty:
                hinweis = "Kontrolle bestanden"
                click.secho("  Kontrolle bestanden: Auswahl ist leer.", fg="green")
                uebersicht.append((cfg, result, hinweis))
                eintraege.append(report_payload(cfg, result))
                continue
            hinweis = "keine Belege"
            click.secho(f"  Die Auswahl liefert keine Belege -- {'uebersprungen' if cfg.skip_empty else 'nichts gebaut'}.",
                        fg="yellow")
            uebersicht.append((cfg, result, hinweis))
            eintraege.append(report_payload(cfg, result))
            continue

        _summary(cfg, result)
        if result.pdf is not None:
            click.echo(f"  Sammel-PDF: {len(result.pdf) / 1_048_576:.1f} MB")
        if result.excel is not None:
            click.echo(f"  Excel: {len(result.excel) / 1024:.0f} KB")
        _echo_findings(result.findings, limit=10)
        for path in result.uploaded:
            click.echo(f"  abgelegt: {path}")

        uebersicht.append((cfg, result, "ok"))
        eintraege.append(report_payload(cfg, result))
        abbruch = abbruch or failed(cfg, result)

    if len(reports) > 1:
        click.secho("\n=== Uebersicht ===", bold=True)
        breite = max(len(c.slug) for c, _, _ in uebersicht)
        for cfg, result, status in uebersicht:
            if result is None:
                click.secho(f"  {cfg.slug:<{breite}}  Fehler", fg="red")
                continue
            n = len(result.documents)
            teile = [f"{n:>4} Beleg(e)"]
            if result.missing_tags:
                teile.append(f"Tag fehlt: {', '.join(sorted(set(result.missing_tags)))}")
            if result.findings:
                teile.append(f"{result.error_count} Fehler / {result.warning_count} Warnungen")
            if result.uploaded:
                teile.append(f"{len(result.uploaded)} Datei(en)")
            if status == "Kontrolle bestanden":
                click.secho(f"  {cfg.slug:<{breite}}  Kontrolle bestanden", fg="green")
                continue
            if cfg.expect_empty:
                click.secho(f"  {cfg.slug:<{breite}}  KONTROLLE FEHLGESCHLAGEN: {n} Dokument(e)", fg="red")
                continue
            farbe = "yellow" if status == "keine Belege" else ("red" if result.error_count else None)
            click.secho(f"  {cfg.slug:<{breite}}  " + ", ".join(teile), fg=farbe)

    if abbruch:
        click.secho("\nAbbruch laut checks.fail_on -- erzeugte Dateien wurden dennoch abgelegt.",
                    fg="red")
    return 2 if abbruch else 0


def main() -> None:
    try:
        cli()
    except (PaperlessError, ConfigError, SinkError) as exc:
        click.secho(f"Fehler: {exc}", fg="red", err=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
