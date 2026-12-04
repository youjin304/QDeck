"""Version comparison and public release links."""

import json
import re


GITHUB_REPOSITORY = "youjin304/QDeck"
RELEASES_URL = f"https://github.com/{GITHUB_REPOSITORY}/releases"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases/latest"


def version_parts(tag):
    match = re.fullmatch(r"v?(\d{1,4})\.(\d{1,4})(?:\.(\d{1,4}))?", tag)
    if not match:
        raise ValueError("Unsupported release version")
    return tuple(int(part or 0) for part in match.groups())


def newer_release(body, current):
    release = json.loads(body)
    if not isinstance(release, dict):
        raise ValueError("Invalid release data")
    if release.get("draft") or release.get("prerelease"):
        return None
    tag = release.get("tag_name")
    if not isinstance(tag, str):
        raise ValueError("Missing release tag")
    return tag if version_parts(tag) > version_parts(current) else None
