"""Prepare the official signed EC module and corresponding source for an offline build."""
import hashlib
import io
from pathlib import Path
import sys
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1] / "build_setup" / "pawnio"
COMMIT = "40a95f0c812b09f78e05b2d5aa4614cbcef67b0a"
MODULE_SHA = "c38fd116e7aff4d1fdb0a494e296be0a6708e5a22fc72f14587442fb7f8f7906"
ARCHIVES = {
    "release": ("https://github.com/namazso/PawnIO.Modules/releases/download/0.2.12/release_0_2_12.zip",
                "09698897ce19b92f1043a2e322cfcf0b1fe823e0b576971b178a65244fb0af9d"),
    "source": (f"https://codeload.github.com/namazso/PawnIO.Modules/zip/{COMMIT}",
               "2ab927e3b99291a31bd10705c003b45d27683749a5f843e0f400e01dd581e442"),
}


def verify(path, expected):
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Missing or changed {path.name}. Run tools/prepare_pawnio.py before building.")


def prepare():
    ROOT.mkdir(exist_ok=True, parents=True)
    for name, (url, digest) in ARCHIVES.items():
        with urlopen(url, timeout=30) as response:
            data = response.read(4_000_000)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected digest for {name}")
        if name == "source":
            (ROOT / "source.zip").write_bytes(data)
        else:
            with ZipFile(io.BytesIO(data)) as archive:
                for item in ("LpcACPIEC.bin", "COPYING"):
                    (ROOT / item).write_bytes(archive.read(item))
    verify(ROOT / "LpcACPIEC.bin", MODULE_SHA)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("No arguments expected")
    prepare()
    print(ROOT)
