# Ziele für k-bilder. Ohne Ziel zeigt make die Liste.
# Ein Ziel erscheint in der Liste, wenn hinter seinem Namen ein Kommentar mit ## steht.

.DEFAULT_GOAL := hilfe
.PHONY: hilfe install test sichern

# Commit-Text für sichern, etwa: make sichern m="Kostenlog eingebaut"
export m

# Dienst aus ~/.config/k-playbook/github.yaml, über den git nach GitHub geht.
DIENST := k-bilder

# Virtuelle Umgebung für Entwicklung und Tests; steht in .gitignore.
VENV := .venv

hilfe: ## Diese Liste zeigen
	@awk -F ':.*## ' '/^[a-zA-Z0-9_-]+:.*## / {printf "  make %-10s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: ## venv anlegen und k-bilder editierbar samt pytest installieren
	@test -x $(VENV)/bin/python || python3 -m venv $(VENV)
	@$(VENV)/bin/pip install -q -e '.[dev]'
	@$(VENV)/bin/k-bilder --version

test: ## Tests mit pytest im venv laufen lassen (vorher: make install)
	@test -x $(VENV)/bin/pytest || { echo "Kein venv mit pytest gefunden. Zuerst: make install" >&2; exit 1; }
	@$(VENV)/bin/pytest -q

sichern: ## Alles committen und nach GitHub pushen (Text: make sichern m="…")
	@git add -A
	@git diff --cached --quiet || git commit -q -m "$${m:-Sicherung $$(date '+%d.%m.%Y %H:%M')}"
	@k-playbook github run $(DIENST) --write -- git push -q
	@git log -1 --format='Stand auf GitHub: %h %s'
