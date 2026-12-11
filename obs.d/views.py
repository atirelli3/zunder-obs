# obs views: note lists (search, bookmarked, random, quick look), vaults, workspaces, media, sort, settings.
import math, os, random, time

import actions as A
import core as C
import rows as W
import search as S
import system as Sys
import textops as X
import vault as V
from rows import R

MAX_ROWS, PREVIEW_ROWS, PREVIEW_READ, QUICK_READ, PREVIEW_CHARS, CONTENT_SECONDS, MIN_CONTENT_CHARS = 500, 25, 64 * 1024, 1 << 20, 8000, 1.5, 3
VIDEO = (".webm", ".mkv", ".flv", ".vob", ".ogv", ".ogg", ".rrc", ".gifv", ".mng", ".mov", ".avi", ".qt", ".wmv", ".yuv", ".rm", ".asf", ".amv", ".mp4", ".m4p",
         ".m4v", ".mpg", ".mp2", ".mpeg", ".mpe", ".mpv", ".svi", ".3gp", ".3g2", ".mxf", ".roq", ".nsv", ".f4v", ".f4p", ".f4a", ".f4b", ".mod")
AUDIO = (".aac", ".aiff", ".ape", ".au", ".flac", ".gsm", ".it", ".m3u", ".m4a", ".mid", ".mod", ".mp3", ".mpa", ".pls", ".ra", ".s3m", ".sid", ".wav", ".wma", ".xm")
MEDIA, IMAGES = VIDEO + AUDIO + (".jpg", ".png", ".gif", ".pdf"), (".jpg", ".png", ".gif")
OPEN_ORDER = {"quicklook": ("quicklook", "obsidian", "newpane", "defaultapp"), "obsidian": ("obsidian", "newpane", "defaultapp", "quicklook"),
              "defaultapp": ("defaultapp", "obsidian", "newpane", "quicklook"), "newpane": ("newpane", "obsidian", "quicklook", "defaultapp")}
SORT_LABELS = {"relevance": "Relevance", "alphabetical-asc": "File name (A to Z)", "alphabetical-desc": "File name (Z to A)", "modified-desc": "Modified time (new to old)",
               "modified-asc": "Modified time (old to new)", "created-desc": "Created time (new to old)", "created-asc": "Created time (old to new)"}


# ═══ sort state
def sort_path(): return C.state_dir() / "sort"
def load_sort(problems):
    try: value = sort_path().read_text().strip()
    except FileNotFoundError: return "relevance"
    except OSError as e: value = f"unreadable: {e}"
    if value not in S.SORT_ORDERS:
        problems.append(f"the saved sort order is invalid ({value[:30]!r}): choose one with `obs sort`")
        return "relevance"
    return value
def code_blocks(text, limit=9):
    lines, out, i = text.split("\n"), [], 0
    while i < len(lines) and len(out) < limit:
        if not lines[i].startswith("```"):
            i += 1
            continue
        j = i + 1
        while j < len(lines) and "```" not in lines[j]: j += 1
        if j == len(lines): break
        out.append((lines[i][3:], "\n".join(lines[i + 1:j]) + ("\n" if j > i + 1 else "")))
        i = j + 1
    return out
def save_sort(order):
    if order not in S.SORT_ORDERS: raise C.Err("unknown sort order")
    C.private_dir(sort_path().parent)
    C.write_atomic(sort_path(), order + "\n")


# ═══ note text: preview, metadata, actions
def read_text(env, note, limit):
    if note["size"] > limit: return None, None
    status, raw = S.read_content(note["path"])
    if status != "available": return None, None
    g = env.prefs["global"]
    return raw, X.render_callouts(X.filter_content(raw, g["removeYAML"], g["removeLatex"], g["removeLinks"]))
def metadata_text(note, raw, shown):
    words = len(shown.split(" "))
    tags, url = X.all_tags(raw), X.fm_property(raw, "url")
    when = time.strftime("%x", time.localtime(note["ctime"] or note["mtime"]))
    rel = note["rel"] if len(note["rel"]) <= 55 else "..." + note["rel"][-55:]
    lines = [f"Characters: {len(shown)}", f"Words: {words}", f"Reading time: {math.ceil(words / 200)} min read"]
    lines += ([f"Tags: {', '.join(tags)}"] if tags else []) + ([f"URL: {url}"] if isinstance(url, str) else [])
    return "\n".join(lines + [f"Created: {when}", f"Size: {note['size'] / 1024:.2f} KB", f"Path: {rel}"])
