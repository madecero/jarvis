#!/usr/bin/env python3
"""Setting Jarvis up and checking it: used by install.sh, uninstall.sh and the `jarvis` command.

  setup_tools.py models           download the speech models that are missing, and check every one against its fingerprint
  setup_tools.py jobs             write the background jobs (LaunchAgents) that config.json calls for; prints their labels
  setup_tools.py doctor           say what works, what is missing, and what to do about it. Exit 0 when nothing is missing
"""
import hashlib
import json
import os
import platform
import plistlib
import shutil
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

import jarvis_config as C

AGENTS = Path.home() / "Library" / "LaunchAgents"
VOICE, NOTES, REVIEW = "local.jarvis.voice", "local.jarvis.notes", "local.jarvis.review"
VENV_PY = C.CODE / ".venv" / "bin" / "python"
HELPERS = ("jarvis-audio", "jarvis-micwatch")
# file name -> (address, sha256). Credits and licenses: docs/credits.md
MODELS = {
    "kokoro-v1.0.onnx": ("https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx", "beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a"),
    "voices-v1.0.bin": ("https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/voices-v1.0.bin", "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"),
    "speaker-campplus-en.onnx": ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
                                 "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx", "98daf9bcf1c8abf3db374fec4c27a5eda7c58705bb3f180d057b085a72a88bb5"),
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def models():
    folder = C.HOME / "models"
    folder.mkdir(parents=True, exist_ok=True)
    bad = 0
    for name, (url, want) in MODELS.items():
        path = folder / name
        if path.exists() and sha256(path) == want:
            print(f"have {name}")
            continue
        print(f"downloading {name}...", flush=True)
        tmp = path.with_name(name + ".part")
        try:
            with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            if sha256(tmp) != want:
                raise ValueError("its fingerprint is not the expected one, so it was thrown away")
            tmp.replace(path)
        except (OSError, ValueError) as e:
            tmp.unlink(missing_ok=True)
            print(f"FAILED: {name}: {e}")
            bad = 1
    repo = C.load()["whisper_model"]
    print(f"speech recognition model {repo} (about 1.6 GB the first time)...", flush=True)
    try:
        from huggingface_hub import snapshot_download
        snapshot_download(repo)
    except Exception as e:
        print(f"FAILED: {repo}: {e}")
        bad = 1
    return bad


def wanted_jobs(cfg):
    # the folder Claude Code was found in comes first: background jobs do not read the shell's settings (nvm and the like)
    path = ":".join([str(Path(cfg["claude_bin"]).parent)] * Path(cfg["claude_bin"]).is_absolute() + ["/opt/homebrew/bin", str(Path.home() / ".local" / "bin"), "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"])
    env = {"PATH": path, "HOME": str(Path.home()), "LANG": "en_US.UTF-8", "PYTHONUNBUFFERED": "1", "JARVIS_HOME": str(C.HOME)}
    job = lambda label, log, *args, **more: {
        "Label": label, "ProgramArguments": [str(VENV_PY), *map(str, args)], "WorkingDirectory": str(C.HOME), "EnvironmentVariables": dict(env),
        "StandardOutPath": str(C.LOG_DIR / log), "StandardErrorPath": str(C.LOG_DIR / log), **more}
    out = {VOICE: job(VOICE, "jarvis.log", C.CODE / "jarvis.py", RunAtLoad=True, KeepAlive=True, ThrottleInterval=10, ProcessType="Interactive")}
    out[VOICE]["EnvironmentVariables"]["HF_HUB_OFFLINE"] = "1"      # everything was downloaded by install.sh; listening needs no network
    if C.notes_on(cfg):
        out[NOTES] = job(NOTES, "notes-job.log", C.CODE / "notes" / "notes.py", "tidy", "all", StartCalendarInterval={"Hour": 3, "Minute": 15})
    if C.review_on(cfg):
        out[REVIEW] = job(REVIEW, "review-job.log", C.CODE / "review" / "jarvis_review.py", "nightly", StartCalendarInterval={"Hour": 3, "Minute": 40})
    return out


def jobs():
    """Write the job files. One that is no longer wanted is removed; stopping it is up to the caller."""
    AGENTS.mkdir(parents=True, exist_ok=True)
    C.LOG_DIR.mkdir(parents=True, exist_ok=True)
    want = wanted_jobs(C.load())
    for label in (VOICE, NOTES, REVIEW):
        path = AGENTS / f"{label}.plist"
        if label in want:
            path.write_bytes(plistlib.dumps(want[label]))
            print(label)
        else:
            path.unlink(missing_ok=True)
    return 0


def ask_service(op):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(5)
            s.connect(str(C.HOME / "control.sock"))
            s.sendall((json.dumps({"op": op}) + "\n").encode())
            return json.loads(s.makefile().readline())["text"]
    except (OSError, ValueError, KeyError):
        return None


