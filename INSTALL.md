# Installing FetchFX

FetchFX is a Python script that DaVinci Resolve runs from its **Workspace ▸ Scripts** menu. It uses a few free command-line tools to search and download. This guide walks through everything from a fresh Mac.

- [Requirements](#requirements)
- [Option A: install with the script (recommended)](#option-a--install-with-the-script-recommended)
- [Option B: install by hand](#option-b--install-by-hand)
- [One-time setup in Resolve](#one-time-setup-in-resolve)
- [Check that it works](#check-that-it-works)
- [Updating](#updating)
- [Uninstalling](#uninstalling)
- [Troubleshooting](#troubleshooting)

---

## Requirements

| Needed | Why | How to get it |
|---|---|---|
| **macOS** | FetchFX uses macOS tools (`afplay` for listening, `pbpaste`, Finder dialogs). | – |
| **DaVinci Resolve** 18 or newer | The host app. Tested with **Resolve Studio 21.2**. The free version should also work, since menu scripts run in both, but it hasn't been tested. | [blackmagicdesign.com](https://www.blackmagicdesign.com/products/davinciresolve) |
| **Python 3** (python.org installer) | Resolve needs a Python 3 install to run Python scripts. It looks in `/Library/Frameworks/Python.framework`. | [python.org/downloads/macos](https://www.python.org/downloads/macos/) |
| **Homebrew** | Easiest way to install the tools below. | [brew.sh](https://brew.sh) |
| **yt-dlp** | Searches YouTube and downloads the audio/video. | `brew install yt-dlp` |
| **ffmpeg** | Converts audio to 48 kHz WAV/MP3, trims, makes thumbnails. | `brew install ffmpeg` |
| **Deno** (or Node 20+) | Recent yt-dlp versions need a JavaScript runtime for YouTube. | `brew install deno` |

`curl`, `afplay` and `osascript` are built into macOS.

---

## Option A: install with the script (recommended)

1. Open **Terminal** and go to the FetchFX folder:
   ```bash
   cd ~/Desktop/job/projects/FetchFX
   ```
2. Run the installer:
   ```bash
   ./install.sh
   ```
   It will:
   - check for DaVinci Resolve and Python 3
   - check for yt-dlp, ffmpeg and a JavaScript runtime, and offer to install any that are missing with Homebrew
   - warn you if yt-dlp is out of date and offer to update it
   - copy `src/FetchFX.py` into Resolve's Scripts folder
   - remove the old **"YouTube to SFX"** script if you had the earlier version

   Add `--yes` to answer "yes" to every question automatically: `./install.sh --yes`

3. If Resolve was open, restart it once so the new menu item appears.

> If macOS says *permission denied*, make the script executable first: `chmod +x install.sh uninstall.sh`

---

## Option B: install by hand

1. Install the tools:
   ```bash
   brew install yt-dlp ffmpeg deno
   ```
2. Install Python 3 from [python.org](https://www.python.org/downloads/macos/) if you don't have it. Check with:
   ```bash
   ls /Library/Frameworks/Python.framework/Versions/
   ```
3. Copy the plugin into Resolve's Scripts folder:
   ```bash
   mkdir -p ~/Library/Application\ Support/Blackmagic\ Design/DaVinci\ Resolve/Fusion/Scripts/Utility
   cp src/FetchFX.py ~/Library/Application\ Support/Blackmagic\ Design/DaVinci\ Resolve/Fusion/Scripts/Utility/
   ```
   Scripts in the **Utility** folder show up in **Workspace ▸ Scripts** on every page.
4. Restart Resolve.

---

## One-time setup in Resolve

### 1. Pick your SFX folder
Open FetchFX. The bottom of the window shows **SFX folder: …**. FetchFX looks for a folder you've added to Resolve's Sound Library whose name contains "SFX". If it picks the wrong one, click **Change…** and choose your folder. Its sub-folders (`whoosh`, `hit`, `riser`, …) appear in the **Save to** list. Type a new name there to create a new sub-folder.

### 2. Index that folder in the Sound Library (for "Add to Sound Library")
FetchFX adds new sounds to a Sound Library that **already indexes your SFX folder**. If you've never added the folder:

1. In Resolve, open the **Sound Library** panel (Edit or Fairlight page, top-left).
2. Open the panel's **•••** options menu and add a library, choosing your SFX folder.
3. Let Resolve finish scanning it.

After that, everything FetchFX downloads into that folder shows up in Sound Library searches immediately. If the folder isn't indexed, FetchFX still saves the file and adds it to the Media Pool and timeline. It just tells you it couldn't add it to the Sound Library.

---

## Check that it works

1. **Workspace ▸ Scripts ▸ FetchFX** opens a window titled *FetchFX — YouTube → SFX*.
2. Type `whoosh sound effect` in the search box and press **Enter**. A list of results appears within a couple of seconds.
3. Click a result. The thumbnail and title show up, and the **Name** field fills in.
4. Press **▶ Listen**. After a short "Loading…", you hear it.
5. Open a project with a timeline, place the playhead somewhere and press **⬇ Download & place on timeline**. The status line turns green and lists where the file went.

---

## Updating

- **FetchFX**: pull or copy the new version, then run `./install.sh` again. Your settings are kept.
- **yt-dlp**: YouTube changes often. If downloads start failing, run:
  ```bash
  brew upgrade yt-dlp
  ```

---

## Uninstalling

```bash
./uninstall.sh
```

This removes the plugin from Resolve and asks whether to also delete FetchFX's settings and temporary files. It **never** touches your SFX folder, the sounds you downloaded, or your Resolve projects. The Sound Library entries FetchFX added stay, since they point at real files in your SFX folder.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| **FetchFX isn't in Workspace ▸ Scripts** | Restart Resolve. Check the file is at `~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/FetchFX.py`. Make sure Python 3 from python.org is installed. |
| **Clicking FetchFX does nothing** | Open **Workspace ▸ Console** and pick **Py3** to see the error. It's almost always a missing Python 3 install. |
| **"YouTube blocked it…" / downloads fail** | Run `brew upgrade yt-dlp`. Make sure Deno or Node is installed (`brew install deno`). |
| **"yt-dlp and ffmpeg are needed"** | `brew install yt-dlp ffmpeg` |
| **No sound when listening** | Check your Mac's output device and volume. Listening uses the macOS `afplay` player, not Resolve's audio output. |
| **"this SFX folder isn't indexed yet"** | Add the folder to the Sound Library once (see [One-time setup](#2-index-that-folder-in-the-sound-library-for-add-to-sound-library)). |
| **New sound isn't in the Sound Library search** | Search again in the panel. If it still doesn't appear, restart Resolve. |
| **Clip landed on a new audio track** | That's on purpose. FetchFX never overwrites clips, so if every track is busy at the playhead it adds a new stereo track. |
| **Want to start over** | Delete `~/Library/Application Support/FetchFX/settings.json`. FetchFX will detect your SFX folder again. |

Still stuck? See [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md) for how each step works under the hood.
