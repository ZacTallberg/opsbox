"""Files: what the agent has left for the operator, and the page he reads them on (ADR 0003, 0019, 0037).

The agent writes into MEDIA_ROOT/outbox on the box (`outbox <file>`); this module lists that folder
as the things that were made (a page and its PDF are one thing), says what each one is from its own
contents, shows one in the browser, and takes one away to a folder it can be brought back from.
Operator only, like the console itself.
"""
import json
import logging
import os
import re
import secrets
import shutil
import time
from datetime import datetime, timedelta
from html import unescape
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse, HttpResponseNotModified, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .views import _admin_only, _secure

log = logging.getLogger(__name__)

# What a browser shows and that cannot act (ADR 0019). Anything else, SVG included, is a download.
OPENS_AS = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".pdf": "application/pdf",
            ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8", ".csv": "text/plain; charset=utf-8",
            ".json": "text/plain; charset=utf-8", ".log": "text/plain; charset=utf-8", ".png": "image/png",
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
# A page the agent wrote is paper: no scripts, no forms, no requests of its own, an origin that is
# not this site's. Only this site's own pages may put it in a frame (the Files page's reader does).
# The one thing it may do is what paper with an address on it does: a link that asks for a new tab
# (target="_blank") opens there when the operator taps it, as an ordinary page of whatever site it is.
PAGE_AS_PAPER = ("sandbox allow-popups allow-popups-to-escape-sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src data:; "
                 "media-src data:; form-action 'none'; base-uri 'none'; frame-ancestors 'self'")
KIND = {".html": "page", ".htm": "page", ".pdf": "pdf", ".md": "text", ".txt": "text", ".csv": "text", ".json": "text",
        ".log": "text", ".png": "picture", ".jpg": "picture", ".jpeg": "picture", ".webp": "picture", ".gif": "picture"}
KIND_WORD = {"page": "Page", "pdf": "PDF", "text": "Text", "picture": "Picture"}
KIND_ORDER = ["page", "pdf", "text", "picture", "other"]
SHARE_AS = {".html": "text/html", ".htm": "text/html", ".pdf": "application/pdf", ".txt": "text/plain", ".md": "text/plain",
            ".csv": "text/csv", ".json": "text/plain", ".log": "text/plain", ".png": "image/png", ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
KEEP_REMOVED = 30 * 86400
FIRST = 6  # things shown before "show the rest": the page is about one phone screen
READ = 8 * 1024 * 1024  # bytes of a file read to say what it is (a page carries its pictures inside it)
INDEX = 200000  # characters of a file's own words kept to find it by
TOKEN = re.compile(r"^\d{9,11}-[0-9a-f]{6}$")
CHAT = re.compile(r"^[0-9a-fA-F-]{6,40}$")


def outbox_dir():
    """The host side is <settings.HOST_MEDIA_DIR>/outbox: the agent writes there, the operator reads here."""
    return Path(settings.MEDIA_ROOT) / "outbox"


def _one(name):
    """The outbox file of that name, or None. The outbox is flat: nothing with a folder in its name
    and nothing hidden (what was removed and what is noted about a file live in dot-folders)."""
    if not isinstance(name, str) or not _listed(name):
        return None
    try:
        base = outbox_dir().resolve()
        path = base / name
        # A link is not a file of the outbox, wherever it points: neither read nor moved.
        return path if not path.is_symlink() and path.is_file() and path.resolve().parent == base else None
    except (OSError, ValueError):
        return None


def _listed(name):
    """A name the outbox shows: not hidden, one the web can ask for by name (UTF-8), and short
    enough to have a note kept beside it."""
    if not name or name.startswith(".") or any(c in name for c in "/\\") or any(ord(c) < 32 or ord(c) == 127 for c in name):
        return False
    try:
        return len(name.encode("utf-8")) <= 240
    except UnicodeError:
        return False


def _size(n):
    if n < 1024:
        return "%d B" % n
    if n < 1024 * 1024:
        return "%d KB" % round(n / 1024)
    mb = n / 1024 / 1024
    return ("%.1f MB" % mb) if mb < 10 else ("%d MB" % round(mb))


def _humane(stem):
    """A file's name read as words: dashes and underscores are spaces, a date stays a date."""
    kept = {}

    def keep(m):
        kept["\x00%d\x00" % len(kept)] = m.group(0)
        return list(kept)[-1]
    words = re.sub(r"\d{4}-\d{2}(?:-\d{2})?", keep, stem)
    words = re.sub(r"[-_]+", " ", words).strip()
    for k, v in kept.items():
        words = words.replace(k, v)
    return (words[:1].upper() + words[1:]) or stem


def _squash(text, n):
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:n].rstrip()


