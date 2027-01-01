#!/usr/bin/env bash
# Sparky installer. Installs for the current user, in place: this checkout is the install.
#
#   ./install.sh                 install everything with sensible defaults
#   ./install.sh --dry-run       show what it would do, change nothing
#   ./install.sh --uninstall     remove services, links and extensions (add --purge to also delete data)
#
# It never uses sudo by itself. Missing system packages are listed with the command to install them;
# pass --install-deps to run that command for you.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DATA_HOME=${XDG_DATA_HOME:-$HOME/.local/share}
CONFIG_HOME=${XDG_CONFIG_HOME:-$HOME/.config}
DATA=$DATA_HOME/sparky
CONF=$CONFIG_HOME/sparky
BIN=$HOME/.local/bin
EXTDIR=$DATA_HOME/gnome-shell/extensions
UNITS=$CONFIG_HOME/systemd/user
VENV=$HERE/.venv

VOICE=kokoro          # kokoro | piper
WHISPER=base.en       # base.en (fast) | small.en (more accurate) | ...
GPU=0                 # 1: also install the NVIDIA libraries for GPU transcription
SERVICE=1 EXTENSIONS=1 DESK=1 WAKE=1
DEPS=0 DRY=0 UNINSTALL=0 PURGE=0

usage() { sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; cat <<'EOF'

Options:
  --voice kokoro|piper     speech voice (default kokoro: more natural, ~450 MB; piper: ~60 MB, plainer)
  --whisper MODEL          speech recognition model (default base.en; small.en is more accurate but slower on a CPU;
                           parakeet, or a path to a .gguf model, uses NVIDIA Parakeet instead of Whisper)
  --gpu                    install the NVIDIA libraries and let Whisper use a GPU (default: CPU only)
  --no-service             do not install or start the systemd user services
  --no-extensions          do not install the GNOME Shell extensions (no top-bar menu, no on-screen face)
  --no-desk                do not install the `desk` desktop-control toolkit and its Claude Code skill
  --no-wake-models         skip the small speech-feature models used for trained wake words
  --install-deps           run `sudo apt-get install` for missing system packages (Debian/Ubuntu)
  --dry-run                print every step without doing it
  --uninstall [--purge]    remove it again; --purge also deletes recordings, models, history and settings
EOF
}

while [ $# -gt 0 ]; do
    case $1 in
        --voice) VOICE=$2; shift ;;
        --whisper) WHISPER=$2; shift ;;
        --gpu) GPU=1 ;;
        --no-service) SERVICE=0 ;;
        --no-extensions) EXTENSIONS=0 ;;
        --no-desk) DESK=0 ;;
        --no-wake-models) WAKE=0 ;;
        --install-deps) DEPS=1 ;;
        --dry-run) DRY=1 ;;
        --uninstall) UNINSTALL=1 ;;
        --purge) PURGE=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
    shift
done
case $VOICE in kokoro|piper) ;; *) echo "--voice must be kokoro or piper" >&2; exit 2 ;; esac

