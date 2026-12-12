# k-bilder

Kommandozeilenwerkzeug, das Bilder über die OpenAI-Bild-API erzeugt und bearbeitet, mit
einem Skill, der KI-Assistenten (Claude Code, OpenCode) Aufruf und Prompt-Regeln erklärt.
Es ersetzt die Skripte `genimage.py` (Bilder für Webseiten) und `sticker/gen.py`
(Telegram-Sticker). Was besprochen und entschieden ist, steht in der Projektdoku in
Kephalaion (siehe unten).

## Installation

Eine Zeile, auf Linux, WSL und macOS, ohne root und ohne Rückfrage; Repo, git und ein
vorinstalliertes Python sind nicht nötig:

```sh
curl -LsSf https://github.com/kephalaion/k-bilder/releases/latest/download/install.sh | sh
```

Das Skript `install.sh` hängt an jedem Release; die Zeile holt es immer aus dem neuesten,
nie aus `main`. Es

1. installiert `uv`, falls es fehlt, mit dem offiziellen Installer von astral.sh. Der trägt
   sein Verzeichnis (`~/.local/bin`) in die Shell-Profile ein; eine neue Shell findet
   danach `uv` und `k-bilder`.
2. ermittelt die neueste Version aus der Weiterleitung von
   `https://github.com/kephalaion/k-bilder/releases/latest`
   (mit `K_BILDER_VERSION=0.2.0` eine bestimmte),
3. installiert sie mit `uv tool install --force` aus dem Quellarchiv des Tags; ein
   passendes Python holt `uv` bei Bedarf selbst,
4. schreibt den Skill mit dem eben installierten `k-bilder skill install`,
5. nennt Version und Skill-Pfad und weist darauf hin, wenn das Verzeichnis der
   uv-Werkzeuge nicht im PATH liegt (Abhilfe: `uv tool update-shell`) oder ein anderes
   `k-bilder` im PATH zuerst gefunden wird.

Ein zweiter Aufruf führt zum selben Stand. Den API-Key fasst das Skript nicht an; er kommt
über `OPENAI_API_KEY` oder `key_command` in der Konfiguration (siehe unten).
Natives Windows ist nicht abgedeckt.

Zum Entwickeln im Repo, mit Python ab 3.10:

```sh
make install          # legt .venv an und installiert k-bilder editierbar samt pytest
make test             # pytest im venv; kein Test greift auf das Netz zu
.venv/bin/k-bilder --version
```

Die Version steht nur in `pyproject.toml`; `k-bilder --version` gibt sie aus.

## Upgrade

```sh
k-bilder upgrade
```

installiert das neueste Release mit `uv tool install --force` und schreibt danach den
Skill aus der neuen Version (über `<bin>/k-bilder skill install`, `<bin>` aus
`uv tool dir --bin`). Ist schon die neueste Version installiert, bleibt es bei der
Meldung. `upgrade` ersetzt nur eine uv-Tool-Installation, wie die Installationszeile sie
anlegt; läuft k-bilder anders (Entwicklungs-venv, pipx, anderes Python), bricht es ab,
statt eine zweite Installation daneben zu legen. In der Entwicklung gilt dann `git pull`
und `make install`, sonst die Installationszeile. Fehlt `uv` im PATH, nennt die Meldung
ebenfalls die Installationszeile.

Nur nachsehen, ohne Anmeldung und ohne etwas zu installieren:

```sh
k-bilder upgrade --check          # eine Zeile Text
k-bilder upgrade --check --json   # {"installiert": "0.2.0", "neueste": "0.3.0", "upgrade_verfuegbar": true}
```

| Exit-Code | Bedeutung |
|---|---|
| 0 | aktuell |
| 10 | ein Upgrade ist verfügbar |
| 1 | die Prüfung ist gescheitert; mit `--json` steht der Grund in `fehler` |

