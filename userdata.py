"""Where everything lives.

The code (this folder) holds no personal data. Everything about the user — profile, CV, letters,
tracker, keys, cached job data — lives in the user folder:

    $JOBAGENT_HOME, or ~/.jobagent if that isn't set

Editable config (sources.json, filters.json, models.json, firm lists) ships with defaults in
`defaults/`. The first time a file is needed it is copied into <user folder>/config/, and from then
on the user's copy is the one that is read and written.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

CODE = Path(__file__).resolve().parent
DEFAULTS = CODE / "defaults"
TEMPLATES = CODE / "templates"

HOME = Path(os.environ.get("JOBAGENT_HOME") or Path.home() / ".jobagent").expanduser()
CONFIG = HOME / "config"
DATA = HOME / "data"            # tracker (applications.json), jobs.json, progress, Gmail suggestions
STATE = HOME / "state"          # caches: seen jobs, sponsor register, job details, discovery
DIGESTS = HOME / "digests"
CV_DIR = HOME / "cv"            # master.json, own_letters.md, tailoring_prompt.md, examples/
FILES = HOME / "applications" / "files"
PACKS = HOME / "applications" / "tailored"
PROFILE = HOME / "profile.md"
SETTINGS = HOME / "settings.json"
TRACKER_CSV = HOME / "applications.csv"
KEYS = HOME / "keys.env"

# files copied from templates/ on `init` (never overwritten)
TEMPLATE_FILES = {
    "profile.md": PROFILE,
    "settings.json": SETTINGS,
    "cv/master.json": CV_DIR / "master.json",
    "cv/own_letters.md": CV_DIR / "own_letters.md",
    "cv/tailoring_prompt.md": CV_DIR / "tailoring_prompt.md",
}


def config(name):
    """Path of an editable config file (sources.json, filters.json, models.json, manual.csv ...).
    Copies the shipped default into the user folder the first time."""
    p = CONFIG / name
    if not p.exists() and (DEFAULTS / name).exists():
        CONFIG.mkdir(parents=True, exist_ok=True)
        shutil.copy(DEFAULTS / name, p)
    return p


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path, data, indent=1):
    """Write to a temp file, then swap it in: a crash or a reader never sees half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=indent, ensure_ascii=False))
    tmp.replace(path)


def settings():
    """settings.json merged over the template's defaults."""
    base = read_json(TEMPLATES / "settings.json", {}) or {}
    return {**base, **(read_json(SETTINGS, {}) or {})}


def name():
    return settings().get("name") or "there"


def file_prefix():
    """Start of generated PDF names, e.g. "SMITH Jane"."""
    s = settings()
    return s.get("file_prefix") or s.get("name") or "My"


def city():
    return settings().get("city") or "London"


def model(job, fallback="sonnet"):
    return (read_json(config("models.json"), {}) or {}).get(job, fallback)


def find_json(text):
    """The first JSON object or list of objects in an answer, skipping prose and "[1]" style references around it."""
    for m in re.finditer(r"[\[{]", text):
        try:
            v = json.JSONDecoder().raw_decode(text, m.start())[0]
        except ValueError:
            continue
        if isinstance(v, dict) or all(isinstance(x, dict) for x in v):
            return v
    raise RuntimeError("Claude didn't return a usable answer. Try again.")


def ask(prompt, job, timeout=420, tools="", turns=1):
    """Ask Claude for JSON. `job` picks the model.

    Prompts contain untrusted postings, so Claude gets only `tools` (none by default): no connectors, plugins, hooks or files.
    With web tools, never put personal data in the prompt: a posting could try to send it away."""
    claude = shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude")
    with tempfile.TemporaryDirectory() as empty:      # nothing of yours in the working folder
        r = subprocess.run([claude, "-p", prompt, "--model", model(job), "--output-format", "json", "--max-turns", str(turns),
                            "--safe-mode", "--strict-mcp-config", "--tools", tools, *(["--allowedTools", tools] if tools else [])],
                           cwd=empty, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-200:])
    return find_json(json.loads(r.stdout).get("result", ""))


def cv_facts(cv):
    """The CV without name, contact details or address, for prompts that don't need them."""
    return {k: v for k, v in (cv or {}).items() if k not in ("name", "contact", "address", "_note")}


def profile():
    return PROFILE.read_text() if PROFILE.exists() else ""


def export(out):
    """Everything the hosted version needs in one JSON file (personal data: keep it private)."""
    apps = (read_json(DATA / "applications.json", {}) or {}).get("applications", [])
    s = {k: v for k, v in settings().items() if k in ("name", "file_prefix", "city") and v}
    packs = [{"id": p.name, "cv": read_json(p / "cv.json"), "cl": read_json(p / "cl.json", {}), "meta": read_json(p / "meta.json", {}),
              "posting": (p / "posting.txt").read_text() if (p / "posting.txt").exists() else ""} for p in PACKS.glob("*") if (p / "cv.json").exists()]
    # a file you never filled in still holds the example person: leave it out
    mine = lambda f, src: f.read_text() if f.exists() and f.read_text() != (TEMPLATES / src).read_text() else ""
    write_json(out, {"format": "jobagent-export",
                     "setup": {**s, "profile": mine(PROFILE, "profile.md"), "master": json.loads(mine(CV_DIR / "master.json", "cv/master.json") or "null"),
                               "letters": mine(CV_DIR / "own_letters.md", "cv/own_letters.md")},
                     "apps": apps, "packs": packs, "jobs": read_json(DATA / "jobs.json", {}),
                     "practice": [{"id": p.stem, **(read_json(p) or {})} for p in (HOME / "applications" / "practice").glob("*.json")],
                     "dismissed": (read_json(DATA / "job_state.json", {}) or {}).get("dismissed", [])})
    os.chmod(out, 0o600)
    return out


def init(verbose=True):
    """Create the user folder and copy templates + default config into it. Never overwrites."""
    for d in (CONFIG, DATA, STATE, DIGESTS, CV_DIR, FILES, PACKS):
        d.mkdir(parents=True, exist_ok=True)
    made = []
    for src, dst in TEMPLATE_FILES.items():
        if not dst.exists():
            shutil.copy(TEMPLATES / src, dst)
            made.append(dst)
    for f in sorted(DEFAULTS.iterdir()):
        if f.name.endswith(".example"):
            continue
        if not (CONFIG / f.name).exists():
            config(f.name)
            made.append(CONFIG / f.name)
    if not KEYS.exists() and (DEFAULTS / "keys.env.example").exists():
        shutil.copy(DEFAULTS / "keys.env.example", KEYS)
        made.append(KEYS)
    if verbose:
        print(f"User folder: {HOME}")
        for p in made:
            print(f"  created {p.relative_to(HOME)}")
        if not made:
            print("  (already set up, nothing changed)")
        print("Next: edit profile.md, settings.json and cv/master.json there, then run `python3 jobagent.py run`.")
    return made