say()  { printf '\033[1m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[33mwarning:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }
run()  { if [ "$DRY" = 1 ]; then printf '   $ %s\n' "$*"; else "$@"; fi; }
have() { command -v "$1" >/dev/null 2>&1; }

[ "$(id -u)" != 0 ] || die "run this as your normal user, not as root"
[ "$(uname -s)" = Linux ] || die "Sparky needs Linux"

# ---------------------------------------------------------------------------------------------------
uninstall() {
    say "Stopping and removing the services"
    for u in sparky sparky-aec; do
        run systemctl --user disable --now "$u.service" 2>/dev/null || true
        run rm -f "$UNITS/$u.service"
    done
    run systemctl --user daemon-reload || true
    say "Removing links"
    run rm -f "$BIN/sparky" "$BIN/desk" "$HOME/.claude/skills/desk"
    for e in sparky@iron-mind.ai desk@iron-mind.ai; do
        [ -L "$EXTDIR/$e" ] && run rm -f "$EXTDIR/$e"
    done
    if have gsettings && [ "$DRY" = 0 ]; then
        python3 - <<'PY'
import ast, subprocess
cur = ast.literal_eval(subprocess.run(['gsettings', 'get', 'org.gnome.shell', 'enabled-extensions'],
                                      capture_output=True, text=True).stdout.strip().replace('@as ', ''))
new = [e for e in cur if e not in ('sparky@iron-mind.ai', 'desk@iron-mind.ai')]
if new != cur:
    subprocess.run(['gsettings', 'set', 'org.gnome.shell', 'enabled-extensions', repr(new)])
PY
    fi
    if [ "$PURGE" = 1 ]; then
        say "Deleting recordings, models, history and settings"
        run rm -rf "$DATA" "$CONF" "$VENV"
    else
        echo "   kept $DATA and $CONF (recordings, trained words, history, settings); add --purge to delete them"
    fi
    say "Done. Log out and back in to unload the extensions."
}
if [ "$UNINSTALL" = 1 ]; then uninstall; exit 0; fi

# ---------------------------------------------------------------------------------------------------
say "Checking this machine"
missing_apt=()
need_cmd() {     # command, apt package
    have "$1" || missing_apt+=("$2")
}
need_py() {      # python statement that must work with the system python, apt package
    python3 -c "$1" >/dev/null 2>&1 || missing_apt+=("$2")
}
have systemctl || die "systemd is required (user services)"
have python3 || die "python3 is required"
need_cmd arecord alsa-utils
need_cmd aplay alsa-utils
need_cmd pw-record pipewire-bin
need_cmd pw-cli pipewire-bin
need_cmd pipewire pipewire
need_py "import gi" python3-gi
need_py "import gi; gi.require_version('Atspi', '2.0')" gir1.2-atspi-2.0
need_py "import PIL" python3-pil
# the radio, the sessions viewer and the hand mouse draw their own windows
need_py "import gi; gi.require_version('Gtk', '3.0')" gir1.2-gtk-3.0
need_py "import cairo, gi; gi.require_foreign('cairo')" python3-gi-cairo
if [ "$DESK" = 1 ]; then
    need_py "import gi; gi.require_version('Gst', '1.0')" gir1.2-gstreamer-1.0
    gst-inspect-1.0 pipewiresrc >/dev/null 2>&1 || missing_apt+=(gstreamer1.0-pipewire)
fi
ls /usr/lib/*/spa-0.2/aec/libspa-aec-webrtc.so >/dev/null 2>&1 || missing_apt+=(libspa-0.2-modules)
mapfile -t missing_apt < <(printf '%s\n' "${missing_apt[@]:-}" | sed '/^$/d' | sort -u)

if [ "${#missing_apt[@]}" -gt 0 ]; then
    echo "   missing system packages: ${missing_apt[*]}"
    if [ "$DEPS" = 1 ]; then
        have apt-get || die "--install-deps only knows apt; install the equivalents of: ${missing_apt[*]}"
        run sudo apt-get install -y "${missing_apt[@]}"
    else
        echo "   install them with:  sudo apt-get install -y ${missing_apt[*]}"
        echo "   (or re-run with --install-deps). Continuing; some features will not work until they are there."
    fi
fi

if have gnome-shell; then
    gv=$(gnome-shell --version 2>/dev/null | grep -o '[0-9]\+' | head -1 || true)
    echo "   GNOME Shell ${gv:-?}"
    [ -z "$gv" ] || [ "$gv" -ge 49 ] || { warn "GNOME Shell $gv is older than the 49 these extensions were written for"; EXTENSIONS=0; }
else
    warn "GNOME Shell not found: the on-screen face and top-bar menu (and desk) need it; the voice assistant itself does not"
    EXTENSIONS=0; DESK=0
fi
[ "${XDG_SESSION_TYPE:-}" = wayland ] || warn "this is not a Wayland session; desk (desktop control) needs Wayland"
have claude || warn "the 'claude' command (Claude Code) is not on PATH. Sparky needs it, installed and logged in. See https://docs.claude.com/en/docs/claude-code"

# ---------------------------------------------------------------------------------------------------
say "Python environment ($VENV)"
if [ ! -x "$VENV/bin/python" ]; then
    if have uv; then
        run uv venv --python 3.12 "$VENV"
    elif have python3.12; then
        run python3.12 -m venv "$VENV"
    elif have python3.11; then
        run python3.11 -m venv "$VENV"
    else
        die "need 'uv' (https://docs.astral.sh/uv/) or python3.11/3.12 to build the environment: the system python may be too new for the speech packages"
    fi
fi
PKGS=(faster-whisper piper-tts kokoro-onnx webrtcvad-wheels numpy)
[ "$GPU" = 1 ] && PKGS+=(nvidia-cublas-cu12 nvidia-cudnn-cu12)
# faster-whisper stays installed either way: it is the fallback if Parakeet cannot load
PARAKEET=0
case $WHISPER in parakeet|*.gguf) PARAKEET=1; PKGS+=('transcribe-cpp==0.6.*') ;; esac
if have uv; then
    run uv pip install --python "$VENV/bin/python" "${PKGS[@]}"
else
    run "$VENV/bin/python" -m pip install --upgrade "${PKGS[@]}"
fi

# ---------------------------------------------------------------------------------------------------
# The virtual keyboard (`sparky keyboard`) has its own environment: hand tracking brings a lot of packages.
say "Virtual keyboard (hand tracking, $HERE/.venv-kbd)"
KBD=$HERE/.venv-kbd
if [ ! -x "$KBD/bin/python" ]; then
    if have uv; then run uv venv --python 3.12 "$KBD"; else run "$VENV/bin/python" -m venv "$KBD"; fi
fi
if have uv; then
    run uv pip install --python "$KBD/bin/python" mediapipe av
else
    run "$KBD/bin/python" -m pip install --upgrade mediapipe av
fi
run mkdir -p "$DATA/models"
[ -s "$DATA/models/hand_landmarker.task" ] || run curl -fL --progress-bar -o "$DATA/models/hand_landmarker.task" \
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task"
have v4l2-ctl || warn "v4l-utils is not installed: the keyboard cannot stop a webcam lowering its frame rate in dim light (sudo apt-get install v4l-utils)"

# ---------------------------------------------------------------------------------------------------
say "Models (stored in $DATA)"
run mkdir -p "$DATA/voices" "$CONF"
if [ ! -f "$DATA/voices/en_GB-alan-medium.onnx" ]; then
    run "$VENV/bin/python" -W ignore -m piper.download_voices en_GB-alan-medium --download-dir "$DATA/voices"
fi
if [ "$VOICE" = kokoro ]; then
    run mkdir -p "$DATA/voices/kokoro"
    for f in kokoro-v1.0.onnx kokoro-v1.0.int8.onnx voices-v1.0.bin; do
        [ -s "$DATA/voices/kokoro/$f" ] || run curl -fL --progress-bar -o "$DATA/voices/kokoro/$f" \
            "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/$f"
    done
fi
[ "$WAKE" = 0 ] || run "$VENV/bin/python" -W ignore -m sparky.wake
if [ "$PARAKEET" = 1 ]; then      # nothing to download: the model file is Handy's, or your own
    if [ "$WHISPER" = parakeet ]; then
        compgen -G "$DATA_HOME/com.pais.handy/models/parakeet*.gguf" >/dev/null ||
        compgen -G "${HF_HUB_CACHE:-${HF_HOME:-$HOME/.cache/huggingface}/hub}/models--*parakeet*/snapshots/*/*.gguf" >/dev/null ||
            warn "no Parakeet model from Handy found; download one in Handy, or Sparky falls back to Whisper base.en"
    else
        [ -f "${WHISPER/#\~/$HOME}" ] || warn "$WHISPER not found; Sparky falls back to Whisper base.en"
    fi
else
    run "$VENV/bin/python" -W ignore -c "
from faster_whisper import WhisperModel
WhisperModel('$WHISPER', device='cpu', compute_type='int8')
print('speech recognition model ready: $WHISPER')"
fi

# ---------------------------------------------------------------------------------------------------
say "Settings ($CONF)"
if [ ! -f "$CONF/config.toml" ]; then
    voice_line='voice = "en_GB-alan-medium"'
    [ "$VOICE" = kokoro ] && voice_line='voice = "kokoro:am_puck"'
    dev_line='whisper_device = "cpu"'
    [ "$GPU" = 1 ] && dev_line='whisper_device = "auto"'
    if [ "$DRY" = 1 ]; then
        echo "   would write $CONF/config.toml (whisper_model = $WHISPER, $voice_line, $dev_line)"
    else
        cat > "$CONF/config.toml" <<EOF
# Sparky settings. Every option, with its default and what it does: config.example.toml in the
# repository, or docs/configuration.md. Restart after editing: systemctl --user restart sparky
whisper_model = "$WHISPER"
$dev_line
$voice_line
EOF
    fi
else
    echo "   keeping your existing $CONF/config.toml"
fi
[ -f "$CONF/persona.local.md" ] || echo "   optional: $CONF/persona.local.md adds your own instructions for the assistant (see docs/personalising.md)"

# ---------------------------------------------------------------------------------------------------
say "Commands"
run mkdir -p "$BIN"
run ln -sfn "$HERE/bin/sparky" "$BIN/sparky"
if [ "$DESK" = 1 ]; then
    run ln -sfn "$HERE/bin/desk" "$BIN/desk"
    if [ -d "$HOME/.claude" ]; then
        run mkdir -p "$HOME/.claude/skills"
        run ln -sfn "$HERE/skill/desk" "$HOME/.claude/skills/desk"
    fi
fi
case ":$PATH:" in *":$BIN:"*) ;; *) warn "$BIN is not on your PATH; add it to use the 'sparky' command" ;; esac

# ---------------------------------------------------------------------------------------------------
if [ "$SERVICE" = 1 ]; then
    say "Services"
    run mkdir -p "$UNITS"
    pw=$(command -v pipewire || echo /usr/bin/pipewire)
    for u in sparky sparky-aec; do
        if [ "$DRY" = 1 ]; then
            echo "   would write $UNITS/$u.service"
        else
            sed -e "s|@INSTALL_DIR@|$HERE|g" -e "s|@PIPEWIRE@|$pw|g" "$HERE/sparky/systemd/$u.service.in" > "$UNITS/$u.service"
        fi
    done
    run systemctl --user daemon-reload
    run systemctl --user enable --now sparky-aec.service sparky.service
fi

# ---------------------------------------------------------------------------------------------------
if [ "$EXTENSIONS" = 1 ]; then
    say "GNOME Shell extensions"
    run mkdir -p "$EXTDIR"
    exts=(sparky@iron-mind.ai)
    [ "$DESK" = 1 ] && exts+=(desk@iron-mind.ai)
    for e in "${exts[@]}"; do
        run ln -sfn "$HERE/extension/$e" "$EXTDIR/$e"
    done
    if have gsettings && [ "$DRY" = 0 ]; then
        python3 - "${exts[@]}" <<'PY'
import ast, subprocess, sys
def get(schema, key):
    return subprocess.run(['gsettings', 'get', schema, key], capture_output=True, text=True).stdout.strip().replace('@as ', '')
cur = ast.literal_eval(get('org.gnome.shell', 'enabled-extensions') or '[]')
new = cur + [e for e in sys.argv[1:] if e not in cur]
if new != cur:
    subprocess.run(['gsettings', 'set', 'org.gnome.shell', 'enabled-extensions', repr(new)])
PY
        # desk reads other applications' accessibility trees, which GNOME only exposes when asked
        [ "$DESK" = 0 ] || gsettings set org.gnome.desktop.interface toolkit-accessibility true
    fi
    echo "   New extensions are picked up when you next log in (GNOME on Wayland cannot load them live)."
fi

# ---------------------------------------------------------------------------------------------------
say "Installed"
cat <<EOF

Next:
  1. $([ "$EXTENSIONS" = 1 ] && echo 'Log out and back in so GNOME loads the extensions. ')Then check everything with:   sparky doctor
  2. Make sure Claude Code is logged in (run 'claude' once in a terminal).
  3. Say "Sparky, what time is it?"   (the first request is slower while Claude Code starts)
  4. Teach it your voice: top bar → Sparky → Voice training (about ten minutes). See docs/voice-training.md.

Sparky runs Claude Code with permissions skipped, so it can do anything you can do on this computer.
Read the 'Safety' section of the README before using it on a machine that matters.
EOF
[ "$DRY" = 1 ] || "$HERE/bin/sparky" doctor 2>/dev/null || true
