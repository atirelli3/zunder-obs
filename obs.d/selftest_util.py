# obs selftest helpers: a throwaway HOME/XDG tree, a fake vault, a fixed clock.
import contextlib, datetime, os, tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

ENV_KEYS = ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR", "LANG", "LC_ALL", "LC_TIME")
NOW = datetime.datetime(2026, 11, 5, 14, 3, 9, 45000, tzinfo=ZoneInfo("Europe/Rome"))
JAN = datetime.datetime(2026, 1, 5, 9, 7, 2, 5000, tzinfo=ZoneInfo("Europe/Rome"))


class Ctx:
    preview = False

    def __init__(self, clip="", sel="", now=NOW):
        self.now, self._clip, self._sel = now, clip, sel
        self.calls = []

    def clipboard(self):
        self.calls.append("clipboard")
        return self._clip

    def selection(self):
        self.calls.append("selection")
        return self._sel


@contextlib.contextmanager
def sandbox():
    with tempfile.TemporaryDirectory(prefix="obs-st-") as d:
        root = Path(d).resolve()
        old = {k: os.environ.get(k) for k in ENV_KEYS}
        for sub in ("home", "cfg", "data", "state", "cache", "run"):
            (root / sub).mkdir(mode=0o700)
        os.environ.update(HOME=str(root / "home"), XDG_CONFIG_HOME=str(root / "cfg"), XDG_DATA_HOME=str(root / "data"),
                          XDG_STATE_HOME=str(root / "state"), XDG_CACHE_HOME=str(root / "cache"), XDG_RUNTIME_DIR=str(root / "run"),
                          LANG="C", LC_ALL="C")
        try:
            yield root
        finally:
            for k, v in old.items():
                if v is None: os.environ.pop(k, None)
                else: os.environ[k] = v


def write(path, text="", mode=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")
    if mode is not None: path.chmod(mode)
    return path
