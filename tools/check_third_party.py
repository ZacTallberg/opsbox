#!/usr/bin/env python3
"""Hold the kit to THIRD-PARTY.md (docs/ADR/K011). Everything the kit carries that is someone else's
is listed there with its licence and its checksum; every version its installers and images pin is
named there, and every version named there is one the kit pins; every licence text in licenses/ is
named, and every one named is there. A release fails when any of these differ: upstream's
tools/release-opsbox.sh runs this before it signs.
What counts as a pin: a line of install/pins.lock, named as `<name> <version>`; a Python package in a
requirements file or its .lock, compared by its normalized name (`Django==6.0.3` is `django==6.0.3`,
`uvicorn[standard]` is `uvicorn`); an image a Dockerfile or a build starts FROM, by name and tag (its
digest is install/pins.lock's to hold, K010); and a package an apt line installs (a word ending in -
is apt's way of leaving a package out, not an install).
  python3 -I tools/check_third_party.py <kit dir>          check, and say what differs
  python3 -I tools/check_third_party.py --list <kit dir>   what it finds, the way THIRD-PARTY.md names it
"""
import hashlib
import os
import re
import sys

SKIP_DIRS = {".git", "licenses", "__pycache__"}
SELF = {"tools/check_third_party.py", "tools/test_third_party.sh"}
FONT = re.compile(r"\.(woff2?|ttf|otf|eot)$", re.I)
VENDOR_DIRS = {"vendor", "vendored", "third_party", "third-party", "node_modules"}
WEB = re.compile(r"\.(m?js|cjs|css)$", re.I)
MARK = re.compile(r"copyright|@license|spdx-license-identifier|\(c\) \d{4}", re.I)
LONG_LINE = 1000

PIN = re.compile(r"(?<![\w.-])([A-Za-z0-9_.\-]+(?:\[[A-Za-z0-9_,.\-]+\])?==[0-9][^\s'\"\\;,)]*)")
FROM = re.compile(r"\bFROM\s+([a-z0-9][\w.\-/:@]*\w)")
VAR = re.compile(r"\b([A-Z][A-Z0-9_]*_(?:VERSION|TAG))(?:=|:-)\"?(v?[0-9][^\s\"'}]*)")
NODESOURCE = re.compile(r"\bsetup_[0-9]+\.x\b")
NPM = re.compile(r"\bnpm (?:i|install)\b.*?\s(@?[\w.\-]+(?:/[\w.\-]+)?@[0-9][^\s\"']*)")
APT = re.compile(r"\bapt(?:-get)?\s+(?:-\S+\s+)*install\s+(.*)")
APT_END = re.compile(r"\s(?:>|&&|\|\||;|\||2>|\))")
DPKG_LIST = re.compile(r"\bfor \w+ in ([^;]+); do dpkg -s")
REQUIREMENTS = re.compile(r"(?:[\w.-]*-)?requirements[\w.-]*\.(?:txt|lock)")
# What, named in THIRD-PARTY.md, is a version the kit would install: a Python pin, a FOO_VERSION= or
# FOO_TAG=, NodeSource's setup_N.x, an npm name@version, an image name:tag (and install/pins.lock's
# `<name> <version>`, which main() knows by the lock's names).
NAMED_PIN = re.compile(r"[A-Za-z0-9_.\-]+(?:\[[A-Za-z0-9_,.\-]+\])?==[0-9]\S*"
                       r"|[A-Z][A-Z0-9_]*_(?:VERSION|TAG)=v?[0-9]\S*"
                       r"|setup_[0-9]+\.x"
                       r"|@?[\w.\-]+(?:/[\w.\-]+)?@[0-9]\S*"
                       r"|[a-z0-9][\w.\-]*(?:/[\w.\-]+)*:\w[\w.\-]*")


def kit_files(root):
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        for f in sorted(files):
            p = os.path.join(d, f)
            if os.path.isfile(p) and not os.path.islink(p):
                yield os.path.relpath(p, root).replace(os.sep, "/")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (UnicodeDecodeError, OSError):
        return None


def carried(root, rel):
    """Whether a file looks like someone else's: a font, anything in a vendor folder, or a script or
    stylesheet that is minified, built (one very long line) or carries a licence header."""
    if FONT.search(rel) or VENDOR_DIRS & set(rel.split("/")[:-1]):
        return True
    if not WEB.search(rel):
        return False
    if ".min." in rel.rsplit("/", 1)[-1]:
        return True
    body = text(os.path.join(root, rel)) or ""
    return bool(MARK.search(body)) or any(len(line) > LONG_LINE for line in body.splitlines())