def run(*args, timeout=30):
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return out.returncode, out.stdout + out.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, repr(e)


def doctor():
    missing = []

    def check(ok, good, bad="", fix="", needed=True):
        print(f"  {'ok     ' if ok else 'MISSING' if needed else 'note   '}  {good if ok else bad}")
        if not ok and fix:
            print(f"             -> {fix}")
        if not ok and needed:
            missing.append(bad)
        return ok

    print("This Mac")
    check(platform.system() == "Darwin" and platform.machine() == "arm64", "Apple silicon", "Jarvis needs a Mac with Apple silicon", "there is no way around this one: speech recognition runs on MLX")
    ver = platform.mac_ver()[0]
    check(tuple(map(int, (ver or "0").split(".")[:2])) >= (14, 4), f"macOS {ver}", f"macOS 14.4 or later is needed (this is {ver or 'unknown'})", "update macOS")
    print("Settings")
    try:
        cfg = C.load()
        check(C.CONFIG_PATH.exists(), f"{C.CONFIG_PATH}", f"no settings file at {C.CONFIG_PATH}", "copy config.example.json there and edit it, or ask Claude to set Jarvis up")
    except C.ConfigError as e:
        check(False, "", str(e), "fix config.json; docs/configuration.md lists every setting")
        cfg = None
    if cfg:
        for name, ws in cfg["workspaces"].items():
            made = Path(ws["dir"]) == C.HOME / "general" or Path(ws["dir"]).is_dir()
            check(made, f"workspace {name}: {ws['dir']}", f"workspace {name}: there is no folder {ws['dir']}", "make the folder, or change its dir in config.json")
        full = cfg["permission_mode"] == "bypassPermissions"
        check(not full, f"agents run in {cfg['permission_mode']} mode", "agents have full access to this Mac (permission_mode is bypassPermissions)",
              "this is a choice, not a fault. \"auto\" is the safer one", needed=False)
        print("Claude Code")
        code, out = run(cfg["claude_bin"], "--version")
        if check(code == 0, f"{cfg['claude_bin']} ({out.strip()[:40]})", "Claude Code was not found", "install it: https://code.claude.com, or set claude_bin in config.json"):
            code, out = run(cfg["claude_bin"], "auth", "status")
            check(code == 0, "signed in", "Claude Code is not signed in", "run: claude auth login")
    print("Program")
    check(VENV_PY.exists(), "Python environment", "the Python environment is not there", "run ./install.sh")
    for h in HELPERS:
        check(os.access(C.CODE / "audio" / h, os.X_OK), h, f"{h} is not built", "run ./install.sh (it needs the Xcode command line tools: xcode-select --install)")
    for name, (_, want) in MODELS.items():
        p = C.HOME / "models" / name
        check(p.exists() and sha256(p) == want, name, f"model {name} is missing or damaged", "run ./install.sh")
    if cfg and VENV_PY.exists():
        code, _ = run(str(VENV_PY), "-c", f"import os; os.environ['HF_HUB_OFFLINE']='1'\nfrom huggingface_hub import snapshot_download; snapshot_download({cfg['whisper_model']!r})")
        check(code == 0, cfg["whisper_model"], "the speech recognition model is not downloaded", "run ./install.sh")
    print("Running")
    mic = ask_service("mic")
    if check(mic is not None, f"Jarvis is running: {mic}", "Jarvis is not running", "run: jarvis on", needed=False):
        warned = (C.HOME / "mic_warned").exists()
        check(not warned, "the microphone gives sound", "the microphone gives only silence", "System Settings > Privacy & Security > Microphone: allow the Python that runs Jarvis")
    check((C.HOME / "voice" / "owner.json").exists(), "your voice is enrolled", "no voiceprint yet, so anyone in the room can answer a question Jarvis asked", "run: jarvis enroll", needed=False)
    if cfg:
        print("Optional parts")
        if C.notes_on(cfg):
            for name, v in cfg["notes"]["vaults"].items():
                check((Path(v["path"]) / ".jarvis-notes").exists(), f"notes vault {name}: {v['path']}", f"notes vault {name} has not been made", f"run: jarvis notes init {name}")
        else:
            print("  off      notes")
        print("  on       nightly review" if C.review_on(cfg) else "  off      nightly review")
    print()
    print("Nothing is missing." if not missing else f"{len(missing)} thing(s) to fix: " + "; ".join(missing))
    return 1 if missing else 0


if __name__ == "__main__":
    cmds = {"models": models, "jobs": jobs, "doctor": doctor}
    if len(sys.argv) != 2 or sys.argv[1] not in cmds:
        sys.exit(__doc__)
    try:
        sys.exit(cmds[sys.argv[1]]())
    except C.ConfigError as e:
        sys.exit(f"FAILED: {e}")
