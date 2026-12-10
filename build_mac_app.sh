#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_NAME="PSR-SX900 Style Studio.app"
APP_DIR="$ROOT_DIR/$APP_NAME"
CONTENTS="$APP_DIR/Contents"
MACOS_DIR="$CONTENTS/MacOS"
RES_DIR="$CONTENTS/Resources"
DIST_DIR="$ROOT_DIR/dist_release"
ZIP_PATH="$DIST_DIR/PSR-SX900_Style_Studio_Mac.zip"

echo "Building portable $APP_NAME in $ROOT_DIR..."

rm -rf "$APP_DIR"
mkdir -p "$MACOS_DIR" "$RES_DIR" "$DIST_DIR"

cat > "$CONTENTS/Info.plist" << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key>
  <string>launcher</string>
  <key>CFBundleIdentifier</key>
  <string>com.yamaha.psrsx900.stylestudio</string>
  <key>CFBundleName</key>
  <string>PSR-SX900 Style Studio</string>
  <key>CFBundleVersion</key>
  <string>1.0.0</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>LSUIElement</key>
  <true/>
  <key>LSMinimumSystemVersion</key>
  <string>12.0</string>
</dict>
</plist>
EOF

cat > "$MACOS_DIR/launcher" << 'EOF'
#!/usr/bin/env bash
set -euo pipefail

# Resolve folder containing the .app bundle dynamically (works for any user/Mac)
ROOT_DIR="$(cd "$(dirname "$0")/../../.." && pwd)"
SUPPORT_DIR="$HOME/Library/Application Support/PSR-SX900 Style Studio"
VENV_DIR="$SUPPORT_DIR/.venv"
ARCH="$(uname -m)"

# Use local .venv if it exists and matches this Mac's CPU architecture (arm64 vs x86_64)
if [ -x "$ROOT_DIR/.venv/bin/python" ]; then
  VENV_ARCH="$("$ROOT_DIR/.venv/bin/python" -c "import platform; print(platform.machine())" 2>/dev/null || echo "")"
  if [ "$VENV_ARCH" = "$ARCH" ]; then
    VENV_DIR="$ROOT_DIR/.venv"
  fi
fi

# First-time native setup (e.g. on M4 Apple Silicon MacBook Pro)
if [ ! -x "$VENV_DIR/bin/python" ] || ! "$VENV_DIR/bin/python" -c "import fastapi, uvicorn, mido, soundfile" 2>/dev/null; then
  PY_BIN="$(command -v python3.11 || command -v python3.12 || command -v python3 || true)"
  if [ -z "$PY_BIN" ]; then
    osascript -e 'display dialog "Python 3 is required. Please install Python 3 from python.org or Homebrew (brew install python)." buttons {"OK"} default button "OK" with icon stop'
    exit 1
  fi
  osascript -e 'display notification "First-time setup: installing audio engine for this Mac (takes ~30 seconds)..." with title "PSR-SX900 Style Studio"' || true
  mkdir -p "$SUPPORT_DIR"
  "$PY_BIN" -m venv "$VENV_DIR"
  "$VENV_DIR/bin/python" -m pip install --upgrade pip >/tmp/psr_sx900_setup.log 2>&1
  "$VENV_DIR/bin/python" -m pip install -r "$ROOT_DIR/requirements.txt" >>/tmp/psr_sx900_setup.log 2>&1
fi

cd "$ROOT_DIR"
if ! curl -sf "http://127.0.0.1:8765/api/health" >/dev/null 2>&1; then
  nohup "$VENV_DIR/bin/python" -m uvicorn backend.server:app --host 127.0.0.1 --port 8765 >/tmp/psr_sx900_studio.log 2>&1 &
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12; do
    if curl -sf "http://127.0.0.1:8765/api/health" >/dev/null 2>&1; then
      break
    fi
    sleep 0.4
  done
fi
open "http://127.0.0.1:8765"
exit 0
EOF
chmod +x "$MACOS_DIR/launcher"

cat > "$ROOT_DIR/Launch_Studio.command" << 'EOF'
#!/usr/bin/env bash
cd "$(dirname "$0")"
exec "./PSR-SX900 Style Studio.app/Contents/MacOS/launcher"
EOF
chmod +x "$ROOT_DIR/Launch_Studio.command"

# Build clean friend-ready ZIP (excludes Intel .venv & caches so M4 Mac builds native arm64 venv)
rm -f "$ZIP_PATH"
(
  cd "$ROOT_DIR"
  zip -r -q "$ZIP_PATH" \
    "$APP_NAME" \
    "Launch_Studio.command" \
    "requirements.txt" \
    "README_FOR_FRIEND.txt" \
    "backend" \
    "frontend" \
    "docs" \
    -x "*/__pycache__/*" "*.pyc" "*/.DS_Store"
)

echo "Built '$APP_NAME' and shareable ZIP: '$ZIP_PATH'"
ls -lh "$ZIP_PATH"
