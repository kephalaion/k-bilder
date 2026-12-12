---
name: k-bilder
description: Erzeugt und bearbeitet Bilder über die OpenAI-Bild-API mit der CLI k-bilder — Bild erzeugen, Bild bearbeiten (mit Referenzbildern und Maske), Sticker (512 px WebP, durchsichtig), Illustration für eine Webseite, Logo oder Icon mit durchsichtigem Hintergrund. Use when the user asks to create, generate, draw, edit or retouch an image, a picture, an illustration, a sticker, an icon or a logo.
---

# k-bilder

`k-bilder` ist eine CLI, die Bilder über die OpenAI-Bild-API erzeugt und bearbeitet. Jeder
Aufruf kostet Geld; die Kosten stehen in einem Kostenlog je Rechner mit einem Limit je
Kalendermonat.

## Wann

Der Nutzer will ein Bild erzeugen oder bearbeiten: eine Illustration für eine Webseite, ein
Foto-ähnliches Bild, ein Logo oder Icon, einen Sticker, eine Änderung an einem vorhandenen
Bild. Nicht für Diagramme, die sich als Code (SVG, Mermaid) besser zeichnen lassen.

## Befehle

```sh
# Bild aus einem Prompt; Format folgt der Endung (.webp, .png, .jpg), Standard WebP
k-bilder gen -o bilder/hero.webp --prompt "…" --size 1536x1024 --json

# günstigere Stufe für Entwürfe, mehrere Varianten (hero-1.webp, hero-2.webp, …)
k-bilder gen -o entwurf/hero.webp --prompt-file prompt.txt --stufe guenstig -n 3 --json

# durchsichtiger Hintergrund (nur .webp oder .png)
k-bilder gen -o logo.png --prompt "…" --transparent --json

# bearbeiten: erstes --image ist das Bild, weitere sind Vorlagen; Maske optional
k-bilder edit -o neu.webp --image foto.png --image stil.jpg --mask maske.png --prompt "…" --json

# Sticker für Telegram: 512x512 WebP mit Alpha-Kanal, Ausgabe muss auf .webp enden
k-bilder sticker -o sticker/katze.webp --prompt "…" --json

# Kosten: Monat gegen Limit, je Monat, je Modell; --monat JJJJ-MM zeigt die Aufrufe
k-bilder costs --json
```

Weitere Optionen: `--size` (`auto`, `BREITExHÖHE` mit Kanten als Vielfache von 16, `2K`,
`4K`; ohne Angabe `auto`, bei `edit` die Größe des ersten Bilds), `--format webp|png|jpeg`,
`--compression 0-100`, `--quality`, `--model`, `--force`.
`k-bilder <befehl> --help` zeigt alles.

## Regeln

- **Immer `--json`** und das Ergebnis lesen: `dateien` (absolute Pfade), `modell`,
  `groesse`, `kosten_usd`, `kostenvermerk`, `monatssumme_usd`, `limit_usd`. Fehler stehen
  als eine Zeile auf stderr; der Exit-Code ist dann nicht 0.
- **Flags steuern die Ausgabe, der Prompt den Inhalt.** Größe, Format, Transparenz und
  Anzahl gehören in die Flags, nicht in den Prompt. Der Prompt beschreibt Motiv, Stil,
  Komposition, Licht und den Zweck des Bilds (etwa „Kopfbild einer Webseite, ruhige
  Fläche rechts für Text“).
- **Text im Bild wörtlich** in den Prompt schreiben, in Anführungszeichen, mit genauer
  Schreibweise. Danach das Bild ansehen und den Text prüfen; Bildmodelle verschreiben sich.
- **Lange Prompts über `--prompt-file`**, nicht über `--prompt`: Datei schreiben oder
  `--prompt-file -` mit einem Heredoc auf stdin.
- **Vor mehreren Bildern** (`-n` größer 1, mehrere Aufrufe hintereinander, Bilder in 4K)
  erst `k-bilder costs --json` ansehen und dem Nutzer die zu erwartenden Kosten nennen.
- **Limit erreicht** (Exit-Code 3): anhalten und den Nutzer fragen. Nie umgehen — nicht
  `limit_usd` ändern, nicht das Log anfassen, keinen anderen Key und keinen anderen Weg
  zur API nehmen.
- **Nie still Modell oder Stufe wechseln.** Scheitert ein Aufruf mit dem gewählten Modell,
  den Fehler melden und fragen, statt mit einer anderen Stufe oder `--model` weiterzumachen.
- **Erfolg nur melden, wenn die Datei existiert und angesehen wurde.** Jeden Pfad aus
  `dateien` öffnen und das Bild ansehen. Erst dann sagen, dass es fertig ist; dazu Pfad und
  Kosten nennen.
- **Nichts überschreiben ohne Auftrag.** Eine vorhandene Ausgabedatei lässt k-bilder stehen
  und bricht ab; `--force` nur, wenn der Nutzer das Ersetzen will.
- `kostenvermerk` `unbekannt` heißt: Die API (etwa über einen Proxy) hat keine Token-Zahlen
  geliefert; das Log zählt 0 USD. Das dem Nutzer sagen.
- `--transparent` und `sticker` prüfen, dass das Bild wirklich durchsichtige Pixel hat;
  sonst Fehler ohne Datei. Die Kosten fallen trotzdem an. Nicht mehrfach blind wiederholen,
  sondern den Prompt ändern (etwa „freigestellt auf durchsichtigem Hintergrund“) oder fragen.

## Exit-Codes

| Code | Bedeutung |
|---|---|
| 0 | erfolgreich |
| 1 | Fehler (Eingabe, Konfiguration, Key, API, Bild); Meldung auf stderr |
| 2 | Aufruf nicht zerlegbar (unbekannte Option, fehlender Wert) |
| 3 | Monatslimit erreicht, kein Bild erzeugt |

Meldet k-bilder einen unbekannten Unterbefehl oder eine unbekannte Option, zuerst
`k-bilder upgrade --check` ansehen; vielleicht kennt erst ein neueres Release den Aufruf.

## Bearbeiten mit Maske

Die Maske ist ein PNG so groß wie das erste `--image`, mit Alpha-Kanal. Bearbeitet werden die
durchsichtigen Stellen der Maske; die API nimmt sie als Hinweis, nicht pixelgenau. Bis zu 16
Referenzbilder, je höchstens 50 MB, PNG, JPEG oder WebP.
