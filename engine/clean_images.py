"""Flatten image grounds to pure white and trim empty margins."""
from PIL import Image
import numpy as np


def whiten(path, out, sat_max=26, bright_min=150, flood_edges=True):
    src = Image.open(path).convert("RGBA")
    im = Image.new("RGBA", src.size, (255, 255, 255, 255))   # composite transparency onto white first
    im.alpha_composite(src)
    a = np.array(im).astype(np.int16)
    rgb, alpha = a[..., :3], a[..., 3]
    mx, mn = rgb.max(axis=2), rgb.min(axis=2)
    flat_light = ((mx - mn) <= sat_max) & (mx >= bright_min)
    out_a = a.copy()
    out_a[..., 0][flat_light] = 255
    out_a[..., 1][flat_light] = 255
    out_a[..., 2][flat_light] = 255
    out_a[..., 3] = 255
    res = Image.fromarray(out_a.astype(np.uint8), "RGBA").convert("RGB")
    # trim uniform white border
    g = np.array(res.convert("L"))
    nonwhite = g < 250
    rows, cols = np.where(nonwhite)
    if len(rows):
        res = res.crop((cols.min(), rows.min(), cols.max() + 1, rows.max() + 1))
    res.save(out)
    print(out, res.size, "whitened px:", int(flat_light.sum()))


whiten("assets/knee-ar.png", "assets/knee-ar-white.png")
whiten("assets/knee-en.png", "assets/knee-en-white.png")
whiten("/tmp/slr-nocap.png", "assets/slr-clean.png", sat_max=42, bright_min=172)
