"""Compile the QDeck app mark at Windows shell and tray sizes. QtSvg is build-time only."""
from pathlib import Path
import struct

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer


DATA = Path(__file__).resolve().parents[1] / "data"
SIZES = (16, 20, 24, 28, 32, 36, 40, 48, 64, 80, 96, 128, 256)

FRAME = """
<defs>
  <linearGradient id="case" x1="0" y1="0" x2="0.65" y2="1">
    <stop stop-color="#384557"/><stop offset="0.43" stop-color="#192133"/>
    <stop offset="1" stop-color="#080e1b"/>
  </linearGradient>
  <linearGradient id="edge" x1="0" y1="0" x2="0.4" y2="1">
    <stop stop-color="#94a4b9"/><stop offset="0.5" stop-color="#2b364b"/>
    <stop offset="1" stop-color="#526582"/>
  </linearGradient>
  <linearGradient id="metal" x1="0.1" y1="0" x2="0.55" y2="1">
    <stop stop-color="#ffffff"/><stop offset="0.47" stop-color="#eaf4ff"/>
    <stop offset="0.52" stop-color="#c8dbf0"/><stop offset="1" stop-color="#879eba"/>
  </linearGradient>
  <linearGradient id="light" x1="0" y1="0" x2="0.8" y2="1">
    <stop stop-color="#8ffdf6"/><stop offset="0.55" stop-color="#11dfff"/>
    <stop offset="1" stop-color="#0289fa"/>
  </linearGradient>
</defs>
<rect x=".25" y=".25" width="23.5" height="23.5" rx="5.2" fill="url(#case)" stroke="url(#edge)" stroke-width=".5"/>
"""

MARK = """
<path d="M3 8.9 8.3 3.6H17L21 7.6V14L18.3 16.7 15.7 14.1 17.5 12.3V9L15.6 7.1H9.8L6.5 10.4V14L9.1 16.6H11.6L15.2 20.2H7.6L3 15.6Z" fill="url(#metal)"/>
<path d="M9.3 11.5H14.4L23 20.2H17.9Z" fill="url(#light)"/>
<path d="M3 8.9 6.5 10.4V14L3 15.6Z" fill="#a3bdd8"/>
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
    save_ico({size: render(FRAME + MARK, size) for size in SIZES})
