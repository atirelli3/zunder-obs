# obs selftest: fuzzy matching (Fuse threshold .3), tag queries, content search rows and caps, sort orders.
import random, time

import prefs as P
import search as S
import vault as V
from selftest_util import sandbox, write


def eq(got, want): assert got == want, f"got {got!r}, want {want!r}"
def note(title, rel=None, mtime=0.0, ctime=0.0): return {"title": title, "rel": rel or title + ".md", "path": "/v/" + (rel or title + ".md"), "mtime": mtime, "ctime": ctime, "size": 10}


# ═══ fuzzy score
def naive_distance(pattern, text):
    prev = [0] * (len(text) + 1)
    for i, pc in enumerate(pattern, 1):
        cur = [i]
        for j, tc in enumerate(text, 1): cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (pc != tc)))
        prev = cur
    return min(prev)


def t_fuzzy_exact_substring_is_zero_any_case_any_place():
    eq(S.fuzzy_score("note", "My Notes"), 0.0)
    eq(S.fuzzy_score("MY", "my notes"), 0.0)
    eq(S.fuzzy_score("s", "xxs"), 0.0)


def t_fuzzy_error_budget_is_thirty_percent_of_the_pattern():
    eq(S.fuzzy_score("notte", "Notes"), 0.2)
    eq(S.fuzzy_score("nots", "Notes"), 0.25)
    eq(S.fuzzy_score("nxtxs", "notes"), None)
    eq(S.fuzzy_score("nto", "note"), None)
    eq(S.fuzzy_score("grocey", "Grocery"), 1 / 6)
    eq(S.fuzzy_score("abcdefghij", "abXdefgYij"), 0.2)
    eq(S.fuzzy_score("abcdefghij", "abXdeXgYij"), 0.3)
    eq(S.fuzzy_score("abcdefghij", "abXdeXgYiZ"), None)


def t_fuzzy_matches_the_brute_force_distance():
    rnd = random.Random(7)
    for _ in range(400):
        pattern = "".join(rnd.choice("abc") for _ in range(rnd.randint(1, 9)))
        text = "".join(rnd.choice("abcd") for _ in range(rnd.randint(0, 14)))
        want = naive_distance(pattern, text)
        got = S.fuzzy_score(pattern, text)
        if want <= int(0.3 * len(pattern) + 1e-9): eq(got, want / len(pattern))
        else: eq(got, None)


# ═══ title and path search
def t_title_search_orders_by_score_then_input_order():
    notes = [note("Meeting notes"), note("plon"), note("planet"), note("Notes on plans"), note("Grocery")]
    eq([n["title"] for n in S.title_search(notes, "notes")], ["Meeting notes", "Notes on plans"])
    eq([n["title"] for n in S.title_search(notes, "plan")], ["planet", "Notes on plans", "plon"])
    eq([n["title"] for n in S.title_search(notes, "grocey")], ["Grocery"])


def t_title_search_words_narrow_and_path_counts():
    notes = [note("Meeting notes"), note("Notes on plans"), note("alpha", "Projects/alpha.md")]
    eq([n["title"] for n in S.title_search(notes, "notes plan")], ["Notes on plans"])
    eq([n["title"] for n in S.title_search(notes, "projects")], ["alpha"])
    eq(S.title_search(notes, "zzzzzz"), [])
    eq([n["title"] for n in S.title_search(notes, "  notes   ")], ["Meeting notes", "Notes on plans"])


def t_parse_query():
    eq(S.parse_query("tag:foo bar"), ("bar", "foo"))
    eq(S.parse_query("TAG:#Foo"), ("", "foo"))
    eq(S.parse_query("a tag:x b tag:y"), ("a  b", "x"))
    eq(S.parse_query("plain words"), ("plain words", None))


# ═══ content search
def build(root):
    v = root / "v"
    (v / ".obsidian").mkdir(parents=True)
    write(v / "alpha.md", "# Alpha\nhello world\nsecond line has Needle here\nthird\n")
    write(v / "beta.md", "needle at start\n")
    write(v / "big.md", "needle " + "x" * (V_BIG + 10))
    write(v / "gamma.md", "---\ntags: [proj]\n---\nbody Needle #inline")
    write(v / "héllo.md", "😀 needle")
    write(v / "zeta.md", "nothing here")
    vault = {"name": "v", "path": str(v)}
    return vault, V.scan_notes(vault, P.defaults())


V_BIG = 1 << 20


def hits_of(hits): return [(h["note"]["rel"], h["match"]["line"], h["match"]["column"]) if h["match"] else (h["note"]["rel"], None, None) for h in hits]


