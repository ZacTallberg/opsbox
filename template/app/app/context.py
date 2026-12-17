"""The build this process was made from. `ship` writes app/build_sha.txt into the image, the base
template serves it as <meta name="build" content="build-<sha>">, and a ship passes only when the live
page serves the build that was just made: a stale or half-started deploy can never look finished."""
import os


def _sha():
    try:
        with open(os.path.join(os.path.dirname(__file__), "build_sha.txt"), encoding="utf-8") as f:
            return f.read().strip() or "dev"
    except OSError:
        return "dev"


def build_sha(request):
    return {"build_sha": _sha()}