def match_preview(note, m):
    lines = [note["title"], note["rel"], f"Line {m['line']}, Column {m['column']}", "-" * 24]
    return "\n".join(lines + [f"{'>' if m['line'] <= c['line'] <= m['endLine'] else ' '}{c['line']:>4}  {c['text'].rstrip()}" for c in m["context"]])
def preview_of(env, note, hit, section, limit=PREVIEW_READ):
    if hit and hit["match"]: return match_preview(note, hit["match"])
    raw, shown = read_text(env, note, limit)
    if shown is None: return "(this note is too large or unreadable for a preview: Enter opens it)"
    text = shown[:PREVIEW_CHARS] + ("\n…" if len(shown) > PREVIEW_CHARS else "")
    if env.prefs[section].get("showMetadata") if section in ("search", "starred") else False: text = metadata_text(note, raw, shown) + "\n" + "-" * 24 + "\n" + text
    return text
def open_actions(env, vault, note, hit, cfg_open, quicklook):
    rel, match = note["rel"], hit["match"] if hit else None
    have = {"obsidian": W.verb("Open Match in Obsidian", "--open-match", vault["path"], rel, match["line"], match["column"], match["endLine"], match["endColumn"]) if match
            else W.verb("Open in Obsidian", "--open", vault["path"], rel)}
    if quicklook: have["quicklook"] = {"title": "Quick Look", "fill": f"obs open {note['path']}"}
    if env.adv_uri(vault): have["newpane"] = W.verb("Open in New Obsidian Tab", "--newtab", vault["path"], rel)
    app = Sys.default_app_name()
    if app: have["defaultapp"] = W.verb(f"Open in {app}", "--default-app", vault["path"], rel)
    return [have[k] for k in OPEN_ORDER[cfg_open] if k in have]
def note_actions(env, vault, note, raw, bookmarked, then, section):
    v, rel, title = vault["path"], note["rel"], note["title"]
    link = A.open_path(note["path"])
    blocks = code_blocks(raw or "")
    code = [{"title": "Copy Code" if len(blocks) == 1 else f"Copy Code ({lang.strip() or 'block'} {i})", "copy": body[:20000]} for i, (lang, body) in enumerate(blocks, 1)]
    template = env.prefs[section].get("appendTemplate", "") if section in env.prefs else ""
    selected = env.prefs[section].get("appendSelectedTemplate", "") if section in env.prefs else ""
    return ([W.verb("Show in File Manager", "--reveal", v, rel), W.verb("Unbookmark Note" if bookmarked else "Bookmark Note", "--unbookmark" if bookmarked else "--bookmark", v, rel, then=then)] + code +
            [W.verb("Edit Note", "--edit", v, rel), {"title": "Append to Note", "fill": f"obs append {note['path']} {template}"},
             W.verb("Append Selected Text to Note", "--append-selected", v, rel, selected), W.verb("Copy Note Content", "--copy-content", v, rel),
             {"title": "Copy Note Title", "copy": title}, {"title": "Copy File Path", "copy": note["path"]}, {"title": "Copy Markdown Link", "copy": f"[{title}]({link})"},
             {"title": "Copy Obsidian Link", "copy": link}, W.verb("Delete Note", "--delete", v, rel, then=then), {"title": "Copy Wikilink", "copy": f"[[{title}]]"},
             W.verb("Reload Notes", "--reload", v, then=then)])
def note_row(env, vault, hit, marks, section, rich, then, quick=False):
    note, match = hit["note"], hit["match"]
    cfg = env.prefs.get(section, {})
    raw, shown = (read_text(env, note, QUICK_READ if quick else PREVIEW_READ) if rich else (None, None))
    opens = open_actions(env, vault, note, hit, cfg.get("primaryAction", "quicklook") if not quick else "obsidian", not quick)
    enter = {k: val for k, val in opens[0].items() if k != "title"} if opens else {"fill": "obs "}
    hint = ("★ " if note["rel"] in marks else "") + (f"L{match['line']}:{match['column']}" if match else "") + (f" {vault['name']}" if env.many else "")
    sub = (match["context"][[c["line"] for c in match["context"]].index(match["line"])]["text"].strip() if match else os.path.dirname(note["rel"]))
    preview = None
    if rich and cfg.get("showDetail", True) or quick: preview = preview_of(env, note, hit, section, QUICK_READ if quick else PREVIEW_READ)
    return R(note["title"], sub, enter, hint.strip(), W.G_CANVAS if note["rel"].endswith(".canvas") else W.G_NOTE,
             opens + note_actions(env, vault, note, raw, note["rel"] in marks, then, section), preview=preview)