# These files are written by the agent from whatever it read, and one worker serves the whole
# console: a file must not be able to make the list slow. Everything below reads a file in one pass
# (a search that only moves forward, or a pattern whose every repeat has a bound), never with a
# pattern that can try again from each character.
_TAG = re.compile(r"</?([A-Za-z][A-Za-z0-9]{0,15})")
_UNSEEN = ("style", "script", "svg", "head", "template", "title", "noscript")
_END = {n: re.compile("</" + n, re.I) for n in _UNSEEN}
_BREAKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "section", "header", "figure", "blockquote", "table", "br", "article", "pre"}
_OPEN_TITLE, _OPEN_BODY = re.compile(r"<title\b", re.I), re.compile(r"<body\b", re.I)
_META = re.compile(r"<meta\b([^>]{0,2000})>", re.I)
_SAID = re.compile(r"""\bcontent\s{0,8}=\s{0,8}(?:"([^"]{0,1000})"|'([^']{0,1000})')""", re.I)


def _words(text, room):
    """The words of some HTML, with what is not shown (styles, scripts, drawings) left out: one pass."""
    out, got, i, n = [], 0, 0, len(text)
    while i < n and got < room:
        j = text.find("<", i)
        if j < 0:
            out.append(text[i:])
            break
        out.append(text[i:j])
        got += j - i
        m = _TAG.match(text, j)
        if not m:
            if text.startswith("<!--", j):
                k = text.find("-->", j + 4)
                i = n if k < 0 else k + 3
            elif text[j + 1:j + 2] in ("!", "?"):
                k = text.find(">", j)
                i = n if k < 0 else k + 1
            else:
                out.append("<")
                i = j + 1
            continue
        name = m.group(1).lower()
        k = text.find(">", m.end())
        if k < 0:
            break
        i = k + 1
        if text[j + 1] != "/" and name in _UNSEEN:
            e = _END[name].search(text, i)
            k = text.find(">", e.end()) if e else -1
            i = n if k < 0 else k + 1
        out.append("\n" if name in _BREAKS else " ")
    return unescape("".join(out))


def _page_facts(raw):
    text = raw.decode("utf-8", "replace")
    top = text[:100000]
    title, said = "", ""
    m = _OPEN_TITLE.search(top)
    if m:
        a = top.find(">", m.end())
        e = _END["title"].search(top, a + 1) if a >= 0 else None
        if e:
            title = _squash(_words(top[a + 1:min(e.start(), a + 1 + 1000)], 1000), 200).replace("\n", " ")
    for m in _META.finditer(top):
        if re.search(r"""\bname\s{0,8}=\s{0,8}["']?description\b""", m.group(1), re.I):
            c = _SAID.search(m.group(1))
            said = _squash(unescape((c.group(1) or c.group(2) or "") if c else ""), 400)
            break
    m = _OPEN_BODY.search(text)
    a = text.find(">", m.end()) if m else -1
    whole = _squash(_words(text[a + 1:] if a >= 0 else text, INDEX * 2), INDEX)
    body = whole[:900].rstrip()
    if title and body.lower().startswith(title.lower()):
        body = body[len(title):].lstrip(" \n.:·-")
    return {"title": title, "peek": said or body, "cover": body, "text": whole}


def _text_facts(raw, suffix):
    text = raw.decode("utf-8", "replace")
    title, whole = "", _squash(text, INDEX)
    cover = whole[:900].rstrip()
    start = text[:20000]
    if suffix == ".md":
        lines = start.split("\n")
        for i, line in enumerate(lines[:200]):
            s = line.strip()
            marks = len(s) - len(s.lstrip("#"))
            if 1 <= marks <= 2 and s[marks:marks + 1] in (" ", "\t"):
                title = re.sub(r"[*_`]", "", s[marks:].strip().rstrip("#").strip())[:200]
                del lines[i]
                break
        start = "\n".join(lines)
        start = re.sub(r"^[ \t]{0,3}(?:#{1,6}|>|[-*+]|\d{1,9}[.)])[ \t]+", "", start, flags=re.M)
        start = re.sub(r"\[([^\]\n]{0,300})\]\([^)\n]{0,2000}\)", r"\1", start)
        start = re.sub(r"[*_`]{1,3}", "", start)
        start = "\n".join(line for line in start.split("\n") if not (line.strip() and (set(line.strip()) <= set("-=_ ") or line.strip().startswith("|"))))
    return {"title": title, "peek": _squash(start, 900), "cover": cover, "text": whole}


