# obs search: Fuse-like fuzzy title/path matching (threshold .3, any location), tag queries, exact content matches, sort orders.
import bisect, os, re, stat, time

import textops as X

THRESHOLD, MAX_NOTES, MAX_FILE, MAX_PER_NOTE, CONTEXT_LINES, MAX_LINE, MAX_PATTERN = 0.3, 50, 1 << 20, 20, 2, 500, 32
SORT_ORDERS = ("relevance", "alphabetical-asc", "alphabetical-desc", "modified-desc", "modified-asc", "created-desc", "created-asc")
STOPPED = "content search stopped at the time limit: the results are partial"


# ═══ fuzzy score: errors / pattern length over the best substring, accepted up to 30%; 0.0 = exact substring
def distance(p, t, limit):
    row = [0] * (len(t) + 1)
    for i, pc in enumerate(p, 1):
        new = [i]
        for j, tc in enumerate(t, 1): new.append(min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (pc != tc)))
        row = new
        if min(row) > limit: return limit + 1
    return min(row)
def fuzzy_score(pattern, text):
    p, t = pattern.lower()[:MAX_PATTERN], text.lower()
    m = len(p)
    if not m: return None
    if p in t: return 0.0
    k = int(THRESHOLD * m + 1e-9)
    if k == 0 or len(t) + k < m: return None
    size = m // (k + 1)
    pieces = [p[i * size:(i + 1) * size if i < k else m] for i in range(k + 1)]
    if not any(piece in t for piece in pieces): return None
    errors = distance(p, t, k)
    return errors / m if errors <= k else None
def note_score(note, word):
    scores = [s for s in (fuzzy_score(word, note["title"]), fuzzy_score(word, note["rel"])) if s is not None]
    return min(scores) if scores else None
def ranked(notes, pattern, limit=None):
    scored = [(s, n) for n in notes if (s := note_score(n, pattern)) is not None]
    scored.sort(key=lambda x: x[0])
    return [n for _, n in scored][:limit]
def title_search(notes, query):
    items = [(n, 0.0) for n in notes]
    for word in query.split():
        items = [(n, s) for n, _ in items if (s := note_score(n, word)) is not None]
    return [n for n, _ in sorted(items, key=lambda x: x[1])]


# ═══ query syntax and reading notes
def parse_query(query):
    text = re.sub(r"tag:\S+", "", query, flags=re.I).strip()
    m = re.search(r"tag:(\S+)", query, re.I)
    return text, (m.group(1).lstrip("#").lower() if m else None)
def read_content(path):
    try: fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError: return "unavailable", None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode): return "unavailable", None
        if info.st_size > MAX_FILE: return "oversized", None
        with os.fdopen(fd, encoding="utf-8", errors="replace", newline="", closefd=False) as f: return "available", f.read()
    except OSError: return "unavailable", None
    finally: os.close(fd)
def u16(s): return len(s.encode("utf-16-le", "surrogatepass")) // 2


