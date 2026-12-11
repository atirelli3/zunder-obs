# obs vaults: discovery, note scanning + 5 min cache, bookmarks, plugin state, workspaces, path safety.
import fnmatch, hashlib, json, os, stat, time
from pathlib import Path

import core as C

CACHE_TTL = 300
DEFAULT_EXCLUDED = (".git", ".obsidian", ".trash", ".excalidraw", ".mobile")
NOTE_EXTS = (".md", ".canvas")
MAX_DEPTH, MAX_BOOKMARK_DEPTH = 64, 50


# ═══ discovery: the preference list (existing dirs only), else Obsidian's own obsidian.json
def vault_of(path):
    path = os.path.normpath(os.path.expanduser(path))
    return {"name": os.path.basename(path), "path": path}
def obsidian_json_paths():
    home = Path.home()
    return [C.config_dir() / "obsidian/obsidian.json", home / ".var/app/md.obsidian.Obsidian/config/obsidian/obsidian.json",
            home / "snap/obsidian/current/.config/obsidian/obsidian.json"]
def missing_paths(prefs): return [p for p in prefs["global"]["vaultPath"] if not os.path.isdir(os.path.expanduser(p))]
def discover(prefs):
    listed = prefs["global"]["vaultPath"]
    if listed: paths = listed
    else:
        data = next((C.read_json(p) for p in obsidian_json_paths() if p.is_file()), None)
        vaults = data.get("vaults") if isinstance(data, dict) else None
        paths = [v["path"] for v in vaults.values() if isinstance(v, dict) and isinstance(v.get("path"), str)] if isinstance(vaults, dict) else []
    out = [vault_of(p) for p in paths]
    return [v for v in out if os.path.isdir(v["path"])]


# ═══ path safety: every action re-resolves its target and must stay inside a known vault
def resolve_inside(vault_path, rel):
    if not isinstance(rel, str) or not rel or "\x00" in rel or os.path.isabs(rel): raise C.Err(f"{rel!r} is not a path inside the vault")
    root = os.path.realpath(vault_path)
    target = os.path.realpath(os.path.join(root, rel))
    if target != root and not target.startswith(root + os.sep): raise C.Err(f"{rel!r} is not inside the vault")
    return Path(target)
def check_note_target(vault_path, rel, target):
    root = os.path.realpath(vault_path)
    if target.suffix not in NOTE_EXTS: raise C.Err("only notes (.md, .canvas) can be used here")
    if any(p.startswith(".") for p in target.relative_to(root).parts): raise C.Err("hidden folders and files are not notes")
    if os.path.islink(os.path.join(root, rel)): raise C.Err("a note that is a symbolic link is not used (it could point at any file)")
    return target
def resolve_note(vault_path, rel): return check_note_target(vault_path, rel, resolve_inside(vault_path, rel))
def rel_of(vault_path, absolute): return os.path.relpath(absolute, os.path.realpath(vault_path)).replace(os.sep, "/")
def config_name(prefs): return prefs["global"]["configFileName"] or ".obsidian"


# ═══ scanning (Raycast: fast-glob **/*.md then **/*.canvas, dot:false, ignore **/<dir>/**, no *.excalidraw.md)
def ignore_entries(vault, prefs, extra=()):
    cfg, out = config_name(prefs), list(DEFAULT_EXCLUDED) + list(prefs["global"]["excludedFolders"]) + list(extra)
    app = C.read_json(Path(vault["path"]) / cfg / "app.json") if (Path(vault["path"]) / cfg / "app.json").is_file() else None
    filters = app.get("userIgnoreFilters") if isinstance(app, dict) else None
    if isinstance(filters, list): out += [f for f in filters if isinstance(f, str)]
    return [e.strip("/").split("/") for e in out + [cfg] if e.strip("/")]
def ignored(parts, entries):
    for e in entries:
        for i in range(len(parts) - len(e) + 1):
            if all(fnmatch.fnmatchcase(parts[i + j], e[j]) for j in range(len(e))): return True
    return False