Für Aufrufer gilt: Jeder Exit-Code außer 0 und 10 heißt „Prüfung gescheitert“, mit oder
ohne JSON; das JSON ist nur bei 0 und 10 ein Ergebnis. Exit-Code 2 kommt allein von der
Kommandozeile, etwa von einer Installation, die `upgrade` noch nicht kennt (0.1.0); sie
gibt kein JSON aus. Ist die installierte Version nicht lesbar (`0+unbekannt`, nur beim
Aufruf aus dem Quellbaum ohne installiertes Paket), meldet `--check` das als Hinweis und
gilt als Upgrade verfügbar.

So kann k-playbook oder ein Skript Installation und Upgrade ohne Wissen über k-bilder
erledigen:

1. Fehlt `k-bilder` im PATH: die Installationszeile.
2. Sonst `k-bilder upgrade --check --json`:
   - 0: nichts zu tun,
   - 10: `k-bilder upgrade`,
   - 2: die Installationszeile (eine Installation ohne den Unterbefehl `upgrade`),
   - jeder andere Code: nichts installieren, das Scheitern melden.

Die Basis-URL des Repos lässt sich für Tests mit `K_BILDER_RELEASE_URL` umlenken (Standard
`https://github.com/kephalaion/k-bilder`); das gilt für `install.sh` und `upgrade` gleich.

## Skill

`k-bilder skill install` schreibt den mitgelieferten Skill nach
`~/.claude/skills/k-bilder/SKILL.md` und ersetzt eine vorhandene Fassung. Die letzte Zeile
der Datei nennt die Version des Pakets (`<!-- k-bilder 0.1.0 -->`). Der Skill erklärt dem
Assistenten die Befehle, verlangt `--json`, hält ihn beim Monatslimit an und lässt ihn
Erfolg erst melden, wenn er das Bild angesehen hat. Installationszeile und
`k-bilder upgrade` schreiben den Skill selbst neu, damit er zur Version der CLI passt.

## Aufruf

```sh
# Bild aus einem Prompt; Standard: WebP, Kompression 80, Größe auto, Stufe hoch
k-bilder gen -o bilder/hero.webp --prompt "Ruhige Berglandschaft im Morgenlicht"

# langer Prompt aus einer Datei (UTF-8) oder von stdin, günstige Stufe, drei Varianten
k-bilder gen -o entwurf/hero.webp --prompt-file prompt.txt --stufe guenstig -n 3
echo "Ein Leuchtturm" | k-bilder gen -o turm.png --prompt-file -

# feste Größe, Kürzel und Format
k-bilder gen -o banner.jpg --prompt "…" --size 1536x1024 --compression 70
k-bilder gen -o poster.webp --prompt "…" --size 4K

# durchsichtiger Hintergrund (nur WebP und PNG)
k-bilder gen -o logo.png --prompt "…" --transparent

# bearbeiten: das erste --image wird bearbeitet, weitere sind Vorlagen (bis 16)
k-bilder edit -o neu.webp --image foto.png --image stil.jpg --prompt "…"
k-bilder edit -o neu.png --image foto.png --mask maske.png --prompt "Himmel blau"

# Sticker für Telegram: 512x512 WebP mit Alpha-Kanal
k-bilder sticker -o sticker/katze.webp --prompt "Fröhliche Katze, Cartoon"

# Kosten und Modelle
k-bilder costs
k-bilder costs --monat 2026-11
k-bilder models         # Bildmodelle, die der API-Key sieht; Modelle der Stufen sind markiert
k-bilder models --all   # alle Modelle des Keys
```

Optionen der Bildbefehle:

