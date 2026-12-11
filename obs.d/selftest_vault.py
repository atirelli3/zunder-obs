# obs selftest: preferences file, vault discovery, note scanning and cache, bookmarks, plugin detection, path safety.
import json, os, stat
from pathlib import Path

import core as C
import prefs as P
import vault as V
from selftest_util import sandbox, write


def eq(got, want): assert got == want, f"got {got!r}, want {want!r}"
def raises(fn, text):
    try: fn()
    except C.Err as e: assert text in str(e), f"{e!s} lacks {text!r}"
    else: raise AssertionError(f"no Err containing {text!r}")


# ═══ preferences
def t_prefs_defaults_without_a_file():
    with sandbox():
        p = P.load()
        eq(p["global"]["configFileName"], ".obsidian")
        eq((p["search"]["showDetail"], p["search"]["searchContent"], p["search"]["primaryAction"]), (True, False, "quicklook"))
        eq((p["daily"]["silent"], p["daily"]["prepend"]), (True, False))
        eq((p["create"]["openOnCreate"], p["create"]["prefNoteName"], p["task"]["noteTag"], p["media"]["imageSize"]), (True, "Untitled", "#task", "medium"))
        eq(p["global"]["vaultPath"], [])


def t_prefs_file_overrides_and_comma_lists():
    with sandbox() as root:
        write(root / "cfg/zunder/obsidian.toml", 'vaultPath = "~/a, ~/b,, "\nexcludedFolders = ["x", "y"]\nremoveYAML = true\n[search]\nshowDetail = false\nprimaryAction = "obsidian"\n[task]\nnotePath = "T.md"\n')
        p = P.load()
        eq(p["global"]["vaultPath"], ["~/a", "~/b"])
        eq(p["global"]["excludedFolders"], ["x", "y"])
        eq((p["global"]["removeYAML"], p["search"]["showDetail"], p["search"]["primaryAction"], p["task"]["notePath"]), (True, False, "obsidian", "T.md"))


def t_prefs_errors_are_loud():
    with sandbox() as root:
        f = root / "cfg/zunder/obsidian.toml"
        write(f, "vaultPath = [")
        raises(P.load, "obsidian.toml")
        write(f, "removeYAML = \"yes\"\n")
        raises(P.load, "removeYAML must be true or false")
        write(f, "[search]\nprimaryAction = \"nope\"\n")
        raises(P.load, "primaryAction must be one of")
        write(f, "[search]\nshowDetial = true\n")
        raises(P.load, "unknown key showDetial")
        write(f, "[searsh]\nx = 1\n")
        raises(P.load, "unknown section searsh")
        write(f, "configFileName = 3\n")
        raises(P.load, "configFileName must be text")


def t_prefs_template_text_lists_every_key_and_parses_back_to_defaults():
    with sandbox() as root:
        text = P.template_text()
        for section, keys in [("global", P.GLOBAL)] + list(P.SECTIONS.items()):
            for key in keys: assert key in text, key
        write(root / "cfg/zunder/obsidian.toml", text)
        eq(P.load(), P.defaults())


# ═══ vault discovery
def mkvault(root, name="v", files=()):
    v = root / name
    (v / ".obsidian").mkdir(parents=True, exist_ok=True)
    for rel in files: write(v / rel, f"# {rel}\n")
    return v


def t_discover_from_preference_keeps_existing_dirs_only():
    with sandbox() as root:
        a, b = mkvault(root, "alpha"), mkvault(root, "beta")
        p = P.defaults()
        p["global"]["vaultPath"] = [str(a) + "/", str(b), str(root / "gone")]
        eq(V.discover(p), [{"name": "alpha", "path": str(a)}, {"name": "beta", "path": str(b)}])


def t_discover_from_obsidian_json_and_flatpak():
    with sandbox() as root:
        a, b = mkvault(root, "alpha"), mkvault(root, "beta")
        write(root / "cfg/obsidian/obsidian.json", json.dumps({"vaults": {"1": {"path": str(a), "ts": 1}, "2": {"path": str(root / "gone")}, "3": {"path": str(b), "open": True}}}))
        eq([v["name"] for v in V.discover(P.defaults())], ["alpha", "beta"])
        os.remove(root / "cfg/obsidian/obsidian.json")
        eq(V.discover(P.defaults()), [])
        write(root / "home/.var/app/md.obsidian.Obsidian/config/obsidian/obsidian.json", json.dumps({"vaults": {"1": {"path": str(a)}}}))
        eq([v["name"] for v in V.discover(P.defaults())], ["alpha"])


def t_discover_preference_wins_without_fallback():
    with sandbox() as root:
        a = mkvault(root, "alpha")
        write(root / "cfg/obsidian/obsidian.json", json.dumps({"vaults": {"1": {"path": str(a)}}}))
        p = P.defaults()
        p["global"]["vaultPath"] = [str(root / "gone")]
        eq(V.discover(p), [])


