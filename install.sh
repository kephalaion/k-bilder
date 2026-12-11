#!/bin/sh
# Installiert das neueste Release von k-bilder samt Skill, ohne root und ohne Rückfrage:
#
#   curl -LsSf https://github.com/kephalaion/k-bilder/releases/latest/download/install.sh | sh
#
# Fehlt uv, holt das Skript es mit dem offiziellen Installer; der trägt sein
# Verzeichnis in die Shell-Profile ein. Ein zweiter Lauf führt zum selben Stand
# und ist zugleich das Upgrade ohne laufendes k-bilder.
#
# Umgebung:
#   K_BILDER_VERSION      eine bestimmte Version statt der neuesten (etwa 0.2.0)
#   K_BILDER_RELEASE_URL  Basis-URL des Repos (Standard https://github.com/kephalaion/k-bilder)
#
# Alles steht in main und wird erst in der letzten Zeile aufgerufen: Bricht der
# Download mitten im Skript ab, läuft kein halbes Skript.

set -eu

say() {
    printf 'k-bilder-install: %s\n' "$*"
}

fail() {
    printf 'k-bilder-install: %s\n' "$*" >&2
    exit 1
}

is_version() {
    case $1 in *[!0-9.]* | "") return 1 ;; esac
    printf '%s\n' "$1" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'
}

main() {
    base_url=${K_BILDER_RELEASE_URL:-https://github.com/kephalaion/k-bilder}
    base_url=${base_url%/}
    # PATH der aufrufenden Shell, bevor dieses Skript ihn ergänzt.
    original_path=$PATH
    uv_fresh=no

    command -v curl >/dev/null 2>&1 \
        || fail "curl fehlt; bitte curl installieren und den Aufruf wiederholen."

    # 1. uv
    if ! command -v uv >/dev/null 2>&1; then
        say "uv fehlt; installiere uv mit dem offiziellen Installer von https://astral.sh/uv/."
        tmp_dir=$(mktemp -d)
        trap 'rm -rf "$tmp_dir"' EXIT
        curl -LsSf -o "$tmp_dir/uv-install.sh" https://astral.sh/uv/install.sh \
            || fail "Der Installer von uv ließ sich nicht laden."
        sh "$tmp_dir/uv-install.sh" || fail "Die Installation von uv ist gescheitert."
        PATH="${XDG_BIN_HOME:-$HOME/.local/bin}:$PATH"
        export PATH
        command -v uv >/dev/null 2>&1 \
            || fail "uv ist installiert, aber nicht unter ${XDG_BIN_HOME:-$HOME/.local/bin} zu finden."
        uv_fresh=yes
    fi

    # 2. Version
    if [ -n "${K_BILDER_VERSION:-}" ]; then
        version=${K_BILDER_VERSION#v}
        is_version "$version" \
            || fail "K_BILDER_VERSION ist keine Version MAJOR.MINOR.PATCH: $K_BILDER_VERSION"
    else
        # Die Weiterleitung von releases/latest nennt den Tag; ihr wird nicht gefolgt.
        # So braucht es die GitHub-API mit ihrem niedrigen Abfragelimit nicht.
        headers=$(curl -sSI --max-time 10 "$base_url/releases/latest") \
            || fail "$base_url/releases/latest ist nicht erreichbar."
        location=$(printf '%s\n' "$headers" | tr -d '\r' \
            | sed -n 's/^[Ll][Oo][Cc][Aa][Tt][Ii][Oo][Nn]:[[:space:]]*//p' | head -n 1)
        case $location in
            */releases/tag/v*) version=${location##*/releases/tag/v} ;;
            *) fail "Es gibt kein Release: $base_url/releases/latest leitet nicht auf einen Tag weiter." ;;
        esac
        version=${version%/}
        is_version "$version" \
            || fail "Das neueste Release hat keine Version MAJOR.MINOR.PATCH: $location"
    fi

    # 3. Installieren aus dem Quellarchiv des Tags
    archive="$base_url/archive/refs/tags/v$version.tar.gz"
    say "Installiere k-bilder $version aus $archive"
    uv tool install --force "$archive" || fail "uv tool install ist gescheitert."

    # 4. Skill aus der neuen Version; der Pfad kommt von uv, nicht aus dem PATH,
    #    der auf ein anderes k-bilder zeigen kann.
    bin_dir=$(uv tool dir --bin) || fail "uv tool dir --bin ist gescheitert."
    program="$bin_dir/k-bilder"
    [ -x "$program" ] || fail "Nach der Installation fehlt $program."
    "$program" skill install || fail "Der Skill ließ sich nicht schreiben: $program skill install"

    # 5. Abschluss
    installed=$("$program" --version) || fail "$program --version ist gescheitert."
    say "Fertig: $installed unter $program"
    say "Skill: ${HOME}/.claude/skills/k-bilder/SKILL.md"

    case ":$original_path:" in
        *":$bin_dir:"*) ;;
        *)
            if [ "$uv_fresh" = yes ]; then
                say "Hinweis: $bin_dir ist noch nicht im PATH dieser Shell; der uv-Installer hat es in die Shell-Profile eingetragen, eine neue Shell findet k-bilder."
            else
                say "Hinweis: $bin_dir ist nicht im PATH; uv tool update-shell trägt es in die Shell-Profile ein, danach eine neue Shell öffnen."
            fi
            ;;
    esac

    found=$(PATH=$original_path; command -v k-bilder 2>/dev/null || true)
    if [ -n "$found" ] && [ "$found" != "$program" ]; then
        say "Hinweis: k-bilder im PATH ist $found, nicht das eben installierte $program."
    fi

    say "Den API-Key liest k-bilder aus OPENAI_API_KEY oder über key_command in ~/.config/k-bilder/config.toml."
}

main "$@"
