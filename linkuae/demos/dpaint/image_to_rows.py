"""Turns an image into what draw_pixels takes: resized to its final size, reduced to an Amiga palette
(12-bit colors), one string per row (0-9, a-v = color indexes 0-31).

    python image_to_rows.py photo.jpg out.json --colors 32
    python image_to_rows.py photo.jpg out.json --size 160x128 --palette "#000000,#AAAAAA,..."

--mode: DPaint's screen format the image is drawn in (see MODES): lores32 (320x256, 32 colors, the
default), medres16 (640x256, 16 colors) or ehb64 (320x256, Extra-Halfbrite: 32 colors set + their 32 halves). It sets the drawable area, the most colors and the shape
of a pixel: a lo-res pixel is taken as square, a med-res one is half as wide, so the image is made
twice as many pixels wide to look the same.
--size WxH: the final size in pixels; without it, the biggest that fits the mode's drawable area
keeping the image's proportions. The image is never cropped nor stretched: a size whose proportions
(as shown, with the mode's pixel shape) differ from the original's by more than 2% is refused with a
warning and the sizes that would fit.

--trim: first crop the plain background around the figure (the border's color), so the figure fills
the canvas; the proportions checked are then the cropped ones.
--colors N: the palette is made from the image: up to N 12-bit colors that are in it (see
extract_palette), in order of how many pixels use them (index 0 the most common): draw_pixels draws
colors in that order, so each color change in DPaint is a single "]".
An image that is already indexed with at most --colors colors (e.g. a 32-color GIF) keeps its own
palette (at 12 bits): at 1:1 its indexes are kept as they are (identical); scaled, it is resized
smoothly and mapped back onto its own colors (use --dither: such images usually are dithered already,
and without it the in-between colors of the scaling fall on wrong ones).
--palette: map onto given colors instead (e.g. DPaint's current palette, from get_screen_pixels
full_palette). Whatever the palette's source, its indexes are reordered by pixel count (load it with
set_palette); --keep-order keeps the given order instead, to draw in DPaint's current palette as is.
--dither: Floyd-Steinberg (more strokes to draw): for paintings and photos with gradients; off by
default, better for flat colors (comics, pixel art). --preview: a PNG scaled x3 to look at.
Writes {"mode": ..., "size": [w, h], "palette": ["#RRGGBB", ...], "rows": [...]}. Needs Pillow and NumPy.
"""
import argparse
import json
import sys

import numpy as np
from PIL import Image

CHARS = "0123456789abcdefghijklmnopqrstuv"
# DPaint IV screen formats (the same names as dpaint.MODES): drawable area (the whole screen: dpaint
# hides the toolbox and title bar while drawing), the most colors, and how many pixels wide one square
# of the image is.
MODES = {"lores32": (320, 256, 32, 1), "medres16": (640, 256, 16, 2), "ehb64": (320, 256, 64, 1)}
EHB = {"ehb64"}                 # Extra-Halfbrite: 32 colors set, 32-63 are their halves (each component >> 1)
EHB_ROUNDS = 12                 # rounds of the EHB palette fit
ASPECT_TOLERANCE = 0.02         # relative difference of proportions accepted (pixel rounding)
FLAT_STEP = 60                  # a pixel is in a flat area if no neighbour differs by more (R+G+B)
TRIM_TOLERANCE = 60             # --trim: R+G+B distance from the background color that counts as figure
TRIM_MARGIN = 4                 # --trim: original pixels kept around the figure
MIN_FLAT = 0.05                 # below this share of flat pixels, the palette comes from all of them


def mode_info(mode):
    if mode not in MODES:
        raise ValueError(f"mode: one of {', '.join(MODES)}, not {mode!r}")
    return MODES[mode]


def fit_size(w, h, mode="lores32"):
    """The biggest size in pixels within the mode's drawable area that shows w x h's proportions."""
    max_w, max_h, _, sx = mode_info(mode)
    scale = min(max_w / (w * sx), max_h / h)
    return max(1, round(w * sx * scale)), max(1, round(h * scale))