def _pdf_facts(raw):
    pages = len(re.findall(rb"/Type\s{0,8}/Page\b(?!s)", raw))
    if not pages:
        counts = [int(n) for n in re.findall(rb"/Type\s{0,8}/Pages\b[^>]{0,200}?/Count\s{1,8}(\d{1,6})(?!\d)", raw)]
        counts += [int(n) for n in re.findall(rb"/Count\s{1,8}(\d{1,6})(?!\d)[^>]{0,200}?/Type\s{0,8}/Pages\b", raw)]
        pages = max(counts or [0])
    title = ""
    m = re.search(rb"/Title\s{0,8}\(((?:[^()\\]|\\.){3,200})\)", raw)
    if m and all(31 < b < 127 for b in m.group(1)):
        title = re.sub(r"\\(.)", r"\1", m.group(1).decode("ascii")).strip()
        # A title a print dialog made up says nothing the file's name does not.
        if re.search(r"\.(?:html?|pdf|docx?|md|txt)$|^(?:untitled|about:blank|microsoft word)", title, re.I):
            title = ""
    return {"title": title, "peek": "", "cover": "", "pages": pages}


_FACTS = {}


def _facts(path, st):
    """What one file says of itself: a title, its first words, a PDF's page count. Read once per
    version of the file."""
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key in _FACTS:
        return _FACTS[key]
    suffix = path.suffix.lower()
    kind = KIND.get(suffix, "other")
    out = {"title": "", "peek": "", "cover": ""}
    try:
        if kind == "page":
            with open(path, "rb") as f:
                out = _page_facts(f.read(READ))
        elif kind == "text":
            with open(path, "rb") as f:
                out = _text_facts(f.read(READ), suffix)
        elif kind == "pdf" and st.st_size <= 40 * 1024 * 1024:
            out = _pdf_facts(path.read_bytes())
    except Exception:  # noqa: BLE001  (a file that cannot be read for its title is still a file on the list)
        log.exception("files: could not read %s for what it says", path.name)
        out = {"title": "", "peek": "", "cover": ""}
    if len(_FACTS) > 2000:
        _FACTS.clear()
    _FACTS[key] = out
    return out


