# k-bilder

Kommandozeilenwerkzeug, das Bilder über die OpenAI-Bild-API erzeugt und bearbeitet, mit
einem Skill, der KI-Assistenten (Claude Code, OpenCode) Aufruf und Prompt-Regeln erklärt.

Noch ist nichts gebaut. Was besprochen und entschieden ist, steht in der Projektdoku in
Kephalaion (siehe unten).

## Arbeiten im Repo

`make` ohne Ziel zeigt alle Ziele. Gesichert wird mit `make sichern`: Das committet alles
und pusht direkt auf `main`, ohne Pull Request. Der Push läuft über
`k-playbook github run k-bilder`; der Dienst `k-bilder` muss dafür in
`~/.config/k-playbook/github.yaml` eingetragen sein.

Die Projektdoku liegt in Kephalaion, Collection `vm:k-bilder`, unter `docs/manual/`
(englisch, je Thema ein Dokument). Die Übersicht ist `docs/index.md`; Kephalaion baut sie
selbst.
