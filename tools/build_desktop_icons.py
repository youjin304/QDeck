"""Compile the QDeck app mark at Windows shell and tray sizes. QtSvg is build-time only."""
from pathlib import Path
import struct

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer


DATA = Path(__file__).resolve().parents[1] / "data"
SIZES = (16, 20, 24, 28, 32, 36, 40, 48, 64, 80, 96, 128, 256)

# One continuous mark. A fine pale edge separates it from dark backgrounds.
MARK = """
<path fill="#2961D6" stroke="#EFF5FF" stroke-width=".85" stroke-linejoin="round"
      fill-rule="evenodd" d="
    M11.4 1C4.7 1 1 4.7 1 11.4S4.7 21.8 11.4 21.8
    Q15 21.8 17.4 20.3L19.6 22.5H23V19.1L20.45 16.55
    Q21.8 14.3 21.8 11.4C21.8 4.7 18.1 1 11.4 1Z
    M11.4 5.8C7.55 5.8 5.8 7.55 5.8 11.4S7.55 17 11.4 17
    Q12.75 17 13.7 16.6L10.45 13.35V10.35H14.25L16.8 12.9
    Q17 12.3 17 11.4C17 7.55 15.25 5.8 11.4 5.8Z"/>
"""


def render(content, size):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{content}</svg>'
    renderer = QSvgRenderer(svg.encode())
    if not renderer.isValid():
        raise ValueError(content)
    image = QImage(size * 4, size * 4, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as painter:
        renderer.render(painter)
    return image.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def save_ico(images):
    directory = struct.pack("<HHH", 0, 1, len(images))
    payload = bytearray()
    for size, image in images.items():
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, "PNG"):
            raise OSError("Cannot encode icon")
        frame = bytes(buffer.data())
        offset = 6 + 16 * len(images) + len(payload)
        directory += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(frame), offset)
        payload.extend(frame)
    (DATA / "qdeck-shell.ico").write_bytes(directory + payload)


if __name__ == "__main__":
    save_ico({size: render(MARK, size) for size in SIZES})