def check_size(src_size, size, mode="lores32"):
    """None if `size` (pixels) shows the proportions of src_size and fits the mode; else the warning."""
    max_w, max_h, _, sx = mode_info(mode)
    (sw, sh), (w, h) = src_size, size
    if w > max_w or h > max_h:
        return f"{w}x{h} does not fit DPaint's drawable area in {mode} ({max_w}x{max_h})"
    diff = abs((w / sx / h) / (sw / sh) - 1)
    if diff > ASPECT_TOLERANCE:
        by_w, by_h = (w, max(1, round(w / sx * sh / sw))), (max(1, round(h * sx * sw / sh)), h)
        fits = [f"{a}x{b}" for a, b in (by_w, by_h) if a <= max_w and b <= max_h]
        pixel = "" if sx == 1 else f", pixels {sx}x narrower in {mode}"
        return (f"the original is {sw}x{sh} (proportion {sw / sh:.3f}); {w}x{h} ({w / sx / h:.3f} as shown"
                f"{pixel}) would crop or stretch it by {diff:.0%}. Sizes that keep it: "
                f"{', '.join(fits) or 'none at this width/height'}"
                f" (largest: {'x'.join(map(str, fit_size(sw, sh, mode)))})")
    return None


def to_12bit(rgb):
    return tuple(round(v / 17) * 17 for v in rgb)


def palette_image(colors):
    pal = Image.new("P", (1, 1))
    flat = [v for c in colors for v in c]
    pal.putpalette(flat + flat[:3] * (256 - len(colors)))               # pad with the first color
    return pal


