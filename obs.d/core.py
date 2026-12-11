# obs core: paths, hostile-text cleaning, URI encoding, private files, notifications, the confirm dialog, launching things.
import fcntl, json, os, stat, subprocess, sys, syslog, tempfile, unicodedata
from pathlib import Path
from urllib.parse import quote

SELF = os.path.realpath(sys.argv[0])
PINENTRY, CANCELLED = "pinentry-gnome3", ("83886179", "83886194")
MAX_STATE, MAX_TEXT, TIMEOUT = 4 << 20, 200, 5
NO_CHARS = {"Cc", "Cf", "Zl", "Zp", "Cs", "Co", "Cn"}


class Err(Exception): pass


# ═══ paths
def xdg(var, default): return Path(os.environ.get(var) or Path.home() / default)
def config_dir(): return xdg("XDG_CONFIG_HOME", ".config")
def config_path(): return config_dir() / "zunder/obsidian.toml"
def state_dir(): return xdg("XDG_STATE_HOME", ".local/state") / "zunder-obsidian"
def data_dir(): return xdg("XDG_DATA_HOME", ".local/share") / "zunder-obsidian"
def cache_dir(): return xdg("XDG_CACHE_HOME", ".cache") / "zunder-obsidian"


# ═══ text from outside is hostile: names, paths and note content can hold markup and control characters
def mark(s): return "".join(" " if c in "<>&" or unicodedata.category(c) in NO_CHARS else c for c in s)
def clean_preview(s): return "".join(c if c in "\n\t" else " " if c in "<>&" or unicodedata.category(c) in NO_CHARS else c for c in s)
def clean_text(s, n=MAX_TEXT):
    s = mark(s)
    return s if len(s) <= n else s[:n - 1] + "…"
def encode(s): return quote(s, safe="-_.!~*'()", errors="replace")


# ═══ private state files: dirs 0700, files 0600, atomic replace, locked read-modify-write
def private_dir(path):
    if not path.parent.exists(): private_dir(path.parent)
    path.mkdir(mode=0o700, exist_ok=True)
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid(): raise Err(f"{path} is not owned by you or not a directory")
    os.chmod(path, 0o700)
def write_atomic(path, text, mode=0o600):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            os.fchmod(f.fileno(), mode)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
def read_json(path):
    try:
        with open(path, "rb") as f: raw = f.read(MAX_STATE + 1)
    except FileNotFoundError: return None
    except OSError as e: raise Err(f"{path.name} unreadable: {e}") from None
    if len(raw) > MAX_STATE: raise Err(f"{path.name} is too large (fix or delete {path})")
    try: return json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError): raise Err(f"{path.name} is not valid JSON (fix or delete {path})") from None
def locked_update(path, change, default):
    private_dir(path.parent)
    fd = os.open(path.parent / f".{path.name}.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        data = read_json(path)
        new = change(default if data is None else data)
        write_atomic(path, json.dumps(new, indent=2, ensure_ascii=False))
        return new
    finally: os.close(fd)


# ═══ notifications, the confirm dialog, launching
def notify(msg):
    msg = mark(msg)
    syslog.syslog(msg[:1000])
    try:
        if subprocess.run(["notify-send", "-a", "obsidian", "--", msg[:300]], timeout=TIMEOUT).returncode == 0: return
    except (OSError, subprocess.TimeoutExpired): pass
    print(msg, file=sys.stderr)
def confirm(desc):
    script = f"SETTITLE obsidian\nSETDESC {mark(desc).replace('%', '%25')}\nSETPROMPT OK\nCONFIRM\nBYE\n"
    try: lines = subprocess.run([PINENTRY], capture_output=True, text=True, timeout=55, input=script).stdout.splitlines()
    except OSError: raise Err(f"{PINENTRY} is not available") from None
    except subprocess.TimeoutExpired: raise Err("the dialog timed out") from None
    if len(lines) < 6 or not all(l.startswith("OK") for l in lines[:4]): raise Err("the dialog did not start")
    last = lines[4:-1][-1]
    if last.startswith("OK"): return True
    if any(c in last for c in CANCELLED): return False
    raise Err(f"the dialog failed: {last[:80]}")
def run(argv, **kw):
    try: return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=kw.pop("timeout", TIMEOUT), **kw)
    except OSError: raise Err(f"{argv[0]} is not available") from None
    except subprocess.TimeoutExpired: raise Err(f"{argv[0]} timed out") from None
def open_uri(uri):
    out = run(["xdg-open", str(uri)])
    if out.returncode: raise Err(f"xdg-open failed: {out.stderr.strip()[:120] or out.returncode}")
open_target = open_uri
