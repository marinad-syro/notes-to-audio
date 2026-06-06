#!/usr/bin/env bash
#
# Notes-to-Audio installer (macOS).
# Sets up the ~/notes-audio folder, installs the daemon, and loads the launchd
# agent that runs it automatically. Run from inside the cloned repo:
#
#     bash install.sh
#
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE="$HOME/notes-audio"
LABEL="com.notes-audio.daemon"
PLIST_DEST="$HOME/Library/LaunchAgents/$LABEL.plist"

echo "→ Creating $BASE and its subfolders..."
mkdir -p "$BASE"/{queue,results,done,output,logs}

echo "→ Installing the daemon script..."
cp "$REPO_DIR/notes_audio_daemon.py" "$BASE/notes_audio_daemon.py"

echo "→ Building the launchd agent from the template..."
mkdir -p "$HOME/Library/LaunchAgents"
sed "s|__HOME__|$HOME|g" "$REPO_DIR/com.notes-audio.daemon.plist.template" > "$PLIST_DEST"

echo "→ (Re)loading the launchd agent..."
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST_DEST"

echo ""
echo "✅ Installed. The background job is live and watching $BASE/queue."
echo ""
echo "Two things you still need (one-time):"
echo "  1. An xAI API key.  Get one at https://console.x.ai , then either:"
echo "       export XAI_API_KEY=xai-...        (add to your ~/.zshrc), OR"
echo "       echo 'XAI_API_KEY=xai-...' > ~/.secrets/xai.env"
echo "  2. rclone authorized to Google Drive as a remote named 'gdrive'."
echo "       brew install rclone && rclone config     (see README, Part 1)"
echo ""
echo "Then test it:"
echo "  cp \"$REPO_DIR/examples/example.job.json\" \"$BASE/queue/\""
echo "  tail -f \"$BASE/logs/daemon.log\"      # watch it work"
echo ""
echo "To uninstall later:  launchctl bootout gui/\$(id -u)/$LABEL"