| Option | Bedeutung |
|---|---|
| `-o`, `--output PFAD` | Ausgabedatei; fehlende Verzeichnisse werden angelegt |
| `--prompt TEXT`, `--prompt-file DATEI` | der Prompt; `--prompt-file -` liest stdin; UTF-8, mit BOM auch UTF-16 |
| `--stufe STUFE` | Stufe aus der Konfiguration (`hoch`, `guenstig` oder eigene) |
| `--model M`, `--quality Q` | überschreiben Modell bzw. Qualität der Stufe einzeln |
| `--size` | `auto`, `BREITExHÖHE`, `2K` = 2048x2048, `4K` = 3840x2160; Standard `auto`, bei `edit` die Größe des ersten Bilds (nicht bei `sticker`) |
| `--format webp\|png\|jpeg` | Format; ohne Angabe aus der Endung von `-o`, sonst WebP (nicht bei `sticker`) |
| `--compression 0-100` | nur WebP und JPEG; Standard 80 (nicht bei `sticker`) |
| `-n ANZAHL` | 1 bis 10 Varianten; ab 2 mit Zähler: `bild-1.webp`, `bild-2.webp` (nicht bei `sticker`) |
| `--transparent` | `background=transparent`, nur WebP und PNG (bei `sticker` immer) |
| `--image REF`, `--mask MASKE` | nur `edit`: Referenzbilder (PNG, JPEG, WebP, je bis 50 MB) und Maske |
| `--force` | vorhandene Ausgabedateien überschreiben |
| `--json` | Ergebnis als ein JSON-Objekt |
| `--base-url URL` | Basis-URL für diesen Aufruf |

Größen prüft k-bilder vor dem Aufruf: beide Kanten Vielfache von 16, keine über 3840 px,
Seitenverhältnis höchstens 3:1, 655.360 bis 8.294.400 Pixel; die Meldung nennt die
verletzte Regel. Bei `auto` wählt die API die Größe selbst, bei `edit` auch abweichend vom
Eingabebild (aus 1536x768 wurde 1774x887). Ohne `--size` schickt `edit` deshalb die Größe
des ersten `--image`; nimmt die API sie nach diesen Regeln nicht an, bleibt es bei `auto`
mit einer Warnung auf stderr. Eine bekannte Endung von `-o` muss zum Format passen; eine unbekannte wird
abgelehnt, ohne Endung gilt das Format. Liefert die API (etwa hinter einem Proxy) ein
anderes Format als verlangt, rechnet Pillow es um.

Vor dem Aufruf der API prüft k-bilder alles, was sich lokal prüfen lässt: Stufe, Größe,
Endung, Prompt, Ausgabepfade, Referenzbilder, Maske (so groß wie das erste Bild, mit
Alpha-Kanal) und das Monatslimit. Eine vorhandene Ausgabedatei wird ohne `--force` nicht
überschrieben, auch nicht, wenn eine andere Sitzung sie während des Aufrufs anlegt.

Mit `--transparent` und bei `sticker` prüft k-bilder nach der Antwort, ob das Bild Pixel
mit Alpha 0 hat. Fehlen sie, endet der Befehl mit einem Fehler und schreibt keine Datei;
die Kosten stehen trotzdem im Kostenlog. Bei mehreren Varianten wird erst geschrieben, wenn
alle geprüft sind: Eine Datei am Ausgabepfad heißt, dass der Befehl gelungen ist.

`sticker` fordert ein Bild in 1024x1024 als PNG an, verkleinert es mit Pillow auf 512x512
und speichert es als WebP mit Alpha-Kanal; `-o` muss auf `.webp` enden.

### Ausgabe

Je Bild eine Zeile mit dem absoluten Pfad, danach eine Zeile mit Modell, Größe, Qualität,
Tokens, Kosten und Monatssumme:

```text
/home/kamran/web/bilder/hero.webp
Modell gpt-image-2.6-sunburst, Größe 1536x1024, Qualität high, Tokens Text-Input 21, Bild-Input 0, Output 824, Kosten 0.0248 USD, Monat 2026-12: 0.0248 von 108.00 USD
```

Mit `--json` dasselbe als ein Objekt: `dateien`, `modell`, `groesse`, `qualitaet`,
`format`, `tokens` (`text_input`, `bild_input`, `output`), `kosten_usd`, `kostenvermerk`,
`monat`, `monatssumme_usd`, `limit_usd`, `kostenlog_geschrieben`. `k-bilder costs --json`
liefert `monatssumme_usd`, `limit_usd`, `limit_erreicht`, `aufrufe_unbekannt`,
`aufrufe_geschaetzt`, `je_monat`, `je_modell` und mit `--monat` die Liste der Aufrufe.

