"""Version comparison and metadata for public GitHub releases."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sys


GITHUB_REPOSITORY = "youjin304/QDeck"
RELEASES_URL = f"https://github.com/{GITHUB_REPOSITORY}/releases"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases/latest"
SETUP_NAME = "QDeckSetup.exe"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\QDeck520Preview"


@dataclass(frozen=True)
class SetupAsset:
    url: str
    sha256: str
    size: int


def version_parts(tag):
    match = re.fullmatch(r"v?(\d{1,4})\.(\d{1,4})(?:\.(\d{1,4}))?", tag)
    if not match:
        raise ValueError("Unsupported release version")
    return tuple(int(part or 0) for part in match.groups())


def available_update(body, current) -> tuple[str | None, SetupAsset | None]:
    release = json.loads(body)
    if not isinstance(release, dict):
        raise ValueError("Invalid release data")
    if release.get("draft") or release.get("prerelease"):
        return None, None
    tag = release.get("tag_name")
    if not isinstance(tag, str):
        raise ValueError("Missing release tag")
    if version_parts(tag) <= version_parts(current):
        return None, None
    return tag, release_setup(release.get("assets"), tag)


def release_setup(assets, tag) -> SetupAsset | None:
    if not isinstance(assets, list):
        return None
    expected_url = f"{RELEASES_URL}/download/{tag}/{SETUP_NAME}"
    for asset in assets:
        if not isinstance(asset, dict) or asset.get("name") != SETUP_NAME:
            continue
        url = asset.get("browser_download_url")
        digest = asset.get("digest")
        size = asset.get("size")
        if (asset.get("state") == "uploaded" and isinstance(url, str) and url.casefold() == expected_url.casefold()
                and isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                and type(size) is int and 0 < size <= 500_000_000):
            return SetupAsset(url, digest.removeprefix("sha256:"), size)
    return None


def installed_build() -> bool:
    if not getattr(sys, "frozen", False):
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            directory, _ = winreg.QueryValueEx(key, "InstallLocation")
        return os.path.samefile(sys.executable, Path(directory) / "QDeck.exe")
    except (ImportError, OSError, TypeError, ValueError):
        return False
