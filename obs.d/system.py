# obs system: everything that starts another program (file manager, trash, editor, clipboard, the Obsidian CLI). argv lists, no shell.
import json, os, re, shutil, subprocess, time
from pathlib import Path

import actions as A
import core as C

RECHECK_DELAY, TOTAL_TIMEOUT, CALL_TIMEOUT = 0.5, 15.0, 10
BACKOFF = (0.1, 0.2, 0.4, 0.8, 1.2, 1.6, 2.0)
PERMANENT = re.compile(r"ENOENT|not found|not enabled|command line interface|unknown command|invalid vault", re.I)
READY, SELECTED = "zunder-layout-ready", "zunder-selected"
NO_CLI = "Command line interface: enable it in Obsidian (Settings > General > Advanced, Obsidian 1.12.7 or later) so Open Match can select the text"
_default_app = []


def reveal(path):
    path = Path(path)
    try:
        out = C.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1", "--object-path", "/org/freedesktop/FileManager1",
                     "--method", "org.freedesktop.FileManager1.ShowItems", f"['{path.as_uri()}']", ""])
        if out.returncode == 0: return
    except C.Err: pass
    C.open_target(path.parent)
def trash(path):
    out = C.run(["gio", "trash", "--", str(path)])
    if out.returncode: raise C.Err(f"gio trash failed: {out.stderr.strip()[:160] or out.returncode}")
def edit(vault_path, path):
    for tool in ("ghostty", "nvim"):
        if not shutil.which(tool): raise C.Err(f"{tool} is not available")
    subprocess.Popen(["ghostty", f"--working-directory={vault_path}", "-e", "nvim", "--", str(path)], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
def copy_text(text):
    try: subprocess.run(["wl-copy"], input=text.encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=C.TIMEOUT, check=True)
    except OSError: raise C.Err("wl-copy is not available (package wl-clipboard)") from None
    except subprocess.TimeoutExpired: raise C.Err("wl-copy timed out") from None
    except subprocess.CalledProcessError as e: raise C.Err(f"wl-copy failed ({e.returncode})") from None
def paste_text():
    out = C.run(["wl-paste", "--no-newline"])
    if out.returncode == 0: return out.stdout
    if "nothing is copied" in out.stderr.lower(): return ""
    raise C.Err(f"wl-paste failed: {out.stderr.strip()[:120] or out.returncode}")


def default_app_name(refresh=False):
    if _default_app and not refresh: return _default_app[0]
    name = None
    try:
        desktop = C.run(["xdg-mime", "query", "default", "text/markdown"]).stdout.strip()
        dirs = [C.xdg("XDG_DATA_HOME", ".local/share")] + [Path(d) for d in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":") if d]
        for d in dirs:
            f = d / "applications" / desktop
            if desktop.endswith(".desktop") and "/" not in desktop and f.is_file():
                name = next((l[5:].strip() for l in f.read_text(errors="replace").splitlines() if l.startswith("Name=")), None)
                break
    except (C.Err, OSError): name = None
    _default_app[:] = [name]
    return name


# ═══ Open Match: the `obsidian` CLI (registered by Obsidian as ~/.local/bin/obsidian; /usr/bin/obsidian is the app itself, never called)
def cli_path():
    for p in (Path.home() / ".local/bin/obsidian", Path("/usr/local/bin/obsidian")):
        if p.is_file() and os.access(p, os.X_OK): return str(p)
    return None
def selection_js(rel, line, col, end_line, end_col):
    a, b = f"{{line:{line - 1},ch:{col - 1}}}", f"{{line:{end_line - 1},ch:{end_col - 1}}}"
    return (f"(() => {{ const f = app.workspace.getActiveFile(); if (!f || f.path !== {json.dumps(rel)}) return \"waiting\"; "
            f"const ed = app.workspace.activeEditor && app.workspace.activeEditor.editor; if (!ed) return \"waiting\"; "
            f"ed.setSelection({a},{b}); ed.scrollIntoView({{from:{a},to:{b}}}, true); return \"{SELECTED}\"; }})()")
def open_match(vault, rel, line, col, end_line, end_col):
    C.open_uri(A.open_path(os.path.join(os.path.realpath(vault["path"]), rel)))
    cli = cli_path()
    if not cli: return "no-cli", NO_CLI
    deadline = time.monotonic() + TOTAL_TIMEOUT
    def call(args):
        out = C.run([cli, f"vault={vault['name']}"] + args, timeout=CALL_TIMEOUT)
        if out.returncode and PERMANENT.search(out.stderr + out.stdout): raise C.Err((out.stderr or out.stdout).strip()[:160])
        return out.stdout
    def wait(script, token):
        for delay in BACKOFF + (BACKOFF[-1],) * 50:
            if token in call(["eval", f"code={script}"]): return True
            if time.monotonic() + delay > deadline: return False
            time.sleep(delay)
        return False
    try:
        call(["open", f"path={rel}"])
        if not wait(f'app.workspace.layoutReady ? "{READY}" : "waiting"', READY): return "failed", "Obsidian did not become ready in time"
        call(["open", f"path={rel}"])
        script = selection_js(rel, line, col, end_line, end_col)
        if not wait(script, SELECTED): return "failed", "Obsidian did not become ready in time: the note is open but the text is not selected"
        time.sleep(RECHECK_DELAY)
        call(["eval", f"code={script}"])
    except C.Err as e: return "failed", str(e)
    return "ok", ""
