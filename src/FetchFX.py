#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FetchFX  -  YouTube to SFX for DaVinci Resolve (macOS)

Open it from:  Workspace > Scripts > FetchFX

Search YouTube (or paste a link), pick a result, listen to it, mark the part you
want, rename it, then download it. The plugin
  1. saves it into your SFX folder (in the sub-folder you pick)
  2. imports it into the Media Pool bin  SFX / <sub-folder>
  3. drops it on the current timeline at the playhead, on the first free track
  4. registers it in Resolve's Sound Library (the library that indexes your SFX folder)

Requirements: yt-dlp + ffmpeg (Homebrew: brew install yt-dlp ffmpeg). See INSTALL.md.
Only download audio/video you have the rights to use.
"""

__version__ = "1.0.1"

import glob
import html
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import time
import uuid
from urllib.parse import quote

APP_NAME = "FetchFX"
WIN_ID = "FetchFXWin"
TIMER_ID = "FetchFXTick"
DEBOUNCE_ID = "FetchFXDebounce"
AFPLAY = "/usr/bin/afplay"

HOME = os.path.expanduser("~")
SUPPORT_DIR = os.path.join(HOME, "Library", "Application Support", APP_NAME)
SETTINGS_PATH = os.path.join(SUPPORT_DIR, "settings.json")
CACHE_DIR = os.path.join(HOME, "Library", "Caches", "FetchFX")   # no spaces: used in <img src>
# where earlier versions (named "YouTube to SFX") kept their settings and temp files
LEGACY_SETTINGS_PATH = os.path.join(HOME, "Library", "Application Support", "YouTube to SFX",
                                    "settings.json")
LEGACY_CACHE_DIR = os.path.join(HOME, "Library", "Caches", "YouTubeToSFX")
THUMB_DIR = os.path.join(CACHE_DIR, "thumbs")
PREVIEW_DIR = os.path.join(CACHE_DIR, "previews")
SEARCH_COUNT = 20
PREVIEW_MAX_SECONDS = 600      # longer videos: only the first 10 minutes are fetched for listening
PREVIEW_IDLE_SECONDS = 120     # a listening copy is deleted 2 minutes after you last played it
RESOLVE_LIB_ROOT = os.path.join(
    HOME, "Library", "Application Support", "Blackmagic Design",
    "DaVinci Resolve", "Resolve Project Library")

EXTRA_BIN_DIRS = ["/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin",
                  os.path.join(HOME, ".deno", "bin"), os.path.join(HOME, ".local", "bin")]
MEDIA_EXTS = (".wav", ".mp3", ".m4a", ".aac", ".flac", ".opus", ".ogg",
              ".mp4", ".mov", ".mkv", ".webm")
ROOT_CATEGORY = "SFX (main folder)"
MODES = [
    ("wav", "Sound  \u2022  WAV"),
    ("mp3", "Sound  \u2022  MP3"),
    ("mp4", "Video  \u2022  MP4"),
]
THUMB_W, THUMB_H = 256, 144
MIN_JS_RUNTIME_VERSION = (2025, 11, 12)   # yt-dlp release that added --js-runtimes


# --------------------------------------------------------------------------
# Resolve / Fusion handles
# --------------------------------------------------------------------------

def get_resolve():
    g = globals()
    if g.get("resolve"):
        return g["resolve"]
    if g.get("app"):
        try:
            return g["app"].GetResolve()
        except Exception:
            pass
    import DaVinciResolveScript as dvr  # external / fallback
    return dvr.scriptapp("Resolve")


def get_bmd():
    g = globals()
    if g.get("bmd"):
        return g["bmd"]
    import DaVinciResolveScript as dvr
    return dvr


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def load_settings():
    for path in (SETTINGS_PATH, LEGACY_SETTINGS_PATH):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_settings(data):
    try:
        os.makedirs(SUPPORT_DIR, exist_ok=True)
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def node_candidates():
    found = []
    for pat in ("/opt/homebrew/opt/node*/bin/node", "/usr/local/opt/node*/bin/node",
                os.path.join(HOME, ".nvm", "versions", "node", "*", "bin", "node")):
        found.extend(sorted(glob.glob(pat), reverse=True))
    return found


def tool_env():
    env = dict(os.environ)
    dirs = list(EXTRA_BIN_DIRS) + [os.path.dirname(p) for p in node_candidates()]
    dirs += env.get("PATH", "").split(os.pathsep) + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    seen, clean = set(), []
    for d in dirs:
        if d and d not in seen:
            seen.add(d)
            clean.append(d)
    env["PATH"] = os.pathsep.join(clean)
    env["PYTHONIOENCODING"] = "utf-8"
    # Resolve's embedded Python sets these; they break Homebrew's Python-based yt-dlp.
    for k in ("PYTHONHOME", "PYTHONPATH", "PYTHONEXECUTABLE"):
        env.pop(k, None)
    return env


def find_tool(name):
    for d in EXTRA_BIN_DIRS + tool_env()["PATH"].split(os.pathsep):
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def find_node():
    p = find_tool("node")
    if p:
        return p
    for c in node_candidates():
        if os.access(c, os.X_OK):
            return c
    return None


def run_quick(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env=tool_env(), stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return -1, str(e)


def ytdlp_version(ytdlp):
    rc, out = run_quick([ytdlp, "--version"])
    m = re.search(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", out or "")
    return tuple(int(x) for x in m.groups()) if m else None


def sanitize_name(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", name or "")
    name = re.sub(r"\s+", " ", name).strip().strip(".")
    return name[:120]


def unique_path(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists("%s %d%s" % (base, n, ext)):
        n += 1
    return "%s %d%s" % (base, n, ext)


def pretty_path(p):
    return p.replace(HOME, "~", 1) if p.startswith(HOME) else p


TRIM_RE = re.compile(r"^\d+(:\d{1,2}){0,2}(\.\d+)?$")


def tc_to_frames(tc, fps, drop):
    parts = [int(x) for x in re.split(r"[:;.,]", tc.strip()) if x != ""]
    while len(parts) < 4:
        parts.insert(0, 0)
    h, m, s, f = parts[-4:]
    nom = int(round(fps))
    frames = (h * 3600 + m * 60 + s) * nom + f
    if drop and nom in (30, 60):
        d = 2 if nom == 30 else 4
        total_min = 60 * h + m
        frames -= d * (total_min - total_min // 10)
    return frames


def frames_to_tc(frames, fps):
    nom = max(1, int(round(fps)))
    f = int(frames) % nom
    s = int(frames) // nom
    return "%02d:%02d:%02d:%02d" % (s // 3600, (s // 60) % 60, s % 60, f)


def probe_media(path):
    """Returns dict(rate, channels, bits, duration, samples, has_video) or None."""
    ffprobe = find_tool("ffprobe")
    if not ffprobe:
        return None
    rc, out = run_quick([ffprobe, "-v", "error", "-show_entries",
                         "stream=codec_type,sample_rate,channels,bits_per_sample,"
                         "bits_per_raw_sample,sample_fmt,duration,duration_ts,time_base"
                         ":format=duration", "-of", "json", path], timeout=30)
    try:
        data = json.loads(out[out.index("{"):])
    except Exception:
        return None
    streams = data.get("streams", [])
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    has_video = any(s.get("codec_type") == "video" for s in streams)
    fmt_dur = float(data.get("format", {}).get("duration") or 0)
    if not audio:
        return {"rate": 48000, "channels": 2, "bits": 0, "duration": fmt_dur,
                "samples": 0, "has_video": has_video}
    rate = int(audio.get("sample_rate") or 48000)
    ch = int(audio.get("channels") or 2)
    bits = int(audio.get("bits_per_sample") or 0) or int(audio.get("bits_per_raw_sample") or 0)
    if not bits:
        sf = audio.get("sample_fmt", "")
        bits = 16 if sf.startswith("s16") else (32 if sf else 0)
    dur = float(audio.get("duration") or fmt_dur or 0)
    samples = int(round(dur * rate))
    if audio.get("time_base") == "1/%d" % rate and audio.get("duration_ts"):
        samples = int(audio["duration_ts"])
    return {"rate": rate, "channels": ch, "bits": bits, "duration": dur or fmt_dur,
            "samples": samples, "has_video": has_video}


# --------------------------------------------------------------------------
# Resolve Sound Library (SoundLib.db inside the project library)
# --------------------------------------------------------------------------

def soundlib_containers():
    """[(db_path, container_id, folder_path)] for every indexed Sound Library folder."""
    out = []
    for db in glob.glob(os.path.join(RESOLVE_LIB_ROOT, "**", "SoundLib.db"), recursive=True):
        try:
            con = sqlite3.connect("file:%s?mode=ro" % quote(db), uri=True, timeout=5)
            for cid, cpath in con.execute(
                    'SELECT "FLAssetBaseContainer_id", "path" FROM "FLAssetBaseContainer"'):
                if cpath:
                    out.append((db, cid, cpath))
            con.close()
        except Exception:
            pass
    return out


def backup_soundlib(db):
    """One-time safety copy of the Sound Library database before FetchFX first writes to it."""
    bak = db + ".before-fetchfx.bak"
    if os.path.exists(bak) or os.path.exists(db + ".before-youtube-to-sfx.bak"):
        return
    try:
        src = sqlite3.connect(db, timeout=10)
        dst = sqlite3.connect(bak)
        src.backup(dst)
        dst.close()
        src.close()
    except Exception:
        pass


def soundlib_add(path, description=""):
    """Registers an audio file that lives inside an indexed Sound Library folder."""
    real = os.path.realpath(path)
    ext = os.path.splitext(real)[1].lower()
    if ext not in (".wav", ".mp3"):
        return False, "Sound Library: only WAV/MP3 files are indexed"
    matches = []
    for db, cid, cpath in soundlib_containers():
        root = os.path.realpath(cpath).rstrip(os.sep)
        if real.startswith(root + os.sep):
            matches.append((len(root), db, cid, root))
    if not matches:
        return False, ("Sound Library: this SFX folder isn't indexed yet. In the Sound "
                       "Library panel use the ... menu > Add Library and pick the folder once.")
    matches.sort(reverse=True)
    _, db, cid, root = matches[0]
    rel = os.path.relpath(real, root)
    info = probe_media(real)
    if not info or not info["samples"]:
        return False, "Sound Library: couldn't read the audio file info"
    filetype = 1 if ext == ".mp3" else 0
    if ext == ".mp3":
        bitcode = 3
    else:
        bitcode = {16: 1, 24: 2}.get(info["bits"], 3)
    backup_soundlib(db)
    con = sqlite3.connect(db, timeout=15)
    try:
        cur = con.cursor()
        cur.execute("BEGIN IMMEDIATE")
        if cur.execute('SELECT 1 FROM "FLAssetBaseFile" WHERE "container_cookie"=? AND "path"=?',
                       (cid, rel)).fetchone():
            con.rollback()
            return True, "already in Sound Library"
        file_id, clip_id = str(uuid.uuid4()), str(uuid.uuid4())
        fname = os.path.basename(real)
        name = os.path.splitext(fname)[0]
        samples = int(info["samples"])
        cur.execute(
            'INSERT INTO "FLAssetBaseFile" ("FLAssetBaseFile_id","DbType","filename","cookie",'
            '"filetype","sample_rate","frame_rate","duration","channel_count","bit_depth",'
            '"container_cookie","path","file_comment") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (file_id, "FLAssetBaseFile", fname, 0, filetype, info["rate"], 0, float(samples),
             info["channels"], bitcode, cid, rel, ""))
        cur.execute(
            'INSERT INTO "FLAssetBaseClip" ("FLAssetBaseClip_id","DbType","name","filename",'
            '"file_cookie","track","category","duration","clip_type","description","user1",'
            '"user2","user3","user4","ed_stop","ed_text","StarRating") '
            'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (clip_id, "FLAssetBaseClip", name[:255], fname[:255], file_id, info["channels"], "",
             float(samples), filetype, (description or "")[:255], "", "", "", "", samples, "", 0))
        con.commit()
        return True, "added to Sound Library"
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        return False, "Sound Library error: %s" % e
    finally:
        con.close()


# --------------------------------------------------------------------------
# Media Pool + timeline
# --------------------------------------------------------------------------

def get_or_make_bin(mp, parent, name):
    for f in parent.GetSubFolderList() or []:
        if f.GetName() == name:
            return f
    return mp.AddSubFolder(parent, name)


def import_clip(mp, path, category, use_sfx_bin):
    real = os.path.realpath(path)
    target = mp.GetCurrentFolder() or mp.GetRootFolder()
    if use_sfx_bin:
        root = mp.GetRootFolder()
        sfx_bin = get_or_make_bin(mp, root, "SFX") or root
        target = (get_or_make_bin(mp, sfx_bin, category) if category else sfx_bin) or sfx_bin
    for clip in target.GetClipList() or []:
        try:
            if os.path.realpath(clip.GetClipProperty("File Path") or "") == real:
                return clip, target
        except Exception:
            pass
    previous = mp.GetCurrentFolder()
    mp.SetCurrentFolder(target)
    items = mp.ImportMedia([path]) or []
    if previous:
        mp.SetCurrentFolder(previous)
    return (items[0] if items else None), target


def find_free_track(tl, kind, start, end, subtype=None):
    for i in range(1, (tl.GetTrackCount(kind) or 0) + 1):
        try:
            if tl.GetIsTrackLocked(kind, i):
                continue
        except Exception:
            pass
        if kind == "audio" and subtype:
            try:
                if (tl.GetTrackSubType("audio", i) or "").lower() != subtype:
                    continue
            except Exception:
                pass
        busy = False
        for it in tl.GetItemListInTrack(kind, i) or []:
            if it.GetStart() < end and it.GetEnd() > start:
                busy = True
                break
        if not busy:
            return i
    ok = tl.AddTrack(kind, subtype) if (kind == "audio" and subtype) else tl.AddTrack(kind)
    return tl.GetTrackCount(kind) if ok else None


def place_on_timeline(project, mp, item, duration_s, channels, with_video):
    tl = project.GetCurrentTimeline()
    if not tl:
        names = set()
        for i in range(1, (project.GetTimelineCount() or 0) + 1):
            t = project.GetTimelineByIndex(i)
            if t:
                names.add(t.GetName())
        name, n = "SFX Timeline", 2
        while name in names:
            name, n = "SFX Timeline %d" % n, n + 1
        tl = mp.CreateEmptyTimeline(name)
        if not tl:
            return None, "couldn't create a timeline"
        project.SetCurrentTimeline(tl)
    try:
        fps = float(str(tl.GetSetting("timelineFrameRate")).split()[0])
    except Exception:
        fps = 24.0
    cur_tc = tl.GetCurrentTimecode() or ""
    drop = (";" in cur_tc) or \
        str(tl.GetSetting("timelineDropFrameTimecode")).strip().lower() in ("1", "true")
    rec = tc_to_frames(cur_tc or "00:00:00:00", fps, drop)
    if rec < tl.GetStartFrame():
        rec, cur_tc = tl.GetStartFrame(), ""
    end = rec + max(1, int(math.ceil(duration_s * fps)))
    subtype = {1: "mono", 2: "stereo", 6: "5.1"}.get(channels, "stereo")
    a_idx = find_free_track(tl, "audio", rec, end, subtype)
    infos, where = [], []
    if with_video:
        v_idx = find_free_track(tl, "video", rec, end)
        infos.append({"mediaPoolItem": item, "mediaType": 1, "trackIndex": v_idx, "recordFrame": rec})
        where.append("V%s" % v_idx)
    infos.append({"mediaPoolItem": item, "mediaType": 2, "trackIndex": a_idx, "recordFrame": rec})
    where.append("A%s" % a_idx)
    placed = mp.AppendToTimeline(infos) or []
    if cur_tc:
        try:
            tl.SetCurrentTimecode(cur_tc)   # Resolve moves the playhead; put it back
        except Exception:
            pass
    if not placed:
        return None, "Resolve refused to place the clip on the timeline"
    if with_video and len(placed) > 1:
        try:
            tl.SetClipsLinked(placed, True)
        except Exception:
            pass
    return placed, "%s at %s on '%s'" % ("+".join(where), cur_tc or tl.GetStartTimecode(),
                                         tl.GetName())


# --------------------------------------------------------------------------
# The window
# --------------------------------------------------------------------------

def fmt_duration(sec):
    try:
        sec = int(round(float(sec)))
    except Exception:
        return ""
    if sec <= 0:
        return ""
    h, m, s = sec // 3600, (sec // 60) % 60, sec % 60
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


def fmt_mark(sec):
    """Seconds -> '1:02.5' (the format the trim fields accept)."""
    sec = max(0.0, float(sec))
    m = int(sec // 60)
    s = sec - m * 60
    return "%d:%04.1f" % (m, s)


def parse_time(text):
    """'1:02.5' / '62.5' / '0:01:02' -> seconds, or None."""
    text = (text or "").strip()
    if not text or not TRIM_RE.match(text):
        return None
    total = 0.0
    for part in text.split(":"):
        total = total * 60 + float(part)
    return total


def friendly_error(lines):
    """Turns yt-dlp output into one short sentence a person can act on."""
    low = "\n".join(lines[-60:]).lower()
    if "unsupported url" in low or "is not a valid url" in low:
        return "That doesn't look like a video link."
    if "private video" in low:
        return "This video is private."
    if "confirm your age" in low or "age-restricted" in low or "age restricted" in low:
        return "This video is age-restricted, so it can't be downloaded."
    if ("unable to download webpage" in low or "nodename nor servname" in low
            or "timed out" in low or "network is unreachable" in low):
        return "Couldn't reach the site. Check your internet connection."
    if ("http error 403" in low or "challenge" in low or "javascript runtime" in low
            or "requested format is not available" in low or "sign in to confirm" in low):
        return ("YouTube blocked it. This usually means yt-dlp is out of date "
                "(run  brew upgrade yt-dlp  in Terminal).")
    if "video unavailable" in low or "this video is not available" in low:
        return "This video isn't available."
    errs = [l for l in lines if l.startswith("ERROR:")]
    if errs:
        msg = re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?([\w-]{6,}:\s*)?", "", errs[-1]).strip()
        return (msg[:160] + "…") if len(msg) > 160 else msg
    return "Something went wrong."


class Proc(object):
    """A child process whose output is read without blocking, polled by the UI timer."""

    def __init__(self, cmd, kind, on_done, on_line=None):
        self.kind, self.on_done, self.on_line = kind, on_done, on_line
        self.lines, self.buf = [], b""
        self.p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, env=tool_env(), cwd=CACHE_DIR)
        os.set_blocking(self.p.stdout.fileno(), False)

    def pump(self):
        """Reads what is available. Returns True once the process has finished."""
        eof = False
        while True:
            try:
                chunk = os.read(self.p.stdout.fileno(), 65536)
            except BlockingIOError:
                break
            except (OSError, ValueError):
                eof = True
                break
            if not chunk:
                eof = True
                break
            self.buf += chunk
        parts = re.split(rb"[\r\n]", self.buf)
        self.buf = parts.pop()
        for part in parts:
            self._line(part)
        if eof and self.p.poll() is not None:
            if self.buf.strip():
                self._line(self.buf)
            self.buf = b""
            try:
                self.p.stdout.close()
            except Exception:
                pass
            return True
        return False

    def _line(self, raw):
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            return
        self.lines.append(line)
        del self.lines[:-400]
        if self.on_line:
            self.on_line(line)

    def kill(self):
        try:
            self.p.kill()
            self.p.wait(timeout=2)
        except Exception:
            pass
        try:
            self.p.stdout.close()
        except Exception:
            pass


BTN_CSS = ("QPushButton { background-color: #2f6fd0; color: white; font-size: 14px; "
           "font-weight: bold; border: none; border-radius: 6px; padding: 6px; }"
           "QPushButton:hover { background-color: #3b7ce3; }"
           "QPushButton:disabled { background-color: #3a3a3a; color: #8a8a8a; }")
LISTEN_CSS = ("QPushButton { background-color: #3d3d3d; color: #f0f0f0; font-weight: bold; "
              "border: none; border-radius: 5px; padding: 5px 14px; }"
              "QPushButton:hover { background-color: #4a4a4a; }"
              "QPushButton:disabled { color: #777; }")
SMALL_BTN_CSS = ("QPushButton { padding: 3px 10px; border-radius: 4px; }"
                 "QPushButton:disabled { color: #666; }")
THUMB_CSS = "QLabel { background-color: #1b1b1b; color: #6f6f6f; border-radius: 6px; }"
STATUS_COLORS = {"ok": "#62c27b", "error": "#e5756f", "muted": "#9a9a9a", "info": "#d0d0d0"}
COLS = [("#", 30), ("Title", 330), ("Channel", 150), ("Length", 60)]


class FetchFX(object):

    def __init__(self):
        self.resolve = get_resolve()
        self.fusion = self.resolve.Fusion()
        self.ui = self.fusion.UIManager
        self.disp = get_bmd().UIDispatcher(self.ui)
        self.settings = load_settings()
        self.procs = []             # running Proc objects
        self.results = []           # search results (dicts)
        self.selected_idx = -1
        self.info = None            # data for the video in the preview card
        self.target_url = ""        # the video that Listen / Download act on
        self.auto_name = ""         # the name we filled in (so we know if the user changed it)
        self.downloading = False
        self.player = None          # afplay process
        self.play_started = 0.0
        self.play_offset = 0.0
        self.pending_play = False   # play as soon as the preview audio arrives
        self.preview_files = {}     # video key -> (audio file, is_partial)
        self.preview_used = {}      # video key -> when it was last played
        self._ticks = 0
        self.last_query = ""        # the text the last search / link lookup was run for
        self.last_enter = ("", 0.0)  # (text, time) of the last Enter, to ignore double events
        self._js_flags = None
        self._ui_cache = {}
        if not self.settings.get("sfx_folder") or not os.path.isdir(self.settings["sfx_folder"]):
            self.settings["sfx_folder"] = self.guess_sfx_folder()

    # ---- setup -----------------------------------------------------------------
    @staticmethod
    def guess_sfx_folder():
        for _, _, cpath in soundlib_containers():
            if os.path.isdir(cpath) and "sfx" in cpath.lower():
                return cpath
        for c in (os.path.join(HOME, "Desktop", "editing", "SFX"),
                  os.path.join(HOME, "Desktop", "SFX"), os.path.join(HOME, "Movies", "SFX"),
                  os.path.join(HOME, "Music", "SFX")):
            if os.path.isdir(c):
                return c
        for _, _, cpath in soundlib_containers():
            if os.path.isdir(cpath):
                return cpath
        return os.path.join(HOME, "Movies", "SFX")

    def build(self):
        ui = self.ui
        lbl = [70, 0]
        muted = "QLabel { color: #8c8c8c; }"
        self.win = self.disp.AddWindow(
            {"ID": WIN_ID, "WindowTitle": "FetchFX  \u2014  YouTube \u2192 SFX", "Geometry": [300, 80, 660, 800]},
            ui.VGroup({"Spacing": 9}, [
                ui.HGroup({"Weight": 0}, [
                    # UIManager widgets only report their default event (TextChanged for a
                    # LineEdit) unless the others are switched on with "Events".
                    ui.LineEdit({"ID": "Query", "Weight": 1,
                                 "Events": {"TextChanged": True, "ReturnPressed": True,
                                            "EditingFinished": True},
                                 "PlaceholderText": "Search YouTube (e.g. “whoosh sound effect”) and press Enter, or paste a link",
                                 "StyleSheet": "QLineEdit { padding: 6px; font-size: 13px; }"}),
                    ui.Button({"ID": "Search", "Text": "Search", "Weight": 0, "MinimumSize": [80, 30]}),
                    ui.Button({"ID": "Paste", "Text": "Paste", "Weight": 0, "MinimumSize": [64, 30]}),
                ]),
                ui.Tree({"ID": "Results", "Weight": 1, "MinimumSize": [0, 170],
                         "Events": {"ItemClicked": True, "CurrentItemChanged": True,
                                    "ItemDoubleClicked": True, "ItemSelectionChanged": True},
                         "SortingEnabled": False, "RootIsDecorated": False, "AlternatingRowColors": True,
                         "SelectionMode": "SingleSelection", "UniformRowHeights": True}),
                ui.HGroup({"Weight": 0, "Spacing": 14}, [
                    ui.Label({"ID": "Thumb", "Weight": 0, "StyleSheet": THUMB_CSS,
                              "Alignment": {"AlignHCenter": True, "AlignVCenter": True},
                              "MinimumSize": [THUMB_W, THUMB_H], "MaximumSize": [THUMB_W, THUMB_H]}),
                    ui.VGroup({"Weight": 1, "Spacing": 5}, [
                        ui.Label({"ID": "Title", "Weight": 0, "WordWrap": True,
                                  "Alignment": {"AlignLeft": True, "AlignTop": True},
                                  "StyleSheet": "QLabel { font-size: 15px; font-weight: bold; }"}),
                        ui.Label({"ID": "Meta", "Weight": 0, "WordWrap": True,
                                  "Alignment": {"AlignLeft": True, "AlignTop": True}, "StyleSheet": muted}),
                        ui.Label({"Text": "", "Weight": 1}),
                        ui.HGroup({"Weight": 0}, [
                            ui.Button({"ID": "Listen", "Text": "▶  Listen", "Weight": 0,
                                       "MinimumSize": [130, 30], "StyleSheet": LISTEN_CSS}),
                            ui.Label({"ID": "PlayTime", "Text": "", "Weight": 1, "StyleSheet": muted}),
                        ]),
                        ui.HGroup({"Weight": 0}, [
                            ui.Button({"ID": "MarkStart", "Text": "Set start", "Weight": 0,
                                       "StyleSheet": SMALL_BTN_CSS,
                                       "ToolTip": "While listening: use this moment as the start"}),
                            ui.Button({"ID": "MarkEnd", "Text": "Set end", "Weight": 0,
                                       "StyleSheet": SMALL_BTN_CSS,
                                       "ToolTip": "While listening: use this moment as the end"}),
                            ui.Label({"Text": "", "Weight": 1}),
                        ]),
                    ]),
                ]),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"Text": "Name", "Weight": 0, "MinimumSize": lbl}),
                    ui.LineEdit({"ID": "Name", "Weight": 1,
                                 "PlaceholderText": "Fills in from the video title - change it if you like"}),
                ]),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"Text": "Save to", "Weight": 0, "MinimumSize": lbl}),
                    ui.ComboBox({"ID": "Category", "Weight": 3, "Editable": True,
                                 "ToolTip": "A folder inside your SFX folder. Type a new name to create one."}),
                    ui.Label({"Text": "   as", "Weight": 0}),
                    ui.ComboBox({"ID": "Mode", "Weight": 2}),
                ]),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"Text": "Only use", "Weight": 0, "MinimumSize": lbl}),
                    ui.LineEdit({"ID": "TrimStart", "Weight": 1, "PlaceholderText": "from 0:00"}),
                    ui.Label({"Text": "  –  ", "Weight": 0}),
                    ui.LineEdit({"ID": "TrimEnd", "Weight": 1, "PlaceholderText": "to the end"}),
                    ui.Button({"ID": "ClearTrim", "Text": "Clear", "Weight": 0, "StyleSheet": SMALL_BTN_CSS}),
                    ui.Label({"Text": "  optional", "Weight": 1, "StyleSheet": muted}),
                ]),
                ui.HGroup({"Weight": 0}, [
                    ui.CheckBox({"ID": "OptTimeline", "Text": "Place at playhead"}),
                    ui.CheckBox({"ID": "OptBin", "Text": "Add to Media Pool"}),
                    ui.CheckBox({"ID": "OptLibrary", "Text": "Add to Sound Library"}),
                ]),
                ui.Button({"ID": "Download", "Text": "Download", "Weight": 0,
                           "MinimumSize": [0, 42], "StyleSheet": BTN_CSS}),
                ui.Label({"ID": "Status", "Text": "", "Weight": 0, "WordWrap": True,
                          "Alignment": {"AlignHCenter": True, "AlignVCenter": True}}),
                ui.HGroup({"Weight": 0}, [
                    ui.Label({"ID": "FolderLabel", "Weight": 1,
                              "StyleSheet": "QLabel { color: #7a7a7a; font-size: 11px; }"}),
                    ui.Button({"ID": "ChangeFolder", "Text": "Change…", "Weight": 0, "Flat": True,
                               "StyleSheet": "QPushButton { color: #8c8c8c; font-size: 11px; border: none; }"}),
                ]),
            ]))
        self.timer = ui.Timer({"ID": TIMER_ID, "Interval": 150, "SingleShot": False})
        self.debounce = ui.Timer({"ID": DEBOUNCE_ID, "Interval": 600, "SingleShot": True})

        tree = self.item("Results")
        hdr = tree.NewItem()
        for i, (title, _) in enumerate(COLS):
            hdr.Text[i] = title
        tree.SetHeaderItem(hdr)
        tree.ColumnCount = len(COLS)
        for i, (_, width) in enumerate(COLS):
            tree.ColumnWidth[i] = width

        w = self.win
        w.On.FetchFXWin.Close = self.on_close
        w.On.Query.TextChanged = self.on_query_changed
        # Enter in the search box searches. EditingFinished is a fallback that also
        # fires on Enter; it only searches when the text is new, so clicking away from
        # an unchanged box doesn't redo the search.
        w.On.Query.ReturnPressed = self.on_query_enter
        w.On.Query.EditingFinished = self.on_query_editing_finished
        w.On.Search.Clicked = self.on_search
        w.On.Paste.Clicked = self.on_paste
        w.On.Results.ItemClicked = self.on_result_event
        w.On.Results.CurrentItemChanged = self.on_result_event
        w.On.Results.ItemDoubleClicked = self.on_result_double
        w.On.Results.ItemSelectionChanged = self.on_selection_changed
        w.On.Listen.Clicked = self.on_listen
        w.On.MarkStart.Clicked = self.on_mark_start
        w.On.MarkEnd.Clicked = self.on_mark_end
        w.On.ClearTrim.Clicked = self.on_clear_trim
        w.On.TrimStart.TextChanged = self.on_trim_changed
        w.On.TrimEnd.TextChanged = self.on_trim_changed
        w.On.Download.Clicked = self.on_download
        w.On.Mode.CurrentIndexChanged = self.on_options_changed
        w.On.OptTimeline.Clicked = self.on_options_changed
        w.On.ChangeFolder.Clicked = self.on_change_folder
        self.disp.On.Timeout = self.on_timer

        for _, label in MODES:
            self.item("Mode").AddItem(label)
        keys = [m[0] for m in MODES]
        mode = self.settings.get("mode", "wav")
        self.item("Mode").CurrentIndex = keys.index(mode) if mode in keys else 0
        self.item("OptTimeline").Checked = self.settings.get("opt_timeline", True)
        self.item("OptBin").Checked = self.settings.get("opt_bin", True)
        self.item("OptLibrary").Checked = self.settings.get("opt_library", True)
        self.refresh_folder_ui(self.settings.get("category"))
        self.on_options_changed(None)
        self.reset_preview()
        self.update_player_ui()
        self.clean_cache()
        self.timer.Start()

        if not find_tool("yt-dlp") or not find_tool("ffmpeg"):
            self.status("yt-dlp and ffmpeg are needed. In Terminal run:  brew install yt-dlp ffmpeg",
                        "error")
        else:
            self.status("Search for a sound, or paste a YouTube link.", "muted")
        clip = self.clipboard()
        if self.extract_url(clip):
            self.item("Query").Text = clip      # TextChanged -> preview loads

    def item(self, ident):
        return self.win.Find(ident)

    def run(self):
        existing = self.ui.FindWindow(WIN_ID)
        if existing:
            existing.Show()
            existing.Raise()
            return
        self.build()
        self.win.Show()
        self.disp.RunLoop()
        self.win.Hide()

    # ---- small helpers -----------------------------------------------------------
    def status(self, text, kind="info"):
        if not text:
            self.item("Status").Text = ""
            return
        self.item("Status").Text = '<span style="color:%s">%s</span>' % (
            STATUS_COLORS.get(kind, STATUS_COLORS["info"]), html.escape(text))

    def download_label(self):
        return ("⬇  Download & place on timeline" if self.item("OptTimeline").Checked
                else "⬇  Download")

    def categories(self):
        sfx = self.settings["sfx_folder"]
        try:
            subs = [d for d in os.listdir(sfx)
                    if not d.startswith((".", "_")) and os.path.isdir(os.path.join(sfx, d))]
        except Exception:
            subs = []
        return sorted(subs, key=lambda s: s.lower())

    def refresh_folder_ui(self, keep=None):
        self.item("FolderLabel").Text = "SFX folder:  " + pretty_path(self.settings["sfx_folder"])
        combo = self.item("Category")
        combo.Clear()
        cats = [ROOT_CATEGORY] + self.categories()
        for c in cats:
            combo.AddItem(c)
        if keep and keep in cats:
            combo.CurrentIndex = cats.index(keep)
        elif keep:
            combo.CurrentText = keep

    def selected_mode(self):
        idx = int(self.item("Mode").CurrentIndex or 0)
        return MODES[max(0, min(idx, len(MODES) - 1))][0]

    def selected_category(self):
        txt = (self.item("Category").CurrentText or "").strip()
        if not txt or txt == ROOT_CATEGORY:
            return ""
        return sanitize_name(txt)

    def remember(self):
        self.settings["mode"] = self.selected_mode()
        self.settings["category"] = self.selected_category() or ROOT_CATEGORY
        self.settings["opt_timeline"] = bool(self.item("OptTimeline").Checked)
        self.settings["opt_bin"] = bool(self.item("OptBin").Checked)
        self.settings["opt_library"] = bool(self.item("OptLibrary").Checked)
        save_settings(self.settings)

    @staticmethod
    def clipboard():
        rc, out = run_quick(["/usr/bin/pbpaste"], timeout=5)
        return (out or "").strip() if rc == 0 else ""

    @staticmethod
    def extract_url(text):
        text = (text or "").strip()
        m = re.search(r"https?://[^\s<>\"']+", text)
        if m:
            return m.group(0)
        m = re.match(r"^((?:www\.|m\.|music\.)?(?:youtube\.com|youtu\.be)/\S+)$", text, re.I)
        return "https://" + m.group(1) if m else ""

    @staticmethod
    def clean_cache():
        """Removes temp files left over from an earlier session (listening copies, thumbnails,
        half-finished downloads)."""
        for d in (THUMB_DIR, PREVIEW_DIR):
            try:
                os.makedirs(d, exist_ok=True)
                for n in os.listdir(d):
                    p = os.path.join(d, n)
                    if os.path.isfile(p):
                        os.remove(p)
            except Exception:
                pass
        for job in glob.glob(os.path.join(CACHE_DIR, "job-*")):
            shutil.rmtree(job, ignore_errors=True)
        shutil.rmtree(LEGACY_CACHE_DIR, ignore_errors=True)

    # ---- temporary listening copies -----------------------------------------------
    def delete_preview(self, key):
        """Deletes the listening copy of one video, including half-finished pieces of it."""
        self.preview_files.pop(key, None)
        self.preview_used.pop(key, None)
        paths = glob.glob(os.path.join(PREVIEW_DIR, glob.escape(key) + ".*"))
        paths.append(os.path.join(PREVIEW_DIR, "_part.wav"))
        for path in paths:
            try:
                os.remove(path)
            except Exception:
                pass

    def delete_all_previews(self):
        self.preview_files.clear()
        self.preview_used.clear()
        for d in (PREVIEW_DIR, THUMB_DIR):
            try:
                for n in os.listdir(d):
                    path = os.path.join(d, n)
                    if os.path.isfile(path):
                        os.remove(path)
            except Exception:
                pass

    def expire_previews(self):
        """Listening copies are temporary: drop any that haven't been played for a little while."""
        now = time.time()
        playing = self.video_key() if self.player else None
        for key, used in list(self.preview_used.items()):
            if key != playing and now - used > PREVIEW_IDLE_SECONDS:
                self.delete_preview(key)

    def mark_preview_used(self):
        key = self.video_key()
        if key in self.preview_files:
            self.preview_used[key] = time.time()

    def js_flags(self, ytdlp):
        if self._js_flags is None:
            flags = []
            ver = ytdlp_version(ytdlp)
            if ver and ver >= MIN_JS_RUNTIME_VERSION:
                deno, node = find_tool("deno"), find_node()
                if deno:
                    flags += ["--js-runtimes", "deno:" + deno]
                elif node:
                    flags += ["--js-runtimes", "node:" + node]
                flags += ["--remote-components", "ejs:github"]
            self._js_flags = flags
        return list(self._js_flags)

    def video_key(self):
        vid = (self.info or {}).get("id") or ""
        if not vid:
            vid = uuid.uuid5(uuid.NAMESPACE_URL, self.target_url or "none").hex[:16]
        return re.sub(r"[^A-Za-z0-9_-]", "", str(vid))[:40] or "video"

    # ---- processes ---------------------------------------------------------------
    def start(self, cmd, kind, on_done, on_line=None):
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            proc = Proc(cmd, kind, on_done, on_line)
        except Exception as e:
            self.status("Couldn't start %s: %s" % (os.path.basename(cmd[0]), e), "error")
            return None
        self.procs.append(proc)
        return proc

    def cancel(self, *kinds):
        for proc in [p for p in self.procs if p.kind in kinds]:
            proc.kill()
            self.procs.remove(proc)

    def running(self, kind):
        return any(p.kind == kind for p in self.procs)

    def on_timer(self, ev):
        who = ev.get("who")
        if who == DEBOUNCE_ID:
            self.load_link_preview()
            return
        if who != TIMER_ID:
            return
        for proc in list(self.procs):
            if not proc.pump():
                continue
            if proc in self.procs:
                self.procs.remove(proc)
            try:
                proc.on_done(proc.p.returncode, proc)
            except Exception as e:
                if proc.kind == "download":
                    self.downloading = False
                    self.item("Download").Enabled = True
                    self.item("Download").Text = self.download_label()
                self.status("Something went wrong: %s" % e, "error")
        self.poll_selection()
        self.update_player_ui()
        self._ticks += 1
        if self._ticks % 30 == 0:
            self.expire_previews()

    # ---- search --------------------------------------------------------------------
    def on_query_changed(self, ev):
        text = (self.item("Query").Text or "").strip()
        if self.extract_url(text):
            self.debounce.Start()
        elif text and text != self.last_query and not self.running("search"):
            self.status("Press Enter to search for \u201c%s\u201d." % text, "muted")

    def on_query_enter(self, ev):
        text = (self.item("Query").Text or "").strip()
        last_text, last_time = self.last_enter
        if text == last_text and time.time() - last_time < 1.0:
            return      # the same Enter, reported twice
        self.last_enter = (text, time.time())
        self.on_search(ev)

    def on_query_editing_finished(self, ev):
        text = (self.item("Query").Text or "").strip()
        if text and text != self.last_query:
            self.on_query_enter(ev)

    def on_search(self, ev):
        self.debounce.Stop()
        text = (self.item("Query").Text or "").strip()
        self.last_query = text
        if not text:
            self.status("Type something to search for, or paste a link.", "muted")
            return
        if self.extract_url(text):
            self.load_link_preview()
            return
        ytdlp = find_tool("yt-dlp")
        if not ytdlp:
            self.status("yt-dlp isn't installed. In Terminal run:  brew install yt-dlp ffmpeg", "error")
            return
        self.cancel("search")
        self.item("Results").Clear()
        self.results, self.selected_idx = [], -1
        self.item("Search").Enabled = False
        self.item("Search").Text = "Searching…"
        self.status("Searching YouTube for “%s”…" % text, "muted")
        cmd = [ytdlp, "--flat-playlist", "--no-warnings", "--no-colors",
               "--print", "YTSFXHIT %(.{id,title,duration,channel,uploader,url})j",
               "--", "ytsearch%d:%s" % (SEARCH_COUNT, text)]
        proc = self.start(cmd, "search", self.after_search)
        if proc:
            proc.query = text
        else:
            self.item("Search").Enabled = True
            self.item("Search").Text = "Search"

    def after_search(self, rc, proc):
        self.item("Search").Enabled = True
        self.item("Search").Text = "Search"
        hits = []
        for line in proc.lines:
            if line.startswith("YTSFXHIT "):
                try:
                    d = json.loads(line[len("YTSFXHIT "):])
                except Exception:
                    continue
                if d.get("id"):
                    d.setdefault("extractor_key", "Youtube")
                    hits.append(d)
        tree = self.item("Results")
        tree.Clear()
        self.results, self.selected_idx = hits, -1
        if not hits:
            self.status(("No results for “%s”." % proc.query) if rc == 0
                        else "Search failed. " + friendly_error(proc.lines), "error")
            return
        for i, d in enumerate(hits):
            row = tree.NewItem()
            row.Text[0] = str(i + 1)
            row.Text[1] = d.get("title") or "(untitled)"
            row.Text[2] = d.get("channel") or d.get("uploader") or ""
            row.Text[3] = fmt_duration(d.get("duration")) or "–"
            tree.AddTopLevelItem(row)
        self.status("%d results. Click one to preview it, double-click to listen." % len(hits), "muted")
        first = tree.TopLevelItem(0)
        if first:
            first.Selected = True
        self.select_result(0)

    def row_index(self, row):
        try:
            return int(row.Text[0]) - 1
        except Exception:
            return -1

    def poll_selection(self):
        if not self.results:
            return
        try:
            sel = self.item("Results").SelectedItems() or {}
            rows = list(sel.values()) if isinstance(sel, dict) else list(sel)
        except Exception:
            return
        if rows:
            idx = self.row_index(rows[0])
            if 0 <= idx < len(self.results) and idx != self.selected_idx:
                self.select_result(idx)

    def on_result_event(self, ev):
        row = ev.get("item")
        idx = self.row_index(row) if row else -1
        if 0 <= idx < len(self.results) and idx != self.selected_idx:
            self.select_result(idx)

    def on_selection_changed(self, ev):
        self.poll_selection()

    def on_result_double(self, ev):
        self.on_result_event(ev)
        if self.player:
            self.stop_player()
        self.on_listen(None)

    def select_result(self, idx):
        if not (0 <= idx < len(self.results)):
            return
        self.selected_idx = idx
        data = dict(self.results[idx])
        url = data.get("url") or ""
        if not url.startswith("http"):
            url = "https://www.youtube.com/watch?v=%s" % data["id"]
        self.set_video(url, data)

    # ---- the selected video (preview card) ---------------------------------------
    def reset_preview(self):
        self.info, self.target_url, self.auto_name = None, "", ""
        self.item("Thumb").Text = "No preview yet"
        self.item("Title").Text = "Nothing selected"
        self.item("Meta").Text = "Search above or paste a link. You can listen before downloading."
        self.item("TrimEnd").PlaceholderText = "to the end"

    def set_video(self, url, data):
        """Shows a video in the preview card and makes it the one Listen/Download use."""
        changed = url != self.target_url
        if changed:
            self.stop_player()
            self.pending_play = False
            self.cancel("info", "thumb", "preview")
            if self.target_url:
                self.delete_preview(self.video_key())
            self.item("TrimStart").Text = ""
            self.item("TrimEnd").Text = ""
        self.target_url, self.info = url, data
        title = data.get("title") or "Untitled"
        self.item("Title").Text = html.escape(title)
        meta = [x for x in (data.get("channel") or data.get("uploader"),
                            fmt_duration(data.get("duration"))) if x]
        self.item("Meta").Text = html.escape("   •   ".join(meta))
        dur = fmt_duration(data.get("duration"))
        self.item("TrimEnd").PlaceholderText = ("to " + dur) if dur else "to the end"
        current = (self.item("Name").Text or "").strip()
        if changed or not current or current == self.auto_name:
            self.auto_name = sanitize_name(title)
            self.item("Name").Text = self.auto_name
        self.update_player_ui()
        self.load_thumbnail(data)

    def load_link_preview(self):
        """A link was pasted into the box: look it up (title, length, thumbnail)."""
        url = self.extract_url(self.item("Query").Text)
        if not url or url == self.target_url:
            return
        ytdlp = find_tool("yt-dlp")
        if not ytdlp:
            self.status("yt-dlp isn't installed. In Terminal run:  brew install yt-dlp ffmpeg", "error")
            return
        self.stop_player()
        self.cancel("info", "thumb", "preview")
        if self.target_url:
            self.delete_preview(self.video_key())
        self.results, self.selected_idx = [], -1
        self.item("Results").Clear()
        self.target_url, self.info = url, None
        self.auto_name = ""
        self.item("Name").Text = ""
        self.item("TrimStart").Text = ""
        self.item("TrimEnd").Text = ""
        self.item("Thumb").Text = "Loading…"
        self.item("Title").Text = "Looking up the video…"
        self.item("Meta").Text = ""
        self.status("")
        cmd = [ytdlp, "--skip-download", "--no-playlist", "--playlist-items", "1", "--no-warnings",
               "--ignore-no-formats-error", "--no-colors",
               "--print", "YTSFXINFO %(.{id,title,duration,uploader,channel,thumbnail,extractor_key})j"]
        cmd += self.js_flags(ytdlp) + ["--", url]
        proc = self.start(cmd, "info", self.after_info)
        if proc:
            proc.url = url

    def after_info(self, rc, proc):
        if proc.url != self.target_url:
            return
        data = None
        for line in proc.lines:
            if line.startswith("YTSFXINFO "):
                try:
                    data = json.loads(line[len("YTSFXINFO "):])
                except Exception:
                    pass
        if not data:
            self.item("Thumb").Text = "No preview"
            self.item("Title").Text = "Couldn't load a preview"
            self.item("Meta").Text = html.escape(friendly_error(proc.lines) +
                                                 " You can still try to download it.")
            return
        self.set_video(proc.url, data)
        self.status("Check the name, then hit Download.", "muted")

    def load_thumbnail(self, data):
        key = self.video_key()
        urls = []
        if (data.get("extractor_key") or "").lower() == "youtube" and data.get("id"):
            urls += ["https://i.ytimg.com/vi/%s/hqdefault.jpg" % key,
                     "https://i.ytimg.com/vi/%s/mqdefault.jpg" % key]
        elif data.get("thumbnail"):
            urls.append(data["thumbnail"])
        ffmpeg = find_tool("ffmpeg")
        if not urls or not ffmpeg:
            self.item("Thumb").Text = "No thumbnail"
            return
        self.item("Thumb").Text = "Loading…"
        os.makedirs(THUMB_DIR, exist_ok=True)
        out = os.path.join(THUMB_DIR, "%s_%d.png" % (key, int(time.time() * 1000)))
        raw = out + ".src"
        script = ('curl -fsSL --max-time 15 -o "$3" "$1" || '
                  '{ [ -n "$2" ] && curl -fsSL --max-time 15 -o "$3" "$2"; } && '
                  '"$5" -y -v error -i "$3" -vf "scale=%d:%d:force_original_aspect_ratio=increase,'
                  'crop=%d:%d" -frames:v 1 "$4"; rm -f "$3"'
                  % (THUMB_W * 2, THUMB_H * 2, THUMB_W * 2, THUMB_H * 2))
        cmd = ["/bin/sh", "-c", script, "sh", urls[0], urls[1] if len(urls) > 1 else "", raw, out, ffmpeg]
        proc = self.start(cmd, "thumb", self.after_thumbnail)
        if proc:
            proc.url, proc.out = self.target_url, out

    def after_thumbnail(self, rc, proc):
        if proc.url != self.target_url:
            return
        if os.path.isfile(proc.out):
            self.item("Thumb").Text = '<img src="%s" width="%d" height="%d">' % (
                html.escape(proc.out, quote=True), THUMB_W, THUMB_H)
        else:
            self.item("Thumb").Text = "No thumbnail"

    # ---- listening -------------------------------------------------------------------
    def on_listen(self, ev):
        if self.player:
            self.stop_player()
            return
        if not self.target_url:
            self.status("Pick a search result or paste a link first.", "muted")
            return
        key = self.video_key()
        cached = self.preview_files.get(key)
        if cached and os.path.isfile(cached[0]):
            self.play(cached[0], cached[1])
            return
        if self.running("preview"):
            self.pending_play = True
            return
        ytdlp, ffmpeg = find_tool("yt-dlp"), find_tool("ffmpeg")
        if not ytdlp or not ffmpeg:
            self.status("yt-dlp and ffmpeg are needed. In Terminal run:  brew install yt-dlp ffmpeg",
                        "error")
            return
        os.makedirs(PREVIEW_DIR, exist_ok=True)
        path_file = os.path.join(PREVIEW_DIR, key + ".path")
        try:
            os.remove(path_file)
        except Exception:
            pass
        dur = float((self.info or {}).get("duration") or 0)
        partial = dur > PREVIEW_MAX_SECONDS
        cmd = [ytdlp, "--no-playlist", "--newline", "--no-colors", "--no-mtime",
               "--ffmpeg-location", os.path.dirname(ffmpeg),
               "-f", "bestaudio[ext=m4a]/bestaudio/best", "-x", "--audio-format", "m4a",
               "-P", PREVIEW_DIR, "-o", key + ".%(ext)s",
               "--print-to-file", "after_move:filepath", path_file] + self.js_flags(ytdlp)
        if partial:
            cmd += ["--download-sections", "*0-%d" % PREVIEW_MAX_SECONDS]
        cmd += ["--", self.target_url]
        proc = self.start(cmd, "preview", self.after_preview, on_line=self.on_preview_line)
        if proc:
            proc.url, proc.key, proc.path_file, proc.partial = self.target_url, key, path_file, partial
            self.pending_play = True
            self.set_prop("Listen", "Text", "Loading…")
            self.set_prop("PlayTime", "Text", "getting the audio")

    def on_preview_line(self, line):
        m = re.match(r"\[download\]\s+(\d+(?:\.\d+)?)%", line)
        if m:
            self.set_prop("PlayTime", "Text", "getting the audio… %d%%" % int(float(m.group(1))))

    def after_preview(self, rc, proc):
        path = ""
        try:
            with open(proc.path_file, "r", encoding="utf-8") as f:
                lines = [l.strip() for l in f if l.strip()]
            path = lines[-1] if lines else ""
        except Exception:
            pass
        if not path or not os.path.isfile(path):
            cands = [os.path.join(PREVIEW_DIR, n) for n in os.listdir(PREVIEW_DIR)
                     if n.startswith(proc.key + ".") and not n.endswith((".path", ".part", ".ytdl"))]
            path = max(cands, key=os.path.getmtime) if cands else ""
        if proc.url != self.target_url:
            self.delete_preview(proc.key)
            return
        if rc != 0 or not path:
            if proc.url == self.target_url:
                self.pending_play = False
                self.status("Couldn't load the audio. " + friendly_error(proc.lines), "error")
                self.update_player_ui()
            return
        self.preview_files[proc.key] = (path, proc.partial)
        if proc.url == self.target_url and self.pending_play:
            self.pending_play = False
            self.play(path, proc.partial)
        else:
            self.update_player_ui()

    def play(self, path, partial=False):
        self.stop_player()
        start = parse_time(self.item("TrimStart").Text)
        end = parse_time(self.item("TrimEnd").Text)
        target, offset = path, 0.0
        if start is not None or end is not None:
            ffmpeg = find_tool("ffmpeg")
            part = os.path.join(PREVIEW_DIR, "_part.wav")
            cmd = [ffmpeg, "-y", "-v", "error"]
            if start:
                cmd += ["-ss", str(start)]
            cmd += ["-i", path]
            if end is not None:
                cmd += ["-t", str(max(0.1, end - (start or 0)))]
            cmd += ["-c:a", "pcm_s16le", part]
            rc, out = run_quick(cmd, timeout=30)
            if rc == 0 and os.path.isfile(part):
                target, offset = part, (start or 0.0)
        try:
            self.player = subprocess.Popen([AFPLAY, target], stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            self.player = None
            self.status("Couldn't play the audio: %s" % e, "error")
            return
        self.play_started, self.play_offset = time.time(), offset
        self.mark_preview_used()
        if partial and offset == 0.0:
            self.status("Long video: listening to the first %d minutes." % (PREVIEW_MAX_SECONDS // 60),
                        "muted")
        self.update_player_ui()

    def stop_player(self):
        if self.player:
            self.mark_preview_used()
            try:
                self.player.terminate()
                self.player.wait(timeout=2)
            except Exception:
                try:
                    self.player.kill()
                except Exception:
                    pass
            self.player = None
        if hasattr(self, "win"):
            self.update_player_ui()

    def position(self):
        return self.play_offset + (time.time() - self.play_started)

    def set_prop(self, ident, prop, value):
        """Sets a widget property only when it changes (this runs on every timer tick)."""
        key = (ident, prop)
        if self._ui_cache.get(key) != value:
            self._ui_cache[key] = value
            setattr(self.item(ident), prop, value)

    def update_player_ui(self):
        if self.player and self.player.poll() is not None:
            self.player = None
            self.mark_preview_used()
        playing = self.player is not None
        loading = self.pending_play and self.running("preview")
        if playing:
            self.set_prop("Listen", "Text", "■  Stop")
            dur = fmt_duration((self.info or {}).get("duration"))
            self.set_prop("PlayTime", "Text", fmt_mark(self.position()) + (("  /  " + dur) if dur else ""))
        elif loading:
            self.set_prop("Listen", "Text", "Loading…")
        else:
            has_part = bool((self.item("TrimStart").Text or "").strip() or
                            (self.item("TrimEnd").Text or "").strip())
            self.set_prop("Listen", "Text", "▶  Listen to part" if has_part else "▶  Listen")
            if not self.running("preview"):
                self.set_prop("PlayTime", "Text", "")
        self.set_prop("Listen", "Enabled", bool(self.target_url))
        self.set_prop("MarkStart", "Enabled", playing)
        self.set_prop("MarkEnd", "Enabled", playing)

    def on_mark_start(self, ev):
        if self.player:
            self.item("TrimStart").Text = fmt_mark(self.position())

    def on_mark_end(self, ev):
        if self.player:
            self.item("TrimEnd").Text = fmt_mark(self.position())

    def on_clear_trim(self, ev):
        self.item("TrimStart").Text = ""
        self.item("TrimEnd").Text = ""

    def on_trim_changed(self, ev):
        if not self.player:
            self.update_player_ui()

    # ---- other events --------------------------------------------------------------
    def on_close(self, ev):
        self.stop_player()
        for proc in list(self.procs):
            if proc.kind != "download":
                proc.kill()
        self.procs = [p for p in self.procs if p.kind == "download"]
        self.delete_all_previews()
        for t in (self.timer, self.debounce):
            try:
                t.Stop()
            except Exception:
                pass
        self.remember()
        self.disp.ExitLoop()

    def on_paste(self, ev):
        clip = self.clipboard()
        if not clip:
            return
        self.item("Query").Text = clip
        self.on_search(None)

    def on_options_changed(self, ev):
        audio = self.selected_mode() != "mp4"
        lib = self.item("OptLibrary")
        lib.Enabled = audio
        lib.Text = "Add to Sound Library" if audio else "Sound Library (sound only)"
        if not self.downloading:
            self.item("Download").Text = self.download_label()

    def on_change_folder(self, ev):
        current = self.settings["sfx_folder"]
        script = ('POSIX path of (choose folder with prompt "Choose your SFX folder" '
                  'default location (POSIX file "%s"))' % current.replace('"', '\\"'))
        rc, out = run_quick(["/usr/bin/osascript", "-e", script], timeout=600)
        chosen = (out or "").strip().splitlines()[-1] if rc == 0 and (out or "").strip() else ""
        if not chosen:
            try:
                chosen = self.fusion.RequestDir(current) or ""
            except Exception:
                chosen = ""
        if chosen and os.path.isdir(chosen):
            self.settings["sfx_folder"] = chosen.rstrip("/")
            self.refresh_folder_ui()
            self.remember()
            self.status("SFX folder changed.", "muted")

    # ---- download ------------------------------------------------------------------
    def on_download(self, ev):
        if self.downloading:
            return
        url = self.target_url or self.extract_url(self.item("Query").Text)
        if not url:
            self.status("Pick a search result or paste a link first.", "error")
            return
        ytdlp, ffmpeg = find_tool("yt-dlp"), find_tool("ffmpeg")
        if not ytdlp or not ffmpeg:
            self.status("yt-dlp and ffmpeg are needed. In Terminal run:  brew install yt-dlp ffmpeg",
                        "error")
            return
        sfx = self.settings["sfx_folder"]
        if not os.path.isdir(sfx):
            try:
                os.makedirs(sfx)
            except Exception:
                self.status("Your SFX folder is missing: " + pretty_path(sfx), "error")
                return
        start = (self.item("TrimStart").Text or "").strip()
        end = (self.item("TrimEnd").Text or "").strip()
        for t in (start, end):
            if t and not TRIM_RE.match(t):
                self.status("Times look like  5  or  0:05  or  1:02.5", "error")
                return
        if start and end and (parse_time(end) or 0) <= (parse_time(start) or 0):
            self.status("The end time has to be after the start time.", "error")
            return
        mode = self.selected_mode()
        category = self.selected_category()
        name = sanitize_name(self.item("Name").Text) or sanitize_name((self.info or {}).get("title"))
        self.remember()

        job_dir = os.path.join(CACHE_DIR, "job-" + time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(job_dir, exist_ok=True)
        path_file = os.path.join(job_dir, "_filepath.txt")
        template = (name.replace("%", "%%") if name else "%(title).90B") + ".%(ext)s"
        cmd = [ytdlp, "--no-playlist", "--newline", "--no-colors", "--no-mtime",
               "--ffmpeg-location", os.path.dirname(ffmpeg), "-P", job_dir, "-o", template,
               "--print-to-file", "after_move:filepath", path_file] + self.js_flags(ytdlp)
        if mode in ("wav", "mp3"):
            cmd += ["-f", "bestaudio/best", "-x", "--audio-format", mode, "--audio-quality", "0",
                    "--postprocessor-args", "ExtractAudio:-ar 48000 -ac 2"]
        else:
            cmd += ["-f", "bv*+ba/b", "-S", "vcodec:h264,res:1080,acodec:aac",
                    "--merge-output-format", "mp4"]
        if start or end:
            cmd += ["--download-sections", "*%s-%s" % (start or "0", end or "inf")]
            if mode == "mp4":
                cmd += ["--force-keyframes-at-cuts"]
        cmd += ["--", url]

        proc = self.start(cmd, "download", self.after_download, on_line=self.on_download_line)
        if not proc:
            return
        proc.job = {"dir": job_dir, "path_file": path_file, "mode": mode, "category": category,
                    "sfx": sfx, "url": url, "key": self.video_key(), "timeline": bool(self.item("OptTimeline").Checked),
                    "bin": bool(self.item("OptBin").Checked),
                    "library": bool(self.item("OptLibrary").Checked) and mode != "mp4"}
        self.downloading = True
        self.item("Download").Enabled = False
        self.item("Download").Text = "Starting download…"
        self.status("")

    def on_download_line(self, line):
        m = re.match(r"\[download\]\s+(\d+(?:\.\d+)?)%", line)
        if m:
            self.item("Download").Text = "Downloading…  %d%%" % int(float(m.group(1)))
        elif line.startswith("[ExtractAudio]"):
            self.item("Download").Text = "Converting…"
        elif line.startswith("[Merger]") or line.startswith("[VideoConvertor]"):
            self.item("Download").Text = "Finishing…"

    def after_download(self, rc, proc):
        job = proc.job
        self.downloading = False
        self.item("Download").Enabled = True
        self.item("Download").Text = self.download_label()
        if rc != 0:
            shutil.rmtree(job["dir"], ignore_errors=True)
            self.status("Download failed. " + friendly_error(proc.lines), "error")
            return
        src = ""
        try:
            with open(job["path_file"], "r", encoding="utf-8") as f:
                lines = [l.strip() for l in f if l.strip()]
            src = lines[-1] if lines else ""
        except Exception:
            pass
        if not src or not os.path.isfile(src):
            cands = [os.path.join(job["dir"], n) for n in os.listdir(job["dir"])
                     if n.lower().endswith(MEDIA_EXTS)]
            src = max(cands, key=os.path.getmtime) if cands else ""
        if not src:
            self.status("The download finished but no file came out of it.", "error")
            return

        dest_dir = os.path.join(job["sfx"], job["category"]) if job["category"] else job["sfx"]
        os.makedirs(dest_dir, exist_ok=True)
        final = unique_path(os.path.join(dest_dir, os.path.basename(src)))
        shutil.move(src, final)
        shutil.rmtree(job["dir"], ignore_errors=True)
        if not (self.player and job["key"] == self.video_key()):
            self.delete_preview(job["key"])
        self.refresh_folder_ui(job["category"] or ROOT_CATEGORY)

        done, problems = ["saved in %s" % (job["category"] or "your SFX folder")], []
        info = probe_media(final) or {"duration": 0, "channels": 2}
        project = self.resolve.GetProjectManager().GetCurrentProject()
        if project is None:
            problems.append("no project is open, so it wasn't added to Resolve")
        else:
            mp = project.GetMediaPool()
            item, _ = import_clip(mp, final, job["category"], job["bin"])
            if not item:
                problems.append("Resolve couldn't import it")
            elif job["timeline"]:
                placed, where = place_on_timeline(project, mp, item, info.get("duration") or 1,
                                                  info.get("channels") or 2, job["mode"] == "mp4")
                if placed:
                    done.append("placed on " + where.split(" on '")[0])
                else:
                    problems.append(where)
        if job["library"]:
            ok, msg = soundlib_add(final, description=os.path.splitext(os.path.basename(final))[0])
            if ok:
                done.append("in Sound Library")
            else:
                problems.append(msg)
        text = "✓  %s  —  %s" % (os.path.basename(final), ",  ".join(done))
        if problems:
            self.status(text + "   (" + "; ".join(problems) + ")", "error")
        else:
            self.status(text, "ok")
        if job["url"] == self.target_url:
            self.item("TrimStart").Text = ""
            self.item("TrimEnd").Text = ""


if not globals().get("_FETCHFX_NO_RUN"):
    FetchFX().run()