def extract_palette(im, colors, seed=1):
    """Up to `colors` 12-bit colors that are really in the image: k-means over the 12-bit colors of its
    flat areas (edges, where smoothing mixes neighbours, are left out), then for each cluster its most
    frequent color, not its mean (a mean of black and white edges is a grey nobody painted). Darkest
    first."""
    a = np.asarray(im, dtype=np.int16)
    h, w, _ = a.shape
    edge = np.zeros((h, w), dtype=np.int16)                         # strongest step to a neighbour
    dy = np.abs(np.diff(a, axis=0)).sum(axis=2)
    dx = np.abs(np.diff(a, axis=1)).sum(axis=2)
    edge[1:] = np.maximum(edge[1:], dy); edge[:-1] = np.maximum(edge[:-1], dy)
    edge[:, 1:] = np.maximum(edge[:, 1:], dx); edge[:, :-1] = np.maximum(edge[:, :-1], dx)
    flat = edge <= FLAT_STEP
    pixels = a[flat] if flat.mean() >= MIN_FLAT else a.reshape(-1, 3)
    nib = np.rint(pixels / 17).astype(np.int64)                       # 12-bit, 0-15 per component
    keys, counts = np.unique(nib[:, 0] * 256 + nib[:, 1] * 16 + nib[:, 2], return_counts=True)
    pts = np.stack([keys // 256, keys // 16 % 16, keys % 16], axis=1).astype(float)
    k = min(colors, len(pts))
    rng = np.random.default_rng(seed)
    centers = [pts[np.argmax(counts)]]                              # k-means++, weighted by counts
    for _ in range(1, k):
        d = np.min([((pts - c) ** 2).sum(axis=1) for c in centers], axis=0) * counts
        centers.append(pts[rng.choice(len(pts), p=d / d.sum())] if d.sum() > 0 else pts[0])
    centers = np.array(centers)
    for _ in range(30):
        label = np.argmin(((pts[:, None, :] - centers[None]) ** 2).sum(axis=2), axis=1)
        new = np.array([np.average(pts[label == i], axis=0, weights=counts[label == i])
                        if (label == i).any() else centers[i] for i in range(k)])
        if np.allclose(new, centers):
            break
        centers = new
    out = []
    for i in range(k):
        members = np.flatnonzero(label == i)
        if len(members):
            n = pts[members[np.argmax(counts[members])]]           # the cluster's most frequent color
            out.append(tuple(int(v) * 17 for v in n))
    out = list(dict.fromkeys(out))
    return sorted(out, key=lambda c: 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2])


def trim_box(im, margin=TRIM_MARGIN):
    """The box around what is not background: the background is the border's median color, and a pixel
    belongs to it if it is within TRIM_TOLERANCE (R+G+B) of that. A margin of pixels is kept around."""
    a = np.asarray(im.convert("RGB"), dtype=np.int16)
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    bg = np.median(border, axis=0)
    ys, xs = np.nonzero(np.abs(a - bg).sum(axis=2) > TRIM_TOLERANCE)
    if not len(xs):
        return 0, 0, im.width, im.height
    h, w = a.shape[:2]
    return (max(0, xs.min() - margin), max(0, ys.min() - margin),
            min(w, xs.max() + 1 + margin), min(h, ys.max() + 1 + margin))


def load(src, trim=False):
    im = Image.open(src).convert("RGB")
    return im.crop(trim_box(im)) if trim else im


def indexed_source(src, colors=32):
    """The image as (indexed image, its palette) if it already has at most `colors` colors (e.g. a
    32-color GIF), else None. Such an image is drawn with its own colors: no smoothing, no remapping."""
    im = Image.open(src)
    if im.mode != "P":
        return None
    used = im.getcolors(256)
    if used is None or len(used) > colors:
        return None
    pal = im.getpalette()
    return im, [tuple(pal[3 * i:3 * i + 3]) for i in range(len(pal) // 3)]


def half(c):
    """What an Extra-Halfbrite screen shows for color index k + 32: color k with each component >> 1."""
    return tuple(v >> 1 for v in c)


def ehb_palette(im, base=None, rounds=EHB_ROUNDS):
    """32 12-bit base colors for an Extra-Halfbrite screen, chosen with their halves in mind: k-means over
    the image's colors where each base offers two candidates (itself and its half); a pixel taken by a
    half pulls its base towards twice its value. Starts from extract_palette's 32 (or `base`)."""
    a = np.asarray(im, dtype=np.int64).reshape(-1, 3)
    keys, counts = np.unique(a[:, 0] * 65536 + a[:, 1] * 256 + a[:, 2], return_counts=True)
    pts = np.stack([keys // 65536, keys // 256 % 256, keys % 256], axis=1).astype(float)
    b = np.array(base or extract_palette(im, 32), dtype=float)
    for _ in range(rounds):
        cand = np.concatenate([b, np.floor(b / 2)])
        label = np.argmin(((pts[:, None, :] - cand[None]) ** 2).sum(axis=2), axis=1)
        new = b.copy()
        for k in range(len(b)):
            own, halves = label == k, label == k + len(b)
            w = np.concatenate([counts[own], counts[halves]])
            if w.sum():
                v = np.concatenate([pts[own], np.minimum(255, pts[halves] * 2 + 1)])
                new[k] = np.average(v, axis=0, weights=w)
        new = np.rint(new / 17) * 17                                 # 12-bit, as the palette will be
        if np.array_equal(new, b):
            break
        b = new
    return [tuple(int(v) for v in c) for c in b]


def convert(src, size, colors=32, palette=None, dither=False, trim=False, keep_order=False, ehb=False):
    """-> (palette, rows, preview image). ehb: `palette` (given or made) is the 32 base colors and the
    image uses 64 indexes: 0-31 those, 32-63 their halves."""
    indexed = indexed_source(src, colors) if palette is None and not trim and not ehb else None
    w, h = size
    if indexed and indexed[0].size == size:
        # Already indexed, at 1:1: its own indexes, untouched; only the unused colors are dropped.
        im, src_pal = indexed
        data = list(im.tobytes())
        used = sorted(set(data))
        remap = {old: new for new, old in enumerate(used)}
        palette = [to_12bit(src_pal[i]) for i in used]
        data = [remap[v] for v in data]
    else:
        im = load(src, trim).resize(size, Image.LANCZOS)             # proportions checked by the caller
        if indexed:                                                  # scaled: back onto its own colors
            src_pal = indexed[1]
            palette = list(dict.fromkeys(to_12bit(src_pal[i]) for _, i in indexed[0].getcolors(256)))
        elif ehb:
            palette = ehb_palette(im, [to_12bit(c) for c in palette] if palette else None)
        elif palette is None:
            palette = extract_palette(im, colors)
        else:
            palette = [to_12bit(c) for c in palette]
        shown = palette + [half(c) for c in palette] if ehb else palette
        mode = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
        data = list(im.quantize(palette=palette_image(shown), dither=mode).tobytes())
    if ehb:
        n = len(palette)
        if not keep_order:                  # base colors by the pixels of the pair (k and its half)
            counts = [0] * (2 * n)
            for v in data:
                counts[v] += 1
            order = sorted(range(n), key=lambda i: -(counts[i] + counts[i + n]))
            new_index = {old: new for new, old in enumerate(order)}
            palette = [palette[i] for i in order]
            data = [new_index[v % n] + (32 if v >= n else 0) for v in data]
        else:
            data = [v % n + (32 if v >= n else 0) for v in data]
        shown = palette + [(0, 0, 0)] * (32 - n) + [half(c) for c in palette]
        q = Image.frombytes("P", size, bytes(data))
        q.putpalette([v for c in shown for v in c])
        return palette, [data[y * w:(y + 1) * w] for y in range(h)], q
    if not keep_order:
        # Index order = how many pixels: draw_pixels draws the most common color first, so each color
        # change is one "]" in DPaint. Colors the image ended up not using go last.
        counts = [0] * len(palette)
        for v in data:
            counts[v] += 1
        order = sorted(range(len(palette)), key=lambda i: -counts[i])
        new_index = {old: new for new, old in enumerate(order)}
        palette = [palette[i] for i in order]
        data = [new_index[v] for v in data]
    q = Image.frombytes("P", size, bytes(data))
    q.putpalette([v for c in palette for v in c])
    rows = ["".join(CHARS[v] for v in data[y * w:(y + 1) * w]) for y in range(h)]
    return palette, rows, q


def convert_to_file(image, out, size=None, colors=None, palette=None, dither=False, trim=False,
                    keep_order=False, preview=None, mode="lores32"):
    """The whole conversion, as the command line does it (the MCP tool convert_image calls this too, so
    both give the same result). size: (w, h) or None for the biggest fit; colors: None for the mode's
    most; palette: [(r, g, b)] or None. Writes `out` (JSON) and, if given, `preview` (PNG x3, the
    mode's pixel shape kept). ValueError with the reason if it can't."""
    _, _, most, sx = mode_info(mode)
    ehb = mode in EHB
    colors = colors or most
    if not 1 <= colors <= most or (ehb and colors != most):
        raise ValueError(f"colors: {'64 (32 set + their halves)' if ehb else f'1-{most}'} in {mode}")
    if palette and len(palette) > (32 if ehb else most):
        raise ValueError(f"palette: {len(palette)} colors, {mode} takes {32 if ehb else most}")
    src_size = load(image, trim).size
    size = tuple(size) if size else fit_size(*src_size, mode)
    warning = check_size(src_size, size, mode)
    if warning:
        raise ValueError(f"not converted: {warning}")
    if keep_order and not palette:
        raise ValueError("keep_order needs a palette")
    palette, rows, q = convert(image, size, colors, palette, dither, trim, keep_order, ehb)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"mode": mode, "size": list(size), "palette": ["#%02X%02X%02X" % c for c in palette], "rows": rows}, f,
                  indent=0)
    if preview:
        q.convert("RGB").resize((size[0] * 3 // sx, size[1] * 3), Image.NEAREST).save(preview)
    return {"mode": mode, "size": list(size), "colors_used": len({v for r in rows for v in r}), "palette_size": len(palette),
            "indexed_source": indexed_source(image, colors) is not None and not palette and not trim}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image")
    ap.add_argument("out")
    ap.add_argument("--mode", default="lores32", choices=list(MODES))
    ap.add_argument("--size", help="WxH, within the mode's drawable area; default: the biggest that fits")
    ap.add_argument("--colors", type=int, help="default: the mode's most (lores32 32, medres16 16)")
    ap.add_argument("--palette", help="comma-separated #RRGGBB, index order")
    ap.add_argument("--keep-order", action="store_true", help="with --palette: keep its index order")
    ap.add_argument("--dither", action="store_true")
    ap.add_argument("--trim", action="store_true", help="crop the plain background around the figure first")
    ap.add_argument("--preview")
    a = ap.parse_args()
    size = tuple(int(v) for v in a.size.lower().split("x")) if a.size else None
    try:
        res = convert_to_file(a.image, a.out, size, a.colors, parse_palette(a.palette) if a.palette else None,
                              a.dither, a.trim, a.keep_order, a.preview, a.mode)
    except ValueError as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    w, h = res["size"]
    print(f"{a.mode} {w}x{h}, {res['colors_used']} colors used of {res['palette_size']} -> {a.out}")


def parse_palette(text):
    """"#RRGGBB,#RRGGBB,..." -> [(r, g, b), ...]"""
    return [tuple(int(c.strip().lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) for c in text.split(",")]


if __name__ == "__main__":
    main()
