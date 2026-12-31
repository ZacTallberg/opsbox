"""Where files people upload are kept: under names that are only names. A file named like a program's
own instructions or settings (CLAUDE.md, .claude/settings.json, a Makefile, a script) is kept under
another name, the way the box's site capture keeps a site's files, so an agent that opens the folder
never takes an upload for one of its own. settings.STORAGES makes this the default storage."""
import re

from django.core.files.storage import FileSystemStorage

NOT_A_NAME = re.compile(r"^(claude.*\.md|agents.*\.md|gemini\.md|copilot-instructions\.md|\.?mcp\.json|"
                        r"settings(\.local)?\.json|makefile|dockerfile|.*\.(sh|py|service))$", re.I)


def plain(part):
    """One folder or file name: no leading dots, and never a name a program treats as its own."""
    part = part.lstrip(".") or "_"
    return "_" + part if NOT_A_NAME.match(part) else part


class PlainNames(FileSystemStorage):
    def get_available_name(self, name, max_length=None):
        name = "/".join(plain(p) for p in str(name).replace("\\", "/").split("/") if p)
        return super().get_available_name(name, max_length=max_length)
