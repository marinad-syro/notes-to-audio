#!/usr/bin/env python3
"""
Notes-to-Audio daemon.

A tiny background worker that turns a "job" (some text) into spoken audio and
uploads the MP3 to Google Drive. It is triggered by launchd whenever a new
*.job.json file lands in the queue folder.

For each job it:
  1. reads the text,
  2. synthesizes speech with the xAI TTS API (/v1/tts), in chunks,
  3. saves the MP3 locally,
  4. uploads it to Google Drive with rclone,
  5. writes a <id>.result.json receipt,
  6. moves the job file to done/.

Only Python's standard library is used (urllib), so it runs under macOS's built-in
/usr/bin/python3 with no `pip install`. rclone is called as a subprocess.

A job file is JSON:
{
  "id": "my-note-2026-06-05-1430",   # unique; used for the receipt filename
  "title": "My Note",                 # human title (used in the MP3 filename)
  "text": "Hello, this is my note.",  # the text to speak
  "voice": "eve",                     # optional, default eve
  "language": "en",                   # optional, default en
  "date": "2026-06-05"                # optional, used in the MP3 filename
}

Configuration is via environment variables (all optional, sensible defaults):
  NOTES_AUDIO_HOME          base folder (default: ~/notes-audio)
  NOTES_AUDIO_REMOTE        rclone remote name (default: gdrive)
  NOTES_AUDIO_DRIVE_FOLDER  Drive folder to upload into (default: "Notes Audio")
  XAI_API_KEY               your xAI key (else read from ~/.secrets/xai.env)
  NOTES_AUDIO_VOICE         default voice (default: eve)
"""

import datetime
import glob
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

# ---- configuration ---------------------------------------------------------
HOME      = os.path.expanduser("~")
BASE      = os.environ.get("NOTES_AUDIO_HOME", os.path.join(HOME, "notes-audio"))
QUEUE     = os.path.join(BASE, "queue")
RESULTS   = os.path.join(BASE, "results")
DONE      = os.path.join(BASE, "done")
OUTPUT    = os.path.join(BASE, "output")
LOGS      = os.path.join(BASE, "logs")
LOCK      = os.path.join(BASE, ".daemon.lock")

XAI_ENV   = os.path.join(HOME, ".secrets", "xai.env")
ENDPOINT  = "https://api.x.ai/v1/tts"
MAX_CHARS = 1800          # chunk size; keeps each request fast

DEFAULT_VOICE    = os.environ.get("NOTES_AUDIO_VOICE", "eve")
DEFAULT_LANGUAGE = "en"

RCLONE_REMOTE = os.environ.get("NOTES_AUDIO_REMOTE", "gdrive")
DRIVE_FOLDER  = os.environ.get("NOTES_AUDIO_DRIVE_FOLDER", "Notes Audio")
# -----------------------------------------------------------------------------