### Meldungen und Exit-Codes

Hilfe und Meldungen sind deutsch, auch die zu einem Aufruf, der sich nicht zerlegen lässt
(unbekannter Unterbefehl, unbekannte Option, fehlender Wert). Jeder Fehler endet als eine
Zeile auf stderr, ohne Traceback; Warnungen stehen ebenfalls auf stderr.

| Code | Bedeutung |
|---|---|
| 0 | erfolgreich, auch Hilfe und `--version` |
| 1 | Fehler: Eingabe, Konfiguration, Key-Kette, API, Bild, Kostenlog oder ein unerwarteter Fehler |
| 2 | der Aufruf lässt sich nicht zerlegen; davor steht die Zeile `Aufruf: …` |
| 3 | das Monatslimit ist erreicht; es wurde kein Bild erzeugt |
| 10 | nur `upgrade --check`: ein Upgrade ist verfügbar |
| 130 | mit Strg+C abgebrochen |
| 141 | die Pipe hinter stdout wurde geschlossen (etwa `k-bilder models \| head -1`) |

Ließ sich die Zeile im Kostenlog nach der Antwort nicht schreiben, schreibt k-bilder die
Bilder trotzdem, warnt und endet mit 1 (`kostenlog_geschrieben` ist dann `false`).

## Kosten und Limit

Die Kosten kommen aus den Token-Zahlen der Antwort (`usage`), nicht aus einem Preis je
Bild. Preise in USD je Million Tokens (Preisseite von OpenAI, Stand 2026-12-11), für
`gpt-image-2`, `gpt-image-2.5-*` und `gpt-image-2.6-*` gleich:

| Text-Input | Bild-Input | Bild-Output |
|---|---|---|
| 5.00 | 8.00 | 30.00 |

Datierte Fassungen (`gpt-image-2-2026-04-21`) kosten wie ihr Modell. Ein Modell, das nicht
in der Tabelle steht, wird mit diesen Preisen gerechnet und als geschätzt vermerkt; ebenso
eine Antwort, die den Input nicht nach Text und Bild aufteilt (dann zählt er ganz als
Bild-Input). Output-Tokens zählen immer zum Preis für Bild-Output.

Das Kostenlog liegt je Rechner unter `~/.local/state/k-bilder/costs.csv` (mit
`XDG_STATE_HOME` unter `$XDG_STATE_HOME/k-bilder/costs.csv`): eine CSV-Zeile je Aufruf der
API mit Zeitstempel (Ortszeit), Befehl, Modell, Größe, Qualität, Anzahl, Tokens (Text-Input,
Bild-Input, Output), USD, Kostenvermerk, Ausgabepfad und Arbeitsverzeichnis. Bei mehreren Varianten stehen im
Ausgabepfad alle Dateien des Aufrufs, getrennt durch `; `. Geschrieben
wird anhängend und mit Dateisperre, weil mehrere Sitzungen gleichzeitig Bilder erzeugen
können. Die Zeile entsteht unmittelbar nach der Antwort, vor jeder weiteren Prüfung und vor
dem Schreiben der Dateien; was die API berechnet hat, steht also auch dann im Log, wenn
k-bilder danach einen Fehler meldet. Ein Aufruf, den die API ablehnt, schreibt keine Zeile.

Trägt die Antwort kein `usage` (möglich hinter einem LiteLLM-Proxy), steht die Zeile mit
leeren Token-Feldern, 0 USD und dem Vermerk `unbekannt` im Log, und eine Warnung geht auf
stderr. `k-bilder costs` weist solche Aufrufe je Monat eigens aus, weil die Summe dann zu
niedrig sein kann:

```text
Monat 2026-12: 1.2345 von 108.00 USD (noch frei: 106.7655 USD)
  Darin 2 Aufrufe mit unbekannten Kosten (ohne usage, mit 0 USD gezählt). Die Summe kann zu niedrig sein.
Kostenlog: /home/kamran/.local/state/k-bilder/costs.csv

Je Monat:
  2026-11  3.1000 USD  41 Aufrufe
  2026-12  1.2345 USD  12 Aufrufe  (davon 2 unbekannt)

Je Modell:
  gpt-image-2.6-flare  0.4000 USD  30 Aufrufe
  gpt-image-2.6-sunburst  3.9345 USD  23 Aufrufe
```

`limit_usd` aus der Konfiguration gilt je Kalendermonat (Ortszeit), Standard 108 USD. Vor
jedem Aufruf liest k-bilder die Monatssumme; ist sie größer oder gleich dem Limit, bricht
der Befehl ohne Aufruf der API ab, nennt Summe und Limit und endet mit Exit-Code 3. Einen
Schalter, der das Limit übergeht, gibt es nicht; das Limit ändert man in der
Konfiguration. Starten zwei Sitzungen gleichzeitig knapp unter dem Limit, können beide
noch einen Aufruf machen.

## Konfiguration

Eine Datei je Rechner: `~/.config/k-bilder/config.toml` (mit `XDG_CONFIG_HOME` unter
`$XDG_CONFIG_HOME/k-bilder/config.toml`). Eine Datei je Projekt gibt es nicht. Fehlt die
Datei, gelten die eingebauten Standards. Unbekannte Schlüssel und falsche Typen meldet
k-bilder mit dem Namen des Schlüssels. Ist die Datei kein gültiges TOML, nennt die Meldung
Zeile und Spalte; ist sie da, aber nicht lesbar, ist das ein Fehler und nicht dasselbe wie
eine fehlende Datei.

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

# Kostenlimit je Kalendermonat in USD.
limit_usd = 108

[tiers.hoch]
model = "gpt-image-2.6-sunburst"
quality = "high"

