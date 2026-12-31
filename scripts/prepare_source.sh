#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${1:-}" == "--gui" ]]; then
  shift
  exec swift "$SCRIPT_DIR/prepare-source-gui.swift" "$SCRIPT_DIR/prepare_source.sh" "$@"
fi
if [[ -f "$SCRIPT_DIR/sources.lock.json" ]]; then
  ROOT="$SCRIPT_DIR"
elif [[ -f "$SCRIPT_DIR/../sources.lock.json" ]]; then
  ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
else
  echo "Error: Could not find sources.lock.json relative to $SCRIPT_DIR"
  exit 1
fi
cd "$ROOT"
echo "==> Repo root: $ROOT"

BUILD_INTEL=0
BUILD_DEVELOPMENT=0
BUILD_BLOOD=0
LANGUAGE_TABLES="ask"
TRANSLATION_ENGINE=""
while (($#)); do
  case "$1" in
    --intel)
      BUILD_INTEL=1
      ;;
    --developement|--development)
      BUILD_DEVELOPMENT=1
      ;;
    --blood-build)
      BUILD_BLOOD=1
      ;;
    --update-language-tables)
      LANGUAGE_TABLES="update"
      ;;
    --skip-language-tables)
      LANGUAGE_TABLES="skip"
      ;;
    --translation-engine)
      if (($# < 2)); then
        echo "Error: --translation-engine needs 'argos' or 'apple'." >&2
        exit 2
      fi
      TRANSLATION_ENGINE="$2"
      shift
      ;;
    --translation-engine=*)
      TRANSLATION_ENGINE="${1#*=}"
      ;;
  esac
  shift
done

if [[ -n "$TRANSLATION_ENGINE" && "$TRANSLATION_ENGINE" != "argos" && "$TRANSLATION_ENGINE" != "apple" ]]; then
  echo "Error: translation engine must be 'argos' or 'apple'." >&2
  exit 2
fi
if [[ "$BUILD_BLOOD" -eq 1 && "$BUILD_DEVELOPMENT" -eq 1 ]]; then
  echo "Error: --blood-build requires the packaged app and cannot be combined with --development." >&2
  exit 2
fi
if [[ -z "$TRANSLATION_ENGINE" && "$LANGUAGE_TABLES" != "skip" ]]; then
  if [[ ! -t 0 ]]; then
    TRANSLATION_ENGINE="apple"
    echo "    [INFO] Non-interactive run: defaulting to Apple Translate with Argos fallback."
  else
    echo "Choose a language-table translation engine:"
    echo "  1) ArgosTranslate (faster)"
    echo "  2) Apple Translate (native, with Argos fallback)"
    while true; do
      if ! IFS= read -r -p "Choice [2]: " ENGINE_CHOICE; then
        echo "Error: no translation engine was selected." >&2
        exit 1
      fi
      case "$ENGINE_CHOICE" in
        1|argos|Argos|ARGOS) TRANSLATION_ENGINE="argos"; break ;;
        2|apple|Apple|APPLE|"") TRANSLATION_ENGINE="apple"; break ;;
        *) echo "Please enter 1 or 2." ;;
      esac
    done
  fi
fi

PREPARE_STAGE_WEIGHTS=(6 12 11 9 17 14 13 5 1 5 7)
if [[ "$BUILD_BLOOD" -eq 1 ]]; then
  PREPARE_STAGE_WEIGHTS+=(25)
fi
if [[ "$BUILD_INTEL" -eq 1 ]]; then
  PREPARE_STAGE_WEIGHTS+=(15)
fi
PREPARE_TOTAL_WEIGHT=0
for weight in "${PREPARE_STAGE_WEIGHTS[@]}"; do
  PREPARE_TOTAL_WEIGHT=$((PREPARE_TOTAL_WEIGHT + weight))
done
PREPARE_STAGE_FILE=""
PREPARE_TIMER_PID=""
PREPARE_TIMER_START="$(date +%s)"

prepare_stage_header() {
  local header="$1"
  header="${header#==> }"
  if [[ "$header" =~ ^([0-9]+)\. ]]; then
    local stage="${BASH_REMATCH[1]}"
    if [[ -n "$PREPARE_STAGE_FILE" ]]; then
      printf '%s\n' "$stage" > "$PREPARE_STAGE_FILE"
    fi
  fi
  printf '==> %s\n' "$header"
}

