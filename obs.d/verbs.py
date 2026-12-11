# obs verbs: every action that changes or launches something. `obs --verb args` runs here; check() validates each argument first.
import json, re, syslog, traceback

import actions as A
import core as C
import prefs as P
import rows as W
import search as S
import system as Sys
import textops as X
import views as Vw
import vault as V

MAX_ARG = 1 << 20
NUMBER = re.compile(r"[0-9]{1,9}")


def target_of(env, vault_path, rel):
    vault = env.vault(vault_path)
    if not vault: raise C.Err("that vault is not known any more")
    target = V.resolve_note(vault["path"], rel)
    if not target.is_file(): raise C.Err(f"{rel} does not exist")
    return vault, target, V.rel_of(vault["path"], target)
def keep_cache(vault, change):
    try: change()
    except (C.Err, OSError):
        try: V.invalidate(vault)
        except OSError: pass
def need(env, vault, core_plugin=None):
    if not env.can(vault, core_plugin): raise C.Err(f"the Advanced URI plugin{' and the ' + core_plugin + ' core plugin' if core_plugin else ''} must be enabled in {vault['name']}")
def vault_arg(env, path):
    vault = env.vault(path)
    if not vault: raise C.Err("that vault is not known any more")
    return vault
def json_arg(text, kind=dict):
    try: data = json.loads(text)
    except (ValueError, RecursionError): raise C.Err("bad action data") from None
    if not isinstance(data, kind): raise C.Err("bad action data")
    return data


# ═══ notes
def do_open(env, v, rel):
    vault, target, _ = target_of(env, v, rel)
    C.open_uri(A.open_path(str(target)))
def do_open_match(env, v, rel, line, col, end_line, end_col):
    vault, _, rel = target_of(env, v, rel)
    status, why = Sys.open_match(vault, rel, int(line), int(col), int(end_line), int(end_col))
    if status != "ok": C.notify(f"Could not open the matching line: {why}")
def do_newtab(env, v, rel):
    vault, _, rel = target_of(env, v, rel)
    need(env, vault)
    C.open_uri(A.newtab_uri(vault["name"], rel))
def do_default_app(env, v, rel): C.open_target(target_of(env, v, rel)[1])
def do_reveal(env, v, rel): Sys.reveal(target_of(env, v, rel)[1])
def do_reveal_media(env, v, rel):
    vault = vault_arg(env, v)
    target = V.resolve_inside(vault["path"], rel)
    if not target.is_file(): raise C.Err(f"{rel} does not exist")
    Sys.reveal(target)
def do_bookmark(env, v, rel):
    vault, target, rel = target_of(env, v, rel)
    V.add_bookmark(vault, env.cfg, rel, target.stem)
    C.notify("Bookmarked " + target.stem)
def do_unbookmark(env, v, rel):
    vault, target, rel = target_of(env, v, rel)
    C.notify(("Removed the bookmark of " if V.remove_bookmark(vault, env.cfg, rel) else "There was no bookmark for ") + target.stem)
def do_copy_content(env, v, rel):
    vault, target, _ = target_of(env, v, rel)
    status, raw = S.read_content(str(target))
    if status != "available": raise C.Err("the note is too large or unreadable to copy")
    g = env.prefs["global"]
    Sys.copy_text(X.filter_content(raw, g["removeYAML"], g["removeLatex"], g["removeLinks"]))
    C.notify("Note content copied")
def do_append(env, v, rel, text):
    vault, _, rel = target_of(env, v, rel)
    A.append_to_note(vault, rel, text, X.SystemCtx())
    keep_cache(vault, lambda: V.update_note(vault, env.prefs, rel))
    C.notify("Added text to note")
def do_append_selected(env, v, rel, template):
    vault, _, rel = target_of(env, v, rel)
    ctx = X.SystemCtx()
    A.append_selected(vault, rel, ctx.selection(), template, ctx)
    keep_cache(vault, lambda: V.update_note(vault, env.prefs, rel))
    C.notify("Added the selected text to the note")
