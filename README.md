# Paperless_ex_python

Bündelt Belege aus [Paperless-ngx](https://docs.paperless-ngx.com/) zu einer
prüffähigen Sammlung: ein **Sammel-PDF** und ein **Excel-Report** je Auswertung,
lokal abgelegt oder nach Nextcloud hochgeladen.

Gedacht für Steuererklärung und Buchhaltung: Du beschreibst in einer YAML-Datei,
welche Belege zusammengehören und welche Felder in den Report sollen – das Werkzeug
zieht sie aus Paperless, prüft sie auf Plausibilität und baut beide Dateien.

---

## Inhalt

1. [Was dabei herauskommt](#was-dabei-herauskommt)
2. [Installation](#installation)
3. [Zugangsdaten](#zugangsdaten)
4. [Schnellstart](#schnellstart)
5. [Die Kommandos](#die-kommandos)
6. [Konfiguration](#konfiguration)
7. [Mehrere Reports in einer Datei](#mehrere-reports-in-einer-datei)
8. [Prüfungen](#prüfungen)
9. [Typische Abläufe](#typische-abläufe)
10. [Fehlerbehebung](#fehlerbehebung)
11. [Entwicklung](#entwicklung)

---

## Was dabei herauskommt

Je Auswertung entstehen zwei Dateien in einem eigenen Ordner:

```
out/
└── belege-2025/
    ├── belege-2025-Belege-2026-08-25.pdf     ← Sammel-PDF
    └── belege-2025-Report-2026-08-25.xlsx    ← Excel-Report
```

**Das Sammel-PDF** ist so aufgebaut, dass ein Dritter sich darin zurechtfindet:

| Bestandteil        | Inhalt                                                                 |
|--------------------|------------------------------------------------------------------------|
| Deckblatt          | Name, Zeitraum, Belegzahl, Seitenzahl, Summen, Erstelldatum             |
| Belegverzeichnis   | jeder Beleg mit Nummer, Datum, Korrespondent und **Seitenzahl im PDF**  |
| Trennblatt je Beleg| laufende Nummer, alle konfigurierten Felder, Link zurück nach Paperless |
| Belegseiten        | das Archiv-PDF aus Paperless (durchsuchbar) oder das Original           |
| Lesezeichen        | ein PDF-Bookmark je Beleg                                               |
| Seitenstempel      | „Seite X von Y" auf jeder Seite                                        |

**Der Excel-Report** hat vier Blätter:

| Blatt        | Inhalt                                                                    |
|--------------|---------------------------------------------------------------------------|
| `Belege`     | eine Zeile je Beleg, Autofilter, Summenzeile als `SUBTOTAL` (rechnet beim Filtern mit) |
| `Auswertung` | Summen je Gruppe, z. B. je Kategorie oder je Konto                         |
| `Pruefungen` | alle Befunde der Plausibilitätsprüfung, farbig nach Schwere                |
| `Info`       | Metadaten des Laufs, inklusive Hinweis auf ausgenommene Fremdwährungsbelege |

Die Spalte *Seite im PDF* verbindet beides: Zu jeder Excel-Zeile findest du den
Beleg im Sammel-PDF auf der genannten Seite.

---

## Installation

Voraussetzung ist Python 3.11 oder neuer.

```bash
git clone git@github.com:foe05/Paperless_ex_python.git
cd Paperless_ex_python

python3 -m venv .venv
./.venv/bin/pip install -r requirements-dev.txt   # inkl. Testabhängigkeiten
```

Für den Produktivbetrieb reicht `requirements.txt`.

Alle Beispiele unten rufen das Werkzeug als Modul auf:

```bash
./.venv/bin/python -m paperless_export.cli <KOMMANDO>
```

Wer den kürzeren Befehl `paperless-export` möchte, installiert das Paket zusätzlich
ins venv:

```bash
./.venv/bin/pip install -e .
./.venv/bin/paperless-export discover
```

---

## Zugangsdaten

Zugangsdaten stehen in einer `.env` im Projektverzeichnis. Vorlage kopieren:

```bash
cp .env.example .env
```

| Variable               | Bedeutung                                                          |
|------------------------|--------------------------------------------------------------------|
| `PAPERLESS_URL`        | Basis-URL der Instanz, z. B. `https://paperless.example.org`        |
| `PAPERLESS_TOKEN`      | API-Token aus Paperless (Einstellungen → Benutzer → Token)          |
| `NEXTCLOUD_URL`        | Basis-URL der Nextcloud                                             |
| `NEXTCLOUD_USER`       | Benutzername                                                        |
| `NEXTCLOUD_PASSWORD`   | **App-Passwort**, nicht das Login-Passwort                          |
| `NEXTCLOUD_BASE_PATH`  | Zielordner in der Nextcloud, z. B. `/Steuer`                        |

Das App-Passwort legst du in Nextcloud unter *Einstellungen → Sicherheit →
App-Passwort erstellen* an. Der Login geht mit dem normalen Passwort nicht, wenn
Zwei-Faktor-Authentifizierung aktiv ist.

Die Nextcloud-Angaben brauchst du nur für `export --nextcloud`. Ohne sie
funktioniert alles andere.

> `.env` ist in `.gitignore` eingetragen und gehört **nicht** ins Repository.

---

## Schnellstart

```bash
# 1. Verbindung testen und sehen, was die Instanz zu bieten hat
./.venv/bin/python -m paperless_export.cli discover

# 2. Eine Vorlage kopieren und an die eigenen Tags anpassen
cp config/report.example.yaml config/meine-auswertung.yaml

# 3. Config prüfen, bevor irgendetwas gebaut wird
./.venv/bin/python -m paperless_export.cli validate -c config/meine-auswertung.yaml

# 4. Probelauf mit wenigen Belegen
./.venv/bin/python -m paperless_export.cli export -c config/meine-auswertung.yaml --limit 5

# 5. Vollständiger Lauf
./.venv/bin/python -m paperless_export.cli export -c config/meine-auswertung.yaml
```

Ergebnis liegt in `./out/<slug>/`.

---

## Die Kommandos

Alle Kommandos verstehen `-v` / `--verbose` für ausführliche Ausgaben.

### `discover` – die Instanz erkunden

```bash
./.venv/bin/python -m paperless_export.cli discover
```

Listet Version, angemeldeten Benutzer, alle **Custom Fields** (mit Typ und den
Optionen von Auswahlfeldern), alle **Tags** und **Dokumenttypen** samt IDs und
Dokumentzahl. Das ist die Vorlage für die Konfiguration: Die Namen, die hier
stehen, trägst du dort ein.

Zugleich der schnellste Verbindungstest.

### `validate` – die Konfiguration prüfen

```bash
validate -c config/meine.yaml            # gegen die Instanz
validate -c config/meine.yaml --offline  # nur YAML-Syntax, ohne Netz
```

| Option      | Wirkung                                                    |
|-------------|------------------------------------------------------------|
| `-c PATH`   | Konfigurationsdatei oder Verzeichnis; mehrfach angebbar (Pflicht) |
| `--only SLUG` | nur bestimmte Reports prüfen, mehrfach angebbar          |
| `--offline` | ohne Verbindung zu Paperless                               |

Prüft Syntax und Spalten, ob alle genannten Custom Fields existieren und ob sich
alle Tagnamen auflösen lassen. Zeigt zum Schluss den fertigen Paperless-Filter –
gut, um zu sehen, was tatsächlich gesucht wird.

### `check` – nur die Plausibilitätsprüfung

```bash
check -c config/meine.yaml
```

Holt die Belege, rechnet die Summen und führt alle Prüfungen aus – **ohne** PDF,
Excel oder Upload. Schnell, weil keine Belegdateien geladen werden. Ideal, um
Datenlücken zu finden, bevor der große Lauf startet.

Endet mit Exit-Code `2`, wenn `checks.fail_on` das vorsieht.

### `export` – bauen und ablegen

Mehrere Dateien oder ganze Verzeichnisse in einem Lauf:

```bash
export -c config/2025/                      # alle *.yaml des Verzeichnisses
export -c config/2025/belege.yaml -c config/2025/ustva.yaml
```

Slugs müssen über alle Dateien hinweg eindeutig sein – sonst überschrieben sich
die Ausgaben, und das Laden bricht ab.

```bash
export -c config/meine.yaml                     # lokal nach ./out
export -c config/meine.yaml --out /pfad/ziel    # lokal woanders hin
export -c config/meine.yaml --nextcloud         # in die Nextcloud
```

| Option                | Wirkung                                                         |
|-----------------------|-----------------------------------------------------------------|
| `-c PATH`             | Konfigurationsdatei **oder Verzeichnis**; mehrfach angebbar (Pflicht) |
| `--only SLUG`         | nur bestimmte Reports, mehrfach angebbar                        |
| `-o`, `--out DIR`     | lokales Zielverzeichnis (Standard `./out`)                      |
| `--nextcloud`         | statt lokal in die Nextcloud hochladen                          |
| `--limit N`           | nur die ersten N Belege je Report – für Probeläufe              |
| `--no-pdf`            | kein Sammel-PDF bauen                                           |
| `--no-excel`          | keinen Excel-Report bauen                                       |
| `--yes`               | Upload-Rückfrage überspringen (für Cronjobs)                    |
| `--continue-on-error` | bei einem Fehler mit dem nächsten Report weitermachen           |
| `--json`              | Ergebnis als JSON auf stdout (siehe unten)                      |

Der Upload fragt vor dem Schreiben nach. Fehlende Ordner in der Nextcloud werden
angelegt, gleichnamige Dateien überschrieben.

**Exit-Codes**

| Code | Bedeutung                                                       |
|------|-----------------------------------------------------------------|
| `0`  | fehlerfrei durchgelaufen                                        |
| `1`  | Abbruch – Konfiguration, Paperless oder Nextcloud                |
| `2`  | gebaut und abgelegt, aber `checks.fail_on` hat angeschlagen     |

### Maschinenlesbare Ausgabe

`check` und `export` verstehen `--json`. Dann steht auf **stdout genau ein
JSON-Dokument**, die menschliche Ausgabe geht nach stderr – so lässt sich das
Ergebnis direkt weiterverarbeiten, etwa in n8n oder einem Cron-Wrapper.

```bash
python -m paperless_export.cli check -c config/2025/ --json > lauf.json
```

```jsonc
{
  "schema_version": 1,
  "command": "export",
  "started_at": "2026-08-25T10:00:00",
  "config": ["config/2025"],
  "sink": "nextcloud:/Steuer",
  "exit_code": 2,
  "ok": false,
  "summary": {
    "reports": 12, "documents": 385, "errors": 0, "warnings": 34,
    "controls": 5, "controls_failed": 1, "files": 22, "reports_failed": 0
  },
  "reports": [
    {
      "slug": "2025-belege-roggentin",
      "status": "ok",              // ok | leer | kontrolle_bestanden
                                   // | kontrolle_fehlgeschlagen | fehler
      "is_control": false,
      "documents": 42,
      "document_ids": [12, 34, ...],
      "totals": {"Netto": 3422.52, "USt-Betrag": 367.53},
      "findings": {"error": 0, "warning": 3},
      "findings_detail": [{"document_id": 2232, "level": "warning", "message": "..."}],
      "missing_tags": [],
      "files": ["2025-belege-roggentin/....pdf"]
    }
  ]
}
```

Zum Verzweigen genügen meist `summary.controls_failed` und `summary.errors`;
`findings_detail` trägt die Einzelbefunde für eine Benachrichtigung.

Mit `--nextcloud` verlangt `--json` zusätzlich `--yes`, weil sich eine Rückfrage
nicht automatisiert beantworten lässt.

---

## Konfiguration

Eine Report-Datei beschreibt **eine** Auswertung. Aufbau:

```yaml
name: "Belegsammlung 2025"         # Titel auf Deckblatt und Infoblatt
slug: belege-2025                  # Ordner- und Dateiname; optional, sonst aus name
currency: EUR                      # Währung für Summen und Zahlenformate
skip_empty: true                   # Reports ohne Treffer überspringen

select:   { ... }                  # welche Belege
columns:  [ ... ]                  # welche Spalten im Excel
group_by: "field:Kategorie"        # Gruppierung für das Auswertungsblatt
checks:   { ... }                  # Plausibilitätsprüfungen
pdf:      { ... }                  # Aufbau des Sammel-PDFs
```

`config/report.example.yaml` ist eine vollständig kommentierte Vorlage.

### `select` – welche Belege

```yaml
select:
  tags_all: ["Jahr2025", "Betrieb"]  # UND: alle Tags müssen anliegen
  tags_any: ["Telefon", "Internet"]  # ODER: mindestens einer
  tags_none: ["Vorlage"]             # schließt Belege mit diesen Tags aus
  document_type: "Rechnung"          # Name oder ID
  correspondent: "Beispiel GmbH"
  created_after: "2025-01-01"        # Belegdatum ab (YYYY-MM-DD)
  created_before: "2025-12-31"       # Belegdatum bis
  ordering: created                  # Sortierung, Standard: created
  allow_missing_tags: false          # unbekannte Tags nicht als Fehler werten
  custom_field: {}                   # Auswahl über Custom-Field-Werte, siehe unten
  extra: {}                          # weitere Paperless-Filter, roh durchgereicht
```

**Auswahl über Custom Fields.** Manche Abgrenzungen hängen nicht am Tag, sondern
am Feldwert – etwa alle Belege in Fremdwährung. Dafür gibt es `custom_field`:

```yaml
select:
  custom_field:
    "Währung": "USD"              # Kurzform, exakter Vergleich
    "Belegart": ["invin", "recpt"] # Liste -> "ist einer von"
```

Ausführlich mit Vergleichsoperator:

```yaml
select:
  custom_field:
    - { field: "Netto",   op: gt,     value: 100 }
    - { field: "Währung", op: exact,  value: "USD" }
```

Mehrere Bedingungen werden UND-verknüpft. Erlaubte Vergleiche: `exact`,
`icontains`, `contains`, `in`, `exists`, `isnull`, `gt`, `gte`, `lt`, `lte`,
`range`. Bei Auswahlfeldern ist der Wert die interne Options-ID, nicht das
Label – `discover` zeigt beides.

Ein Tagname, den es in der Instanz nicht gibt, bricht den Lauf normalerweise ab –
das fängt Tippfehler. Bei einer Periodenserie ist das falsch, denn die Tags
kommender Monate existieren naturgemäß noch nicht. Mit `allow_missing_tags: true`
bleibt der betroffene Report leer, statt den Lauf zu beenden, und die Ausgabe
nennt die fehlenden Tags. Die Semantik folgt der Mengenlehre: ein fehlender Tag in
`tags_all` macht die Auswahl unerfüllbar, in `tags_any` fällt nur diese eine
Alternative weg, und in `tags_none` schließt er ohnehin nichts aus.

Tags, Dokumenttypen und Korrespondenten darfst du als **Name oder als ID**
angeben. Namen löst das Werkzeug beim Start auf und meldet Tippfehler sofort.

Mindestens ein einschränkendes Kriterium ist Pflicht – sonst würde der Export die
gesamte Instanz ziehen, und das ist nie gemeint.

### `columns` – die Spalten des Excel-Reports

```yaml
columns:
  - { header: "Nr.",    source: index,          type: int,   width: 6 }
  - { header: "Netto",  source: "field:Netto",  type: money, width: 14, total: true }
```

| Schlüssel | Bedeutung                                                     |
|-----------|---------------------------------------------------------------|
| `header`  | Spaltenüberschrift (Pflicht)                                  |
| `source`  | Datenquelle (Pflicht, siehe unten)                            |
| `type`    | Formatierung, Standard `text`                                 |
| `width`   | Spaltenbreite, Standard 16                                    |
| `total`   | `true` → Summenzeile am Ende des Blattes                      |

**Quellen** – entweder ein Custom Field per `field:<Name>` oder eine dieser
eingebauten Angaben:

| `source`         | Inhalt                                        |
|------------------|-----------------------------------------------|
| `index`          | laufende Nummer im Report                     |
| `id`             | Paperless-Dokument-ID                         |
| `title`          | Titel                                         |
| `created`        | Belegdatum aus Paperless                      |
| `added`          | Datum der Ablage in Paperless                 |
| `correspondent`  | Korrespondent (aufgelöster Name)              |
| `document_type`  | Dokumenttyp (aufgelöster Name)                |
| `tags`           | alle Tags, kommagetrennt                      |
| `page`           | **Startseite im Sammel-PDF**                  |
| `pages`          | Seitenzahl des Belegs                         |
| `link`           | Deep-Link in die Paperless-Oberfläche         |
| `filename`       | ursprünglicher Dateiname                      |

**Typen**

| `type`    | Wirkung                                                        |
|-----------|----------------------------------------------------------------|
| `text`    | Text (Standard)                                                |
| `date`    | echtes Datum, formatiert `TT.MM.JJJJ`                          |
| `money`   | Zahl mit Währungsformat – rechenbar, nicht Text                |
| `number`  | Zahl mit zwei Nachkommastellen                                 |
| `int`     | ganze Zahl                                                     |
| `percent` | Prozentwert                                                    |
| `bool`    | `ja` / `nein`                                                  |
| `link`    | klickbarer Hyperlink                                           |

Auswahlfelder (`select` in Paperless) erscheinen automatisch mit ihrem **Label**,
nicht mit der internen Options-ID.

### `group_by` – das Auswertungsblatt

```yaml
group_by: "field:Kategorie"   # oder: correspondent, document_type, field:<Name> …
```

Erzeugt das Blatt *Auswertung* mit Belegzahl und Summen je Gruppe. Ohne Angabe
entfällt das Blatt.

### `pdf` – Aufbau des Sammel-PDFs

```yaml
pdf:
  enabled: true              # false → gar kein PDF
  cover: true                # Deckblatt
  toc: true                  # Belegverzeichnis mit Seitenzahlen
  separators: true           # Trennblatt je Beleg
  bookmarks: true            # PDF-Lesezeichen
  stamp_page_numbers: true   # „Seite X von Y"
  original: false            # false = Archiv-PDF (durchsuchbar), true = Originaldatei
```

---

## Mehrere Reports in einer Datei

Für eine Steuererklärung brauchst du meist nicht einen Report, sondern viele –
je Tag-Kombination eine PDF/Excel-Kombi. Die Schleife steckt in der Konfiguration:

```yaml
defaults:                        # gilt für alle Reports
  select:
    tags_all: ["Jahr2025"]       # Grundfilter, z. B. das Steuerjahr
  columns: [ ... ]               # einmal definiert, gilt überall
  checks:  { ... }

reports:
  - name: "Versicherungen 2025"
    slug: versicherungen-2025
    select:
      tags_all: ["Versicherung"]     # ergibt: Jahr2025 UND Versicherung

  - name: "Fahrzeugkosten 2025"
    slug: fahrzeug-2025
    select:
      tags_all: ["Fahrzeug"]
```

Jeder Report landet in einem eigenen Unterordner, benannt nach seinem `slug`.

**Merge-Regeln zwischen `defaults` und einem Report**

| Angabe                                      | Verhalten                                    |
|---------------------------------------------|----------------------------------------------|
| `select.tags_all` / `tags_any` / `tags_none`| ergänzen sich – Grundfilter **UND** Report-Tag |
| alles andere (`currency`, `columns`, `checks`, `pdf`, `group_by`, …) | der Report überschreibt |

Ein einzelner Report darf also eigene Spalten, eine eigene Gruppierung oder
weichere Prüfungen setzen, ohne den Rest anzufassen.

### `for_each` – Serien ohne Copy-Paste

Statt zwölf fast gleicher Blöcke:

```yaml
  - name: "Monatsabschluss {monat}/2025"
    slug: "monat-2025-{monat}"
    for_each:
      monat: ["01","02","03","04","05","06","07","08","09","10","11","12"]
    select:
      tags_all: ["Monat-{monat}-2025"]
```

Als **Mapping** bildet `for_each` das kartesische Produkt über alle Variablen
(`jahr` × `quartal` = 8 Reports). Als **Liste von Mappings** nimmt es jede Zeile
genau so – nützlich, wenn Label und Tag auseinanderfallen:

```yaml
    for_each:
      - { quartal: "Q1", zeitraum: "Jan–Mär" }
      - { quartal: "Q2", zeitraum: "Apr–Jun" }
```

Platzhalter `{name}` wirken in `name`, `slug` und allen `select`-Werten. Der `slug`
muss je Report eindeutig bleiben – ein `for_each` ohne Platzhalter im `slug` bricht
deshalb sofort mit einer Meldung ab, statt alle Ausgaben übereinander zu schreiben.

### `_bausteine` – Spaltensätze einmal definieren

Schlüssel auf oberster Ebene, die mit `_` beginnen, ignoriert das Werkzeug. Sie
sind der Ort für YAML-Anker, die du weiter unten einsetzt – nützlich, wenn eine
Datei mehrere Report-Formen enthält:

```yaml
_bausteine:
  belegspalten: &belegspalten
    - { header: "Nr.",   source: index,         type: int }
    - { header: "Netto", source: "field:Netto", type: money, total: true }
  dokumentspalten: &dokumentspalten
    - { header: "Nr.",    source: index, type: int }
    - { header: "Titel",  source: title }

defaults:
  columns: *belegspalten

reports:
  - { name: "Belege",    slug: belege,    select: { tags_all: ["X"] } }
  - { name: "Dokumente", slug: dokumente, columns: *dokumentspalten,
      select: { tags_all: ["Y"] } }
```

### `expect_empty` – Kontrollreports

Ein Report, der **leer sein soll**. Findet er doch etwas, ist das ein Fehler, und
der Lauf endet mit Exit-Code 2 – unabhängig von `fail_on`, denn genau dafür ist er
da. Die Treffer stehen im Excel, damit du sie ansehen kannst.

```yaml
  - name: "KONTROLLE – Belege ohne Periodentag"
    slug: kontrolle-periode
    expect_empty: true
    pdf: false            # es geht ums Aufspüren, nicht ums Ausliefern
    skip_empty: false
    select:
      tags_all: ["Rechnung"]
      tags_none: ["Periode-01", "Periode-02"]
```

So drehst du die Beweislast um: Statt zu hoffen, nichts vergessen zu haben,
lässt du das Werkzeug nachweisen, dass nichts durchgefallen ist. Typische
Kontrollen sind Belege ohne Kategorie-Tag, Belege ohne Periodenzuordnung und
Dokumente, die in keinem Paket landen.

`config/steuer.example.yaml` zeigt alle Varianten kommentiert.

---

## Prüfungen

```yaml
checks:
  required_fields: ["Rechnungsdatum", "Netto", "Brutto"]
  currency_must_be: EUR
  sum_check: { netto: "Netto", tax: "USt-Betrag", gross: "Brutto" }   # oder: true
  tolerance: 0.02
  date_matches: { field: "Rechnungsdatum", tolerance_days: 0 }
  duplicate_by: ["Rechnungsnummer", "Sender"]
  date_within_period: true
  fail_on: none          # none | warning | error
```

`date_matches` hält ein Datums-Custom-Field gegen das Ausstellungsdatum des
Dokuments. Ein Versatz von wenigen Tagen ist Alltag und lässt sich über
`tolerance_days` stumm schalten; ein abweichendes **Jahr** ist immer ein Fehler –
unabhängig von der Toleranz, denn es verschiebt den Beleg in eine andere
Steuerperiode. Kurzform ohne Toleranz: `date_matches: "Rechnungsdatum"`.

| Prüfung              | Schwere   | Wann sie anschlägt                                    |
|----------------------|-----------|-------------------------------------------------------|
| `required_fields`    | `error`   | eines der Felder ist leer                             |
| `sum_check`          | `error`   | Netto + USt ≠ Brutto außerhalb der Toleranz           |
| PDF-Einbettung       | `error`   | Beleg ist defekt oder nicht ladbar                    |
| `currency_must_be`   | `warning` | Beleg hat eine andere Währung                         |
| `date_matches`       | `error`   | Datumsfeld fällt in ein **anderes Jahr** als das Ausstellungsdatum |
| `date_matches`       | `warning` | Datumsfeld weicht um mehr als `tolerance_days` ab     |
| `duplicate_by`       | `warning` | zwei Belege teilen sich alle genannten Feldwerte      |
| `date_within_period` | `warning` | Belegdatum außerhalb `created_after`/`created_before` oder gar nicht gesetzt |

Befunde stehen in der Konsolenausgabe und vollständig im Excel-Blatt *Prüfungen*.

**Fremdwährungen.** Belege in einer anderen Währung als `currency` bleiben aus
allen Summen ausgenommen – eine Summe aus EUR und USD sagt nichts aus. Sie stehen
mit ihrem Betrag in der Belegliste, erscheinen als Warnung und werden im Blatt
*Info* namentlich aufgeführt. Eine Umrechnung findet nicht statt.

**Defekte Belege** kippen den Lauf nicht. Statt der Belegseiten kommt eine
Platzhalterseite ins PDF, der Grund steht darauf und im Prüfprotokoll.

`fail_on` steuert nur den Exit-Code – die Dateien werden in jedem Fall erzeugt:

| Wert      | Exit-Code 2 bei …                    |
|-----------|--------------------------------------|
| `none`    | nie (Standard)                       |
| `error`   | mindestens einem Fehler              |
| `warning` | mindestens einem Fehler oder Warnung |

---

## Typische Abläufe

**Neue Auswertung einrichten**

```bash
discover                                    # Tags und Feldnamen nachschlagen
cp config/report.example.yaml config/neu.yaml       # Vorlage anpassen
validate -c config/neu.yaml                 # Namen und Filter prüfen
check -c config/neu.yaml                    # Datenlücken finden, bevor gebaut wird
export -c config/neu.yaml --limit 5         # Probelauf ansehen
export -c config/neu.yaml                   # vollständig
```

**Einen einzelnen Report aus vielen nachbauen**

```bash
export -c config/steuer.yaml --only quartal-2025-Q4
```

**Nur die Zahlen, ohne das große PDF**

```bash
export -c config/steuer.yaml --no-pdf       # schnell, lädt keine Belegdateien
```

**Unbeaufsichtigt per Cronjob**

```bash
export -c config/steuer.yaml --nextcloud --yes --continue-on-error
```

---

## Fehlerbehebung

| Meldung                                              | Ursache und Abhilfe                                                                 |
|------------------------------------------------------|-------------------------------------------------------------------------------------|
| `Server akzeptiert API-Version N nicht (406)`        | Paperless ist zu neu oder zu alt für die eingestellte API-Version. Die gemeldete Maximalversion steht in der Meldung; `API_VERSION` in `paperless_export/paperless/client.py` anpassen. |
| `Paperless lehnt den Token ab (401)`                 | `PAPERLESS_TOKEN` falsch oder abgelaufen.                                            |
| `Keine Berechtigung (403)`                           | Der Token-Benutzer darf die Dokumente nicht lesen.                                    |
| `Tag '…' gibt es in dieser Instanz nicht`            | Tippfehler in der Config – `discover` zeigt die gültigen Namen.                       |
| `Die Config verweist auf Custom Fields, die es nicht gibt` | Feldname stimmt nicht exakt, inklusive Groß-/Kleinschreibung und Sonderzeichen.  |
| `Nextcloud lehnt die Anmeldung ab (401)`             | App-Passwort statt Login-Passwort verwenden.                                          |
| `Nextcloud antwortet 409 auf Verzeichnis …`          | Ein übergeordneter Ordner fehlt. `NEXTCLOUD_BASE_PATH` prüfen.                         |
| `mehrere Reports teilen sich denselben slug`         | `slug` eindeutig setzen; bei `for_each` gehört ein Platzhalter hinein.                 |
| `select enthält kein einschränkendes Kriterium`      | Ohne Tag oder Zeitraum würde die ganze Instanz exportiert – Auswahl ergänzen.          |
| Report bleibt leer                                    | Die Tags werden **verundet**. `validate` zeigt den tatsächlichen Filter.               |

Bei unklarem Verhalten hilft `-v`:

```bash
./.venv/bin/python -m paperless_export.cli -v export -c config/meine.yaml
```

---

## Entwicklung

```bash
./.venv/bin/python -m pytest
```

Die Testsuite läuft vollständig offline – ohne Paperless-Instanz und ohne
Nextcloud. WebDAV-Aufrufe werden gegen eine nachgebaute Session geprüft.

**Aufbau**

| Modul                          | Aufgabe                                                    |
|--------------------------------|------------------------------------------------------------|
| `paperless_export/config.py`   | Report-Konfiguration aus YAML, Vererbung, `for_each`        |
| `paperless_export/settings.py` | Zugangsdaten aus `.env`                                     |
| `paperless_export/paperless/`  | REST-Client und Dokumentmodell samt Feldauflösung           |
| `paperless_export/build/`      | Sammel-PDF, Excel-Report, Summenbildung                     |
| `paperless_export/checks/`     | Plausibilitätsprüfungen                                     |
| `paperless_export/sinks/`      | Ablageziele: lokales Verzeichnis, Nextcloud über WebDAV     |
| `paperless_export/run.py`      | Ablauf eines Exportlaufs                                    |
| `paperless_export/cli.py`      | Kommandozeile                                               |