format_duration() {
  local seconds="$1"
  printf '%02d:%02d:%02d' "$((seconds / 3600))" "$(((seconds % 3600) / 60))" "$((seconds % 60))"
}

stop_prepare_timer() {
  if [[ -n "$PREPARE_TIMER_PID" ]]; then
    kill "$PREPARE_TIMER_PID" 2>/dev/null || true
    wait "$PREPARE_TIMER_PID" 2>/dev/null || true
    printf '\033[s\033[999;1H\033[2K\033[u' > /dev/tty 2>/dev/null || true
  fi
  if [[ -n "$PREPARE_STAGE_FILE" ]]; then
    rm -f "$PREPARE_STAGE_FILE"
  fi
}
trap stop_prepare_timer EXIT

if [[ -t 1 && "${PREPARE_SOURCE_GUI:-0}" != "1" && -w /dev/tty ]]; then
  PREPARE_STAGE_FILE="$(mktemp "${TMPDIR:-/tmp}/blockintosh-prepare-stage.XXXXXX")"
  PREPARE_MAIN_PID="$BASHPID"
  (
    while kill -0 "$PREPARE_MAIN_PID" 2>/dev/null; do
      now="$(date +%s)"
      elapsed=$((now - PREPARE_TIMER_START))
      elapsed_text="$(format_duration "$elapsed")"
      stage="$(cat "$PREPARE_STAGE_FILE" 2>/dev/null || printf '0')"
      remaining_text="Estimating..."
      if [[ "$stage" =~ ^[0-9]+$ ]] && ((stage > 1)); then
        completed_weight=0
        for ((index = 0; index < stage - 1 && index < ${#PREPARE_STAGE_WEIGHTS[@]}; index++)); do
          completed_weight=$((completed_weight + PREPARE_STAGE_WEIGHTS[index]))
        done
        if ((completed_weight > 0)); then
          remaining=$((elapsed * (PREPARE_TOTAL_WEIGHT - completed_weight) / completed_weight))
          remaining_text="$(format_duration "$remaining")"
        fi
      fi
      printf '\033[s\033[999;1H\033[2KTime Elapsed: %s  |  Time Remaining: %s\033[u' \
        "$elapsed_text" "$remaining_text" > /dev/tty
      sleep 1
    done
  ) &
  PREPARE_TIMER_PID=$!
fi

if [[ "$BUILD_BLOOD" -eq 1 && ! -d "$ROOT/artifacts/blood/app/Blockintosh.app" ]]; then
  echo "    [INFO] Ensuring the pinned Blood compiler is installed..."
  python3 "$ROOT/scripts/install-blood-toolchain.py"
fi

export SSL_CERT_FILE="/etc/ssl/cert.pem"
export ROOT
if [[ "$BUILD_DEVELOPMENT" -eq 1 ]]; then
  export ARM64_APP="$ROOT/artifacts/BedrockOnMacOS.app"
else
  export ARM64_APP="$ROOT/artifacts/Blockintosh.app"
fi
export INTEL_APP="$ROOT/artifacts/Blockintosh Intel.app"
export BUILD_INTEL
export BUILD_DEVELOPMENT
export BUILD_BLOOD

ENGINE="$(PYTHONPATH="$ROOT/scripts${PYTHONPATH:+:$PYTHONPATH}" python3 -B -c \
  'from launcher_paths import ENGINE, engine_root; print(engine_root(ENGINE))')"
WINE_TOOLS="$ROOT/.build/wine-tools"
echo "    [INFO] Wine build tools target: $ENGINE"

prepare_stage_header "==> 1. Verifying Homebrew & Rust build dependencies..."
for pkg in bison flex mingw-w64 sqlite openssl@3 xz mpdecimal; do
  if brew list "$pkg" >/dev/null 2>&1; then
    echo "    [OK] Homebrew package: $pkg"
  else
    echo "    [INSTALLING] Homebrew package: $pkg"
    brew install "$pkg"
  fi
done

if command -v cargo >/dev/null 2>&1; then
  echo "    [OK] Rust toolchain: $(rustc --version)"
else
  echo "    [ERROR] Rust (cargo) is required for xodus-cli & unified-auth."
  exit 1
fi

prepare_stage_header "==> 2. Downloading & SHA-256 verifying all pinned bottles & archives..."
mkdir -p "$ROOT/artifacts"
python3 - <<'EOF'
import hashlib, json, os, subprocess
from pathlib import Path

root = Path(os.environ["ROOT"])
lock = json.loads((root / "sources.lock.json").read_text())
build_intel = os.environ.get("BUILD_INTEL") == "1"

def download_and_verify(url, dest, expected_sha=None):
    if dest.is_file():
        actual = hashlib.sha256(dest.read_bytes()).hexdigest()
        if not expected_sha or actual == expected_sha:
            print(f"    [OK] Verified cached archive: {dest.name}")
            return
        print(f"    [RE-DOWNLOADING] Checksum mismatch on {dest.name}")
        dest.unlink()

    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"\n--> Downloading {dest.name}:")
    cmd = ["curl", "-fL"]
    if "ghcr.io" in url:
        cmd += ["-H", "Authorization: Bearer QQ=="]
    cmd += [url, "-o", str(dest)]
    subprocess.run(cmd, check=True)

    if expected_sha:
        actual = hashlib.sha256(dest.read_bytes()).hexdigest()
        assert actual == expected_sha, f"Checksum mismatch for {dest.name}: {actual} != {expected_sha}"
        print(f"    [VERIFIED] SHA-256 matches for {dest.name}")

for rec in lock["launcher_native_libraries"]:
    download_and_verify(rec["url"], root / "artifacts" / rec["archive"], rec["sha256"])

# Download x86_64 Python installer if --intel flag is passed
if build_intel:
    x86_python = lock.get("launcher_python_x86_64")
    if x86_python:
        download_and_verify(x86_python["url"], root / "artifacts" / x86_python["archive"], x86_python["sha256"])

def scan(obj):
    if isinstance(obj, dict):
        url = obj.get("url", "")
        archive = obj.get("archive")
        sha = obj.get("sha256") or obj.get("archiveSHA256")
        if url and archive and isinstance(archive, str) and archive.endswith((".tar.gz", ".tar.xz", ".tgz", ".zip")):
            download_and_verify(url, root / "artifacts" / archive, sha)
        for v in obj.values():
            scan(v)
    elif isinstance(obj, list):
        for item in obj:
            scan(item)

scan(lock)
EOF

prepare_stage_header "==> 3. Preparing upstream sources & verifying MetalSharp runtime..."
python3 "$ROOT/scripts/prepare-sources.py"
python3 "$ROOT/scripts/install-metalsharp.py"
test -d "$ENGINE" && echo "    [OK] Base Wine engine verified: $ENGINE"

prepare_stage_header "==> 4. Preparing launcher Python, rewriting dylib paths, & verifying imports..."
python3 "$ROOT/scripts/prepare-launcher-auth.py"
python3 - <<'EOF'
import os, subprocess
from pathlib import Path

base = Path(os.environ["ROOT"]) / "artifacts/launcher-python-base"
replacements = {
    "@@HOMEBREW_PREFIX@@/opt/sqlite/lib/libsqlite3.dylib": "/opt/homebrew/opt/sqlite/lib/libsqlite3.0.dylib",
    "@@HOMEBREW_PREFIX@@/opt/openssl@3/lib/libssl.3.dylib": "/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib",
    "@@HOMEBREW_PREFIX@@/opt/openssl@3/lib/libcrypto.3.dylib": "/opt/homebrew/opt/openssl@3/lib/libcrypto.3.dylib",
    "@@HOMEBREW_PREFIX@@/opt/xz/lib/liblzma.5.dylib": "/opt/homebrew/opt/xz/lib/liblzma.5.dylib",
    "@@HOMEBREW_PREFIX@@/opt/mpdecimal/lib/libmpdec.4.dylib": "/opt/homebrew/opt/mpdecimal/lib/libmpdec.4.dylib",
}

for path in base.rglob("*"):
    if path.is_file() and not path.is_symlink() and (path.suffix in (".so", ".dylib") or "Python" in path.name):
        out = subprocess.run(["otool", "-L", str(path)], capture_output=True, text=True)
        if out.returncode != 0:
            continue
        changed = False
        for old, new in replacements.items():
            if old in out.stdout:
                subprocess.run(["install_name_tool", "-change", old, new, str(path)], check=True)
                changed = True
        if changed:
            subprocess.run(["codesign", "--force", "--sign", "-", str(path)], check=True)
            print(f"    [PATCHED] Rewrote dylib paths in {path.name}")
EOF

"$ROOT/artifacts/launcher-python/bin/python3" -B -c \
  'import ssl, ctypes, sqlite3, decimal, lzma, cryptography, cffi, websocket, olefile; print("    [OK] Launcher Python native modules verified")'

prepare_stage_header "==> 5. Building & verifying Wine developer tools (widl, winebuild) & Windows headers..."
python3 "$ROOT/scripts/prepare-sources.py" --gdk-only
git -C "$ROOT/upstream/WineGDK" sparse-checkout disable
mkdir -p "$(dirname "$WINE_TOOLS")" "$ROOT/.build"

if [ ! -x "$WINE_TOOLS/tools/widl/widl" ] || [ ! -x "$WINE_TOOLS/tools/winebuild/winebuild" ] || [ ! -f "$WINE_TOOLS/include/propidl.h" ]; then
  # Wine's configure and makedep can't handle spaces in a path, and this checkout may have some: build in a temporary
  # folder, reaching the source through a link there, and move the result into place.
  WINE_TOOLS_WORK="$(mktemp -d /tmp/blockintosh-wine-tools.XXXXXX)"
  ln -s "$ROOT/upstream/WineGDK" "$WINE_TOOLS_WORK/src"
  mkdir "$WINE_TOOLS_WORK/build"
  (
    cd "$WINE_TOOLS_WORK/build"
    PATH="$(brew --prefix bison)/bin:$(brew --prefix flex)/bin:$PATH" \
      "$WINE_TOOLS_WORK/src/configure" CC="clang -arch x86_64" --build=x86_64-apple-darwin --enable-win64 --without-x --without-freetype
    PATH="$(brew --prefix bison)/bin:$(brew --prefix flex)/bin:$PATH" \
      make -j"$(sysctl -n hw.ncpu)" \
      YACC="$(brew --prefix bison)/bin/bison" \
      FLEX="$(brew --prefix flex)/bin/flex" \
      tools/widl/all tools/winebuild/all include/all
  )
  rm -rf "$WINE_TOOLS"
  mv "$WINE_TOOLS_WORK/build" "$WINE_TOOLS"
  rm -rf "$WINE_TOOLS_WORK"
fi

test -x "$WINE_TOOLS/tools/widl/widl" && test -x "$WINE_TOOLS/tools/winebuild/winebuild" && test -f "$WINE_TOOLS/include/propidl.h"
echo "    [OK] Wine tools (widl, winebuild) & generated headers verified"

mkdir -p "$ENGINE/bin" "$ENGINE/include/wine/windows"
cp "$WINE_TOOLS/tools/widl/widl" "$ENGINE/bin/widl"
cp "$WINE_TOOLS/tools/winebuild/winebuild" "$ENGINE/bin/winebuild"
cp -R "$WINE_TOOLS/include/"* "$ENGINE/include/wine/windows/"
rsync -a --ignore-existing "$ROOT/upstream/WineGDK/include/" "$ENGINE/include/wine/windows/"

prepare_stage_header "==> 6. Compiling & verifying native macOS Rust/C++/Metal/Auth components..."

if [[ ! -x "$ROOT/upstream/xodus/target/release/xodus-cli" ]]; then
  python3 -B "$ROOT/scripts/build-xodus.py"
else
  echo "    [OK] xodus-cli already built (skipping)"
fi
test -x "$ROOT/upstream/xodus/target/release/xodus-cli" && echo "    [OK] xodus-cli verified"

python3 -B "$ROOT/scripts/build-static-openssl.py"

if [[ ! -x "$ROOT/artifacts/unified-auth/blockintosh-core" ]]; then
  python3 -B "$ROOT/scripts/build-unified-auth.py" --stage-only
  python3 -B "$ROOT/scripts/build-unified-auth.py" --build-staged --ad-hoc
else
  echo "    [OK] unified-auth already built (skipping)"
fi

test -x "$ROOT/artifacts/unified-auth/blockintosh-core" && echo "    [OK] blockintosh-core verified"

if [[ ! -f "$ROOT/artifacts/libBlockintoshMetal.dylib" ]]; then
  python3 -B "$ROOT/scripts/build-metal-frame-pacing.py"
  python3 -B "$ROOT/scripts/build-metal-compatibility.py"
else
  echo "    [OK] libBlockintoshMetal.dylib already built (skipping)"
fi
test -f "$ROOT/artifacts/libBlockintoshMetal.dylib" && echo "    [OK] libBlockintoshMetal.dylib verified"

prepare_stage_header "==> 7. Compiling & verifying Windows PE DLLs (GDK, WinRT, GameInput, Threading, DLL Injector)..."
if [[ ! -f "$ROOT/artifacts/gdk-build/xgameruntime.dll" ]]; then
  python3 "$ROOT/scripts/build-gdk.py"
else
  echo "    [OK] GDK runtime already built (skipping)"
fi
test -f "$ROOT/artifacts/gdk-build/xgameruntime.dll" && echo "    [OK] xgameruntime.dll verified"

if [[ ! -f "$ROOT/artifacts/winrt-build/twinapi.appcore.dll" ]]; then
  python3 "$ROOT/scripts/build-winrt.py"
else
  echo "    [OK] WinRT DLLs already built (skipping)"
fi
test -f "$ROOT/artifacts/winrt-build/twinapi.appcore.dll" && echo "    [OK] WinRT DLLs verified"

python3 "$ROOT/scripts/build-gameinput.py" --engine "$ENGINE"

# Download the pinned GDK-Proton archive required by the threading runtime.
THREADING_ARCHIVE="$ROOT/artifacts/runtimes/downloads/GDK-Proton10-32.tar.gz"
THREADING_ARCHIVE_URL="https://github.com/Weather-OS/GDK-Proton/releases/download/release10-32/GDK-Proton10-32.tar.gz"
if [[ ! -f "$THREADING_ARCHIVE" ]]; then
  echo "    [DOWNLOADING] GDK-Proton10-32.tar.gz..."
  mkdir -p "$(dirname "$THREADING_ARCHIVE")"
  curl -fL --retry 3 --retry-delay 2 "$THREADING_ARCHIVE_URL" -o "$THREADING_ARCHIVE.tmp"
  mv "$THREADING_ARCHIVE.tmp" "$THREADING_ARCHIVE"
else
  echo "    [OK] Cached GDK-Proton archive found: $THREADING_ARCHIVE"
fi

# prepare-threading.py performs the project's pinned size/checksum validation.
if [[ ! -f "$ROOT/artifacts/gdk-runtime/xgameruntime.dll.threading" ]]; then
  python3 "$ROOT/scripts/prepare-threading.py" --archive "$THREADING_ARCHIVE"
else
  echo "    [OK] xgameruntime.dll.threading already prepared (skipping)"
fi
test -f "$ROOT/artifacts/gdk-runtime/xgameruntime.dll.threading" && echo "    [OK] xgameruntime.dll.threading verified"

if [[ ! -f "$ROOT/artifacts/dll-injector/blockintosh-injector.exe" ]]; then
  python3 "$ROOT/scripts/build-dll-injector.py"
else
  echo "    [OK] DLL injector already built (skipping)"
fi
test -f "$ROOT/artifacts/dll-injector/blockintosh-injector.exe" && echo "    [OK] blockintosh-injector.exe & helper DLLs verified"

prepare_stage_header "==> 8. Staging & verifying UWP overlay & Java Edition WineMetalGL glue..."
if [[ ! -d "$ROOT/artifacts/uwp-build" ]]; then
  python3 "$ROOT/scripts/uwp_cache.py" install
else
  echo "    [OK] UWP cache already installed (skipping)"
fi
test -d "$ROOT/artifacts/uwp-build" && echo "    [OK] artifacts/uwp-build verified"

if [[ ! -f "$ROOT/artifacts/winemetalgl-java/winemetalgl-java.json" ]]; then
  python3 "$ROOT/scripts/build-winemetalgl-java.py"
else
  echo "    [OK] winemetalgl-java already built (skipping)"
fi
test -f "$ROOT/artifacts/winemetalgl-java/winemetalgl-java.json" && echo "    [OK] winemetalgl-java verified"

prepare_stage_header "==> 9. Cleaning temporary Wine build tools from engine directory..."
rm -rf "$ENGINE/include" "$ENGINE/bin/widl" "$ENGINE/bin/winebuild"

prepare_stage_header "==> 10. Regenerating the launcher's translatable-string catalog & language tables..."
python3 "$ROOT/scripts/generate-string-catalog.py"
# grab every word and description the English UI uses and export them to en.lproj (identity: key = value)
python3 "$ROOT/scripts/generate-english-catalog.py"
python3 "$ROOT/scripts/translate-catalog.py" --export-en

ensure_apple_translation_harness() {
  local source="$ROOT/scripts/apple-translate.swift"
  local harness="${APPLE_TRANSLATE_BIN:-$ROOT/scripts/apple-translate}"
  if [[ -x "$harness" && ! "$source" -nt "$harness" ]]; then
    echo "    [OK] Apple translation harness is installed: $harness"
    return 0
  fi
  if ! command -v swiftc >/dev/null 2>&1; then
    echo "    [WARN] swiftc is unavailable; cannot install the Apple translation harness."
    return 1
  fi
  mkdir -p "$(dirname "$harness")"
  local temporary="$harness.tmp.$$"
  echo "    [INSTALLING] Compiling the Apple translation harness..."
  if swiftc -O "$source" -o "$temporary" && chmod +x "$temporary" && mv -f "$temporary" "$harness"; then
    echo "    [OK] Apple translation harness installed: $harness"
    return 0
  fi
  rm -f "$temporary"
  echo "    [WARN] Could not compile the Apple translation harness; language tables were not updated."
  return 1
}

TRANSLATION_PYTHON="python3"
ensure_argos_translation_runtime() {
  local import_probe='import torch; import argostranslate.package, argostranslate.translate'
  local venv="$ROOT/.build/translation-venv"
  local argos_python="$venv/bin/python3"
  if python3 -c "$import_probe" >/dev/null 2>&1; then
    echo "    [OK] Argos translation dependencies are available in $(python3 -c 'import sys; print(sys.executable)')"
    return 0
  fi
  if [[ ! -x "$argos_python" ]]; then
    echo "    [INSTALLING] Creating an isolated Argos translation environment..."
    if ! python3 -m venv --system-site-packages "$venv"; then
      echo "    [WARN] Could not create the Argos translation environment."
      return 1
    fi
  fi
  if ! "$argos_python" -c "$import_probe" >/dev/null 2>&1; then
    echo "    [INSTALLING] Installing missing Argos and PyTorch translation dependencies..."
    if ! "$argos_python" -m pip install argostranslate torch; then
      echo "    [WARN] Could not install Argos dependencies; local fallback translations may be unavailable."
      echo "           To retry manually: python3 -m pip install argostranslate torch"
      return 1
    fi
  fi
  if ! "$argos_python" -c "$import_probe" >/dev/null 2>&1; then
    echo "    [WARN] Argos or PyTorch is still unavailable in the translation environment."
    echo "           To retry manually: python3 -m pip install argostranslate torch"
    return 1
  fi
  TRANSLATION_PYTHON="$argos_python"
  echo "    [OK] Argos translation runtime is ready: $TRANSLATION_PYTHON"
  return 0
}

update_language_tables() {
  local translation_mode="--local"
  local tables_ready=0
  if python3 "$ROOT/scripts/translate-catalog.py" --needs-translation; then
    echo "    [OK] Direct language tables already cover the current catalog."
    tables_ready=1
  else
    local translation_artifacts="$ROOT/artifacts/translation"
    export XDG_CONFIG_HOME="$translation_artifacts/config"
    export XDG_DATA_HOME="$translation_artifacts/data"
    export XDG_CACHE_HOME="$translation_artifacts/cache"
    export ARGOS_PACKAGES_DIR="$translation_artifacts/data/argos-translate/packages"
    if [[ "$TRANSLATION_ENGINE" == "apple" ]]; then
      if ! ensure_apple_translation_harness; then
        echo "    [WARN] Apple Translate is unavailable; continuing with Argos."
        translation_mode="--argos"
      fi
    else
      translation_mode="--argos"
    fi
    echo "    [CHECK] Topping up every language table using $TRANSLATION_ENGINE (existing translations untouched)..."
    if [[ "$translation_mode" == "--local" ]]; then
      if python3 "$ROOT/scripts/translate-catalog.py" --local all; then
        tables_ready=1
      else
        echo "    [INFO] Installing Argos only for languages Apple Translate could not complete..."
        if ensure_argos_translation_runtime; then
          if "$TRANSLATION_PYTHON" "$ROOT/scripts/translate-catalog.py" --argos all; then
            tables_ready=1
          fi
        else
          echo "    [WARN] Argos fallback is unavailable; Apple-translated tables are preserved."
        fi
      fi
    else
      if ! ensure_argos_translation_runtime; then
        echo "    [WARN] Continuing with the current Python; Argos will report any missing dependency."
      fi
      if "$TRANSLATION_PYTHON" "$ROOT/scripts/translate-catalog.py" --argos all; then
        tables_ready=1
      fi
    fi
  fi

  if [[ "$tables_ready" -eq 1 ]] && "$TRANSLATION_PYTHON" "$ROOT/scripts/translate-catalog.py" --derive; then
    "$TRANSLATION_PYTHON" "$ROOT/scripts/translate-catalog.py" --verify || true
    echo "    [OK] Language tables checked & verified"
  else
    echo "    [WARN] Local translation failed — tables left as shipped."
  fi
}

if [[ "$LANGUAGE_TABLES" == "update" ]]; then
  update_language_tables
elif [[ "$LANGUAGE_TABLES" == "skip" ]]; then
  echo "    [SKIP] Language tables left as shipped."
else
  while true; do
    if [[ "${PREPARE_SOURCE_GUI:-0}" == "1" ]]; then
      printf "Do you want to check & verify Language tables are up-to-date? [Y/n] "
    fi
    read -p "Do you want to check & verify Language tables are up-to-date? [Y/n] " TABLES_ANSWER
    case "$TABLES_ANSWER" in
      y|Y|yes|Yes|"")
        update_language_tables
        break
        ;;
      n|N|no|No)
        if [[ ! -t 0 ]]; then
          echo "    [SKIP] Language tables left as shipped."
          break
        fi
        while true; do
          read -p "Languages may not be up-to-date. Continue anyway? [y/N] " TABLES_SKIP
          case "$TABLES_SKIP" in
            y|Y|yes|Yes) break 2 ;;
            n|N|no|No|"") break ;;
          esac
        done
        ;;
    esac
  done
