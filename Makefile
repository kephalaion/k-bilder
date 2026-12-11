# Ziele für k-bilder. Ohne Ziel zeigt make die Liste.
# Ein Ziel erscheint in der Liste, wenn hinter seinem Namen ein Kommentar mit ## steht.

.DEFAULT_GOAL := hilfe
.PHONY: hilfe install test sichern release

# Commit-Text für sichern, etwa: make sichern m="Kostenlog eingebaut"
export m

# Version für release, etwa: make release v=0.2.0
export v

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

# Ein Release in einem Schritt: prüfen, Version setzen, committen, taggen, pushen und
# das GitHub-Release mit install.sh als Asset anlegen. Bricht der Lauf nach Commit und
# Tag ab, setzt derselbe Aufruf ihn fort: Ein lokaler Tag auf HEAD bei dieser Version in
# pyproject.toml gilt als Fortsetzung; Setzen, Commit und Tag entfallen dann.
# Die Tests laufen direkt, nicht über $(MAKE) test: Eine Zeile mit $(MAKE) führt make
# auch bei make -n aus, und make -n release soll ein Trockenlauf bleiben.
# Der lokale Tag wird vor dem fetch gelesen, und fetch holt keine Tags: So bleibt ein
# Tag, den es nur auf GitHub gibt, als solcher erkennbar.
release: ## Release anlegen: Version, Tag, Push, GitHub-Release mit install.sh (v=0.2.0)
	@set -eu; \
	fail() { echo "release: $$*" >&2; exit 1; }; \
	case "$${v:-}" in *[!0-9.]*|"") v=ungueltig ;; esac; \
	printf '%s\n' "$$v" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$$' \
		|| fail "Version fehlt oder ist kein MAJOR.MINOR.PATCH; Aufruf: make release v=0.2.0"; \
	tag="v$$v"; \
	[ "$$(git symbolic-ref --short -q HEAD || true)" = main ] || fail "Nicht auf dem Branch main."; \
	[ -z "$$(git status --porcelain)" ] || fail "Der Arbeitsbaum ist nicht sauber."; \
	[ -f install.sh ] || fail "install.sh fehlt."; \
	local_tag=$$(git rev-parse -q --verify "refs/tags/$$tag^{commit}" || true); \
	k-playbook github run $(DIENST) -- git fetch -q --no-tags origin || fail "git fetch origin ist gescheitert."; \
	git merge-base --is-ancestor origin/main HEAD \
		|| fail "origin/main ist kein Vorfahr von HEAD; erst holen und zusammenführen."; \
	test -x $(VENV)/bin/pytest || fail "Kein venv mit pytest gefunden. Zuerst: make install"; \
	$(VENV)/bin/pytest -q || fail "Die Tests sind gescheitert."; \
	current=$$(sed -n 's/^version = "\(.*\)"$$/\1/p' pyproject.toml | head -n 1); \
	remote_tag=$$(k-playbook github run $(DIENST) -- git ls-remote --tags origin "refs/tags/$$tag") \
		|| fail "git ls-remote ist gescheitert."; \
	if [ -z "$$local_tag" ] && [ -z "$$remote_tag" ]; then \
		$(VENV)/bin/python -c 'import re, sys; p = "pyproject.toml"; t = open(p, encoding="utf-8").read(); open(p, "w", encoding="utf-8").write(re.sub(r"(?m)^version = \".*\"$$", "version = \"" + sys.argv[1] + "\"", t, count=1))' "$$v"; \
		git add pyproject.toml; \
		git diff --cached --quiet || git commit -q -m "Release $$tag"; \
		git tag -a "$$tag" -m "Release $$tag"; \
		echo "Version $$v gesetzt, Tag $$tag angelegt."; \
	elif [ "$$local_tag" = "$$(git rev-parse HEAD)" ] && [ "$$current" = "$$v" ]; then \
		if [ -n "$$remote_tag" ] && [ "$${remote_tag%%[[:space:]]*}" != "$$(git rev-parse "refs/tags/$$tag")" ]; then \
			fail "Der Tag $$tag auf GitHub zeigt woanders hin als der lokale."; \
		fi; \
		echo "Fortsetzung: Tag $$tag steht schon auf HEAD."; \
	elif [ -n "$$local_tag" ]; then \
		fail "Der lokale Tag $$tag zeigt nicht auf HEAD, oder pyproject.toml nennt nicht $$v."; \
	else \
		fail "Den Tag $$tag gibt es nur auf GitHub, nicht lokal."; \
	fi; \
	again="Fortsetzen mit demselben Aufruf: make release v=$$v"; \
	k-playbook github run $(DIENST) --write -- git push origin main "$$tag" \
		|| fail "Der Push ist gescheitert. $$again"; \
	if k-playbook github run $(DIENST) -- gh release view "$$tag" >/dev/null 2>&1; then \
		k-playbook github run $(DIENST) --write -- gh release upload "$$tag" install.sh --clobber \
			|| fail "install.sh ließ sich nicht an das Release hängen. $$again"; \
	else \
		k-playbook github run $(DIENST) --write -- gh release create "$$tag" --verify-tag --generate-notes install.sh \
			|| fail "Das Release ließ sich nicht anlegen. $$again"; \
	fi; \
	echo "Release $$tag mit install.sh ist auf GitHub."