def t_discover_invalid_obsidian_json_is_an_error():
    with sandbox() as root:
        write(root / "cfg/obsidian/obsidian.json", "{nope")
        raises(lambda: V.discover(P.defaults()), "obsidian.json")


# ═══ scanning
def t_scan_rules():
    with sandbox() as root:
        v = mkvault(root, "v", ["a.md", "sub/b.md", "sub/deeper/c.md", ".hidden.md", ".dotdir/x.md", ".obsidian/x.md", ".trash/t.md", ".git/g.md",
                                "Templates/tpl.md", "Old/skip.md", "deep/Old/x.md", "x.excalidraw.md", "README.txt", "Zed.md", "board.canvas", ".cfgx/y.md", "zz/Mixed.MD"])
        write(v / ".cfgx/app.json", json.dumps({"userIgnoreFilters": ["Templates/"]}))
        (root / "outside").mkdir()
        write(root / "outside/o.md", "x")
        os.symlink(root / "outside", v / "linkout")
        os.symlink(v / "sub", v / "linkin")
        p = P.defaults()
        p["global"]["excludedFolders"] = ["Old"]
        p["global"]["configFileName"] = ".cfgx"
        notes = V.scan_notes({"name": "v", "path": str(v)}, p)
        eq([n["rel"] for n in notes], ["Zed.md", "a.md", "sub/b.md", "sub/deeper/c.md", "board.canvas"])
        eq([n["title"] for n in notes], ["Zed", "a", "b", "c", "board"])
        n = notes[1]
        eq((n["path"], n["size"] > 0, isinstance(n["mtime"], float), isinstance(n["ctime"], float)), (str(v / "a.md"), True, True, True))


def t_scan_glob_entries_and_nested_ignore():
    with sandbox() as root:
        v = mkvault(root, "v", ["Archive/2024/n.md", "Archive/keep.md", "p/Archive/2024/m.md", "tmp-1/a.md", "tmp-2/b.md", "ok/c.md"])
        p = P.defaults()
        p["global"]["excludedFolders"] = ["Archive/2024", "tmp-*"]
        eq([n["rel"] for n in V.scan_notes({"name": "v", "path": str(v)}, p)], ["Archive/keep.md", "ok/c.md"])


# ═══ cache
def t_cache_ttl_invalidate_update_delete():
    with sandbox() as root:
        v = {"name": "v", "path": str(mkvault(root, "v", ["a.md"]))}
        p = P.defaults()
        eq([n["rel"] for n in V.load_notes(v, p, now=1000.0)], ["a.md"])
        files = [f for f in (root / "cache/zunder-obsidian").iterdir() if f.name.startswith("notes-")]
        eq(len(files), 1)
        eq(stat.S_IMODE(files[0].stat().st_mode), 0o600)
        write(Path(v["path"]) / "b.md", "x")
        eq([n["rel"] for n in V.load_notes(v, p, now=1100.0)], ["a.md"])
        eq([n["rel"] for n in V.load_notes(v, p, now=1000.0 + V.CACHE_TTL + 1)], ["a.md", "b.md"])
        write(Path(v["path"]) / "c.md", "x")
        V.invalidate(v)
        eq([n["rel"] for n in V.load_notes(v, p, now=1200.0)], ["a.md", "b.md", "c.md"])
        V.update_note(v, p, "a.md", now=1201.0)
        V.delete_note(v, p, "b.md")
        eq([n["rel"] for n in V.load_notes(v, p, now=1202.0)], ["a.md", "c.md"])


def t_cache_corrupt_file_is_rescanned():
    with sandbox() as root:
        v = {"name": "v", "path": str(mkvault(root, "v", ["a.md"]))}
        p = P.defaults()
        V.load_notes(v, p, now=1000.0)
        for f in (root / "cache/zunder-obsidian").iterdir():
            if f.name.startswith("notes-"): f.write_text("{bad")
        eq([n["rel"] for n in V.load_notes(v, p, now=1001.0)], ["a.md"])


def t_cache_key_follows_the_exclusion_list():
    with sandbox() as root:
        v = {"name": "v", "path": str(mkvault(root, "v", ["a.md", "x/b.md"]))}
        p = P.defaults()
        eq(len(V.load_notes(v, p, now=1000.0)), 2)
        p["global"]["excludedFolders"] = ["x"]
        eq(len(V.load_notes(v, p, now=1001.0)), 1)


# ═══ bookmarks
BM = {"items": [{"type": "group", "title": "G", "ctime": 5, "items": [{"type": "file", "path": "g/in.md", "title": "in"}, {"type": "search", "query": "q"}]},
                {"type": "file", "path": "top.md", "title": "top", "extra": 1}, {"type": "group", "title": "empty", "items": []}]}


