"""What the admin attached, kept and handed back (operator console ADR 0036).

Every console shares this file byte for byte (ADR 0016). A console's own `views.py` decides who may
ask and where its uploads are kept, and calls:

    keep_thumb(folder, name, small)   beside a saved upload: keep the small picture the page sent with it
    serve(request, folder, name)      one file of that folder to whoever the view has let through

A file shown in the browser is shown as what it is and nothing more: no kind that is a page, a policy
that fetches and runs nothing, and an SVG (a page, to a browser) shut out of the site's origin.
"""
import re
from pathlib import Path
from urllib.parse import quote

from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse

THUMB_MAX = 400 * 1024
SHOWN_AS = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
            ".avif": "image/avif", ".heic": "image/heic", ".heif": "image/heif", ".svg": "image/svg+xml",
            ".pdf": "application/pdf", ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8",
            ".csv": "text/plain; charset=utf-8", ".json": "text/plain; charset=utf-8", ".log": "text/plain; charset=utf-8",
            ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".ogg": "audio/ogg",
            ".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}
SHOWN_POLICY = "default-src 'none'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'"
SHUT_OUT = "sandbox; default-src 'none'; style-src 'unsafe-inline'"


def thumb_path(folder, name):
    return Path(folder) / ".thumbs" / (name + ".jpg")


def keep_thumb(folder, name, small):
    """A small picture is kept only when it is one: a JPEG, and small."""
    if small is None or small.size > THUMB_MAX:
        return False
    data = small.read()
    if data[:3] != b"\xff\xd8\xff":
        return False
    target = thumb_path(folder, name)
    try:
        target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o644)
    except OSError:
        return False  # the file itself is saved: it is shown from that
    return True


def _span(f, n):
    try:
        while n > 0:
            chunk = f.read(min(n, 65536))
            if not chunk:
                return
            n -= len(chunk)
            yield chunk
    finally:
        f.close()


def _whole_or_part(request, path, content_type):
    """The file, or the part of it the browser asked for: a phone plays a video only from a server
    that can hand it over in parts."""
    size = path.stat().st_size
    m = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", request.headers.get("Range", "").strip())
    if m and (m.group(1) or m.group(2)):
        if m.group(1):
            start, end = int(m.group(1)), min(int(m.group(2)), size - 1) if m.group(2) else size - 1
        else:
            start, end = max(0, size - int(m.group(2))), size - 1
        if start >= size:
            resp = HttpResponse(status=416)
            resp["Content-Range"] = f"bytes */{size}"
            return resp
        if start > end:
            return FileResponse(open(path, "rb"), content_type=content_type)  # not a range: the whole file
        f = open(path, "rb")
        f.seek(start)
        resp = StreamingHttpResponse(_span(f, end - start + 1), status=206, content_type=content_type)
        resp["Content-Range"] = f"bytes {start}-{end}/{size}"
        resp["Content-Length"] = str(end - start + 1)
    else:
        resp = FileResponse(open(path, "rb"), content_type=content_type)
    return resp


def serve(request, folder, name):
    """One file directly in `folder`. `?thumb=1` is the small picture of a photo (the photo itself
    when none was kept), `?download=1` saves it. A kind a browser cannot show is always a download."""
    base = Path(folder).resolve()
    try:
        path = (base / name).resolve()
        found = path.parent == base and path.is_file() and not path.name.startswith(".")
    except (OSError, ValueError):
        found = False
    if not found:
        raise Http404("No such file")
    filename, kind = path.name, SHOWN_AS.get(path.suffix.lower())
    if request.GET.get("thumb") == "1":
        small = thumb_path(base, path.name)
        if small.is_file():
            path, kind = small, "image/jpeg"
        elif not (kind or "").startswith("image/"):
            raise Http404("No picture of that file")
    download = request.GET.get("download") == "1" or not kind
    resp = _whole_or_part(request, path, "application/octet-stream" if download else kind)
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Cross-Origin-Resource-Policy"] = "same-origin"
    resp["Vary"] = "Cookie"
    if resp.status_code == 416:
        resp["Cache-Control"] = "no-store"
        return resp
    resp["Accept-Ranges"] = "bytes"
    resp["Content-Disposition"] = ("attachment" if download else "inline") + "; filename*=UTF-8''" + quote(filename)
    resp["X-Robots-Tag"] = "noindex, nofollow"
    resp["Referrer-Policy"] = "no-referrer"
    # A file keeps its name for good and is never written again, so the browser may keep its copy.
    resp["Cache-Control"] = "private, max-age=604800, immutable"
    if download or kind == "image/svg+xml":
        resp["Content-Security-Policy"] = SHUT_OUT
    elif kind != "application/pdf":
        resp["Content-Security-Policy"] = SHOWN_POLICY
    return resp