def do_edit(env, v, rel):
    vault, target, _ = target_of(env, v, rel)
    Sys.edit(vault["path"], target)
def do_delete(env, v, rel):
    vault, target, rel = target_of(env, v, rel)
    if not C.confirm(f'Move the note "{target.stem}" to the trash?'): return
    Sys.trash(target)
    keep_cache(vault, lambda: V.delete_note(vault, env.prefs, rel))
    C.notify(f"Moved {target.stem} to the trash")
def do_reload(env, v):
    V.invalidate(vault_arg(env, v))
    C.notify("Notes reloaded")


# ═══ vaults, workspaces, Advanced URI commands
def do_open_vault(env, v): C.open_uri(A.open_vault(vault_arg(env, v)["name"]))
def do_reveal_vault(env, v): Sys.reveal(vault_arg(env, v)["path"])
def do_workspace(env, v, name):
    vault = vault_arg(env, v)
    need(env, vault, "workspaces")
    if name not in V.read_workspaces(vault, env.cfg)[0]: raise C.Err(f"no workspace named {name!r}")
    C.open_uri(A.workspace_uri(vault["name"], name))
def do_daily(env, v):
    vault = vault_arg(env, v)
    need(env, vault, "daily-notes")
    C.open_uri(A.daily(vault["name"]))
def do_daily_append(env, v, text):
    vault, cfg = vault_arg(env, v), env.prefs["daily"]
    need(env, vault, "daily-notes")
    data = A.daily_data(text, cfg["appendTemplate"], X.SystemCtx())
    if not data.strip(): raise C.Err("nothing to append")
    C.open_uri(A.daily_append(vault["name"], data, cfg["prepend"], cfg["heading"], cfg["silent"]))
def do_task(env, v, payload):
    vault, cfg, p = vault_arg(env, v), env.prefs["task"], json_arg(payload)
    need(env, vault)
    if not isinstance(p.get("text"), str) or not isinstance(p.get("due", ""), str) or not p["text"].strip(): raise C.Err("bad task")
    ctx = X.SystemCtx()
    path = A.check_rel(X.apply_templates("", cfg["notePath"], ctx))
    C.open_uri(A.task_uri(vault["name"], path, A.task_line(p["text"], p.get("due", ""), cfg["noteTag"], cfg["creationDate"], ctx), cfg["heading"], cfg["silent"]))
def do_capture(env, v, kind, text):
    vault = vault_arg(env, v)
    A.quick_capture(vault, env.prefs, kind, text, X.SystemCtx())
    keep_cache(vault, lambda: V.invalidate(vault))
    C.notify("Saved to Obsidian")
def do_create(env, v, payload):
    vault, p = vault_arg(env, v), json_arg(payload)
    if not (isinstance(p.get("name"), str) and isinstance(p.get("path"), str) and isinstance(p.get("content"), str) and isinstance(p.get("tags"), list)
            and all(isinstance(t, str) for t in p["tags"])): raise C.Err("bad note data")
    out = A.create_note(vault, env.prefs, p, X.SystemCtx(), lambda name: C.confirm(f'Override the note "{name}"?'))
    if not out["saved"]: return
    keep_cache(vault, lambda: V.invalidate(vault))
    C.notify("Note created: " + out["rel"])
    if p.get("open") is True: C.open_uri(A.open_path(str(V.resolve_inside(vault["path"], out["rel"]))))


# ═══ custom actions, sort, settings
def do_run_action(env, ident, text):
    action = next((a for a in A.load_actions() if a["id"] == ident), None)
    if not action: raise C.Err("that custom action does not exist any more")
    vault = next((x for x in env.vaults if x["name"] == action["vaultName"]), None) if action["vaultName"] else (env.vaults[0] if env.vaults else None)
    if not vault: raise C.Err(f"the vault {action['vaultName']!r} of this action was not found" if action["vaultName"] else "no vault found")
    C.open_uri(A.action_uri(action, text, X.SystemCtx(), vault["name"]))
