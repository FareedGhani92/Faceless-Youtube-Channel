#!/bin/bash
# Makes and uploads 3 Shorts right now (public), using the same settings as the
# daily 18:00 autopilot. Does not affect the daily schedule. Safe to close the
# window when it says "All done".
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/opt/ffmpeg-full/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
# Only one copy at a time (opening it twice once uploaded 6 instead of 3).
LOCK="/tmp/faceless-upload-now.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  echo "Another 'Upload 3 Shorts now' is already running. Close this window."
  exit 1
fi
trap 'rmdir "$LOCK"' EXIT
caffeinate -i -w $$ &   # keep the Mac awake while this runs

ok=0; tries=0
while [ $ok -lt 3 ] && [ $tries -lt 6 ]; do
  tries=$((tries+1))
  echo; echo "=== Short $((ok+1)) of 3 (attempt $tries) ==="
  if .venv/bin/python run.py --upload; then ok=$((ok+1)); fi
done
echo; echo "=== All done: $ok of 3 Shorts uploaded. You can close this window. ==="
