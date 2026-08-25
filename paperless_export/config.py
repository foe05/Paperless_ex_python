"""Report-Konfiguration: welche Belege, welche Spalten, welche Pruefungen."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path
from typing import Any, Sequence

import yaml


class ConfigError(RuntimeError):
    pass


# -- Spalten ----------------------------------------------------------------

# Quellen, die nicht aus einem Custom Field kommen, sondern aus dem Dokument
# selbst bzw. aus dem Build-Lauf.
BUILTIN_SOURCES = {
    "index",          # laufende Nummer im Report
    "id",             # Paperless-Dokument-ID
    "title",
    "created",        # Erstell-/Belegdatum aus Paperless
    "added",
    "correspondent",
    "document_type",
    "tags",
    "page",           # Startseite im Sammel-PDF
    "pages",          # Seitenanzahl des Belegs
    "link",           # Deep-Link in die Paperless-Oberflaeche
    "filename",
}

COLUMN_TYPES = {"text", "date", "money", "number", "percent", "bool", "link", "int"}


@dataclass(frozen=True)
class Column:
    header: str
    source: str
    type: str = "text"
    width: float = 16.0
    total: bool = False  # Summenzeile am Ende

    @property
    def custom_field(self) -> str | None:
        """Name des Custom Fields, falls die Spalte aus einem solchen kommt."""
        if self.source.startswith("field:"):
            return self.source[len("field:") :].strip()
        return None

    @classmethod
    def parse(cls, raw: Any, where: str) -> "Column":
        if not isinstance(raw, dict):
            raise ConfigError(f"{where}: Spalte muss ein Mapping sein, ist {type(raw).__name__}")
        try:
            header = str(raw["header"])
            source = str(raw["source"])
        except KeyError as exc:
            raise ConfigError(f"{where}: Spalte ohne Schluessel {exc}") from exc

        col = cls(
            header=header,
            source=source,
            type=str(raw.get("type", "text")),
            width=float(raw.get("width", 16)),
            total=bool(raw.get("total", False)),
        )
        if col.type not in COLUMN_TYPES:
            raise ConfigError(
                f"{where}: unbekannter Spaltentyp '{col.type}' "
                f"(erlaubt: {', '.join(sorted(COLUMN_TYPES))})"
            )
        if col.custom_field is None and col.source not in BUILTIN_SOURCES:
            raise ConfigError(
                f"{where}: unbekannte Quelle '{col.source}'. Erlaubt sind "
                f"{', '.join(sorted(BUILTIN_SOURCES))} oder 'field:<Name des Custom Fields>'"
            )
        return col


# -- Auswahl ----------------------------------------------------------------

# Von Paperless unterstuetzte Vergleiche in custom_field_query.
CUSTOM_FIELD_OPS = {
    "exact", "icontains", "contains", "in", "exists", "isnull",
    "gt", "gte", "lt", "lte", "range",
}


@dataclass(frozen=True)
class CustomFieldFilter:
    """Auswahl ueber den Wert eines Custom Fields (Paperless custom_field_query)."""

    field: str
    op: str = "exact"
    value: Any = None

    def as_query(self) -> list:
        return [self.field, self.op, self.value]

    @classmethod
    def parse_all(cls, raw: Any) -> list["CustomFieldFilter"]:
        if raw is None:
            return []

        # Kurzform: {"Waehrung": "USD"} bzw. {"Waehrung": ["USD", "CHF"]}
        if isinstance(raw, dict):
            out = []
            for name, value in raw.items():
                op = "in" if isinstance(value, list) else "exact"
                out.append(cls(field=str(name), op=op, value=value))
            return out

        if not isinstance(raw, list):
            raise ConfigError("select.custom_field muss ein Mapping oder eine Liste sein")

        out = []
        for i, entry in enumerate(raw):
            if not isinstance(entry, dict):
                raise ConfigError(f"select.custom_field[{i}] muss ein Mapping sein")
            unknown = set(entry) - {"field", "op", "value"}
            if unknown:
                raise ConfigError(f"select.custom_field[{i}]: unbekannte Schluessel {sorted(unknown)}")
            if "field" not in entry:
                raise ConfigError(f"select.custom_field[{i}]: 'field' fehlt")
            op = str(entry.get("op", "exact"))
            if op not in CUSTOM_FIELD_OPS:
                raise ConfigError(
                    f"select.custom_field[{i}]: unbekannter Vergleich '{op}' "
                    f"(erlaubt: {', '.join(sorted(CUSTOM_FIELD_OPS))})"
                )
            out.append(cls(field=str(entry["field"]), op=op, value=entry.get("value")))
        return out


@dataclass(frozen=True)
class Selection:
    """Welche Dokumente in den Report gehen.

    Tags duerfen als ID (int) oder als Name (str) angegeben werden; Namen loest
    der Resolver spaeter gegen die Instanz auf.
    """

    tags_all: list[int | str] = field(default_factory=list)
    tags_any: list[int | str] = field(default_factory=list)
    tags_none: list[int | str] = field(default_factory=list)
    document_type: int | str | None = None
    correspondent: int | str | None = None
    created_after: str | None = None
    created_before: str | None = None
    ordering: str = "created"
    # Nicht existierende Tags nicht als Fehler werten -- noetig fuer Periodenserien,
    # deren kuenftige Monate es naturgemaess noch nicht gibt.
    allow_missing_tags: bool = False
    custom_field: list[CustomFieldFilter] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def parse(cls, raw: Any) -> "Selection":
        if raw is None:
            raise ConfigError("'select' fehlt -- ohne Auswahl gibt es nichts zu exportieren")
        if not isinstance(raw, dict):
            raise ConfigError(f"'select' muss ein Mapping sein, ist {type(raw).__name__}")

        def as_list(key: str) -> list[int | str]:
            value = raw.get(key) or []
            if isinstance(value, (int, str)):
                value = [value]
            if not isinstance(value, list):
                raise ConfigError(f"select.{key} muss eine Liste sein, ist {type(value).__name__}")
            return list(value)

        known = {
            "tags_all", "tags_any", "tags_none", "document_type", "correspondent",
            "created_after", "created_before", "ordering", "allow_missing_tags",
            "custom_field", "extra",
        }
        unknown = set(raw) - known
        if unknown:
            raise ConfigError(f"select: unbekannte Schluessel {sorted(unknown)}")

        sel = cls(
            tags_all=as_list("tags_all"),
            tags_any=as_list("tags_any"),
            tags_none=as_list("tags_none"),
            document_type=raw.get("document_type"),
            correspondent=raw.get("correspondent"),
            created_after=_as_date_str(raw.get("created_after"), "select.created_after"),
            created_before=_as_date_str(raw.get("created_before"), "select.created_before"),
            ordering=str(raw.get("ordering", "created")),
            allow_missing_tags=bool(raw.get("allow_missing_tags", False)),
            custom_field=CustomFieldFilter.parse_all(raw.get("custom_field")),
            extra=dict(raw.get("extra") or {}),
        )
        if not any([sel.tags_all, sel.tags_any, sel.document_type, sel.correspondent,
                    sel.created_after, sel.created_before, sel.custom_field, sel.extra]):
            raise ConfigError(
                "select enthaelt kein einschraenkendes Kriterium -- das wuerde die "
                "gesamte Instanz exportieren. Bitte Tags oder Zeitraum angeben."
            )
        return sel


def _as_date_str(value: Any, where: str) -> str | None:
    """Akzeptiert YYYY-MM-DD als String oder als von YAML geparstes date."""
    if value is None:
        return None
    text = value.isoformat() if hasattr(value, "isoformat") else str(value)
    parts = text.split("-")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ConfigError(f"{where}: '{text}' ist kein Datum im Format YYYY-MM-DD")
    return text


# -- Pruefungen -------------------------------------------------------------


DEFAULT_SUM_FIELDS = {"netto": "Netto", "tax": "USt-Betrag", "gross": "Brutto"}


@dataclass(frozen=True)
class DateMatch:
    """Vergleicht ein Datumsfeld mit dem Ausstellungsdatum des Dokuments.

    Kleine Abweichungen sind Alltag; ein abweichendes *Jahr* ist fast immer ein
    Tippfehler und faellt deshalb schaerfer aus.
    """

    field: str
    tolerance_days: int = 0

    @classmethod
    def parse(cls, raw: Any) -> "DateMatch | None":
        if raw in (None, False):
            return None
        if isinstance(raw, str):
            return cls(field=raw)
        if not isinstance(raw, dict):
            raise ConfigError("checks.date_matches muss ein Feldname oder ein Mapping sein")
        unknown = set(raw) - {"field", "tolerance_days"}
        if unknown:
            raise ConfigError(f"checks.date_matches: unbekannte Schluessel {sorted(unknown)}")
        if "field" not in raw:
            raise ConfigError("checks.date_matches: 'field' fehlt")
        return cls(field=str(raw["field"]), tolerance_days=int(raw.get("tolerance_days", 0)))


@dataclass(frozen=True)
class SumCheck:
    """Brutto == Netto + USt, mit den Feldnamen dieser Instanz."""

    netto: str
    tax: str
    gross: str

    @classmethod
    def parse(cls, raw: Any) -> "SumCheck | None":
        if raw in (None, False):
            return None
        if raw is True:
            return cls(**DEFAULT_SUM_FIELDS)
        if not isinstance(raw, dict):
            raise ConfigError("checks.sum_check muss bool oder ein Mapping netto/tax/gross sein")
        unknown = set(raw) - set(DEFAULT_SUM_FIELDS)
        if unknown:
            raise ConfigError(f"checks.sum_check: unbekannte Schluessel {sorted(unknown)}")
        merged = {**DEFAULT_SUM_FIELDS, **{k: str(v) for k, v in raw.items()}}
        return cls(**merged)


@dataclass(frozen=True)
class ChecksConfig:
    required_fields: list[str] = field(default_factory=list)
    currency_must_be: str | None = None
    sum_check: SumCheck | None = None
    tolerance: float = 0.02
    date_within_period: bool = True
    date_matches: DateMatch | None = None
    duplicate_by: list[str] = field(default_factory=list)
    fail_on: str = "none"          # none | warning | error

    @classmethod
    def parse(cls, raw: Any) -> "ChecksConfig":
        raw = raw or {}
        if not isinstance(raw, dict):
            raise ConfigError(f"'checks' muss ein Mapping sein, ist {type(raw).__name__}")
        known = {
            "required_fields", "currency_must_be", "sum_check", "tolerance",
            "date_within_period", "date_matches", "duplicate_by", "fail_on",
        }
        unknown = set(raw) - known
        if unknown:
            raise ConfigError(f"checks: unbekannte Schluessel {sorted(unknown)}")

        fail_on = str(raw.get("fail_on", "none"))
        if fail_on not in {"none", "warning", "error"}:
            raise ConfigError("checks.fail_on muss 'none', 'warning' oder 'error' sein")
        return cls(
            required_fields=[str(x) for x in (raw.get("required_fields") or [])],
            currency_must_be=(str(raw["currency_must_be"]) if raw.get("currency_must_be") else None),
            sum_check=SumCheck.parse(raw.get("sum_check")),
            tolerance=float(raw.get("tolerance", 0.02)),
            date_within_period=bool(raw.get("date_within_period", True)),
            date_matches=DateMatch.parse(raw.get("date_matches")),
            duplicate_by=[str(x) for x in (raw.get("duplicate_by") or [])],
            fail_on=fail_on,
        )


# -- PDF --------------------------------------------------------------------


@dataclass(frozen=True)
class PdfConfig:
    enabled: bool = True
    cover: bool = True
    toc: bool = True
    separators: bool = True
    bookmarks: bool = True
    stamp_page_numbers: bool = True
    original: bool = False  # Originaldatei statt Archiv-PDF laden

    @classmethod
    def parse(cls, raw: Any) -> "PdfConfig":
        raw = raw if raw is not None else {}
        if isinstance(raw, bool):
            return cls(enabled=raw)
        if not isinstance(raw, dict):
            raise ConfigError(f"'pdf' muss ein Mapping oder bool sein, ist {type(raw).__name__}")
        return cls(
            enabled=bool(raw.get("enabled", True)),
            cover=bool(raw.get("cover", True)),
            toc=bool(raw.get("toc", True)),
            separators=bool(raw.get("separators", True)),
            bookmarks=bool(raw.get("bookmarks", True)),
            stamp_page_numbers=bool(raw.get("stamp_page_numbers", True)),
            original=bool(raw.get("original", False)),
        )


# -- Gesamt -----------------------------------------------------------------


@dataclass(frozen=True)
class ReportConfig:
    name: str
    slug: str
    currency: str
    select: Selection
    columns: list[Column]
    checks: ChecksConfig
    pdf: PdfConfig
    group_by: str | None
    skip_empty: bool = True
    expect_empty: bool = False
    source_path: Path | None = None

    @classmethod
    def load(cls, path: str | Path) -> "ReportConfig":
        """Laedt eine Datei mit genau einem Report."""
        reports = load_reports(path)
        if len(reports) != 1:
            raise ConfigError(
                f"{path} enthaelt {len(reports)} Reports -- hier wird genau einer erwartet."
            )
        return reports[0]

    @classmethod
    def parse(cls, raw: Any, source_path: Path | None = None) -> "ReportConfig":
        if not isinstance(raw, dict):
            raise ConfigError("Config muss ein Mapping auf oberster Ebene sein")

        try:
            name = str(raw["name"])
        except KeyError:
            raise ConfigError("Pflichtfeld 'name' fehlt") from None

        slug = str(raw.get("slug") or _slugify(name))
        columns_raw = raw.get("columns")
        if not columns_raw:
            raise ConfigError("'columns' fehlt oder ist leer -- der Excel-Report braucht Spalten")
        columns = [Column.parse(c, f"columns[{i}]") for i, c in enumerate(columns_raw)]

        group_by = raw.get("group_by")
        if group_by is not None:
            group_by = str(group_by)
            if not group_by.startswith("field:") and group_by not in BUILTIN_SOURCES:
                raise ConfigError(f"group_by: unbekannte Quelle '{group_by}'")

        return cls(
            name=name,
            slug=slug,
            currency=str(raw.get("currency", "EUR")),
            select=Selection.parse(raw.get("select")),
            columns=columns,
            checks=ChecksConfig.parse(raw.get("checks")),
            pdf=PdfConfig.parse(raw.get("pdf")),
            group_by=group_by,
            skip_empty=bool(raw.get("skip_empty", True)),
            expect_empty=bool(raw.get("expect_empty", False)),
            source_path=source_path,
        )

    # -- abgeleitet ---------------------------------------------------------

    @property
    def custom_field_names(self) -> list[str]:
        """Alle Custom Fields, die Spalten oder Pruefungen brauchen."""
        names = {c.custom_field for c in self.columns if c.custom_field}
        names.update(self.checks.required_fields)
        names.update(self.checks.duplicate_by)
        if self.checks.date_matches:
            names.add(self.checks.date_matches.field)
        names.update(f.field for f in self.select.custom_field)
        if self.checks.sum_check:
            sc = self.checks.sum_check
            names.update([sc.netto, sc.tax, sc.gross])
        if self.group_by and self.group_by.startswith("field:"):
            names.add(self.group_by[len("field:") :].strip())
        return sorted(names)

    def basename(self, kind: str) -> str:
        return f"{self.slug}-{kind}"


# Slugs werden zu Datei- und Nextcloud-Pfaden -- deshalb reines ASCII.
_TRANSLIT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "é": "e", "è": "e", "á": "a", "à": "a"})


def _slugify(text: str) -> str:
    out = []
    for ch in text.lower().translate(_TRANSLIT):
        if ch.isalnum() and ch.isascii():
            out.append(ch)
        elif ch in " -_/":
            out.append("-")
    slug = "".join(out)
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug.strip("-") or "report"


# -- Mehrere Reports in einer Datei ----------------------------------------

# Platzhalter wie {monat} in einem for_each-Report.
_VAR_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")

LIST_SELECT_KEYS = ("tags_all", "tags_any", "tags_none")


def _as_list(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, (str, int)):
        return [value]
    return list(value)


def _merge_select(base: dict, override: dict) -> dict:
    """Tag-Listen ergaenzen sich, alles andere ueberschreibt.

    So wirkt ein 'tags_all: [EUeR25]' in den defaults als Grundfilter, den jeder
    Teilreport um seinen eigenen Tag erweitert.
    """
    out = {**base, **override}
    for key in LIST_SELECT_KEYS:
        merged = _as_list(base.get(key))
        for item in _as_list(override.get(key)):
            if item not in merged:
                merged.append(item)
        if merged:
            out[key] = merged
    return out


def _merge_report(defaults: dict, entry: dict) -> dict:
    """Legt einen Report-Eintrag ueber die gemeinsamen defaults."""
    out = {**defaults}
    for key, value in entry.items():
        if key == "select" and isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge_select(out[key], value)
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = {**out[key], **value}
        else:
            out[key] = value
    return out


def _substitute(value: Any, variables: dict[str, Any], where: str) -> Any:
    """Ersetzt {name}-Platzhalter rekursiv in Strings."""
    if isinstance(value, str):
        def repl(m: "re.Match") -> str:
            key = m.group(1)
            if key not in variables:
                raise ConfigError(
                    f"{where}: Platzhalter '{{{key}}}' ist in for_each nicht definiert "
                    f"(vorhanden: {', '.join(sorted(variables)) or 'keine'})"
                )
            return str(variables[key])
        return _VAR_RE.sub(repl, value)
    if isinstance(value, dict):
        return {k: _substitute(v, variables, where) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute(v, variables, where) for v in value]
    return value


def _for_each_rows(spec: Any, where: str) -> list[dict[str, Any]]:
    """Die Wertekombinationen eines for_each.

    Mapping   -> kartesisches Produkt ueber alle Variablen
    Liste     -> jede Zeile genau so, wie sie dasteht (fuer gepaarte Werte)
    """
    if isinstance(spec, list):
        rows = []
        for i, row in enumerate(spec):
            if not isinstance(row, dict):
                raise ConfigError(f"{where}: for_each-Eintrag {i} muss ein Mapping sein")
            rows.append(dict(row))
        return rows

    if not isinstance(spec, dict):
        raise ConfigError(f"{where}: for_each muss ein Mapping oder eine Liste sein")
    if not spec:
        raise ConfigError(f"{where}: for_each ist leer")

    names = list(spec)
    value_lists = []
    for name in names:
        values = _as_list(spec[name])
        if not values:
            raise ConfigError(f"{where}: for_each.{name} ist leer")
        value_lists.append(values)

    return [dict(zip(names, combo)) for combo in product(*value_lists)]


def load_reports(path: str | Path) -> list[ReportConfig]:
    """Laedt eine Config-Datei -- mit einem Report oder mit vielen.

    Eine Datei mit 'reports:' liefert mehrere; alles darunter erbt von 'defaults:'.
    Ein 'for_each:' an einem Eintrag vervielfacht ihn ueber seine Wertekombinationen.
    """
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"Config nicht gefunden: {p}")
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{p}: YAML fehlerhaft -- {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError(f"{p}: Config muss ein Mapping auf oberster Ebene sein")

    if "reports" not in raw:
        return [ReportConfig.parse(raw, source_path=p)]

    defaults = raw.get("defaults") or {}
    if not isinstance(defaults, dict):
        raise ConfigError(f"{p}: 'defaults' muss ein Mapping sein")
    entries = raw.get("reports")
    if not isinstance(entries, list) or not entries:
        raise ConfigError(f"{p}: 'reports' muss eine nicht-leere Liste sein")

    # Schluessel mit fuehrendem '_' sind reine Bausteine: Sie tragen YAML-Anker,
    # die weiter unten per *alias eingesetzt werden, und werden sonst ignoriert.
    unerwartet = {k for k in raw if not str(k).startswith("_")} - {"defaults", "reports"}
    if unerwartet:
        raise ConfigError(
            f"{p}: neben 'defaults' und 'reports' sind keine weiteren Schluessel erlaubt "
            f"-- gefunden: {sorted(unerwartet)}. Gemeinsame Angaben gehoeren unter 'defaults'; "
            f"Bausteine fuer YAML-Anker brauchen einen Namen mit fuehrendem '_'."
        )

    reports: list[ReportConfig] = []
    for i, entry in enumerate(entries):
        where = f"{p}: reports[{i}]"
        if not isinstance(entry, dict):
            raise ConfigError(f"{where}: muss ein Mapping sein")

        spec = entry.get("for_each")
        rohlinge = [entry]
        if spec is not None:
            entry = {k: v for k, v in entry.items() if k != "for_each"}
            rohlinge = [_substitute(entry, row, where) for row in _for_each_rows(spec, where)]

        for rohling in rohlinge:
            reports.append(ReportConfig.parse(_merge_report(defaults, rohling), source_path=p))

    doppelt = sorted({r.slug for r in reports if [x.slug for x in reports].count(r.slug) > 1})
    if doppelt:
        raise ConfigError(
            f"{p}: mehrere Reports teilen sich denselben slug ({', '.join(doppelt)}) -- "
            f"sie wuerden einander ueberschreiben. Bitte 'slug' eindeutig setzen."
        )
    return reports


def load_report_files(paths: "Sequence[str | Path]") -> list[ReportConfig]:
    """Laedt mehrere Config-Dateien und/oder ganze Verzeichnisse.

    Verzeichnisse werden nach *.yaml und *.yml durchsucht (alphabetisch, nicht
    rekursiv). Slugs muessen ueber alle Dateien hinweg eindeutig sein, sonst
    ueberschreiben sich die Ausgaben.
    """
    dateien: list[Path] = []
    for roh in paths:
        p = Path(roh)
        if p.is_dir():
            gefunden = sorted([f for f in p.iterdir()
                               if f.is_file() and f.suffix in (".yaml", ".yml")])
            if not gefunden:
                raise ConfigError(f"{p}: enthaelt keine .yaml-Dateien")
            dateien.extend(gefunden)
        else:
            dateien.append(p)

    reports: list[ReportConfig] = []
    herkunft: dict[str, Path] = {}
    for datei in dateien:
        for r in load_reports(datei):
            if r.slug in herkunft:
                raise ConfigError(
                    f"Slug '{r.slug}' kommt in {herkunft[r.slug]} und in {datei} vor -- "
                    f"die Ausgaben wuerden einander ueberschreiben."
                )
            herkunft[r.slug] = datei
            reports.append(r)
    return reports