def t_bookmarks_read_flattens_groups():
    with sandbox() as root:
        v = {"name": "v", "path": str(mkvault(root))}
        eq(V.read_bookmarks(v, ".obsidian"), set())
        write(Path(v["path"]) / ".obsidian/bookmarks.json", json.dumps(BM))
        eq(V.read_bookmarks(v, ".obsidian"), {"g/in.md", "top.md"})


def t_bookmarks_add_and_remove_roundtrip_keeps_everything_else():
    with sandbox() as root:
        v = {"name": "v", "path": str(mkvault(root))}
        f = Path(v["path"]) / ".obsidian/bookmarks.json"
        write(f, json.dumps(BM, indent=2), mode=0o640)
        V.add_bookmark(v, ".obsidian", "new é.md", "new é")
        data = json.loads(f.read_text())
        eq(data["items"][-1], {"type": "file", "title": "new é", "path": "new é.md"})
        eq(data["items"][0], BM["items"][0])
        eq(f.read_text(), json.dumps(data, indent=2, ensure_ascii=False))
        assert not f.read_text().endswith("\n")
        eq(stat.S_IMODE(f.stat().st_mode), 0o640)
        V.add_bookmark(v, ".obsidian", "new é.md", "new é")
        eq(len(json.loads(f.read_text())["items"]), 4)
        V.remove_bookmark(v, ".obsidian", "g/in.md")
        data = json.loads(f.read_text())
        eq([i["path"] for i in data["items"][0]["items"] if i.get("type") == "file"], [])
        eq(data["items"][0]["ctime"], 5)
        V.remove_bookmark(v, ".obsidian", "nothing.md")
        eq(json.loads(f.read_text()), data)


def t_bookmarks_create_file_and_refuse_invalid_json():
    with sandbox() as root:
        v = {"name": "v", "path": str(mkvault(root))}
        f = Path(v["path"]) / ".obsidian/bookmarks.json"
        V.add_bookmark(v, ".obsidian", "a.md", "a")
        eq(json.loads(f.read_text()), {"items": [{"type": "file", "title": "a", "path": "a.md"}]})
        f.write_text("{broken")
        raises(lambda: V.add_bookmark(v, ".obsidian", "b.md", "b"), "bookmarks.json")
        raises(lambda: V.read_bookmarks(v, ".obsidian"), "bookmarks.json")
        eq(f.read_text(), "{broken")


# ═══ plugins and workspaces
def t_plugin_detection():
    with sandbox() as root:
        v = {"name": "v", "path": str(mkvault(root))}
        cfg = Path(v["path"]) / ".obsidian"
        eq((V.has_community(v, ".obsidian", "obsidian-advanced-uri"), V.core_enabled(v, ".obsidian", "daily-notes")), (False, False))
        write(cfg / "community-plugins.json", json.dumps(["dataview", "obsidian-advanced-uri"]))
        write(cfg / "core-plugins.json", json.dumps({"daily-notes": True, "workspaces": False}))
        eq((V.has_community(v, ".obsidian", "obsidian-advanced-uri"), V.core_enabled(v, ".obsidian", "daily-notes"), V.core_enabled(v, ".obsidian", "workspaces")), (True, True, False))
        write(cfg / "core-plugins.json", json.dumps(["file-explorer", "daily-notes"]))
        eq((V.core_enabled(v, ".obsidian", "daily-notes"), V.core_enabled(v, ".obsidian", "workspaces")), (True, False))
        write(cfg / "community-plugins.json", "{bad")
        raises(lambda: V.has_community(v, ".obsidian", "x"), "community-plugins.json")


def t_workspaces():
    with sandbox() as root:
        v = {"name": "v", "path": str(mkvault(root))}
        eq(V.read_workspaces(v, ".obsidian"), ([], None))
        write(Path(v["path"]) / ".obsidian/workspaces.json", json.dumps({"workspaces": {"Zeta": {}, "Alpha": {}}, "active": "Alpha"}))
        eq(V.read_workspaces(v, ".obsidian"), (["Zeta", "Alpha"], "Alpha"))


# ═══ path safety
def t_resolve_inside():
    with sandbox() as root:
        v = mkvault(root, "v", ["a.md", "sub/b.md"])
        (root / "outside").mkdir()
        os.symlink(root / "outside", v / "esc")
        eq(V.resolve_inside(str(v), "sub/b.md"), v / "sub/b.md")
        eq(V.resolve_inside(str(v), "sub/../a.md"), v / "a.md")
        for bad in ("../x.md", "/etc/passwd", "esc/x.md", "a\x00.md", "", "sub/../../x"):
            raises(lambda bad=bad: V.resolve_inside(str(v), bad), "inside")
        eq(V.rel_of(str(v), v / "sub/b.md"), "sub/b.md")
