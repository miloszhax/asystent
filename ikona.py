"""Rysuje ikonę aplikacji (asystent.ico) - kafelek w stylu Windows 11 z dymkiem rozmowy."""
from __future__ import annotations

from pathlib import Path


def make_icon(path: Path) -> Path:
    from PIL import Image, ImageDraw

    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # tło: zaokrąglony kafelek z gradientem niebieskim
    for y in range(size):
        t = y / size
        col = (int(0 + 40 * t), int(120 - 30 * t), int(212 - 20 * t), 255)
        d.line([(0, y), (size, y)], fill=col)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([8, 8, size - 8, size - 8], radius=56, fill=255)
    img.putalpha(mask)
    # dymek rozmowy
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([52, 62, 204, 166], radius=30, fill=(255, 255, 255, 255))
    d.polygon([(88, 160), (78, 206), (128, 162)], fill=(255, 255, 255, 255))
    # trzy kropki
    for x in (92, 128, 164):
        d.ellipse([x - 11, 103, x + 11, 125], fill=(0, 103, 192, 255))
    img.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return path


if __name__ == "__main__":
    print(make_icon(Path(__file__).resolve().parent / "asystent.ico"))