def do_save_action(env, payload):
    A.save_action(json_arg(payload))
    C.notify("Action saved")
def do_delete_action(env, ident):
    action = next((a for a in A.load_actions() if a["id"] == ident), None)
    if not action: return C.notify("That action was already deleted")
    if C.confirm(f'Delete the action "{action["title"]}"?'):
        A.delete_action(ident)
        C.notify("Action deleted")
def do_export(env):
    Sys.copy_text(A.export_actions())
    C.notify("Actions copied as JSON")
def do_import(env):
    text = Sys.paste_text()
    try: data = json.loads(text)
    except (ValueError, RecursionError): raise C.Err("Invalid JSON: the clipboard does not hold an exported action list") from None
    valid = [a for a in (A.normalize_action(x) for x in data) if a] if isinstance(data, list) else []
    if not valid: raise C.Err("Invalid JSON: no valid actions found in the clipboard")
    known = {a["id"] for a in A.load_actions()}
    lines = [f"{a['title']}: {a['mode']} {a['path']}" + (" (replaces an existing action)" if a["id"] in known else "") for a in valid[:6]]
    skipped = len(data) - len(valid)
    note = f"\n\n{skipped} entries are not valid actions and are skipped." if skipped else ""
    if not C.confirm(f"Found {len(valid)} actions. This will merge them with your existing ones:\n" + "\n".join(lines) + ("\n..." if len(valid) > 6 else "") + note): return
    C.notify(f"Imported {A.import_actions(text)} actions")
def do_sort(env, order):
    Vw.save_sort(order)
def do_settings(env):
    path = C.config_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        C.write_atomic(path, P.template_text(), 0o644)
    Sys.edit(str(path.parent), path)
def do_noop(env): return None


VERBS = {"--open": (do_open, 2), "--open-match": (do_open_match, 6), "--newtab": (do_newtab, 2), "--default-app": (do_default_app, 2), "--reveal": (do_reveal, 2),
         "--reveal-media": (do_reveal_media, 2), "--bookmark": (do_bookmark, 2), "--unbookmark": (do_unbookmark, 2), "--copy-content": (do_copy_content, 2), "--append": (do_append, 3),
         "--append-selected": (do_append_selected, 3), "--edit": (do_edit, 2), "--delete": (do_delete, 2), "--reload": (do_reload, 1),
         "--open-vault": (do_open_vault, 1), "--reveal-vault": (do_reveal_vault, 1), "--workspace": (do_workspace, 2), "--daily": (do_daily, 1),
         "--daily-append": (do_daily_append, 2), "--task": (do_task, 2), "--capture": (do_capture, 3), "--create": (do_create, 2), "--run-action": (do_run_action, 2),
         "--save-action": (do_save_action, 1), "--delete-action": (do_delete_action, 1), "--export-actions": (do_export, 0), "--import-actions": (do_import, 0),
         "--sort": (do_sort, 1), "--settings": (do_settings, 0), "--noop": (do_noop, 0)}
NUMERIC = {"--open-match": (2, 3, 4, 5)}
EXTRA = {"--capture": lambda a: a[1] in A.CAPTURE_TITLES, "--sort": lambda a: a[0] in S.SORT_ORDERS}
def check(verb, args):
    if verb not in VERBS or len(args) != VERBS[verb][1]: return False
    if any(not isinstance(a, str) or "\x00" in a or len(a) > MAX_ARG for a in args): return False
    if any(not NUMBER.fullmatch(args[i]) for i in NUMERIC.get(verb, ())): return False
    return EXTRA.get(verb, lambda a: True)(args)
def run(argv):
    verb, args = argv[0], argv[1:]
    if not check(verb, args): return C.notify("obs: bad action")
    try: VERBS[verb][0](None if verb == "--settings" else W.Env(), *args)
    except C.Err as e: C.notify(f"obs: {e}")
    except Exception as e:
        syslog.syslog(traceback.format_exc()[:2000])
        C.notify(f"obs: {type(e).__name__}: {e}")
