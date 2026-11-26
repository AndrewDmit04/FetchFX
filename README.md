# FetchFX

**YouTube → SFX for DaVinci Resolve.** Search YouTube from inside Resolve, listen to a sound, mark the part you want, and drop it straight onto your timeline. It also lands in your SFX folder, the Media Pool and Resolve's Sound Library.

> macOS only · tested with DaVinci Resolve Studio 21.2

---

## What it does

- **Search or paste**: type something like `whoosh sound effect`, or paste a YouTube link.
- **Preview first**: see the thumbnail, title, channel and length before anything is downloaded.
- **Listen**: play the audio right in the plugin, then use **Set start** / **Set end** to keep only the part you need.
- **Rename**: the file name is filled in from the video title, and you can change it.
- **One click, four places**:
  1. saved into your **SFX folder** (in the sub-folder you pick, e.g. `whoosh/`)
  2. imported into the **Media Pool** bin `SFX / <sub-folder>`
  3. placed on the **timeline at the playhead**, on the first free audio track (a new track is added if needed)
  4. added to Resolve's **Sound Library**, so it shows up in Sound Library searches right away
- **Cleans up after itself**: the temporary listening audio is deleted 2 minutes after you last played it, when you switch videos, after you download, and when you close the window.

## Quick install

```bash
cd FetchFX
./install.sh
```

The installer checks for everything FetchFX needs (Python 3, yt-dlp, ffmpeg, a JavaScript runtime), offers to install whatever is missing with Homebrew, and copies the plugin into Resolve's Scripts folder.

Then in Resolve: **Workspace ▸ Scripts ▸ FetchFX**

For the full step-by-step guide (including a manual install without the script), see **[INSTALL.md](INSTALL.md)**.

## Using it

1. Open **Workspace ▸ Scripts ▸ FetchFX**.
2. Type what you're looking for in the search box and press **Enter** (or click **Search**). You can also paste a YouTube link.
3. Click a result to preview it. Double-click it or press **▶ Listen** to hear it.
4. *(Optional)* While it plays, press **Set start** and **Set end** to grab just that part. **▶ Listen to part** plays your selection back.
5. Check the **Name**, pick a **Save to** folder and a format (**WAV**, **MP3** or **MP4 video**).
6. Press **⬇ Download & place on timeline**.

The three checkboxes (**Place at playhead**, **Add to Media Pool**, **Add to Sound Library**) and your folder and format choices are remembered between sessions.

## Where things live

| What | Location |
|---|---|
| The plugin | `~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/FetchFX.py` |
| Settings | `~/Library/Application Support/FetchFX/settings.json` |
| Temporary files (auto-deleted) | `~/Library/Caches/FetchFX/` |
| Your downloads | your SFX folder (shown at the bottom of the FetchFX window; change it with **Change…**) |
| Sound Library safety backup | `…/Resolve Project Library/Resolve Projects/SoundLib.db.before-fetchfx.bak` |

`~/Library` is hidden in Finder. Use **Go ▸ Go to Folder…** (⇧⌘G) and paste the path.

## Project layout

```
FetchFX/
├── README.md            ← you are here
├── INSTALL.md           ← full install guide + troubleshooting
├── CHANGELOG.md
├── install.sh           ← one-command installer
├── uninstall.sh         ← removes the plugin (and optionally its settings/cache)
├── src/
│   └── FetchFX.py       ← the plugin (one self-contained Python file)
└── docs/
    └── HOW-IT-WORKS.md  ← architecture and internals
```

## A note on rights

Downloading from YouTube is against YouTube's Terms of Service except where YouTube allows it. Only download audio and video you have the rights to use, such as royalty-free / "no copyright" sound effect channels, your own uploads, or material you've licensed.