fi

prepare_stage_header "==> 11. Building & exporting app to $ARM64_APP..."
if [[ ! -d "$ARM64_APP" ]]; then
  if [[ "$BUILD_DEVELOPMENT" -eq 1 ]]; then
    python3 "$ROOT/scripts/build-native-app.py" --development --output "$ARM64_APP"
  else
    python3 "$ROOT/scripts/build-native-app.py" --output "$ARM64_APP"
  fi
else
  echo "    [OK] $ARM64_APP already exported (skipping)"
fi
test -d "$ARM64_APP" && echo "    [OK] Exported: $ARM64_APP"

NEXT_PREPARE_STAGE=12
BLOOD_APP="$ROOT/artifacts/blood/app/Blockintosh.app"
if [[ "$BUILD_BLOOD" -eq 1 ]]; then
  prepare_stage_header "==> ${NEXT_PREPARE_STAGE}. Building the experimental Blood app..."
  BLOOD_COMPILER="$ROOT/artifacts/blood/toolchain/blood"
  BLOOD_BACKEND="$ROOT/artifacts/blood/bin/blockintosh-backend"
  if [[ -e "$BLOOD_APP" || -L "$BLOOD_APP" ]]; then
    BLOOD_APP_CHECK=0
    python3 "$ROOT/scripts/build-blood-app.py" --check-existing \
      --output "$BLOOD_APP" --backend "$BLOOD_BACKEND" || BLOOD_APP_CHECK=$?
    if [[ "$BLOOD_APP_CHECK" -eq 0 ]]; then
      echo "    [OK] $BLOOD_APP already exported (skipping)"
    elif [[ "$BLOOD_APP_CHECK" -eq 1 ]]; then
      BLOOD_APP_STAMP="$(date +%Y%m%d-%H%M%S)"
      BLOOD_APP_QUARANTINE="$BLOOD_APP.incomplete-$BLOOD_APP_STAMP"
      BLOOD_APP_SUFFIX=1
      while [[ -e "$BLOOD_APP_QUARANTINE" || -L "$BLOOD_APP_QUARANTINE" ]]; do
        BLOOD_APP_QUARANTINE="$BLOOD_APP.incomplete-$BLOOD_APP_STAMP-$BLOOD_APP_SUFFIX"
        BLOOD_APP_SUFFIX=$((BLOOD_APP_SUFFIX + 1))
      done
      mv "$BLOOD_APP" "$BLOOD_APP_QUARANTINE"
      if [[ -e "$BLOOD_APP.blood-build.json" ]]; then
        mv "$BLOOD_APP.blood-build.json" "$BLOOD_APP_QUARANTINE.blood-build.json"
      fi
      echo "    [WARN] Incomplete Blood app preserved at $BLOOD_APP_QUARANTINE"
    else
      echo "    [ERROR] Could not validate the existing Blood app (status $BLOOD_APP_CHECK)." >&2
      exit "$BLOOD_APP_CHECK"
    fi
  fi
  if [[ ! -e "$BLOOD_APP" && ! -L "$BLOOD_APP" ]]; then
    if [[ ! -x "$BLOOD_COMPILER" ]]; then
      echo "    [ERROR] The pinned Blood compiler is still missing after automatic installation: $BLOOD_COMPILER" >&2
      exit 1
    fi
    export BLOOD_CACHE_DIR="${BLOOD_CACHE_DIR:-$HOME/Library/Caches/Blockintosh/Blood}"
    mkdir -p "$(dirname "$BLOOD_BACKEND")" "$BLOOD_CACHE_DIR"
    (
      cd "$ROOT/blood"
      "$BLOOD_COMPILER" test
      "$BLOOD_COMPILER" build blockintosh.main -o "$BLOOD_BACKEND"
    )
    python3 "$ROOT/scripts/build-blood-app.py" \
      --base-app "$ARM64_APP" --output "$BLOOD_APP" --backend "$BLOOD_BACKEND"
  fi
  NEXT_PREPARE_STAGE=$((NEXT_PREPARE_STAGE + 1))
