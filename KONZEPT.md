# k-bilder — Konzept

Stand: 2026-12-11. Diese Datei hält fest, was vor dem Start besprochen und
recherchiert wurde. Noch ist nichts gebaut.

## Worum es geht

k-bilder wird ein Kommandozeilenwerkzeug, das Bilder über die OpenAI-Bild-API
erzeugt und bearbeitet. Es ist für den Aufruf durch KI-Assistenten (Claude Code,
OpenCode) und von Hand gedacht und bringt einen Skill mit, der dem Assistenten
Aufruf und Prompt-Regeln erklärt.

Es ersetzt zwei Scripts im Repo `kascada/plusakte` (lokal `~/src`):

- `basisakte/tools/genimage.py` — Bilder für aktesrc-Webseiten, speichert WebP,
  führt ein Kostenlog mit Limit.
- `basisakte/sticker/gen.py` — transparente 512er-WebP für Telegram-Sticker.

Beide duplizieren denselben Kern. Sticker wird in k-bilder ein Modus.

## Warum ein eigenes Werkzeug

Anlass war, dass `genimage.py` veraltet ist: Es nutzt `gpt-image-1.5` und
`gpt-image-1-mini`, erzeugt fest 1024x1024 und schätzt die Kosten mit einem
Festpreis pro Bild (Stand März 2026). Laut OpenAI-Guide sind alle Modelle vor
`gpt-image-2` abgeschaltet; das Script läuft also vermutlich nicht mehr.

Die Recherche nach fertigen Werkzeugen ergab mehrere Kandidaten, aber keinen,
der ohne Abstriche passt. Alle sind Community-Projekte einzelner Maintainer;
geprüft wurden nur die Projektseiten, kein Code.

