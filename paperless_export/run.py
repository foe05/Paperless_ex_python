"""Ablauf eines Exportlaufs: auswaehlen, laden, pruefen, bauen, ablegen."""

from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from .build.excel import build_excel
from .build.pdf import Entry, build_collection_pdf
from .build.totals import compute_totals
from .checks.rules import Finding, run_checks, should_fail
from .config import ReportConfig
from .paperless.client import PaperlessClient, PaperlessError
from .paperless.model import Document, build_documents
from .sinks.base import Sink

log = logging.getLogger(__name__)

Progress = Callable[[str, int, int], None]


@dataclass
class RunResult:
    documents: list[Document] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    pdf: bytes | None = None
    excel: bytes | None = None
    uploaded: list[str] = field(default_factory=list)
    failed_downloads: list[tuple[int, str]] = field(default_factory=list)
    missing_tags: list[str] = field(default_factory=list)

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.level == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.level == "warning")


# -- Auswahl ----------------------------------------------------------------


def _resolve(
    values: Sequence[Any],
    lookup: dict[str, int],
    what: str,
    *,
    allow_missing: bool = False,
    missing: list[str] | None = None,
) -> list[int]:
    """Wandelt Tag-/Typ-Namen in IDs; IDs bleiben unveraendert.

    Mit allow_missing werden unbekannte Namen gesammelt statt zu scheitern -- der
    Aufrufer entscheidet dann, was ihr Fehlen fuer die Auswahl bedeutet.
    """
    out = []
    for v in values:
        if isinstance(v, int):
            out.append(v)
            continue
        key = str(v).strip().lower()
        if key not in lookup:
            if allow_missing:
                if missing is not None:
                    missing.append(str(v))
                continue
            raise PaperlessError(
                f"{what} '{v}' gibt es in dieser Instanz nicht. "
                f"'paperless-export discover' zeigt die verfuegbaren Namen."
            )
        out.append(lookup[key])
    return out


# Signalisiert, dass die Auswahl nicht erfuellbar ist -- ein geforderter Tag
# existiert nicht, also kann kein Dokument passen.
UNERFUELLBAR = object()


def build_filters(
    cfg: ReportConfig,
    client: PaperlessClient,
    missing: list[str] | None = None,
) -> dict[str, Any] | Any:
    """Uebersetzt die Config-Auswahl in Paperless-Filterparameter."""
    sel = cfg.select
    tags = {t["name"].strip().lower(): t["id"] for t in client.tags()}
    params: dict[str, Any] = {}
    tol = sel.allow_missing_tags
    fehlt: list[str] = [] if missing is None else missing

    def tagliste(werte, feld):
        return _resolve(werte, tags, "Tag", allow_missing=tol, missing=fehlt)

    if sel.tags_all:
        ids = tagliste(sel.tags_all, "tags_all")
        # Ein geforderter, aber nicht existierender Tag macht die Auswahl leer
        if tol and len(ids) < len([v for v in sel.tags_all]):
            return UNERFUELLBAR
        params["tags__id__all"] = ids
    if sel.tags_any:
        ids = tagliste(sel.tags_any, "tags_any")
        if not ids:
            return UNERFUELLBAR  # keine der Alternativen existiert
        params["tags__id__in"] = ids
    if sel.tags_none:
        # Ein nicht existierender Tag schliesst nichts aus -- einfach weglassen
        ids = tagliste(sel.tags_none, "tags_none")
        if ids:
            params["tags__id__none"] = ids

    if sel.document_type is not None:
        types = {t["name"].strip().lower(): t["id"] for t in client.document_types()}
        params["document_type__id"] = _resolve([sel.document_type], types, "Dokumenttyp")[0]
    if sel.correspondent is not None:
        corrs = {c["name"].strip().lower(): c["id"] for c in client.correspondents()}
        params["correspondent__id"] = _resolve([sel.correspondent], corrs, "Korrespondent")[0]

    if sel.created_after:
        params["created__date__gte"] = sel.created_after
    if sel.created_before:
        params["created__date__lte"] = sel.created_before
    if sel.ordering:
        params["ordering"] = sel.ordering

    if sel.custom_field:
        # Mehrere Bedingungen verknuepft Paperless ueber ["AND", [...]]
        abfragen = [f.as_query() for f in sel.custom_field]
        params["custom_field_query"] = json.dumps(
            abfragen[0] if len(abfragen) == 1 else ["AND", abfragen],
            ensure_ascii=False,
        )

    params.update(sel.extra)
    return params