def log(msg):
    line = "%s  %s" % (datetime.datetime.now().isoformat(timespec="seconds"), msg)
    print(line, flush=True)
    try:
        with open(os.path.join(LOGS, "daemon.log"), "a") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_key():
    """Prefer the XAI_API_KEY env var; fall back to ~/.secrets/xai.env."""
    env_key = os.environ.get("XAI_API_KEY")
    if env_key:
        return env_key.strip()
    if not os.path.exists(XAI_ENV):
        raise RuntimeError(
            "No XAI_API_KEY env var and no key file at %s. "
            "Add XAI_API_KEY=xai-... to that file (get a key at https://console.x.ai)."
            % XAI_ENV
        )
    key = None
    with open(XAI_ENV) as f:
        for line in f:
            line = line.strip()
            if line.startswith("export "):
                line = line[len("export "):]
            if line.startswith("XAI_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        raise RuntimeError("XAI_API_KEY not set in %s" % XAI_ENV)
    return key


def chunk(text, limit):
    """Split text into <=limit-char pieces, breaking on paragraph boundaries."""
    chunks, cur = [], ""
    for para in text.split("\n\n"):
        piece = para + "\n\n"
        if len(cur) + len(piece) > limit and cur:
            chunks.append(cur)
            cur = piece
        else:
            cur += piece
    if cur.strip():
        chunks.append(cur)
    return chunks or [text]


def synth_chunk(text, key, voice, language):
    """Call xAI /v1/tts for one chunk; return raw MP3 bytes."""
    body = json.dumps({
        "text": text,
        "voice_id": voice,
        "language": language,
        # 64 kbps mono keeps files small & phone-friendly; bump for higher quality.
        "output_format": {"codec": "mp3", "sample_rate": 24000, "bit_rate": 64000},
    }).encode("utf-8")
    req = urllib.request.Request(
        ENDPOINT, data=body, method="POST",
        headers={"Authorization": "Bearer " + key,
                 "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        raise RuntimeError("xAI API %s: %s" % (e.code, detail))


def kebab(s):
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s or "note"


def which(cmd):
    for p in os.environ.get("PATH", "").split(os.pathsep) + \
             ["/usr/local/bin", "/opt/homebrew/bin", os.path.join(HOME, "bin")]:
        full = os.path.join(p, cmd)
        if os.path.isfile(full) and os.access(full, os.X_OK):
            return full
    return None


def upload(mp3_path, filename):
    """Upload to Drive via rclone. Returns (ok, message)."""
    if not which("rclone"):
        return False, "rclone not installed - kept local copy only"
    remote_path = "%s:%s/%s" % (RCLONE_REMOTE, DRIVE_FOLDER, filename)
    try:
        subprocess.run(
            ["rclone", "copyto", mp3_path, remote_path],
            check=True, capture_output=True, text=True, timeout=600,
        )
        return True, remote_path
    except subprocess.CalledProcessError as e:
        return False, "rclone error: %s" % (e.stderr or e.stdout or str(e))
    except Exception as e:
        return False, "rclone failed: %r" % e


def process(job_path, key):
    job = json.load(open(job_path, encoding="utf-8"))
    jid    = job.get("id") or kebab(job.get("title", "note"))
    title  = job.get("title", "Note")
    text   = (job.get("text") or "").strip()
    voice  = job.get("voice", DEFAULT_VOICE)
    lang   = job.get("language", DEFAULT_LANGUAGE)
    date   = job.get("date") or datetime.date.today().isoformat()
    filename = "%s-%s.mp3" % (kebab(title), date)

    log("job %s: '%s' (%d chars, voice=%s)" % (jid, title, len(text), voice))
    if len(text) < 30:
        raise RuntimeError("text too short (%d chars)" % len(text))

    chunks = chunk(text, MAX_CHARS)
    audio = b""
    for i, c in enumerate(chunks, 1):
        log("  synth chunk %d/%d (%d chars)" % (i, len(chunks), len(c)))
        audio += synth_chunk(c, key, voice, lang)

    mp3_path = os.path.join(OUTPUT, filename)
    with open(mp3_path, "wb") as f:
        f.write(audio)
    log("  wrote %s (%.1f KB)" % (mp3_path, len(audio) / 1024.0))

    ok, msg = upload(mp3_path, filename)
    log("  upload: %s (%s)" % ("ok" if ok else "FAILED", msg))

    result = {
        "id": jid,
        "title": title,
        "status": "done" if ok else "uploaded_failed",
        "filename": filename,
        "drive_folder": DRIVE_FOLDER,
        "local_path": mp3_path,
        "uploaded": ok,
        "upload_detail": msg,
        "approx_minutes": round(len(text) / 150.0 / 6.0, 1),
        "finished_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    with open(os.path.join(RESULTS, jid + ".result.json"), "w") as f:
        json.dump(result, f, indent=2)
    log("  result written for %s" % jid)


def write_error(job_path, err):
    try:
        jid = json.load(open(job_path)).get("id") or os.path.basename(job_path)
    except Exception:
        jid = os.path.basename(job_path)
    with open(os.path.join(RESULTS, jid + ".result.json"), "w") as f:
        json.dump({"id": jid, "status": "error", "error": str(err),
                   "finished_at": datetime.datetime.now().isoformat(timespec="seconds")},
                  f, indent=2)


def main():
    for d in (QUEUE, RESULTS, DONE, OUTPUT, LOGS):
        os.makedirs(d, exist_ok=True)

    # simple lock so two launchd triggers don't overlap
    if os.path.exists(LOCK) and time.time() - os.path.getmtime(LOCK) < 1800:
        log("another run in progress; exiting")
        return
    open(LOCK, "w").write(str(os.getpid()))

    try:
        jobs = sorted(glob.glob(os.path.join(QUEUE, "*.job.json")))
        if not jobs:
            return
        key = load_key()
        for job_path in jobs:
            try:
                process(job_path, key)
            except Exception as e:
                log("ERROR on %s: %r" % (os.path.basename(job_path), e))
                write_error(job_path, e)
            finally:
                dest = os.path.join(DONE, os.path.basename(job_path))
                try:
                    os.replace(job_path, dest)
                except Exception:
                    pass
    finally:
        try:
            os.remove(LOCK)
        except Exception:
            pass


if __name__ == "__main__":
    main()
