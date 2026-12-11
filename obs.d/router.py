# obs router: the keyword model of net/nv. Empty query = command rows then the note list; a partial word = those commands first;
# an exact keyword = that view only (the keyword wins over free text: `obs notes` searches, `obs new` creates).
import core as C
import forms as F
import rows as W
import views as Vw

VIEWS = {"starred": lambda env, rest: Vw.search_view(env, rest, "starred", True), "random": lambda env, rest: Vw.random_view(env), "vault": Vw.vault_view,
         "workspace": Vw.workspace_view, "daily": F.daily_view, "new": F.new_view, "task": F.task_view, "capture": F.capture_view, "actions": F.actions_view,
         "media": Vw.media_view, "sort": Vw.sort_view, "settings": Vw.settings_view}


def build(q):
    q = q.strip()
    try: env = W.Env()
    except C.Err as e:
        if not str(e).startswith("obsidian.toml"): raise
        return [W.err_row(f"obs: {e}", action=W.run_action("--settings"))]
    word, _, rest = q.partition(" ")
    rest = rest.strip()
    if word in VIEWS: rows = VIEWS[word](env, rest)
    elif word == "open" and rest: rows = Vw.quicklook_view(env, rest)
    elif word == "append" and rest: rows = F.append_view(env, rest)
    else: rows = (W.command_rows(q) if " " not in q else []) + Vw.search_view(env, q)
    return [W.err_row(p) for p in env.problems] + rows
