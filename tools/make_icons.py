"""Generate the Carolits PWA icons (run from the project root).

    python tools/make_icons.py
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "static" / "icons"
SIZE = 1024
BACKGROUND = (11, 18, 32, 255)
EMERALD = (52, 211, 153, 255)
LIGHT = (236, 253, 245, 255)


def _heart_points(cx: float, cy: float, scale: float, steps: int = 360) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for index in range(steps):
        t = 2 * math.pi * index / steps
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        points.append((cx + x * scale, cy - y * scale))
    return points


def draw_icon(scale: float = 1.0) -> Image.Image:
    image = Image.new("RGBA", (SIZE, SIZE), BACKGROUND)
    draw = ImageDraw.Draw(image)

    heart_scale = 17.0 * scale
    draw.polygon(
        _heart_points(SIZE / 2, SIZE / 2 - 10 * scale, heart_scale),
        fill=EMERALD,
    )

    # ECG line across the heart.
    line_width = max(3, int(26 * scale))
    left = SIZE / 2 - 250 * scale
    right = SIZE / 2 + 250 * scale
    mid = SIZE / 2 - 10 * scale
    pulse = [
        (left, mid),
        (left + 80 * scale, mid),
        (left + 130 * scale, mid - 95 * scale),
        (left + 185 * scale, mid + 105 * scale),
        (left + 235 * scale, mid - 40 * scale),
        (left + 275 * scale, mid),
        (right, mid),
    ]
    draw.line(pulse, fill=LIGHT, width=line_width, joint="curve")
    return image


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    full = draw_icon(1.0)
    maskable = draw_icon(0.72)

    outputs = {
        "icon-192.png": (full, 192),
        "icon-512.png": (full, 512),
        "icon-maskable-512.png": (maskable, 512),
        "apple-touch-icon.png": (full, 180),
        "favicon-32.png": (full, 32),
        "favicon-64.png": (full, 64),
    }
    for name, (image, size) in outputs.items():
        image.resize((size, size), Image.LANCZOS).save(OUT / name, format="PNG")
        print(f"wrote {OUT / name}")


if __name__ == "__main__":
    main()
