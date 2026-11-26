# Changelog

## 1.0.1
- **Enter searches.** Pressing Enter in the search box now runs the search (or loads a pasted link), and the status line reminds you to press Enter while you type. Typing new words and clicking away also searches.
  - The cause: Resolve's UIManager only sends a widget's *default* event (`TextChanged` for a text box) unless the others are switched on with the `Events` attribute, so `ReturnPressed` never reached FetchFX.
- **Double-click a result to listen** now works as well (same cause). Selection changes also respond instantly.
- Enter in the **Name** box no longer starts a download. Use the **Download** button, so a habitual Enter never grabs the wrong thing.

## 1.0.0: first release as FetchFX

Renamed from the working title **"YouTube to SFX"**. The installer removes the old script, and settings carry over automatically.

### Features
- **Search YouTube** from inside Resolve (up to 20 results), or paste a link.
- **Preview card** with thumbnail, title, channel and length, shown before anything is downloaded.
- **Listen** to a result, with a playback clock and **Set start / Set end** to keep only the part you want. **Listen to part** plays the selection back.
- **Editable name**, filled in from the video title.
- **Formats:** WAV (48 kHz stereo), MP3, or MP4 video (H.264 preferred so Resolve can decode it).
- **One click does it all:** saves into your SFX folder (sub-folder of your choice), imports into the Media Pool bin `SFX/<sub-folder>`, places the clip at the playhead on the first free track (adding a track if needed, never overwriting), and adds it to Resolve's Sound Library.
- **Automatic cleanup** of temporary listening audio and thumbnails.
- Remembers your SFX folder, sub-folder, format and options.
- Plain-language error messages (for example "YouTube blocked it… run `brew upgrade yt-dlp`").

### Under the hood
- Non-blocking process handling, so the window stays responsive during searches and downloads.
- Drop-frame-aware playhead → frame conversion (29.97 / 59.94 DF).
- One-time `SoundLib.db` backup before the first Sound Library write.
- Results list uses text only. Icons on list items crash Resolve 21.2's UI layer.
