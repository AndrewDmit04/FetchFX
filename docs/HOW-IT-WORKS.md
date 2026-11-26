# How FetchFX works

FetchFX is one self-contained Python file, `src/FetchFX.py`. DaVinci Resolve runs it from **Workspace ▸ Scripts**, using the Python 3 install on the Mac. Everything runs locally: there is no server and no account.

## The pieces

| Piece | Used for |
|---|---|
| **Resolve scripting API** (`resolve`, `bmd` globals) | Media Pool import, timeline placement, reading the playhead |
| **Fusion UIManager** (`fusion.UIManager`, `bmd.UIDispatcher`) | The FetchFX window: search box, results list, preview card, buttons |
| **yt-dlp** | YouTube search, looking up a link, fetching the listening copy, the final download |
| **ffmpeg / ffprobe** | Converting to 48 kHz stereo WAV/MP3, trimming, resizing thumbnails, reading audio info |
| **curl** (built into macOS) | Fetching thumbnails |
| **afplay** (built into macOS) | Playing the listening copy |
| **SQLite** (Python's `sqlite3`) | Adding entries to Resolve's Sound Library database |

## Flow

```
search words ──► yt-dlp "ytsearch20:…" (--flat-playlist)  ──► results list
link         ──► yt-dlp --skip-download --print {id,title,…} ──► preview card

pick a result ─► curl thumbnail → ffmpeg 512×288 PNG ─────────► preview card
▶ Listen      ─► yt-dlp bestaudio → m4a in ~/Library/Caches/FetchFX/previews
               └► afplay (Set start / Set end read the playback clock)

⬇ Download    ─► yt-dlp -x → ffmpeg 48 kHz stereo WAV/MP3 (or MP4), into a temp job folder
               ├► moved into  <SFX folder>/<sub-folder>/<Name>.wav   (never overwrites: "Name 2.wav")
               ├► MediaPool.ImportMedia  → bin  SFX/<sub-folder>
               ├► MediaPool.AppendToTimeline at the playhead, first free track
               └► SoundLib.db  +1 FLAssetBaseFile, +1 FLAssetBaseClip
```

### Keeping the window responsive
Every external tool runs as a child process. The window never waits on one. A UI timer, every 150 ms, reads whatever output is ready (non-blocking pipes), updates progress, and calls a completion handler when the process exits. The same tick updates the playback clock and notices when you click a different result.

### Placing on the timeline
1. Read the playhead with `Timeline.GetCurrentTimecode()` and convert it to a frame number. This handles drop-frame rates like 29.97 and 59.94 DF.
2. Find the first unlocked audio track whose format matches (stereo) and has nothing between the playhead and the end of the new clip. If none is free, add a new stereo track.
3. Call `MediaPool.AppendToTimeline([{mediaPoolItem, mediaType: 2, trackIndex, recordFrame}])`. In video mode, the video and audio halves are placed separately and then linked.
4. Put the playhead back where it was. Resolve moves it to the end of the new clip.

### Adding to the Sound Library
Resolve's scripting API has no Sound Library functions. The Sound Library is a SQLite database, `SoundLib.db`, inside the Resolve project library folder:

- `FLAssetBaseContainer`: one row per indexed folder (`path` = the folder)
- `FLAssetBaseFile`: one row per audio file (`path` relative to the container, `sample_rate`, `channel_count`, `duration` in samples, `bit_depth` code 1 = 16-bit, 2 = 24-bit, 3 = float/compressed, `filetype` 0 = WAV, 1 = MP3)
- `FLAssetBaseClip`: one row per clip that points at a file (`name`, `duration`, `ed_stop` = duration, `track` = channel count)

FetchFX finds the container whose folder holds the new file and inserts one file row and one clip row in a single transaction. Before its first write, it saves a one-time backup next to the database (`SoundLib.db.before-fetchfx.bak`). If the file is already listed, nothing is written.

> ⚠️ This database layout isn't documented by Blackmagic. It was read from Resolve 21.2 and could change in a future version. If a Resolve update breaks it, FetchFX reports a Sound Library error and still saves, imports and places the clip.

### Temporary files
Everything temporary lives in `~/Library/Caches/FetchFX/`:

| Folder | What | Deleted when |
|---|---|---|
| `previews/` | listening copies (`<video id>.m4a`) | 2 min after last play · switching videos · after the real download · closing the window · next launch |
| `thumbs/` | preview thumbnails | closing the window · next launch |
| `job-…/` | a download in progress | as soon as the finished file is moved into your SFX folder |

For long videos (over 10 minutes), only the first 10 minutes are fetched for listening.

## Settings

`~/Library/Application Support/FetchFX/settings.json` stores the SFX folder, last sub-folder, format and the three checkboxes. On first run, FetchFX reads the settings of the earlier "YouTube to SFX" version if they exist.

## Developing

- The file runs from Resolve's menu as-is. To load it without opening the window (for testing), set `_FETCHFX_NO_RUN = True` in the globals before `exec`, then create `FetchFX()` yourself.
- UIManager tips learned the hard way:
  - **Don't put icons on tree (list) items.** Reading back an item's `Icon` crashes Resolve 21.2. FetchFX shows the thumbnail only in the preview card, as an `<img>` inside a label.
  - **Widgets only send their default event** (`TextChanged` for a LineEdit, `Clicked` for a Button, `CurrentIndexChanged` for a ComboBox). Anything else, like `ReturnPressed`, `EditingFinished` or a Tree's `ItemDoubleClicked`, must be switched on with `"Events": {"ReturnPressed": True, …}` in the widget's attributes, or it silently never fires.
  - `ui.QueueEvent(widget, "EventName", {})` returns `True` only if that event is switched on for the widget. It's a handy way to test wiring without clicking.
  - Events fired by changing a widget from code are delivered later, inside `RunLoop()`, not immediately.
  - Unknown attributes on UI proxies come back as `None` instead of raising an error.
- Resolve's own Python logs: **Workspace ▸ Console ▸ Py3**.