def fetch_documents(
    cfg: ReportConfig,
    client: PaperlessClient,
    missing: list[str] | None = None,
) -> list[Document]:
    """Holt die ausgewaehlten Dokumente samt aufgeloester Stammdaten."""
    params = build_filters(cfg, client, missing)
    if params is UNERFUELLBAR:
        log.info("%s: Auswahl nicht erfuellbar -- fehlende Tags: %s",
                 cfg.slug, ", ".join(sorted(set(missing or []))) or "(nicht erfasst)")
        return []
    log.debug("Paperless-Filter: %s", params)

    raws = list(client.documents(**params))
    log.info("%d Dokument(e) ausgewaehlt", len(raws))

    field_defs = client.custom_fields()
    known = {d.name for d in field_defs}
    missing = [n for n in cfg.custom_field_names if n not in known]
    if missing:
        raise PaperlessError(
            "Die Config verweist auf Custom Fields, die es nicht gibt: "
            + ", ".join(missing)
            + ". 'paperless-export discover' zeigt die vorhandenen Namen."
        )

    return build_documents(
        raws,
        field_defs=field_defs,
        correspondents={c["id"]: c["name"] for c in client.correspondents()},
        document_types={t["id"]: t["name"] for t in client.document_types()},
        tag_names={t["id"]: t["name"] for t in client.tags()},
        base_url=client.base_url,
    )


# -- Ablauf -----------------------------------------------------------------


def run_export(
    cfg: ReportConfig,
    client: PaperlessClient,
    sink: Sink | None = None,
    *,
    with_pdf: bool = True,
    with_excel: bool = True,
    limit: int | None = None,
    progress: Progress | None = None,
) -> RunResult:
    """Fuehrt den Export aus. Ohne sink werden die Dateien nur gebaut, nicht abgelegt."""
    result = RunResult()

    def step(label: str, done: int, total: int) -> None:
        if progress:
            progress(label, done, total)

    docs = fetch_documents(cfg, client, result.missing_tags)
    if limit is not None:
        docs = docs[:limit]
        for i, d in enumerate(docs, start=1):
            d.index = i
    result.documents = docs

    if not docs:
        log.warning("Die Auswahl liefert keine Dokumente -- es wird nichts gebaut.")
        return result

    result.findings = run_checks(cfg, docs)
    result.totals = compute_totals(cfg, docs)

    if with_pdf and cfg.pdf.enabled:
        entries = [Entry(doc=d) for d in docs]
        for i, e in enumerate(entries, start=1):
            step("Belege laden", i - 1, len(entries))
            try:
                e.pdf_bytes = client.download(e.doc.id, original=cfg.pdf.original)
            except Exception as exc:
                e.error = f"Download fehlgeschlagen: {exc}"
                result.failed_downloads.append((e.doc.id, str(exc)))
                log.warning("Beleg ID %s konnte nicht geladen werden: %s", e.doc.id, exc)
        step("Belege laden", len(entries), len(entries))

        step("PDF bauen", 0, 1)
        result.pdf = build_collection_pdf(cfg, entries, result.totals)
        step("PDF bauen", 1, 1)
        # Trennblattfehler kommen erst beim Bauen ans Licht -- Checks danach ergaenzen
        for e in entries:
            if e.error and not any(f.doc_id == e.doc.id and "eingebettet" in f.message for f in result.findings):
                result.findings.append(
                    Finding(e.doc.index, e.doc.id, "error", e.doc.title,
                            f"Beleg nicht eingebettet: {e.error}")
                )

    if with_excel:
        step("Excel bauen", 0, 1)
        result.excel = build_excel(cfg, docs, result.findings)
        step("Excel bauen", 1, 1)

    if sink is not None:
        stamp = dt.date.today().isoformat()
        targets = []
        if result.pdf is not None:
            targets.append((f"{cfg.slug}/{cfg.basename('Belege')}-{stamp}.pdf", result.pdf))
        if result.excel is not None:
            targets.append((f"{cfg.slug}/{cfg.basename('Report')}-{stamp}.xlsx", result.excel))
        for i, (path, data) in enumerate(targets, start=1):
            step("Hochladen", i - 1, len(targets))
            sink.put(path, data)
            result.uploaded.append(path)
        step("Hochladen", len(targets), len(targets))

    return result


def failed(cfg: ReportConfig, result: RunResult) -> bool:
    return should_fail(cfg, result.findings)