def image(ref):
    """An image by name and tag, the way THIRD-PARTY.md names it: without its digest (install/pins.lock
    holds that, and tools/test_pins.sh holds the Dockerfiles to it) or Docker Hub's default prefix."""
    ref = ref.split("@", 1)[0]
    for prefix in ("docker.io/library/", "docker.io/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def norm(token):
    """A name as it is compared: case aside, and a Python pin by its normalized package name without
    extras (`Django==6.0.3` in requirements.txt is `django==6.0.3` in requirements.lock)."""
    token = token.lower()
    if "==" not in token:
        return token
    name, version = token.split("==", 1)
    return re.sub(r"[-_.]+", "-", name.split("[", 1)[0]) + "==" + version


def pins(root, rel):
    """What a file has the box or an image install, as (token, line number): exact pins where there
    are pins, and the names of system packages."""
    name = rel.rsplit("/", 1)[-1]
    if name.endswith(".md") or rel in SELF:
        return
    body = text(os.path.join(root, rel))
    if body is None:
        return
    if name == "pins.lock":
        for n, line in enumerate(body.splitlines(), 1):
            w = line.split("#", 1)[0].split()
            if len(w) >= 2:
                yield "%s %s" % (w[0], w[1]), n
        return
    requirements = REQUIREMENTS.fullmatch(name) is not None
    dockerfile = name.startswith("Dockerfile") or name.endswith(".Dockerfile")
    for n, line in enumerate(body.splitlines(), 1):
        code = line.split("#", 1)[0] if (requirements or dockerfile) else line
        if requirements:
            for t in PIN.findall(code.split(";", 1)[0]):
                yield t, n
            continue
        if re.search(r"\bpip3? install\b", code):
            for t in PIN.findall(code):
                yield t, n
        if (dockerfile and code.lstrip().upper().startswith("FROM")) or (not dockerfile and "FROM " in code and " build" in code):
            for t in FROM.findall(code):
                yield image(t), n
        for var, value in VAR.findall(code):
            yield "%s=%s" % (var, value), n
        for t in NODESOURCE.findall(code):
            yield t, n
        for t in NPM.findall(code):
            yield t, n
        m = APT.search(code)
        if m:
            words = APT_END.split(" " + m.group(1), 1)[0].split()
            for w in words:
                # A word ending in - is apt's "leave this package out" (herokuish- in install/10-base.sh).
                if not w.startswith("-") and not w.endswith("-") and not re.search(r"[$\"'<>`{}()]", w):
                    yield w, n
        m = DPKG_LIST.search(code)
        if m:
            for w in m.group(1).split():
                if not re.search(r"[$\"'<>`{}()]", w):
                    yield w, n


def notices(root):
    """What THIRD-PARTY.md says: the carried files' checksums, everything it names in backticks, and
    the paths it names in backticks outside the checksum list."""
    path = os.path.join(root, "THIRD-PARTY.md")
    body = text(path)
    if body is None:
        return None, set(), []
    sums, named, outside = {}, set(), []
    for line in body.splitlines():
        m = re.fullmatch(r" {4}([0-9a-f]{64})  (\S.*)", line)
        if m:
            sums[m.group(2)] = m.group(1)
            continue
        found = re.findall(r"`([^`\n]+)`", line)
        named.update(found)
        outside.extend(found)
    return sums, named, outside


def main(argv):
    listing = "--list" in argv
    args = [a for a in argv if a != "--list"]
    if len(args) != 1 or not os.path.isdir(args[0]):
        sys.exit(__doc__)
    root = os.path.abspath(args[0])
    files = list(kit_files(root))
    found = [f for f in files if carried(root, f)]
    installs = {}
    for f in files:
        for t, n in pins(root, f):
            installs.setdefault(norm(t), (t, "%s:%d" % (f, n)))
    if listing:
        print("Carried (checksums for THIRD-PARTY.md):")
        for f in found:
            print("    %s  %s" % (sha256(os.path.join(root, f)), f))
        print("Installed (each to be named in backticks):")
        for key in sorted(installs):
            print("  `%s`  %s" % installs[key])
        return 0
    sums, named, outside = notices(root)
    wrong = []
    if sums is None:
        sys.exit("FAIL: the kit has no THIRD-PARTY.md")
    for f in found:
        if f not in sums:
            wrong.append("%s is someone else's work by the look of it, and THIRD-PARTY.md does not list it: name it there "
                         "with what it is, its licence and its checksum (tools/check_third_party.py --list prints it), "
                         "and put the licence's full text in licenses/" % f)
    for f, want in sorted(sums.items()):
        p = os.path.join(root, f)
        if not os.path.isfile(p):
            wrong.append("THIRD-PARTY.md lists %s and the kit does not carry it" % f)
        elif sha256(p) != want:
            wrong.append("%s is not the file THIRD-PARTY.md describes (its checksum changed): say what it is now, "
                         "its version and licence, and write its new checksum" % f)
        elif f not in outside:
            wrong.append("THIRD-PARTY.md has a checksum for %s but does not say what it is or its licence" % f)
    said = {norm(t) for t in named}
    for key, (t, where) in sorted(installs.items()):
        if key not in said:
            wrong.append("%s installs `%s` and THIRD-PARTY.md does not name it: say what it is and its licence, "
                         "with the full text in licenses/" % (where, t))
    locked = {key.split()[0] for key in installs if " " in key}  # pins.lock's are the only tokens with a space
    for t in sorted(named):
        w = t.split()
        if (NAMED_PIN.fullmatch(t) or (len(w) == 2 and w[0].lower() in locked)) and norm(t) not in installs:
            wrong.append("THIRD-PARTY.md names `%s` and the kit installs no such version: name what it installs now" % t)
    texts = set(os.listdir(os.path.join(root, "licenses"))) if os.path.isdir(os.path.join(root, "licenses")) else set()
    for t in sorted(n for n in named if n.startswith("licenses/") and not n.endswith("/")):
        if t[len("licenses/"):] not in texts:
            wrong.append("THIRD-PARTY.md names %s and the kit has no such file" % t)
    for t in sorted(texts):
        if "licenses/" + t not in named:
            wrong.append("licenses/%s is not named in THIRD-PARTY.md" % t)
    if not texts:
        wrong.append("the kit has no licenses/ folder of full licence texts")
    for w in wrong:
        print("FAIL:", w)
    if wrong:
        return 1
    print("   THIRD-PARTY.md names the %d files the kit carries from others (unchanged), the %d things it installs, "
          "and the %d licence texts in licenses/" % (len(sums), len(installs), len(texts)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