def _noted(folder, name):
    """What was written down beside a file when it was left (`outbox` on the box does it): the chat
    that made it, and a title and a line about it where the file cannot say so itself."""
    try:
        d = json.loads((folder / (name + ".json")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    chat = str(d.get("chat") or "")
    return {"chat": chat if CHAT.match(chat) else "", "title": _squash(str(d.get("title") or ""), 200).replace("\n", " "),
            "note": _squash(str(d.get("note") or ""), 400),
            "opens": str(d.get("opens") or "") if re.match(r"^https://[^\s\"<>\\]+$", str(d.get("opens") or "")) else ""}


def _when(at, now):
    """A time as the operator would say it: the clock for today, the day for this week, else the date."""
    day = (now.date() - at.date()).days
    clock = at.strftime("%-I:%M %p").lower()
    if day == 0:
        return "Today", clock
    if day == 1:
        return "Yesterday", clock
    if 1 < day < 7:
        return at.strftime("%A"), clock
    return at.strftime("%-d %B") + ("" if at.year == now.year else at.strftime(" %Y")), clock


def _href(name):
    return "/studio/console/files/" + quote(name)


def things():
    """The outbox as the things that were made, newest first. Files that share a name and differ in
    their ending are one thing in several forms (a page and its PDF, a packet and its text)."""
    base = outbox_dir()
    if not base.is_dir():
        return []
    stems = {}
    for p in base.iterdir():
        if not _listed(p.name):
            continue
        try:
            if p.is_symlink() or not p.is_file():
                continue
            st = p.stat()
        except OSError:
            continue
        stems.setdefault(p.stem if p.suffix else p.name, []).append((p, st))
    now = timezone.localtime()
    out = []
    for stem, files in stems.items():
        forms = []
        for p, st in files:
            suffix = p.suffix.lower()
            kind = KIND.get(suffix, "other")
            facts, noted = _facts(p, st), _noted(base / ".meta", p.name)
            forms.append({
                "name": p.name, "kind": kind, "word": KIND_WORD.get(kind) or (suffix[1:].upper() or "File"), "size": st.st_size,
                "size_words": _size(st.st_size), "at": st.st_mtime, "facts": facts, "noted": noted, "suffix": suffix,
                "opens": suffix in OPENS_AS, "href": _href(p.name), "share_as": SHARE_AS.get(suffix, "application/octet-stream"),
                "mono": suffix in (".csv", ".json", ".log"), "markdown": suffix == ".md", "pages": facts.get("pages") or 0,
            })
        forms.sort(key=lambda f: (KIND_ORDER.index(f["kind"]), f["name"]))
        # Two forms of one kind (notes.md, notes.txt) are told apart by their endings.
        for f in forms:
            if sum(1 for g in forms if g["word"] == f["word"]) > 1 and f["suffix"]:
                f["said"] = f["suffix"][1:].upper()
        for f in forms:
            f["word"] = f.pop("said", f["word"])
        lead = forms[0]

        def first(key, where="facts"):
            return next((f[where][key] for f in forms if f[where].get(key)), "")
        at = timezone.localtime(datetime.fromtimestamp(max(f["at"] for f in forms), tz=timezone.get_current_timezone()))
        day, clock = _when(at, now)
        peek = first("note", "noted") or first("peek")
        out.append({
            "key": stem, "title": first("title", "noted") or first("title") or _humane(stem), "peek": peek.replace("\n", " ")[:320],
            "cover": first("cover")[:700], "chat": first("chat", "noted"), "kind": lead["kind"], "forms": forms, "lead": lead,
            "at": int(max(f["at"] for f in forms)), "day": day, "clock": clock, "date": at.strftime("%-d %B %Y"),
            "size": sum(f["size"] for f in forms), "size_words": _size(sum(f["size"] for f in forms)),
            "words": " + ".join(dict.fromkeys(f["word"] for f in forms)), "pages": next((f["pages"] for f in forms if f["pages"]), 0),
            "names": [f["name"] for f in forms], "text": " ".join(f["facts"].get("text", "") for f in forms).lower(),
            "search": " ".join([first("title", "noted"), first("title"), stem] + [f["name"] for f in forms] + [peek]).lower(),
        })
    out.sort(key=lambda t: (-t["at"], t["key"]))
    return out


def _held(folder):
    """The files one removal holds."""
    try:
        return sorted(p for p in folder.iterdir() if _listed(p.name) and not p.is_symlink() and p.is_file())
    except OSError:
        return []


def removed():
    """What was taken away and can still be put back, newest first. Each removal is a folder of its
    own in `.trash`, named for when it was made; one older than the keep is deleted here."""
    trash = outbox_dir() / ".trash"
    if not trash.is_dir():
        return []
    now, out = time.time(), []
    for d in trash.iterdir():
        if not (TOKEN.match(d.name) and d.is_dir() and not d.is_symlink()):
            continue
        at = int(d.name.split("-")[0])
        if now - at > KEEP_REMOVED:
            shutil.rmtree(d, ignore_errors=True)
            continue
        names = [p.name for p in _held(d)]
        if names:
            out.append({"token": d.name, "at": at, "names": names})
    out.sort(key=lambda s: -s["at"])
    for s in out:
        s["names"].sort(key=lambda n: (KIND_ORDER.index(KIND.get(Path(n).suffix.lower(), "other")), n))
        s["title"] = _humane(Path(s["names"][0]).stem)
        s["until"] = timezone.localtime(datetime.fromtimestamp(s["at"] + KEEP_REMOVED, tz=timezone.get_current_timezone())).strftime("%-d %B")
    return out


def _newest(t):
    if t["day"] in ("Today", "Yesterday"):
        return "%s at %s" % (t["day"].lower(), t["clock"])
    return "%s at %s" % (t["day"], t["clock"]) if " " not in t["day"] else t["day"]


def _page(request, open_name=""):
    all_things = things()
    days = []
    for i, t in enumerate(all_things):
        t["later"] = i >= FIRST
        if not days or days[-1]["day"] != t["day"]:
            days.append({"day": t["day"], "date": t["date"], "things": [], "later": t["later"]})
        days[-1]["things"].append(t)
    kinds = []
    for k, word in (("page", "Pages"), ("pdf", "PDFs"), ("text", "Text"), ("picture", "Pictures"), ("other", "Other")):
        n = sum(1 for t in all_things if any(f["kind"] == k for f in t["forms"]))
        if n:
            kinds.append({"kind": k, "word": word, "n": n})
    biggest = max([t["size"] for t in all_things] + [1])
    for t in all_things:
        # The strip under the count: one stroke for each thing, taller the larger it is.
        t["stroke"] = 22 + round(78 * (t["size"] / biggest) ** 0.33)
        t["json"] = json.dumps({
            "key": t["key"], "title": t["title"], "peek": t["peek"], "words": t["words"], "day": t["day"], "clock": t["clock"],
            "at": t["at"], "chat": t["chat"], "pages": t["pages"], "size": t["size_words"],
            "forms": [{"name": f["name"], "kind": f["kind"], "word": f["word"], "size": f["size_words"], "bytes": f["size"], "href": f["href"],
                       "opens": f["opens"], "mono": f["mono"], "md": f["markdown"], "share": f["share_as"], "pages": f["pages"]} for f in t["forms"]],
        })
    nonce = secrets.token_urlsafe(16)
    files = sum(len(t["forms"]) for t in all_things)
    return nonce, {
        "days": days, "things": all_things, "count": len(all_things), "files": files, "more": max(0, len(all_things) - FIRST),
        "size_words": _size(sum(t["size"] for t in all_things)), "kinds": kinds if len(kinds) > 1 else [],
        "newest": _newest(all_things[0]) if all_things else "", "removed": removed(), "csp_nonce": nonce, "csrf": get_token(request), "open_name": open_name,
        "console_name": "Operator", "keep_days": KEEP_REMOVED // 86400,
    }


def _policy(resp, nonce):
    resp["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self' 'nonce-" + nonce + "'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; frame-src 'self'; manifest-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
    return _secure(resp)


@require_GET
def console_files(request):
    """The Files page. `?as=json` is the same list for a script (the console's menu counts what is
    new from it); `?part=list` is only the list, for the page to redraw itself after a change."""
    denied = _admin_only(request)
    if denied:
        return denied
    if request.GET.get("as") == "json":
        # `&text=1` adds each thing's own words, which the page finds by; it asks once it is drawn.
        full = request.GET.get("text") == "1"
        return _secure(JsonResponse({"things": [dict({"key": t["key"], "title": t["title"], "at": t["at"], "kind": t["kind"]},
                                                     **({"text": t["text"]} if full else {})) for t in things()]}))
    nonce, ctx = _page(request)
    if request.GET.get("part") == "list":
        return _policy(HttpResponse(render_to_string("studio/files_list.html", ctx)), nonce)
    return _policy(HttpResponse(render_to_string("studio/files.html", ctx)), nonce)


@require_GET
def console_file(request, name):
    """One file, operator only. Plain, it is a download. `?view=1` is the Files page with it open to
    read. `?open=1` shows it in the browser (ADR 0019): reached as a link, a page, text or picture
    opens in the reader, which has the way back; `&bare=1` is the file alone, which is what the
    reader itself puts in its frame.

    A page shown is paper, not a program: the policy gives it no scripts, no forms, no requests of
    its own and an origin that is not this site's, so nothing in a file the agent wrote can act
    with the operator's session.

    A note left for someone else (`outbox --opens <address>`, ADR 0107) sends anyone who is not signed
    in here on to that address: the operator texts them this file's own link, and it works for them."""
    if not request.user.is_authenticated and request.method == "GET" and _one(name) is not None:
        opens = _noted(outbox_dir() / ".meta", name).get("opens")
        if opens:
            return _secure(redirect(opens))
    denied = _admin_only(request)
    if denied:
        return denied
    path = _one(name)
    if path is None:
        raise Http404("No such file")
    suffix = path.suffix.lower()
    if request.GET.get("view") == "1":
        nonce, ctx = _page(request, open_name=path.name)
        return _policy(HttpResponse(render_to_string("studio/files.html", ctx)), nonce)
    shown = OPENS_AS.get(suffix) if request.GET.get("open") == "1" else None
    if (shown and suffix != ".pdf" and request.GET.get("bare") != "1" and request.headers.get("Sec-Fetch-Dest") == "document"):
        return _secure(redirect(_href(path.name) + "?view=1"))
    st = path.stat()
    etag = '"%x-%x"' % (st.st_mtime_ns, st.st_size)
    # The web server in front compresses pages and text and marks the tag weak (W/"…") when it does.
    have = [t.strip()[2:] if t.strip().startswith("W/") else t.strip() for t in request.headers.get("If-None-Match", "").split(",")]
    if shown and etag in have:
        resp = HttpResponseNotModified()
    else:
        # A download is bytes, whatever it is called: never a script or a page this site's own pages could load.
        resp = FileResponse(open(path, "rb"), as_attachment=not shown, filename=path.name, content_type=shown or "application/octet-stream")
    resp["X-Content-Type-Options"] = "nosniff"
    if not shown:
        resp["Content-Security-Policy"] = "sandbox; default-src 'none'"
    elif shown.startswith("text/html"):
        resp["Content-Security-Policy"] = PAGE_AS_PAPER
    elif suffix != ".pdf":
        # (A PDF carries no policy: the browser's own reader does not run under one.)
        resp["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'self'"
    if shown:
        resp["X-Frame-Options"] = "SAMEORIGIN"
    _secure(resp)
    if shown:
        # The operator's own browser may keep what it was shown, and asks each time whether it is
        # still the file: a list of covers does not fetch every page whole on every visit. A
        # download is kept nowhere, as before.
        resp["ETag"] = etag
        resp["Cache-Control"] = "private, no-cache"
        del resp["Pragma"]
    return resp


def _move(pairs):
    """Move each (from, to), or none of them: what was moved is moved back when one cannot be."""
    done = []
    try:
        for a, b in pairs:
            os.replace(a, b)
            done.append((a, b))
    except OSError:
        for a, b in reversed(done):
            try:
                os.replace(b, a)
            except OSError:
                log.exception("files: %s could not be moved back to %s", b, a)
        raise


@require_POST
def console_files_act(request):
    """Take things away, or put back what one such act took. Nothing is deleted here: what is
    removed waits KEEP_REMOVED in a folder of its own (`.trash/<when>-<mark>/`, its notes in
    `.meta` inside it) and is deleted when the list is next read after that."""
    denied = _admin_only(request)
    if denied:
        return denied
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    base = outbox_dir()
    trash = base / ".trash"
    action = data.get("action")
    busy = _secure(JsonResponse({"ok": False, "error": "This box could not move it just now."}, status=500))
    if action == "remove":
        names = data.get("names")
        names = list(dict.fromkeys(names)) if isinstance(names, list) and all(isinstance(n, str) for n in names) else []
        paths = [_one(n) for n in names] if 0 < len(names) <= 20 else []
        if not paths or None in paths:
            return _secure(JsonResponse({"ok": False, "error": "That file is not here any more."}, status=404))
        token = "%d-%s" % (time.time(), secrets.token_hex(3))
        there = trash / token
        try:
            (there / ".meta").mkdir(parents=True)
            pairs = [(p, there / p.name) for p in paths]
            pairs += [(base / ".meta" / (p.name + ".json"), there / ".meta" / (p.name + ".json")) for p in paths
                      if (base / ".meta" / (p.name + ".json")).is_file()]
            _move(pairs)
        except OSError:
            shutil.rmtree(there, ignore_errors=True) if not _held(there) else None
            return busy
        return _secure(JsonResponse({"ok": True, "token": token, "removed": len(paths)}))
    if action == "restore":
        token = data.get("token")
        there = trash / token if isinstance(token, str) and TOKEN.match(token) else None
        held = _held(there) if there is not None and there.is_dir() and not there.is_symlink() else []
        if not held:
            return _secure(JsonResponse({"ok": False, "error": "That is no longer kept."}, status=404))
        # Forms of one thing share a name, so they come back under one name: the old one, or the
        # old one with a number where something new has taken it since.
        try:
            taken = {(q.stem if q.suffix else q.name) for q in base.iterdir() if not q.name.startswith(".")}
        except OSError:
            return busy
        rename = {}
        for stem in sorted({(p.stem if p.suffix else p.name) for p in held}):
            new, n = stem, 2
            ends = [p.suffix for p in held if (p.stem if p.suffix else p.name) == stem]
            while new in taken or not all(_listed(new + e) for e in ends):
                new, n = "%s-%d" % (stem[:200], n), n + 1
            rename[stem] = new
            taken.add(new)
        pairs, back = [], []
        for p in held:
            dest = base / (rename[p.stem if p.suffix else p.name] + p.suffix)
            pairs.append((p, dest))
            back.append(dest.name)
            note = there / ".meta" / (p.name + ".json")
            if note.is_file():
                pairs.append((note, base / ".meta" / (dest.name + ".json")))
        try:
            (base / ".meta").mkdir(exist_ok=True)
            _move(pairs)
        except OSError:
            return busy
        shutil.rmtree(there, ignore_errors=True)
        return _secure(JsonResponse({"ok": True, "names": back}))
    return _secure(JsonResponse({"ok": False, "error": "That is not something this page does."}, status=400))
