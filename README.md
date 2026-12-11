# k-bilder

Kommandozeilenwerkzeug, das Bilder über die OpenAI-Bild-API erzeugt und bearbeitet, mit
einem Skill, der KI-Assistenten (Claude Code, OpenCode) Aufruf und Prompt-Regeln erklärt.

Gebaut ist bisher das Gerüst: Konfiguration, Key-Kette und der Befehl `k-bilder models`.
Die Bildbefehle (`gen`, `edit`, `sticker`, `costs`) und der Skill folgen. Was besprochen
und entschieden ist, steht in der Projektdoku in Kephalaion (siehe unten).

## Installation

Zum Entwickeln im Repo, mit Python ab 3.10:

```sh
make install          # legt .venv an und installiert k-bilder editierbar samt pytest
make test             # pytest im venv; kein Test ruft die echte API
.venv/bin/k-bilder --version
```

Als Werkzeug auf dem Pfad, sobald `uv` vorhanden ist (noch ungeprüft):

```sh
uv tool install git+https://github.com/kephalaion/k-bilder
```

Die Version steht in `pyproject.toml`; `k-bilder --version` gibt sie aus.

## Aufruf

```sh
k-bilder models         # Bildmodelle, die der API-Key sieht; Modelle der Stufen sind markiert
k-bilder models --all   # alle Modelle des Keys
```

Fehlt das Modell einer konfigurierten Stufe in der Liste, steht darunter eine Warnung.
`--base-url URL` setzt die Basis-URL für einen Aufruf.

## Konfiguration

Eine Datei je Rechner: `~/.config/k-bilder/config.toml` (mit `XDG_CONFIG_HOME` unter
`$XDG_CONFIG_HOME/k-bilder/config.toml`). Eine Datei je Projekt gibt es nicht. Fehlt die
Datei, gelten die eingebauten Standards. Unbekannte Schlüssel und falsche Typen meldet
k-bilder mit dem Namen des Schlüssels.

Vorrang: Flag vor Umgebungsvariable vor Datei vor Standard. Für die Basis-URL heißt das:
`--base-url` vor `OPENAI_BASE_URL` vor `base_url` in der Datei vor dem Endpunkt von OpenAI.

Beispiel mit allen Schlüsseln; die Werte der Stufen, `default_tier` und `limit_usd` sind
die Standards:

```toml
# Kommando, das den API-Key ausgibt (dritte Quelle der Key-Kette). Ohne Standard.
key_command = "basisakte MySQLOpenAI"

# Basis-URL der API, etwa ein LiteLLM-Proxy. Ohne Standard: der Endpunkt von OpenAI.
base_url = "http://localhost:4000/v1"

# Stufe, die gilt, wenn keine gewählt ist.
default_tier = "hoch"

# Kostenlimit je Kalendermonat in USD (wird erst mit den Bildbefehlen ausgewertet).
limit_usd = 108

[tiers.hoch]
model = "gpt-image-2.6-sunburst"
quality = "high"

[tiers.guenstig]
model = "gpt-image-2.6-flare"
quality = "low"
```

Eine Stufe darf auch nur `model` oder nur `quality` überschreiben. Weitere Stufen sind
möglich, brauchen dann aber beide Angaben.

## Key-Quellen

Der API-Key kommt aus einer Kette von Quellen; die erste, die einen Key liefert, gewinnt:

1. die Umgebungsvariable `OPENAI_API_KEY`,
2. `OPENAI_API_KEY` aus einer Datei `.env` im Arbeitsverzeichnis (eine `.env` gewinnt also
   gegen `key_command`),
3. `key_command` aus der Konfiguration. Die Ausgabe ist entweder der nackte Key oder eine
   Zeile `OPENAI_API_KEY=...`, wie `basisakte MySQLOpenAI` sie liefert; Anführungszeichen
   um den Wert werden entfernt. Das Kommando wird ohne Shell gestartet, in Wörter zerlegt
   wie in der Shell; Pipes und Umleitungen gehen darin nicht.

Der Key erscheint in keiner Ausgabe und keiner Fehlermeldung. Findet keine Quelle einen
Key, nennt die Meldung die drei Quellen und den Pfad der Konfigurationsdatei.

Ein Key besteht nur aus sichtbaren ASCII-Zeichen. Liefert eine Quelle einen Wert mit
Leerraum im Inneren, Steuerzeichen (etwa eine Variable mit zwei Zeilen) oder Zeichen
außerhalb von ASCII, bricht k-bilder mit einer Meldung ab, die die Quelle nennt; die
nächste Quelle wird dann nicht versucht.

## Arbeiten im Repo

`make` ohne Ziel zeigt alle Ziele. Gesichert wird mit `make sichern`: Das committet alles
und pusht direkt auf `main`, ohne Pull Request. Der Push läuft über
`k-playbook github run k-bilder`; der Dienst `k-bilder` muss dafür in
`~/.config/k-playbook/github.yaml` eingetragen sein.

Die Projektdoku liegt in Kephalaion, Collection `vm:k-bilder`, unter `docs/manual/`
(englisch, je Thema ein Dokument). Die Übersicht ist `docs/index.md`; Kephalaion baut sie
selbst.