# ═══ exact content matches: literal, case-insensitive, whole phrase; 1-based line/column in UTF-16 units like Raycast
def find_matches(content, query):
    q = query.strip()
    if not q: return []
    lines, newlines = content.split("\n"), [m.start() for m in re.finditer("\n", content)]
    def pos(offset):
        k = bisect.bisect_left(newlines, offset)
        return k + 1, u16(content[(newlines[k - 1] + 1 if k else 0):offset]) + 1
    out = []
    for m in re.finditer(re.escape(q), content, re.I):
        if len(out) >= MAX_PER_NOTE: break
        (line, column), (end_line, end_column) = pos(m.start()), pos(m.end())
        first_col0 = m.start() - (newlines[line - 2] + 1 if line > 1 else 0)
        context = []
        for n in range(max(1, line - CONTEXT_LINES), min(len(lines), end_line + CONTEXT_LINES) + 1):
            text, start = lines[n - 1], 0
            if len(text) > MAX_LINE:
                if line <= n <= end_line:
                    start = min(max(0, (first_col0 if n == line else 0) - MAX_LINE // 2), len(text) - MAX_LINE)
                text = text[start:start + MAX_LINE]
            context.append({"line": n, "text": text, "startColumn": start + 1})
        out.append({"line": line, "column": column, "endLine": end_line, "endColumn": end_column, "context": context})
    return out
def plain(note): return {"id": note["rel"], "note": note, "match": None}
def analyze(note, query, skipped=None):
    status, content = read_content(note["path"])
    if status != "available" and skipped is not None: skipped.append(note["rel"])
    return (find_matches(content, query) if status == "available" else []), status
def add_result(note, matches, status, query, with_match, plain_rows):
    if matches: with_match.extend({"id": f"{note['rel']}:{m['line']}:{m['column']}", "note": note, "match": m} for m in matches)
    elif status == "oversized" or query.lower() in note["title"].lower() or query.lower() in note["rel"].lower(): plain_rows.append(plain(note))


def tagged_notes(notes, tag, query, expired, skipped=None, notices=None):
    found = []
    for note in notes:
        if expired(): break
        if len(found) >= MAX_NOTES:
            if notices is not None: notices.append(f"only the first {MAX_NOTES} tagged notes are shown")
            break
        status, content = read_content(note["path"])
        if status != "available" and skipped is not None: skipped.append(note["rel"])
        if status == "available" and tag in [t.lower() for t in X.all_tags(content)]:
            found.append((note, find_matches(content, query) if query else [], status))
    return found
def run(vault, notes, query, content, deadline=None):
    text, tag = parse_query(query)
    notices, skipped = [], []
    def expired():
        if deadline is not None and time.monotonic() > deadline:
            if STOPPED not in notices: notices.append(STOPPED)
            return True
        return False
    def done(hits):
        if skipped: notices.append(f"{len(skipped)} note{'s' if len(skipped) != 1 else ''} skipped: too large (over 1 MiB) or unreadable")
        return hits, notices
    if not text and tag is None: return [plain(n) for n in notes], notices
    if tag is not None and not content:
        tagged = tagged_notes(notes, tag, "", expired, skipped, notices)
        return done([plain(n) for n in (title_search([n for n, _, _ in tagged], text) if text else [n for n, _, _ in tagged])])
    with_match, plain_rows = [], []
    if tag is not None:
        tagged = tagged_notes(notes, tag, text, expired, skipped, notices)
        if not text: return done([plain(n) for n, _, _ in tagged])
        by_rel = {n["rel"]: (n, m, s) for n, m, s in tagged}
        titles = ranked([n for n, _, _ in tagged], text, MAX_NOTES)
        for n in titles: add_result(*by_rel[n["rel"]], text, with_match, plain_rows)
        for n, m, s in tagged:
            if n not in titles and m: add_result(n, m, s, text, with_match, plain_rows)
        return done(with_match + plain_rows)
    if not content: return [plain(n) for n in title_search(notes, text)], notices
    titles = ranked(notes, text, MAX_NOTES)
    seen = {n["rel"] for n in titles}
    for n in titles:
        if expired(): break
        add_result(n, *analyze(n, text, skipped), text, with_match, plain_rows)
    counted = 0
    for n in (notes if len(titles) < MAX_NOTES else []):
        if n["rel"] in seen: continue
        if len(titles) + counted >= MAX_NOTES or expired(): break
        matches, status = analyze(n, text, skipped)
        if matches:
            counted += 1
            add_result(n, matches, status, text, with_match, plain_rows)
    return done(with_match + plain_rows)


# ═══ sorting
def sort_notes(notes, order):
    keys = {"alphabetical-asc": (lambda n: (n["title"].casefold(), n["title"]), False), "alphabetical-desc": (lambda n: (n["title"].casefold(), n["title"]), True),
            "modified-desc": (lambda n: n["mtime"], True), "modified-asc": (lambda n: n["mtime"], False),
            "created-desc": (lambda n: n["ctime"], True), "created-asc": (lambda n: n["ctime"], False)}
    if order not in keys: return list(notes)
    key, reverse = keys[order]
    return sorted(notes, key=key, reverse=reverse)
def sort_hits(hits, order):
    if order == "relevance": return list(hits)
    unique = list({h["note"]["rel"]: h["note"] for h in hits}.values())
    rank = {n["rel"]: i for i, n in enumerate(sort_notes(unique, order))}
    return sorted(hits, key=lambda h: (rank[h["note"]["rel"]], h["match"]["line"] if h["match"] else 0))
