---
name: note-to-audio
description: >
  Convert a Notion note into an MP3 and upload it to Google Drive. Triggers on
  phrases like "convert [note] to audio", "read me my [note] as audio", "turn my
  [note] into an mp3", "make an audio version of [note]", or any request to listen
  to a Notion note. Use this whenever the user wants an audio version of a Notion page.
---

# Note to Audio

Turns a Notion note into spoken audio the user can listen to anywhere, by handing
the work off to a small background job ("daemon") on the user's own Mac.

**Why the hand-off:** the environment Claude runs in here can't call the xAI API or
do large uploads directly. So Claude does the part it's good at — finding and
cleaning the note — then drops a "job file" into a watched folder. A launchd daemon
on the Mac (set up once, see the project README) does the synthesis and upload, and
writes back a receipt Claude reads.

Pipeline: Notion (fetch) → Claude (clean text) → **drop job in `~/notes-audio/queue/`**
→ daemon (xAI TTS + rclone upload) → Google Drive → Claude returns the link.

## Step 0 — Identify the note
If the user gave a Notion URL, use it. Otherwise search Notion for the title/topic.
If multiple matches, pick the most recently edited; if truly ambiguous, ask.

## Step 1 — Fetch the page
Fetch the page and extract all text-bearing blocks: paragraphs, headings, bullets,
numbered lists, toggles, callouts, quotes. Ignore images, embeds, databases,
table-of-contents blocks, dividers.

## Step 2 — Clean the text for speech
Notion markdown sounds bad read aloud. Remove heading symbols (keep the text),
bold/italic markers, checkboxes, backticks/code fences, URLs, and list bullets/number
prefixes. Convert symbols to words (`→` "leads to", `&` "and", `%` "percent"), spell
out acronyms phonetically (e.g. "M1" → "M one", "LED" → "L E D"), and add a natural
transition before each section ("Moving on to ..."). Start with a spoken intro:
`Note: [page title].` Goal: flowing prose with no formatting noise.

## Step 3 — Make sure the queue folder is reachable
The queue is `~/notes-audio/queue/` on the user's Mac. If that folder isn't connected
this session, connect it first (request access to `~/notes-audio`). If it can't be
reached (e.g. a phone/remote session away from the Mac), tell the user the job can't
be dispatched until the folder is reachable.

## Step 4 — Drop a job file
Write `~/notes-audio/queue/<id>.job.json` with a unique id like
`<kebab-title>-<YYYY-MM-DD>-<HHMM>`:

```json
{ "id": "...", "title": "...", "text": "<cleaned speech-ready text>",
  "voice": "eve", "language": "en", "date": "YYYY-MM-DD" }
```

Voices: `eve` (default), `ara`, `rex`, `sal`, `leo`. Writing the file is the whole
trigger. Do NOT call the xAI API directly — the daemon does that.

## Step 5 — Wait for the receipt
The daemon writes `~/notes-audio/results/<id>.result.json` when done (roughly 30s per
~1,800 characters, plus upload). Poll every ~20–30s for a few minutes.

## Step 6 — Report back
- If `status` is `done`: get the Drive link (search the user's Drive for the
  `filename` in the receipt) and return it, with title and approx minutes.
- If `status` is `error`/`uploaded_failed`: report the detail. The MP3 still exists
  locally at `~/notes-audio/output/<filename>` even if the upload failed.

## Errors
- No receipt + the Mac may be asleep: the job waits in `queue/` and runs when the Mac
  wakes — nothing is lost. Tell the user it's queued.
- Daemon never picks it up: the launchd agent may be unloaded — point the user to the
  project README and the logs in `~/notes-audio/logs/`.
