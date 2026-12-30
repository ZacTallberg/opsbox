"""The kit's third-party notices, for anyone who uses the console (docs/ADR/K011): THIRD-PARTY.md, and
the full licence texts it names. tools/check-console.sh puts both into the image, in notices/."""
import os
from pathlib import Path
from string import Template

from django.contrib.staticfiles.storage import staticfiles_storage
from django.http import Http404, HttpResponse
from django.utils.html import escape

HERE = Path(__file__).resolve().parent.parent
FOLDER = next((p for p in (HERE / "notices", HERE.parent) if (p / "THIRD-PARTY.md").is_file()), HERE / "notices")

PAGE = Template("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Notices and licences</title><link rel="stylesheet" href="$fonts">
<style>
:root { --bg:#faf4ee; --ink:#2a1d20; --muted:#7d6a70; --line:#ead9d2; --accent:#b05656; color-scheme:light dark; }
@media (prefers-color-scheme: dark) { :root { --bg:#141013; --ink:#f6eef0; --muted:#a3929a; --line:#3a2e34; --accent:#f0a9a9; } }
body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.55 Inter, system-ui, sans-serif; }
main { max-width:900px; margin:0 auto; padding:28px 18px 64px; }
h1, h2 { font-family:playfair, Georgia, serif; line-height:1.15; }
h1 { font-style:italic; font-size:2.3rem; margin:.2em 0 .5em; }
h2 { font-size:1.5rem; margin:1.6em 0 .5em; }
a { color:var(--accent); }
code { font:12.5px/1.4 ui-monospace, Menlo, Consolas, monospace; overflow-wrap:anywhere; }
table { border-collapse:collapse; display:block; overflow-x:auto; font-size:14px; }
th, td { text-align:left; vertical-align:top; padding:9px 10px; border-top:1px solid var(--line); min-width:9em; }
th { color:var(--muted); font-weight:600; }
pre { white-space:pre-wrap; overflow-wrap:anywhere; }
@media (max-width: 640px) {
  table, tbody, tr, td { display:block; } thead { display:none; }
  tr { border-top:1px solid var(--line); padding:12px 0; } td { border:0; padding:2px 0; min-width:0; }
}
</style></head><body><main>
<pre id="notices">$text</pre>
</main>
<script src="$marked"></script><script src="$purify"></script>
<script>(function () { var s = document.getElementById('notices'); if (!window.marked || !window.DOMPurify) return;
  var d = document.createElement('div'); d.innerHTML = DOMPurify.sanitize(marked.parse(s.textContent)); s.replaceWith(d); })();</script>
</body></html>""")


def _static(name):
    try:
        return staticfiles_storage.url(name)
    except ValueError:
        return "/static/" + name


def index(request):
    """THIRD-PARTY.md, read as a page; its links open the licence texts below it."""
    path = FOLDER / "THIRD-PARTY.md"
    if not path.is_file():
        raise Http404("This console was built without its notices.")
    return HttpResponse(PAGE.substitute(
        text=escape(path.read_text(encoding="utf-8")), fonts=escape(_static("studio/fonts/fonts.css")),
        marked=escape(_static("studio/vendor/marked.min.js")), purify=escape(_static("studio/vendor/purify.min.js"))))


def text(request, name):
    """One licence text, as it is. Only the files in the folder are served, by their exact names."""
    folder = FOLDER / "licenses"
    if not folder.is_dir() or name not in os.listdir(folder):
        raise Http404("No such licence text.")
    return HttpResponse((folder / name).read_bytes(), content_type="text/plain; charset=utf-8")