[tiers.guenstig]
model = "gpt-image-2.6-flare"
quality = "low"
```

Eine Stufe darf auch nur `model` oder nur `quality` überschreiben. Weitere Stufen sind
möglich, brauchen dann aber beide Angaben. Alle Bildmodelle kosten je Token dasselbe; die
Stufe `guenstig` spart über die Qualität `low`, die weniger Output-Tokens erzeugt.

## Key-Quellen

Der API-Key kommt aus einer Kette von Quellen; die erste, die einen Key liefert, gewinnt:

1. die Umgebungsvariable `OPENAI_API_KEY`,
2. `OPENAI_API_KEY` aus einer Datei `.env` im Arbeitsverzeichnis (eine `.env` gewinnt also
   gegen `key_command`),
3. `key_command` aus der Konfiguration. Die Ausgabe ist entweder der nackte Key oder eine
   Zeile `OPENAI_API_KEY=...`, wie `basisakte MySQLOpenAI` sie liefert; Anführungszeichen
   um den Wert werden entfernt. Das Kommando wird ohne Shell gestartet, in Wörter zerlegt
   wie in der Shell; Pipes und Umleitungen gehen darin nicht.

Anführungszeichen um den ganzen Wert werden in jeder Quelle entfernt, ebenso ein BOM. Eine
`.env` und die Ausgabe von `key_command` dürfen auch in UTF-16 mit BOM vorliegen, wie die
Windows PowerShell sie schreibt. Eine `.env`, die da ist, aber nicht gelesen werden kann,
ist ein Fehler; die nächste Quelle wird dann nicht versucht.

Findet keine Quelle einen Key, nennt die Meldung die drei Quellen und den Pfad der
Konfigurationsdatei.

Der Key erscheint in keiner Ausgabe und keiner Fehlermeldung. Dafür gilt:

- Meldungen von k-bilder nennen die Quelle eines Werts, nie den Wert: nicht den Inhalt der
  `.env`, nicht die Ausgabe von `key_command`, nicht das Kommando selbst und nicht die
  Basis-URL.
- Text, der von der API oder aus dem SDK stammt, zeigt k-bilder nur, wenn er nichts vom Key
  zitiert. Als Zitat gilt jede Folge von vier Zeichen aus dem geheimen Teil des Keys (dem
  Teil hinter Vorsätzen wie `sk-proj-`), ohne Rücksicht auf Groß- und Kleinschreibung und
  auf eingestreute Zeichen, der Key in Base64- oder Hex-Schreibweise und alles, was wie ein
  Key oder ein Authorization-Header aussieht, auch maskiert (`sk-****`). Dann steht statt
  des Texts der Satz, dass die Meldung nicht gezeigt wird; HTTP-Status und Fehlercode
  bleiben. Das trifft selten auch eine Meldung, die nur zufällig vier Zeichen mit dem Key
  teilt.
- Bei einem abgelehnten Key (HTTP 401), bei Verbindungsfehlern und bei unerwarteten Fehlern
  nennt die Meldung nur die Fehlerart.
- Eine Modell-id, die den Key oder ein Stück von acht Zeichen daraus trägt oder keine
  druckbare Zeile ist, gibt `k-bilder models`
  nicht aus; die Antwort gilt dann als nicht von der erwarteten API.

Ein Text, der den Key so verändert zitiert, dass kein Stück von vier Zeichen übrig bleibt
(etwa verschlüsselt), ist daran nicht zu erkennen.

Ein Key besteht nur aus sichtbaren ASCII-Zeichen. Liefert eine Quelle einen Wert mit
Leerraum im Inneren, Steuerzeichen (etwa eine Variable mit zwei Zeilen) oder Zeichen
außerhalb von ASCII, bricht k-bilder mit einer Meldung ab, die die Quelle nennt; die
nächste Quelle wird dann nicht versucht.

## Arbeiten im Repo

`make` ohne Ziel zeigt alle Ziele. Gesichert wird mit `make sichern`: Das committet alles
und pusht direkt auf `main`, ohne Pull Request. Der Push läuft über
`k-playbook github run k-bilder`; der Dienst `k-bilder` muss dafür in
`~/.config/k-playbook/github.yaml` eingetragen sein.

Weil `make sichern` jeden Zwischenstand auf `main` pusht, gilt `main` nicht als
installierbare Version; installiert wird nur ein Release. Ein Release legt

```sh
make release v=0.2.0
```

in einem Schritt an. Es bricht ab, wenn `v` kein `MAJOR.MINOR.PATCH` ist, der Branch nicht
`main` ist, der Arbeitsbaum nicht sauber ist, `install.sh` fehlt, `origin/main` nach
`git fetch` kein Vorfahr von `HEAD` ist oder die Tests scheitern. Dann setzt es die Version
in `pyproject.toml`, committet „Release v0.2.0“, setzt den Tag `v0.2.0`, pusht `main` und
den Tag und legt das GitHub-Release mit erzeugten Notizen und `install.sh` als Asset an.
Netz- und GitHub-Befehle laufen über `k-playbook github run k-bilder`, die schreibenden mit
`--write`. `make -n release v=0.2.0` zeigt die Befehle, ohne etwas auszuführen.

Bricht der Lauf nach Commit und Tag ab (Push oder Release gescheitert), setzt derselbe
Aufruf `make release v=0.2.0` ihn fort: Ein lokaler Tag auf `HEAD` bei dieser Version in
`pyproject.toml` gilt als Fortsetzung, und gibt es das Release schon, wird nur `install.sh`
neu angehängt. Ein lokaler Tag auf einem anderen Commit oder ein Tag nur auf GitHub bricht
ab.

Die Projektdoku liegt in Kephalaion, Collection `vm:k-bilder`, unter `docs/manual/`
(englisch, je Thema ein Dokument). Die Übersicht ist `docs/index.md`; Kephalaion baut sie
selbst.
