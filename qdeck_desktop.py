"""Read-only view metadata. No Qt imports, firmware operations or command execution."""
import json
from pathlib import Path


DESKTOP = json.loads((Path(__file__).parent / "data" / "desktop.json").read_text(encoding="utf-8"))
if DESKTOP["schema"] != 1:
    raise ValueError("Unsupported desktop schema")


def destinations(query):
    terms = query.casefold().split()
    for section in ("pages", "settings", "dialogs"):
        for entry in DESKTOP[section]:
            haystack = " ".join(entry.get(k, "") for k in ("label", "aliases", "group", "id")).casefold()
            if all(term in haystack for term in terms):
                yield section, entry