| Werkzeug | Art | Stärken | Lücken für uns |
|---|---|---|---|
| [gpt-image-2-skill](https://github.com/Wangnov/gpt-image-2-skill) | Rust-CLI plus Claude-Code-Skill | Ausgabepfad, freie Größe oder `2K`/`4K`, WebP, bis 16 Referenzbilder, eigene Transparenz-Pipeline, Historie in SQLite; aktiv gepflegt (0.8.0 vom 06.11.2026) | Standardmodell `gpt-image-2`; ob 0.8.0 die 2.6-Modelle und `xhigh`/`max` kennt, ist ungeprüft (gelesen wurde 0.5.2). Kein Kostenlimit, kein Key aus eigener Quelle. |
| [mcp-openai-images-audio](https://pypi.org/project/mcp-openai-images-audio/) | MCP-Server | schreibt direkt auf Platte, meldet Kosten je Bild | seit Mai 2026 keine Version mehr, Modell fest verdrahtet, nur feste Größenliste |
| Offizielle `openai`-CLI (Go, `openai images generate`) | Binary von OpenAI | kennt alle Parameter und Modelle | kein Ausgabepfad; `b64_json` muss per Pipe dekodiert werden |
| Codex `$imagegen` | eingebaut in Codex CLI | läuft über das ChatGPT-Abo, kein API-Key | nur in Codex |
| [llm-openai-images](https://pypi.org/project/llm-openai-images/) | Plugin für `llm` | Ausgabepfad, Referenzbilder | hängt laut Projektseite bei `gpt-image-1.5` |

`img-cli` (PyPI) ließ sich nicht abrufen und ist unbewertet.

Am nächsten kommt `gpt-image-2-skill`; es lohnt sich, dort vor dem Bau
nachzusehen, wie Größen-Kürzel, Transparenz-Pipeline und Skill gelöst sind.

Verworfen wurde auch, `genimage.py` durch einen Wrapper um die offizielle
`openai`-CLI zu ersetzen: Für Ausgabepfad, Key und Kostenlog bräuchte man den
Wrapper ohnehin, die CLI brächte dann nur eine zusätzliche Abhängigkeit.

## Was die API bietet (Stand der Doku, 2026-12-11)

Quelle sind der Image-Generation-Guide und die CLI-Referenz von OpenAI. Nichts
davon ist bisher mit unserem Key gegen die API geprüft.

**Modelle**

- Aktuell: `gpt-image-2.6-sunburst`, `gpt-image-2.6-flare` (für neue
  Integrationen empfohlen), `gpt-image-2.5-sunburst`, `gpt-image-2.5-flare`.
  „Flare“ ist die schnelle Alltagsvariante, „Sunburst“ die hochwertige.
- Älter, aber dokumentiert: `gpt-image-2` (liefert Snapshot
  `gpt-image-2-2026-04-21`).
- `gpt-image-1` wurde am 23.10.2026 abgeschaltet. Der Guide nennt alles vor
  `gpt-image-2` als abgeschaltet; die CLI-Referenz listet `gpt-image-1.5` und
  `gpt-image-1-mini` noch. Widerspruch, per `models.list` zu klären.
- Preise laut Pricing-Seite, je Million Bild-Token (Input / Output):
  `gpt-image-2` $4 / $15, `gpt-image-2.5-flare` $5 / $30,
  `gpt-image-2.6-*` $8 / $30. Abgerechnet wird nach Token, nicht pro Bild.
- Für GPT-Image-Modelle kann eine Verifizierung der Organisation nötig sein.

**Parameter**

| Parameter | Werte |
|---|---|
| `size` | `auto`, empfohlen `1024x1024`, `1536x1024`, `1024x1536`; frei als `BREITExHÖHE`: beide Seiten Vielfache von 16, Seitenverhältnis 1:3 bis 3:1, keine Kante über 3840 px, 655.360 bis 8.294.400 Pixel gesamt. Über 2560x1440 experimentell. |
| `quality` | `low`, `medium`, `high`, `auto`; bei Sunburst/Flare zusätzlich `xhigh`, `max` |
| `complexity` | `low`, `medium`, `high` (Standard `high`); neu mit 2.6, steuert die Planung, kein Aufpreis |
| `output_format` | `png` (Standard), `jpeg`, `webp`; bei 2.6 auch `svg` und animiertes `gif` (beides braucht Freischaltung) |
| `output_compression` | 0–100, nur `jpeg` und `webp` |
| `background` | `transparent`, `opaque`, `auto`; transparent nur mit `png` oder `webp` |
| `moderation` | `auto`, `low` |
| `n` | 1–10 Varianten je Aufruf |
| `stream`, `partial_images` | Teilbilder 0–3, je 100 Output-Token extra |
| `safety_identifier` | bis 128 Zeichen; `user` ist veraltet |

Die Antwort enthält das Bild immer als base64 in `data[].b64_json`.

**Bearbeiten (`/v1/images/edits`)**

- Ein oder mehrere Referenzbilder (`image` bzw. `image[]`).
- `mask`: gleiche Größe und gleiches Format wie das erste Bild, mit Alphakanal,
  unter 50 MB. Wirkt als Hinweis, nicht pixelgenau.
- `markup` (ab 2.5): Anmerkungsebene als transparentes PNG in der Größe des
  ersten Bildes; nicht zusammen mit `mask`.
- `input_fidelity`: bei `gpt-image-2` nicht einstellbar; für Sunburst/Flare
  nicht dokumentiert gefunden.

**Transparenz** ist für die Sticker entscheidend und unklar: Für die 2.5-Modelle
ist `background=transparent` dokumentiert, für `gpt-image-2` „in preview“, für
die 2.6-Modelle nicht ausdrücklich genannt. Muss getestet werden; als Ausweg
gibt es die lokale Freistellung, wie `gpt-image-2-skill` sie macht.

## Entscheidungen

- **Name:** k-bilder.
- **Ort:** lokal `~/dev/k-bilder`; Repo `kephalaion/k-bilder` auf GitHub,
  öffentlich.
- **k-playbook:** k-bilder ist ein k-playbook-Projekt mit eigener
  Kephalaion-Collection `vm:k-bilder` (Tasks, Doku).
- **Form:** CLI. Kein MCP-Server; er brächte gegenüber der CLI keinen Mehrwert.
- **Sprache:** Python. Installation und Upgrade voraussichtlich per
  `uv tool install` aus dem Repo.
- **Modelle:** Vorschlag `gpt-image-2.6-sunburst` für hohe Qualität,
  `gpt-image-2` als günstige Variante — vorbehaltlich der Prüfung gegen die API.
- **Größe:** direkt angebbar, statt fest 1024x1024.
- **Referenzbilder:** von Anfang an dabei (Bearbeiten mit Vorlagen und Maske).
- **Sticker:** als Modus eingebaut (512er-WebP, transparent).
- **Kosten:** aus den Token-Zahlen der Antwort berechnet, nicht als Festpreis.

## Umfang der ersten Fassung

- Erzeugen: Prompt direkt oder aus Datei, Ausgabepfad, Größe, Qualität, Format
  (WebP als Standard), Kompression, Varianten.
- Bearbeiten: Referenzbilder, Maske.
- Sticker-Modus.
- Kostenlog mit Limit.
- Skill, der mit dem Werkzeug installiert wird.
- Danach in `~/src`: `tools/genimage.py` und `sticker/gen.py` entfernen,
  Verweise in `basisakte/aktesrc/README.md` und
  `basisakte/aktesrc/service/ismail/konzept.md` anpassen.

## Key und Endpunkt

Der Key soll aus einer Kette von Quellen kommen; die erste, die liefert, gilt:

1. Umgebungsvariable `OPENAI_API_KEY` (auch aus `.env`).
2. Ein konfigurierbares Kommando, das den Key ausgibt. Das deckt
   `basisakte MySQLOpenAI` ab (gibt `OPENAI_API_KEY=...` aus), ohne dass
   k-bilder basisakte kennt.
3. Später: k-playbook als Quelle.

Dazu eine konfigurierbare Basis-URL, damit ein LiteLLM-Proxy ohne Sonderweg
nutzbar ist. LiteLLM gibt es bei uns, aber nicht auf diesem Rechner. Ob es die
neuen Parameter (`complexity`, `markup`) durchreicht, ist ungeprüft.

## Skill und Verteilung

So verteilt k-playbook Skills heute: Die mitgelieferten Skills liegen im
Release, werden je Projekt unter `.k-playbook/share/skills/` abgelegt und
einzeln per Symlink in `.claude/skills/` eingehängt (OpenCode liest dort mit).
Jedes Briefing zieht die Verlinkung nach. git-surgeon ist der Sonderfall eines
fremden Werkzeugs: Sein Skill liegt hostweit unter
`~/.claude/skills/git-surgeon/`, k-playbook kümmert sich um Installation und
Update.

Für k-bilder in zwei Schritten:

1. **Eigenständig (erste Fassung):** Der Skill steckt im Paket. Ein Unterbefehl
   wie `k-bilder skill install` schreibt ihn nach `~/.claude/skills/k-bilder/`.
   Er gilt damit hostweit, auch ohne k-playbook. Ein Upgrade schreibt ihn neu,
   sodass Skill und CLI zur selben Version gehören.
2. **Über k-playbook (später):** k-playbook kennt k-bilder wie git-surgeon,
   installiert und aktualisiert es mit `/k-upgrade` und ruft dafür nur
   `install` und `skill install` auf. Im selben Schritt käme der Key aus
   k-playbook.

## Offen

- **Kostenlog:** Ort und Form. Bisher lag `genimage.log.csv` neben dem Script,
  mit Limit 108 USD (~100 €). Idee: ein zentrales Log je Rechner, etwa unter
  `~/.local/state/k-bilder/`. Hier zu klären.
- **Modellliste und Transparenz** einmal mit unserem Key gegen die API prüfen.
- **Auslieferung:** `uv tool install` aus dem Repo bestätigen; Versionierung
  und Upgrade-Weg festlegen.
- **Konfiguration:** wo Key-Kommando, Basis-URL, Standardmodell und Limit
  stehen (Datei je Rechner, je Projekt, oder beides).
- **Aufrufschnittstelle:** Unterbefehle und Flags; ob die alten Flags von
  `genimage.py` (`--output`, `--prompt`, `--prompt-file`, `--quality
  hoch|guenstig`) erhalten bleiben.
- **Weitere API-Funktionen:** `markup`, SVG, GIF, Streaming — später oder nie.

## Quellen

- [OpenAI Image-Generation-Guide](https://developers.openai.com/api/docs/guides/image-generation)
- [OpenAI CLI: images generate](https://developers.openai.com/api/reference/cli/resources/images/methods/generate)
- [OpenAI CLI (Überblick)](https://developers.openai.com/api/docs/libraries/openai-cli)
- [OpenAI Pricing](https://developers.openai.com/api/docs/pricing)
- [gpt-image-2-skill (docs.rs)](https://docs.rs/crate/gpt-image-2-skill/0.5.2)
- [mcp-openai-images-audio (PyPI)](https://pypi.org/project/mcp-openai-images-audio/)
- [llm-openai-images (PyPI)](https://pypi.org/project/llm-openai-images/)
- [Codex imagegen-Skill](https://tessl.io/registry/skills/github/openai/codex/imagegen)
