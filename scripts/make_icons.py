"""Genera los iconos de la web app (diseño propio: escudo con barras de análisis)."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "webapp" / "icons"


def draw(size: int, maskable: bool) -> Image.Image:
    S = size * 4  # sobremuestreo para bordes suaves
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    top, bottom = (29, 78, 216), (14, 35, 110)
    bg = Image.new("RGBA", (S, S))
    for y in range(S):
        t = y / (S - 1)
        bg.paste(tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,), (0, y, S, y + 1))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=0 if maskable else int(S * 0.22), fill=255)
    img.paste(bg, (0, 0), mask)
    # zona útil: 80 % central para iconos "maskable"
    k = 0.62 if maskable else 0.78
    w = S * k
    x0, y0 = (S - w) / 2, (S - w * 1.08) / 2
    cx = S / 2
    shield = [(x0, y0 + w * 0.12), (cx, y0), (x0 + w, y0 + w * 0.12), (x0 + w, y0 + w * 0.55),
              (cx, y0 + w * 1.08), (x0, y0 + w * 0.55)]
    d.polygon(shield, fill=(255, 255, 255, 255))
    # barras ascendentes
    bw = w * 0.13
    gap = w * 0.07
    base = y0 + w * 0.72
    heights = [0.22, 0.36, 0.52]
    total = 3 * bw + 2 * gap
    for i, h in enumerate(heights):
        bx = cx - total / 2 + i * (bw + gap)
        d.rounded_rectangle([bx, base - w * h, bx + bw, base], radius=bw * 0.25,
                            fill=(29, 78, 216, 255) if i < 2 else (245, 158, 11, 255))
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    draw(192, False).save(OUT / "icon-192.png")
    draw(512, False).save(OUT / "icon-512.png")
    draw(512, True).save(OUT / "icon-maskable-512.png")
    print("iconos en", OUT)
