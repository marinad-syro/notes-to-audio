# 🎧 Notes → Audio

Turn your Notion notes into audio files without opening your laptop. Ask Claude to
"make audio of my [topic] notes," and a few minutes later an MP3 is sitting in your
Google Drive, ready for your commute — no copy-pasting, no monthly subscription.

> **macOS only.** The background job uses `launchd`, which is Mac-specific.

---

## How it works

There are two halves:

**1.** A small Python program on your Mac that takes some text, turns it into speech
with xAI, and uploads the MP3 to Google Drive. It runs in the background and wakes up
automatically whenever there's something to do. This half works on its own — you can
feed it text by hand (see ["Use it without Claude"](#use-it-without-claude)).

**2.** Claude (in the Claude desktop app's *Cowork* mode) reads a note from Notion,
cleans it up so it sounds natural read aloud, and hands it to the first half. This is
the part that makes it feel magic: you just ask.

```
You ask Claude  →  Claude pulls + cleans the Notion note  →  drops a "job" in a folder
                                                                      │
   Drive link  ←  Claude reports back  ←  background job: xAI speech + upload ◄┘
```

The two halves talk through a plain folder on your Mac. Claude leaves a small job file
in `~/notes-audio/queue/`; the background job notices, does the work, and leaves a
receipt. That folder is the whole interface between them.

---

## What you'll need

- **A Mac** (this uses macOS's built-in `launchd`).
- **An xAI API key** — free to create at [console.x.ai](https://console.x.ai). This
  is what powers the voice. (Usage is paid per use, but pennies for typical notes.)
- **[rclone](https://rclone.org)** — a free tool that uploads to Google Drive without
  a browser. Installed in Part 1.
- **Python 3** — already on macOS. (The first run may prompt you to install Apple's
  Command Line Tools; click *Install*.)
- *For the Claude half:* the **Claude desktop app** with **Cowork**, a **Notion**
  connector, and this repo's **`note-to-audio` skill** installed.

---

## Part 1 — Set up the background job (≈10 minutes)

### 1a. Get this code

```bash
git clone https://github.com/marinad-syro/notes-to-audio.git
cd notes-to-audio
```

### 1b. Authorize Google Drive (rclone)

```bash
brew install rclone     # no Homebrew? see https://rclone.org/install/
rclone config
```

In the prompts: `n` (new remote) → name it **`gdrive`** (exactly) → choose
`drive` (Google Drive) → leave client_id/secret blank → scope `1` (full access) →
leave the rest default → `y` to "use auto config" (a browser opens; sign in and
**Allow**) → `n` to Shared Drive → `y` to confirm → `q` to quit.

Check it: `rclone lsd gdrive:` should list your Drive folders. Make a folder called
**`Notes Audio`** in your Drive (the background job uploads there).

### 1c. Add your xAI key

Either export it in your shell profile:

```bash
echo 'export XAI_API_KEY=xai-your-key-here' >> ~/.zshrc && source ~/.zshrc
```

…or drop it in a file it also checks:

```bash
mkdir -p ~/.secrets && echo 'XAI_API_KEY=xai-your-key-here' > ~/.secrets/xai.env
```

### 1d. Install the background job

```bash
bash install.sh
```

This creates `~/notes-audio/` (with `queue/`, `output/`, `results/`, etc.), copies
the program there, and loads the `launchd` agent that runs it automatically. It prints
a checklist when it's done.

### 1e. Test it

```bash
cp examples/example.job.json ~/notes-audio/queue/
tail -f ~/notes-audio/logs/daemon.log     # watch it; Ctrl-C to stop watching
```

Within a few seconds the log shows it synthesizing and uploading, and
`Example-Note-<date>.mp3` appears in your Drive's **Notes Audio** folder. 🎉

---

## Part 2 — Set up the Claude side

This is what lets you just *ask* instead of writing job files yourself. You'll need the
**Claude desktop app** with **Cowork** turned on.

1. In Claude's settings, enable the **Notion connector** so Claude can read your notes.
2. In Cowork, point Claude at the `skill/note-to-audio` folder inside the repo you
   cloned and ask it to set that up as a skill.

You don't pre-connect any folders. Just ask:

> "make an audio version of my spinal cord notes"

The first time, Claude will ask for permission to access your `~/notes-audio` folder so
it can drop the job there — approve it once and it remembers. From then on, Claude finds
the note in Notion, cleans it, drops the job, waits for the background job to finish, and
hands you the Drive link.

You can also do this from your phone — just use the dispatch tab in the Claude app.
Your Mac only needs to be awake.

---

## Use it without Claude

This half doesn't need Claude at all — it just reads job files. Write one yourself:

```bash
cat > ~/notes-audio/queue/my-note.job.json <<'JSON'
{ "id": "my-note", "title": "My Note", "text": "Whatever you want spoken aloud.", "voice": "eve" }
JSON
```

The MP3 lands in your Drive's **Notes Audio** folder. Any script that can write a JSON
file can drive this.

---

## Troubleshooting

- **Nothing happens after dropping a job.** Check `~/notes-audio/logs/daemon.err`.
  Reload the agent:
  `launchctl bootout gui/$(id -u)/com.notes-audio.daemon; launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.notes-audio.daemon.plist`
- **`xAI API 4xx`** in the log → key problem. Confirm `XAI_API_KEY` is set, or that
  `~/.secrets/xai.env` contains it.
- **`rclone not installed` / upload failed** → `brew install rclone` and finish
  `rclone config` (remote must be named `gdrive`). Test with `rclone lsd gdrive:`.
- **"Operation not permitted" reading files** → keep the folder in your home directory
  (`~/notes-audio`), NOT in Desktop/Documents/Downloads, which macOS restricts for
  background jobs.
- **Watch it live:** `tail -f ~/notes-audio/logs/daemon.log`

---

## How it works under the hood (for the curious)

`notes_audio_daemon.py` is ~200 lines of standard-library Python. `launchd` runs it
whenever the `queue/` folder changes. It splits the text into ~1,800-character chunks
(faster, more reliable TTS), calls xAI for each, stitches the MP3, uploads with
rclone, and writes a receipt. A lock file stops overlapping runs, and every job is
wrapped so one failure can't jam the queue or get lost. If your Mac is asleep when a
job arrives, it waits in the queue and runs the moment the Mac wakes.

---

## License

MIT — see [LICENSE](LICENSE). Built with [Claude](https://claude.com).
