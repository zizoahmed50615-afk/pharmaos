#!/usr/bin/env bash
# THE BROWSER EVERY RENDERED GATE MEASURES IN, PINNED RATHER THAN RESOLVED.
#
# Why this exists: on 31 Dec 2026 the required JS job went red on check:labels because the runner image
# had rolled one machine from Google Chrome 159.0.8154.58 to .112 while the rest of the fleet stayed on
# .58 - five of six JS jobs that night reported .58 and one reported .112. The gate was right to refuse:
# a width that moves with the browser is not a property of the label. But a required check whose verdict
# depends on which machine picks up the job is not a check, and a baseline declared on a lucky draw
# cannot be re-verified tomorrow. So the browser is installed at a named version and the job stops if it
# cannot get it.
#
# THE INSTALL IS ITSELF AN INSTRUMENT, so it verifies its own result: if the binary it installed does not
# report the pinned version, it says so in one sentence and exits non-zero. It never falls back to
# whatever the image ships - a silent fallback is how the check ended up measuring a browser nobody
# recorded.
set -euo pipefail

PIN_VERSION="159.0.8154.112"
PIN_STRING="Google Chrome for Testing ${PIN_VERSION}"
DEST="${RUNNER_TEMP:-/tmp}/chrome-pin"
URL="https://storage.googleapis.com/chrome-for-testing-public/${PIN_VERSION}/linux64/chrome-linux64.zip"

mkdir -p "$DEST"
curl -fsSL --retry 3 --retry-delay 2 -o "$DEST/chrome.zip" "$URL"
unzip -q -o "$DEST/chrome.zip" -d "$DEST"

CHROME_BIN="$DEST/chrome-linux64/chrome"
if [ ! -x "$CHROME_BIN" ]; then
  chmod +x "$CHROME_BIN" 2>/dev/null || true
fi
if [ ! -x "$CHROME_BIN" ]; then
  echo "::error title=browser pin::the pinned browser is not at ${CHROME_BIN} after unpacking ${URL}, so the rendered gates have nothing to attach to. This job stops here rather than measuring in whatever browser the image happens to ship."
  exit 1
fi

got="$("$CHROME_BIN" --version 2>&1 | head -1 | sed -E 's/[[:space:]]+$//')"
if [ "$got" != "$PIN_STRING" ]; then
  echo "::error title=browser pin::the browser that installed is not the pinned browser: expected '${PIN_STRING}', got '${got}'. The rendered gates are not measured in the recorded environment, so this job stops rather than answering in a version nobody recorded."
  exit 1
fi

echo "browser pinned: ${got} at ${CHROME_BIN}"
if [ -n "${GITHUB_ENV:-}" ]; then
  echo "CHROME=${CHROME_BIN}" >> "$GITHUB_ENV"
else
  echo "CHROME=${CHROME_BIN}"
fi