# ═══ the search / bookmarked lists
def bookmarks_of(env, vault):
    try: return V.read_bookmarks(vault, env.cfg)
    except C.Err as e:
        env.problems.append(str(e))
        return set()
def vault_hits(env, vault, notes, marks, text, section, order, deadline, notices, starred):
    if starred: notes = [n for n in notes if n["rel"] in marks]
    if not text.strip():
        notes = S.sort_notes(notes, "modified-desc" if order == "relevance" else order)
        return [S.plain(n) for n in notes]
    plain_text, tag = S.parse_query(text)
    content = bool(env.prefs[section]["searchContent"]) and (len(plain_text) >= MIN_CONTENT_CHARS or tag is not None)
    hits, more = S.run(vault, notes, text, content, deadline)
    notices.extend(m for m in more if m not in notices)
    return S.sort_hits(hits, order)
def search_view(env, q, section="search", starred=False):
    if not env.vaults: return [no_vault_row()]
    order, notices = load_sort(env.problems), []
    loaded = [(v, V.load_notes(v, env.prefs, errors=env.problems), bookmarks_of(env, v)) for v in env.vaults]
    deadline = time.monotonic() + CONTENT_SECONDS
    rows, total = [], 0
    for vault, notes, marks in loaded:
        hits = vault_hits(env, vault, notes, marks, q, section, order, deadline, notices, starred)
        total += len(hits)
        for hit in hits:
            if len(rows) >= MAX_ROWS: break
            rows.append(note_row(env, vault, hit, marks, section, len(rows) < PREVIEW_ROWS, "obs " + q if q else "obs "))
    head = [R(n, "Enter goes back", {"fill": "obs "}, "notice", W.G_ERR) for n in notices]
    if total > MAX_ROWS: rows.append(R(f"{total - MAX_ROWS} more results", "narrow the search", {"fill": f"obs {q} "}, "", W.G_NOTE))
    if not total and q.strip() and section == "search" and S.parse_query(q)[1] is None: rows = [create_row(env, v, q.strip()) for v in env.vaults]
    elif not total: rows = [R("No notes found", "no bookmarked notes" if starred else "nothing matches" if q.strip() else "this vault has no notes yet", {"fill": "obs "}, "", W.G_NOTE)]
    return head + rows
def create_row(env, vault, name):
    try: A.check_name(name)
    except C.Err: return R(f'No note matches "{name}"', "that text cannot be a note name", {"fill": "obs "}, "", W.G_NOTE)
    return R(f'Create Note "{name}"', vault["name"] if env.many else "", {"run": f"xdg-open {W.shlex.quote(A.new_note(vault['name'], name, ''))}"}, "new", W.G_NEW)
def no_vault_row():
    return R("No Obsidian vault found", "open Obsidian once, or set vaultPath in obsidian.toml (Enter opens it)", W.run_action("--settings"), "settings", W.G_VAULT)


# ═══ quick look (obs open <path>) and random
def locate(env, path):
    for vault in env.vaults:
        try: rel = V.rel_of(vault["path"], V.resolve_inside(vault["path"], os.path.relpath(path, os.path.realpath(vault["path"]))))
        except (C.Err, ValueError): continue
        note = next((n for n in V.load_notes(vault, env.prefs) if n["rel"] == rel), None)
        if note: return vault, note
    return None, None
def quicklook_view(env, path):
    vault, note = locate(env, path.strip())
    if not note: return [R("That note is not in a vault (any more)", "Enter goes back", {"fill": "obs "}, "error", W.G_ERR)]
    return [note_row(env, vault, S.plain(note), bookmarks_of(env, vault), "search", True, f"obs open {note['path']}", quick=True)]
