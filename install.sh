#!/bin/bash
# FetchFX installer (macOS)
#   ./install.sh          ask before installing anything
#   ./install.sh --yes    answer "yes" to every question
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$HERE/src/FetchFX.py"
SCRIPTS_DIR="$HOME/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility"
OLD_SCRIPT="$SCRIPTS_DIR/YouTube to SFX.py"
MIN_YTDLP="2025.11.12"   # first yt-dlp release with the JavaScript-runtime support YouTube now needs

ASSUME_YES=0
case "${1:-}" in -y|--yes) ASSUME_YES=1 ;; esac

bold() { printf "\n\033[1m%s\033[0m\n" "$*"; }
ok()   { printf "  \033[32m✓\033[0m %s\n" "$*"; }
warn() { printf "  \033[33m!\033[0m %s\n" "$*"; }
err()  { printf "  \033[31m✗\033[0m %s\n" "$*"; }
ask()  {
    if [[ $ASSUME_YES == 1 ]]; then return 0; fi
    local reply
    read -r -p "    $1 [y/N] " reply
    [[ "$reply" =~ ^[Yy]$ ]]
}

[[ "$(uname)" == "Darwin" ]] || { err "FetchFX only runs on macOS."; exit 1; }
[[ -f "$SRC" ]] || { err "Can't find src/FetchFX.py. Run this script from the FetchFX folder."; exit 1; }

# Homebrew's folders aren't always on PATH in a fresh Terminal.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
for d in /opt/homebrew/opt/node*/bin /usr/local/opt/node*/bin "$HOME/.deno/bin"; do
    if [[ -d "$d" ]]; then PATH="$PATH:$d"; fi
done

printf "\033[1mFetchFX installer\033[0m  (YouTube → SFX for DaVinci Resolve)\n"

# ---------------------------------------------------------------- 1. Resolve
bold "1. DaVinci Resolve"
if ls -d /Applications/DaVinci\ Resolve* >/dev/null 2>&1; then
    ok "DaVinci Resolve found"
else
    warn "DaVinci Resolve wasn't found in /Applications. Install it first (or ignore this if it lives somewhere else)."
fi

# ---------------------------------------------------------------- 2. Python
bold "2. Python 3 (Resolve uses it to run FetchFX)"
versions=""
for v in /Library/Frameworks/Python.framework/Versions/3.*; do
    if [[ -d "$v" ]]; then versions+="$(basename "$v") "; fi
done
if [[ -n "$versions" ]]; then
    ok "Python found: $versions"
else
    warn "No python.org Python 3 found. Resolve needs it to run Python scripts."
    warn "Install it from https://www.python.org/downloads/macos/ and restart Resolve."
fi

# ---------------------------------------------------------------- 3. Tools
bold "3. Download tools"
BREW="$(command -v brew || true)"
missing=()
for tool in yt-dlp ffmpeg; do
    if command -v "$tool" >/dev/null 2>&1; then
        ok "$tool found ($(command -v "$tool"))"
    else
        err "$tool is missing"
        missing+=("$tool")
    fi
done
if command -v deno >/dev/null 2>&1; then
    ok "JavaScript runtime found: deno"
elif command -v node >/dev/null 2>&1; then
    ok "JavaScript runtime found: node $(node --version 2>/dev/null)"
else
    err "no JavaScript runtime (yt-dlp needs one for YouTube)"
    missing+=("deno")
fi

if (( ${#missing[@]} )); then
    if [[ -n "$BREW" ]]; then
        if ask "Install ${missing[*]} with Homebrew now?"; then
            brew install "${missing[@]}"
            ok "installed ${missing[*]}"
        else
            warn "Skipped. Install later with:  brew install ${missing[*]}"
        fi
    else
        err "Homebrew isn't installed. Get it from https://brew.sh, then run:  brew install ${missing[*]}"
    fi
fi

if command -v yt-dlp >/dev/null 2>&1; then
    ver="$(yt-dlp --version 2>/dev/null || echo 0)"
    if [[ "$ver" < "$MIN_YTDLP" ]]; then
        warn "yt-dlp $ver is older than $MIN_YTDLP. YouTube downloads may fail with it."
        if [[ -n "$BREW" ]] && ask "Update yt-dlp now (brew upgrade yt-dlp)?"; then
            brew upgrade yt-dlp || warn "Update failed. Try again later with:  brew upgrade yt-dlp"
            ok "yt-dlp is now $(yt-dlp --version 2>/dev/null)"
        fi
    else
        ok "yt-dlp $ver is recent enough"
    fi
fi

# ---------------------------------------------------------------- 4. Plugin
bold "4. Install the plugin"
mkdir -p "$SCRIPTS_DIR"
cp "$SRC" "$SCRIPTS_DIR/FetchFX.py"
ok "Copied to: $SCRIPTS_DIR/FetchFX.py"
if [[ -f "$OLD_SCRIPT" ]]; then
    rm -f "$OLD_SCRIPT"
    ok "Removed the old \"YouTube to SFX\" script (FetchFX replaces it)"
fi

bold "Done!"
echo "  In DaVinci Resolve open:  Workspace ▸ Scripts ▸ FetchFX"
echo "  If it isn't listed yet, restart Resolve."
echo "  First time? See INSTALL.md → \"One-time setup in Resolve\"."