def t_content_search_rows_lines_columns_utf16_and_oversize():
    with sandbox() as root:
        vault, notes = build(root)
        hits, notices = S.run(vault, notes, "needle", content=True)
        eq(hits_of(hits), [("alpha.md", 3, 17), ("beta.md", 1, 1), ("gamma.md", 4, 6), ("héllo.md", 1, 4)])
        eq(notices, ["1 note skipped: too large (over 1 MiB) or unreadable"])
        m = hits[0]["match"]
        eq((m["endLine"], m["endColumn"], hits[0]["id"]), (3, 23, "alpha.md:3:17"))
        eq([c["line"] for c in m["context"]], [1, 2, 3, 4, 5])
        eq(m["context"][2]["text"], "second line has Needle here")


def t_content_search_title_hits_follow_the_literal_rule():
    with sandbox() as root:
        vault, notes = build(root)
        eq(hits_of(S.run(vault, notes, "beta", content=True)[0]), [("beta.md", None, None)])
        eq(hits_of(S.run(vault, notes, "alpah", content=True)[0]), [])
        eq(hits_of(S.run(vault, notes, "big", content=True)[0]), [("big.md", None, None)])


def t_content_search_off_is_title_only():
    with sandbox() as root:
        vault, notes = build(root)
        eq(hits_of(S.run(vault, notes, "needle", content=False)[0]), [])
        eq(hits_of(S.run(vault, notes, "alpha", content=False)[0]), [("alpha.md", None, None)])


def t_tag_queries_exact_and_inline_and_with_text():
    with sandbox() as root:
        vault, notes = build(root)
        eq(hits_of(S.run(vault, notes, "tag:proj", content=False)[0]), [("gamma.md", None, None)])
        eq(hits_of(S.run(vault, notes, "tag:pro", content=True)[0]), [])
        eq(hits_of(S.run(vault, notes, "tag:#INLINE", content=True)[0]), [("gamma.md", None, None)])
        eq(hits_of(S.run(vault, notes, "tag:proj needle", content=True)[0]), [("gamma.md", 4, 6)])
        eq(hits_of(S.run(vault, notes, "tag:proj nomatch", content=True)[0]), [])
        eq(hits_of(S.run(vault, notes, "tag:proj gam", content=False)[0]), [("gamma.md", None, None)])
        eq(hits_of(S.run(vault, notes, "tag:proj zeta", content=False)[0]), [])


def t_per_note_and_total_caps():
    with sandbox() as root:
        v = root / "v"
        (v / ".obsidian").mkdir(parents=True)
        write(v / "many.md", "needle\n" * 25)
        for i in range(60): write(v / f"n{i:02d}.md", "needle")
        vault = {"name": "v", "path": str(v)}
        notes = V.scan_notes(vault, P.defaults())
        hits, _ = S.run(vault, notes, "needle", content=True)
        eq(len({h["note"]["rel"] for h in hits}), 50)
        eq(len(hits), 20 + 49)
        eq(len([h for h in hits if h["note"]["rel"] == "many.md"]), 20)


def t_content_search_deadline_is_reported():
    with sandbox() as root:
        vault, notes = build(root)
        hits, notices = S.run(vault, notes, "needle", content=True, deadline=time.monotonic() - 1)
        assert len(notices) == 1 and "stopped" in notices[0], notices


def t_long_context_line_is_windowed_around_the_match():
    with sandbox() as root:
        v = root / "v"
        (v / ".obsidian").mkdir(parents=True)
        write(v / "wide.md", "a" * 600 + "needle" + "b" * 600)
        vault = {"name": "v", "path": str(v)}
        hits, _ = S.run(vault, V.scan_notes(vault, P.defaults()), "needle", content=True)
        c = hits[0]["match"]["context"][0]
        eq((len(c["text"]), "needle" in c["text"], c["startColumn"] > 1), (500, True, True))


# ═══ sorting
def t_sort_orders():
    ns = [note("b", mtime=2.0, ctime=3.0), note("A", mtime=3.0, ctime=1.0), note("c", mtime=1.0, ctime=2.0)]
    t = lambda order: [n["title"] for n in S.sort_notes(ns, order)]
    eq(t("relevance"), ["b", "A", "c"])
    eq(t("alphabetical-asc"), ["A", "b", "c"])
    eq(t("alphabetical-desc"), ["c", "b", "A"])
    eq(t("modified-desc"), ["A", "b", "c"])
    eq(t("modified-asc"), ["c", "b", "A"])
    eq(t("created-desc"), ["b", "c", "A"])
    eq(t("created-asc"), ["A", "c", "b"])
    eq(len(S.SORT_ORDERS), 7)


def t_sort_hits_groups_by_note_then_line():
    a, b = note("a"), note("b")
    hits = [{"note": b, "match": {"line": 9}, "id": "b9"}, {"note": a, "match": {"line": 5}, "id": "a5"}, {"note": b, "match": {"line": 2}, "id": "b2"}, {"note": a, "match": {"line": 1}, "id": "a1"}]
    eq([h["id"] for h in S.sort_hits(hits, "alphabetical-asc")], ["a1", "a5", "b2", "b9"])
    eq([h["id"] for h in S.sort_hits(hits, "relevance")], ["b9", "a5", "b2", "a1"])