def random_view(env):
    if not env.vaults: return [no_vault_row()]
    pool = [(v, n) for v in env.vaults for n in V.load_notes(v, env.prefs, errors=env.problems)]
    if not pool: return [R("No notes to pick from", "", {"fill": "obs "}, "", W.G_RANDOM)]
    vault, note = random.choice(pool)
    row = note_row(env, vault, S.plain(note), bookmarks_of(env, vault), "random", True, "obs random ", quick=True)
    return [row, R("Another random note", "", W.run_action("--noop", then="obs random "), "", W.G_RANDOM)]


# ═══ vaults, workspaces, media, sort, settings
def vault_view(env, q):
    rows = [R(v["name"], W.short_path(v["path"]), W.run_action("--open-vault", v["path"]), "", W.G_VAULT,
              [W.verb("Show in File Manager", "--reveal-vault", v["path"]), {"title": "Copy File Path", "copy": v["path"]}]) for v in env.vaults if q.lower() in v["name"].lower()]
    return rows or [no_vault_row()]
def workspace_view(env, q):
    rows, missing = [], []
    for vault in env.vaults:
        try:
            if not env.can(vault, "workspaces"):
                missing.append(vault["name"])
                continue
            names, active = V.read_workspaces(vault, env.cfg)
        except C.Err as e:
            rows.append(W.err_row(str(e)))
            continue
        rows += [R(n, vault["name"] if env.many else "", W.run_action("--workspace", vault["path"], n), "✓ active" if n == active else "", W.G_WS) for n in names if q.lower() in n.lower()]
    if missing: rows.append(R("Required plugins missing", f"Advanced URI (community) and Workspaces (core) must be enabled in: {', '.join(missing)}", {"fill": "obs "}, "setup", W.G_ERR))
    return rows or [R("No workspaces found", "save a workspace in Obsidian first", {"fill": "obs "}, "", W.G_WS)]
def media_files(env, vault, typ, text):
    from_prefs = env.prefs["media"]["excludedFolders"]
    entries = V.ignore_entries(vault, env.prefs, from_prefs)
    found = V.walk_files(vault, entries, lambda n: n.endswith(MEDIA))
    items = sorted(({"title": e.name, "rel": V.rel_of(vault["path"], e.path), "path": e.path} for e in found), key=lambda m: m["title"])
    return [m for m in items if (not typ or m["rel"].endswith(typ)) and (not text or text.lower() in m["title"].lower() or text.lower() in m["rel"].lower())]
def media_view(env, q):
    if not env.vaults: return [no_vault_row()]
    words = q.split()
    typ = ""
    if words and words[0].startswith(".") and words[0].lower() in MEDIA: typ, words = words[0].lower(), words[1:]
    rows, found = [], 0
    for vault in env.vaults:
        for m in media_files(env, vault, typ, " ".join(words)):
            found += 1
            if len(rows) >= MAX_ROWS: continue
            ext = os.path.splitext(m["title"])[1].lower()
            rows.append(R(m["title"], os.path.dirname(m["rel"]), {"open": m["path"]}, ext + (f" {vault['name']}" if env.many else ""), W.G_MEDIA,
                          [{"title": "Open in Obsidian", "run": f"xdg-open {W.shlex.quote(A.open_path(m['path']))}"}, W.verb("Show in File Manager", "--reveal-media", vault["path"], m["rel"]),
                           {"title": "Copy File Path", "copy": m["path"]}], image=m["path"] if ext in IMAGES else None))
    if found > MAX_ROWS: rows.append(R(f"{found - MAX_ROWS} more files", "narrow the search", {"fill": f"obs media {q} "}, "", W.G_MEDIA))
    return rows or [R("No media found", "images, video, audio and PDFs of the vault", {"fill": "obs media "}, "", W.G_MEDIA)]
def sort_view(env, q):
    current = load_sort(env.problems)
    return [R(label, "current" if order == current else "", W.run_action("--sort", order, then="obs "), "✓" if order == current else "", W.G_SORT)
            for order, label in SORT_LABELS.items() if q.lower() in label.lower() or q.lower() in order]
def settings_view(env, q):
    rows = [R("Open obsidian.toml", W.short_path(str(C.config_path())), W.run_action("--settings"), "edit", W.G_CFG)]
    return rows + [R(v["name"], W.short_path(v["path"]), {"fill": "obs vault "}, "vault", W.G_VAULT) for v in env.vaults]
