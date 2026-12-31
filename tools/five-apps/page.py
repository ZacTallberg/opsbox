"""One page of what came of the five requests: a row for each, a column for each agent, its phone pictures light and
dark, the desktop, what a stranger sees, and the answer. Everything is inside the file, so it can be sent to anyone.
    python3 -I page.py asks.json out.html <results folder>..."""
import base64, glob, html, io, json, os, sys
try:
    from PIL import Image
except ImportError:
    Image = None
asks, out, runs = json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3:]
NAMES = {"claude": "Claude", "gemini": "Gemini", "chatgpt": "ChatGPT"}
E = html.escape


def pic(path, wide):
    if Image:
        im = Image.open(path).convert("RGB"); w = min(im.width, wide)
        im = im.resize((w, round(im.height * w / im.width))); im = im.crop((0, 0, w, min(im.height, w * 5)))
        b = io.BytesIO(); im.save(b, "WEBP", quality=78); return "data:image/webp;base64," + base64.b64encode(b.getvalue()).decode()
    return "data:image/png;base64," + base64.b64encode(open(path, "rb").read()).decode()


def cell(d, a):
    f = os.path.join(d, a["name"], "result.json")
    if not os.path.exists(f):
        return "<article class=none>Not asked</article>"
    r = json.load(open(f)); m = lambda s: "%d min" % round(s / 60) if s else "never"
    shots = []
    for name, words, wide in (("phone", "On a phone", 560), ("phone-dark", "At night", 560), ("stranger", "A stranger", 560), ("phone-whole", "All of it", 560), ("desktop", "On a computer", 1100)):
        p = next(iter(glob.glob(os.path.join(d, a["name"], "*%s.png" % name))), "")
        p = os.path.join(d, a["name"], name + ".png") if os.path.exists(os.path.join(d, a["name"], name + ".png")) else p
        if p:
            shots.append('<figure class=%s><a><img loading=lazy alt="%s" src="%s"></a><figcaption>%s</figcaption></figure>' % (name, words, pic(p, wide), words))
    facts = [("Live after", m(r["live_after"])), ("Finished after", m(r["seconds"]) if r["finished"] else "it did not"), ("Steps", r["steps"]), ("Asked for a yes", r["cards"])]
    return "<article><h3>%s</h3><dl>%s</dl><div class=shots>%s</div><details><summary>What it said</summary><p>%s</p></details></article>" % (
        E(NAMES.get(r["agent"], r["agent"])), "".join("<div><dt>%s</dt><dd>%s</dd></div>" % (k, v) for k, v in facts),
        "".join(shots) or "<p class=none>It made no app.</p>", E(r["answer"]).replace("\n", "<br>"))


rows = "".join('<section><h2>“%s”</h2><div class=agents>%s</div></section>' % (E(a["ask"]), "".join(cell(d, a) for d in runs)) for a in asks)
open(out, "w").write("""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Five apps</title><style>
:root{color-scheme:light dark;--ink:light-dark(#17201b,#eef3ef);--soft:light-dark(#5b6b62,#9db0a5);--bg:light-dark(#f3f5f1,#101512);--line:light-dark(#d6ddd5,#2a342e);--go:light-dark(#0c6b43,#6fd3a1)}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.5 ui-sans-serif,system-ui,sans-serif}
header,section{padding:28px max(18px,calc(50vw - 720px))}h1{font:700 clamp(40px,11vw,92px)/.95 ui-serif,Georgia,serif;margin:12px 0;letter-spacing:-.03em}header p{color:var(--soft);max-width:40em}
section{border-top:1px solid var(--line)}h2{font:600 clamp(21px,4.4vw,32px)/1.25 ui-serif,Georgia,serif;max-width:26em;margin:0 0 18px}
.agents{display:grid;gap:36px;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr))}h3{margin:0 0 6px;font-size:19px;color:var(--go)}
dl{display:flex;flex-wrap:wrap;gap:6px 26px;margin:0 0 14px}dt{font-size:14px;color:var(--soft)}dd{margin:0;font-weight:650;font-variant-numeric:tabular-nums}
.shots{display:flex;gap:14px;overflow-x:auto;scroll-snap-type:x proximity;padding-bottom:10px}figure{margin:0;flex:0 0 min(64vw,270px);scroll-snap-align:start}figure.desktop{flex-basis:min(88vw,560px)}
.shots img{width:100%;display:block;border-radius:14px;border:1px solid var(--line)}figure.phone-whole a{display:block;max-height:584px;overflow-y:auto;border-radius:14px}figcaption{font-size:14px;color:var(--soft);padding-top:6px}
summary{cursor:pointer;padding:12px 0;font-weight:600}.none{color:var(--soft)}</style>
<header><h1>Five apps</h1><p>The same five sentences, sent once each, word for word. Whatever came back is here untouched.</p></header>""" + rows + "</html>")
print(out, "%.1f MB" % (os.path.getsize(out) / 1e6))
