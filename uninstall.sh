#!/bin/bash
# FetchFX uninstaller (macOS)
# Removes the plugin from DaVinci Resolve. Optionally removes FetchFX's settings and temp files.
# Never touches your SFX folder, your downloaded sounds or your Resolve projects.
set -euo pipefail

SCRIPTS_DIR="$HOME/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility"
SETTINGS_DIR="$HOME/Library/Application Support/FetchFX"
CACHE_DIR="$HOME/Library/Caches/FetchFX"
LEGACY_SETTINGS_DIR="$HOME/Library/Application Support/YouTube to SFX"
LEGACY_CACHE_DIR="$HOME/Library/Caches/YouTubeToSFX"

ok()  { printf "  \033[32m✓\033[0m %s\n" "$*"; }
ask() { local r; read -r -p "  $1 [y/N] " r; [[ "$r" =~ ^[Yy]$ ]]; }

printf "\033[1mFetchFX uninstaller\033[0m\n"

removed=0
for f in "$SCRIPTS_DIR/FetchFX.py" "$SCRIPTS_DIR/YouTube to SFX.py"; do
    if [[ -f "$f" ]]; then rm -f "$f"; ok "Removed $(basename "$f") from Resolve's Scripts menu"; removed=1; fi
done
[[ $removed == 1 ]] || ok "The plugin wasn't installed"

# Temp files are always safe to remove.
rm -rf "$CACHE_DIR" "$LEGACY_CACHE_DIR"
ok "Removed temporary files"

if [[ -d "$SETTINGS_DIR" || -d "$LEGACY_SETTINGS_DIR" ]]; then
    if ask "Also delete FetchFX's settings (your SFX folder choice, last options)?"; then
        rm -rf "$SETTINGS_DIR" "$LEGACY_SETTINGS_DIR"
        ok "Removed settings"
    fi
fi

echo
echo "  Your SFX folder, downloaded sounds and Resolve projects were not touched."
echo "  Restart Resolve to refresh the Scripts menu."