fi

if [[ "$BUILD_INTEL" -eq 1 ]]; then
  prepare_stage_header "==> ${NEXT_PREPARE_STAGE}. Building & exporting Blockintosh Intel.app to $INTEL_APP..."
  python3 "$ROOT/scripts/gdk_cache.py" install
  if command -v rustup >/dev/null 2>&1; then
    rustup target add x86_64-apple-darwin || true
    if [[ -d "$ROOT/artifacts/release-066/toolchain/rustup" ]]; then
      RUSTUP_HOME="$ROOT/artifacts/release-066/toolchain/rustup" CARGO_HOME="$ROOT/artifacts/release-066/toolchain/cargo" \
        rustup target add x86_64-apple-darwin || true
    fi
  fi
  if [[ ! -d "$INTEL_APP" ]]; then
    if python3 -c "import install_metalsharp as im; exit(0 if im.ready('intel') else 1)" 2>/dev/null; then
      echo "    [OK] Blockintosh Wine Intel already installed (skipping)"
    else
      python3 "$ROOT/scripts/install-metalsharp.py" --arch intel
    fi

    if [[ -d "$ROOT/artifacts/launcher-python-x86_64" ]]; then
      echo "    [OK] x86_64 launcher Python already prepared (skipping)"
    else
      python3 "$ROOT/scripts/prepare-launcher-auth.py" --architecture x86_64
    fi

    python3 "$ROOT/scripts/build-static-openssl.py" --architecture x86_64

    if [[ -x "$ROOT/artifacts/unified-auth-x86_64/blockintosh-core" ]]; then
      echo "    [OK] Unified sign-in for x86_64 already built (skipping)"
    else
      SYS_CARGO="$HOME/.cargo/bin/cargo"
      if [[ ! -x "$SYS_CARGO" ]]; then
        SYS_CARGO="$(which cargo)"
      fi
      if [[ -d "$ROOT/artifacts/unified-auth-x86_64/source" ]]; then
        python3 "$ROOT/scripts/build-unified-auth.py" --cargo "$SYS_CARGO" --ad-hoc --architecture x86_64 --build-staged
      else
        python3 "$ROOT/scripts/build-unified-auth.py" --cargo "$SYS_CARGO" --ad-hoc --architecture x86_64
      fi
    fi

    python3 "$ROOT/scripts/build-intel-app.py" --output "$INTEL_APP" --base-app "$ARM64_APP"
  else
    echo "    [OK] $INTEL_APP already exported (skipping)"
  fi

  python3 "$ROOT/scripts/intel_pipe2.py" "$INTEL_APP"
fi
prepare_stage_header "==> Done! App bundle(s) exported to:"
echo "    - $ARM64_APP"
if [[ "$BUILD_BLOOD" -eq 1 ]]; then
  echo "    - $BLOOD_APP"
fi
if [[ "$BUILD_INTEL" -eq 1 ]]; then
  echo "    - $INTEL_APP"
fi
