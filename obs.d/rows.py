# obs rows: the JSON row shape zunder reads, verb commands (obs --verb args), the per-run environment (preferences + vaults).
import functools, os, shlex, shutil

import core as C
import prefs as P
import textops as X
import vault as V

G_NOTE, G_CANVAS, G_BOOK, G_VAULT, G_DAILY, G_NEW, G_TASK, G_CAPTURE, G_ACTION, G_MEDIA, G_SORT, G_CFG, G_ERR, G_WS, G_RANDOM = (
    "", "", "", "", "", "", "", "", "", "", "", "", "", "", "")
KEYWORDS = (("starred", "Bookmarked Notes", G_BOOK), ("random", "Random Note", G_RANDOM), ("vault", "Open Vault", G_VAULT), ("workspace", "Open Workspace", G_WS),
            ("daily", "Daily Note", G_DAILY), ("new", "Create Note", G_NEW), ("task", "Append Task", G_TASK), ("capture", "Quick Capture", G_CAPTURE),
            ("actions", "Custom Actions", G_ACTION), ("media", "Search Media", G_MEDIA), ("sort", "Sort Notes", G_SORT), ("settings", "Settings", G_CFG))
ZUNDER_FALLBACK = "~/.cache/zunder-trial/zunder-0.3.6/zunder"


def R(title, sub="", action=None, hint="", glyph=G_NOTE, actions=(), image=None, preview=None):
    row = {"title": C.clean_text(title, 200), "subtitle": C.clean_text(sub, 300), "hint": C.clean_text(hint, 60), "glyph": glyph,
           "action": action or {"fill": "obs "}, "actions": list(actions)}
    if image: row["image"] = str(image)
    if preview is not None: row["preview"] = C.clean_preview(preview)
    return row
def err_row(msg, fill="obs ", action=None): return R(msg, "Enter goes back" if not action else "Enter opens obsidian.toml", action or {"fill": fill}, "error", G_ERR)
@functools.lru_cache(maxsize=1)
def zunder_cmd(): return shutil.which("zunder") or os.path.expanduser(ZUNDER_FALLBACK)
def me(verb, *args): return " ".join([shlex.quote(C.SELF), "--verb", verb] + [shlex.quote(str(a)) for a in args])
def reopen(query): return f"; {shlex.quote(zunder_cmd())} show {shlex.quote(query)}"
def verb(title, name, *args, then=None): return {"title": title, "run": me(name, *args) + (reopen(then) if then else "")}
def run_action(name, *args, then=None): return {"run": me(name, *args) + (reopen(then) if then else "")}


class Env:
    def __init__(self):
        self.prefs = P.load()
        self.vaults = V.discover(self.prefs)
        self.cfg = V.config_name(self.prefs)
        self.preview_ctx = X.PreviewCtx()
        self.many = len(self.vaults) > 1
        self.problems, self._adv = [], {}
        self.problems += [f"vaultPath {p} does not exist" for p in V.missing_paths(self.prefs)]
        names = [v["name"] for v in self.vaults]
        self.problems += [f"two vaults are both called {n}: Advanced URI cannot tell them apart" for n in sorted(set(names)) if names.count(n) > 1]
    def vault(self, path): return next((v for v in self.vaults if v["path"] == path), None)
    def adv_uri(self, vault):
        if vault["path"] not in self._adv: self._adv[vault["path"]] = V.has_community(vault, self.cfg, "obsidian-advanced-uri")
        return self._adv[vault["path"]]
    def can(self, vault, core_plugin=None):
        ok = self.adv_uri(vault)
        return ok and (core_plugin is None or V.core_enabled(vault, self.cfg, core_plugin))
def command_rows(prefix=""):
    return [R(title, "", {"fill": f"obs {kw} "}, kw, glyph) for kw, title, glyph in KEYWORDS if kw.startswith(prefix)]
def short_path(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path