def walk_files(vault, entries, wanted, errors=None):
    root = os.path.realpath(vault["path"])
    seen, found = {root}, []
    def inside(real): return real == root or real.startswith(root + os.sep)
    def report(msg):
        if errors is not None: errors.append(msg)
    def visit(folder, parts):
        if len(parts) > MAX_DEPTH: return report(f"{'/'.join(parts[:3])}/... is nested deeper than {MAX_DEPTH} folders: not scanned")
        try: items = sorted(os.scandir(folder), key=lambda e: (e.is_symlink(), e.name))
        except OSError as e: return report(f"{'/'.join(parts) or vault['name']} cannot be read: {e.strerror}")
        for e in items:
            if e.name.startswith("."): continue
            try: e.name.encode("utf-8")
            except UnicodeEncodeError: report("a file name that is not valid UTF-8 was skipped"); continue
            real = os.path.realpath(e.path)
            if not inside(real) or any(p.startswith(".") for p in real[len(root):].split(os.sep)): continue
            try: is_dir, is_file = e.is_dir(), e.is_file() and not e.is_symlink()
            except OSError: continue
            if is_dir:
                if real in seen or ignored(parts + [e.name], entries): continue
                seen.add(real)
                visit(e.path, parts + [e.name])
            elif is_file and wanted(e.name): found.append(e)
    visit(root, [])
    return found
def note_of(vault, path):
    st, ext = os.stat(path), len(".canvas") if path.endswith(".canvas") else len(".md")
    return {"title": os.path.basename(path)[:-ext], "rel": rel_of(vault["path"], path), "path": path, "mtime": float(st.st_mtime),
            "ctime": float(getattr(st, "st_birthtime", st.st_ctime)), "size": st.st_size}
HAS_BIRTH = hasattr(os.stat("."), "st_birthtime")
def birth_times(root):
    try: out = C.run(["find", root, "-type", "f", "(", "-name", "*.md", "-o", "-name", "*.canvas", ")", "-printf", "%B@\t%P\\0"], timeout=20)
    except C.Err: return {}
    times = {}
    for item in (out.stdout.split("\0") if out.returncode == 0 else []):
        stamp, _, rel = item.partition("\t")
        try: when = float(stamp)
        except ValueError: continue
        if rel and when > 0: times[rel] = when
    return times
def scan_notes(vault, prefs, errors=None):
    entries = ignore_entries(vault, prefs)
    files = walk_files(vault, entries, lambda n: n.endswith((".md", ".canvas")) and not n.endswith(".excalidraw.md"), errors)
    notes = []
    for e in files:
        try: notes.append(note_of(vault, e.path))
        except OSError: continue
    born = {} if HAS_BIRTH or not notes else birth_times(os.path.realpath(vault["path"]))
    return sorted(({**n, "ctime": born.get(n["rel"], n["ctime"])} for n in notes), key=lambda n: (n["rel"].endswith(".canvas"), n["rel"]))


# ═══ cache: one JSON per vault + exclusion list, 5 min like Raycast, dropped after our own writes
def cache_prefix(vault): return "notes-" + hashlib.sha1(vault["path"].encode()).hexdigest()[:12] + "-"
def cache_file(vault, prefs):
    sig = hashlib.sha1(json.dumps([ignore_entries(vault, prefs)]).encode()).hexdigest()[:12]
    return C.cache_dir() / f"{cache_prefix(vault)}{sig}.json"
def valid_note(n):
    return isinstance(n, dict) and all(isinstance(n.get(k), str) for k in ("title", "rel", "path")) and all(isinstance(n.get(k), (int, float)) for k in ("mtime", "ctime", "size"))
def read_cache(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("lastCached"), (int, float)) and isinstance(data.get("notes"), list) and all(valid_note(n) for n in data["notes"]): return data
    except (OSError, ValueError): pass
    return None
def write_cache(path, data):
    C.private_dir(path.parent)
    C.write_atomic(path, json.dumps(data))
def load_notes(vault, prefs, now=None, force=False, errors=None):
    now, path = time.time() if now is None else now, cache_file(vault, prefs)
    data = None if force else read_cache(path)
    if data and 0 <= now - data["lastCached"] <= CACHE_TTL: return data["notes"]
    problems = []
    notes = scan_notes(vault, prefs, problems)
    if problems and errors is not None: errors.extend(p for p in problems if p not in errors)
    if not problems:
        try: write_cache(path, {"lastCached": now, "notes": notes})
        except OSError: pass
    return notes
def invalidate(vault):
    try: files = [f for f in C.cache_dir().iterdir() if f.name.startswith(cache_prefix(vault))]
    except FileNotFoundError: return
    for f in files: f.unlink(missing_ok=True)
def edit_cache(vault, prefs, change, now=None, reset=False):
    path = cache_file(vault, prefs)
    data = read_cache(path)
    if not data: return
    data["notes"] = change(data["notes"])
    if reset: data["lastCached"] = time.time() if now is None else now
    write_cache(path, data)
def update_note(vault, prefs, rel, now=None):
    def change(notes):
        try: fresh = note_of(vault, os.path.join(os.path.realpath(vault["path"]), rel))
        except OSError: return [n for n in notes if n["rel"] != rel]
        return [fresh if n["rel"] == rel else n for n in notes]
    edit_cache(vault, prefs, change, now, reset=True)
def delete_note(vault, prefs, rel): edit_cache(vault, prefs, lambda notes: [n for n in notes if n["rel"] != rel])


# ═══ bookmarks.json (Obsidian's own file): read live, write atomically, keep every unknown key
def bookmarks_path(vault, cfg): return Path(vault["path"]) / cfg / "bookmarks.json"
def load_bookmarks(vault, cfg):
    data = C.read_json(bookmarks_path(vault, cfg))
    if data is not None and not (isinstance(data, dict) and isinstance(data.get("items", []), list)): raise C.Err(f"bookmarks.json has an unexpected shape (fix {bookmarks_path(vault, cfg)})")
    return data
def flatten_bookmarks(items, depth=0):
    if depth > MAX_BOOKMARK_DEPTH: raise C.Err("bookmarks.json is nested too deeply")
    out = set()
    for it in items:
        if not isinstance(it, dict): continue
        if it.get("type") == "file" and isinstance(it.get("path"), str): out.add(it["path"])
        if isinstance(it.get("items"), list): out |= flatten_bookmarks(it["items"], depth + 1)
    return out
def read_bookmarks(vault, cfg):
    data = load_bookmarks(vault, cfg)
    return flatten_bookmarks(data.get("items", [])) if data else set()
def write_bookmarks(vault, cfg, data):
    path = bookmarks_path(vault, cfg)
    if not path.parent.is_dir(): raise C.Err(f"{vault['name']} has no {cfg} folder: it is not an Obsidian vault yet")
    try: mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError: mode = 0o644
    C.write_atomic(path, json.dumps(data, indent=2, ensure_ascii=False), mode)
def add_bookmark(vault, cfg, rel, title):
    data = load_bookmarks(vault, cfg) or {"items": []}
    if rel in flatten_bookmarks(data.setdefault("items", [])): return
    data["items"].append({"type": "file", "title": title, "path": rel})
    write_bookmarks(vault, cfg, data)
def drop_bookmark(items, rel, depth=0):
    if depth > MAX_BOOKMARK_DEPTH: raise C.Err("bookmarks.json is nested too deeply")
    removed = 0
    for it in list(items):
        if not isinstance(it, dict): continue
        if it.get("type") == "file" and it.get("path") == rel:
            items.remove(it)
            removed += 1
        elif isinstance(it.get("items"), list): removed += drop_bookmark(it["items"], rel, depth + 1)
    return removed
def remove_bookmark(vault, cfg, rel):
    data = load_bookmarks(vault, cfg)
    removed = drop_bookmark(data.get("items", []), rel) if data else 0
    if removed: write_bookmarks(vault, cfg, data)
    return removed


# ═══ plugin state and workspaces
def has_community(vault, cfg, plugin_id):
    data = C.read_json(Path(vault["path"]) / cfg / "community-plugins.json")
    return isinstance(data, list) and plugin_id in data
def core_enabled(vault, cfg, plugin_id):
    data = C.read_json(Path(vault["path"]) / cfg / "core-plugins.json")
    return bool(data.get(plugin_id)) if isinstance(data, dict) else isinstance(data, list) and plugin_id in data
def read_workspaces(vault, cfg):
    data = C.read_json(Path(vault["path"]) / cfg / "workspaces.json")
    if not isinstance(data, dict) or not isinstance(data.get("workspaces"), dict): return [], None
    active = data.get("active")
    return list(data["workspaces"]), active if isinstance(active, str) else None
