"""Reference image preprocessing: auto-crop multi-view turnaround sheets and prep projection."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image


@dataclass(frozen=True)
class PreparedImage:
    """Result of preprocessing a user-uploaded reference image."""

    path: Path
    original_path: Path
    was_grid_cropped: bool
    grid_shape: tuple[int, int]
    notes: str
    texproj_path: Optional[Path] = None


def _is_close(a: tuple[int, int, int], b: tuple[int, int, int], tol: int = 20) -> bool:
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol and abs(a[2] - b[2]) <= tol


def _uniform_borders(im: Image.Image) -> bool:
    """Return True when the outer edges resemble a clean studio/sheet backdrop."""
    w, h = im.size
    px = im.load()
    pts = [
        (2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3),
        (w // 2, 2), (w // 2, h - 3), (2, h // 2), (w - 3, h // 2),
    ]
    samples = [px[x, y] for x, y in pts]
    med = tuple(sorted(c[i] for c in samples)[len(samples) // 2] for i in range(3))
    return sum(1 for s in samples if _is_close(s, (med[0], med[1], med[2]), tol=32)) >= 6


def _contiguous_spans(indices: list[int], min_len: int = 4) -> list[tuple[int, int]]:
    """Group sorted integer indices into contiguous (start, end_exclusive) spans."""
    if not indices:
        return []
    spans: list[tuple[int, int]] = []
    start = prev = indices[0]
    for idx in indices[1:]:
        if idx <= prev + 2:
            prev = idx
        else:
            if prev - start + 1 >= min_len:
                spans.append((start, prev + 1))
            start = prev = idx
    if prev - start + 1 >= min_len:
        spans.append((start, prev + 1))
    return spans


def _row_is_uniform(px: object, y: int, w: int, step_x: int) -> bool:
    left = px[3, y]
    right = px[w - 4, y]
    if not _is_close(left, right, tol=22):
        return False
    misses = 0
    total = 0
    for x in range(0, w, step_x):
        total += 1
        if not _is_close(px[x, y], left, tol=18):
            misses += 1
    return total > 0 and (misses / total) <= 0.015


def _col_is_bg(px: object, x: int, y0: int, y1: int, step_y: int) -> bool:
    misses = 0
    total = 0
    for y in range(y0, y1, step_y):
        total += 1
        if not _is_close(px[x, y], px[3, y], tol=18):
            misses += 1
    return total > 0 and (misses / total) <= 0.015


def _extract_subject_bounds(panel: Image.Image) -> tuple[int, int, int, int]:
    """Find tight foreground bounds (x0, y0, x1, y1), ignoring detached caption-pill strips."""
    pw, ph = panel.size
    px = panel.load()
    step_x = max(1, pw // 160)
    fg_rows: list[int] = []
    for y in range(ph):
        row_bg = px[2, y]
        misses = 0
        total = 0
        for x in range(0, pw, step_x):
            total += 1
            if not _is_close(px[x, y], row_bg, tol=18):
                misses += 1
        if total > 0 and (misses / total) > 0.015:
            fg_rows.append(y)

    spans = _contiguous_spans(fg_rows, min_len=max(8, int(ph * 0.08)))
    y0, y1 = max(spans, key=lambda s: s[1] - s[0]) if spans else (0, ph)

    fg_cols: list[int] = []
    step_y = max(1, (y1 - y0) // 160)
    for x in range(pw):
        misses = 0
        total = 0
        for y in range(y0, y1, step_y):
            total += 1
            if not _is_close(px[x, y], px[2, y], tol=18):
                misses += 1
        if total > 0 and (misses / total) > 0.015:
            fg_cols.append(x)

    x0, x1 = (fg_cols[0], fg_cols[-1] + 1) if fg_cols else (0, pw)
    return x0, y0, x1, y1


def _strip_label_islands_and_tight_crop(panel: Image.Image) -> tuple[Image.Image, Image.Image]:
    """Return (padded_ai_input, tight_texproj_bleed_image) for a single studio panel."""
    pw, ph = panel.size
    px = panel.load()
    x0, y0, x1, y1 = _extract_subject_bounds(panel)
    tight = panel.crop((x0, y0, x1, y1))

    # Padded studio portrait for AI 3D reconstruction
    bg = px[2, max(0, min(ph - 1, (y0 + y1) // 2))]
    pad = max(16, int(max(x1 - x0, y1 - y0) * 0.06))
    canvas = Image.new("RGB", (tight.width + 2 * pad, tight.height + 2 * pad), bg)
    canvas.paste(tight, (pad, pad))

    # Tight foreground texture-projection map with edge color bleed so curved boundaries stay fur-colored
    tex = tight.copy()
    tex.thumbnail((512, 512), Image.Resampling.LANCZOS)
    tw, th = tex.size
    tpx = tex.load()
    fg_mask = [
        [not _is_close(tpx[x, y], bg, tol=22) for x in range(tw)]
        for y in range(th)
    ]
    for _ in range(14):
        next_mask = [row[:] for row in fg_mask]
        updates: list[tuple[int, int, tuple[int, int, int]]] = []
        for y in range(th):
            for x in range(tw):
                if fg_mask[y][x]:
                    continue
                acc = [0, 0, 0]
                cnt = 0
                for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < th and 0 <= nx < tw and fg_mask[ny][nx]:
                        c = tpx[nx, ny]
                        acc[0] += c[0]
                        acc[1] += c[1]
                        acc[2] += c[2]
                        cnt += 1
                if cnt:
                    updates.append((x, y, (acc[0] // cnt, acc[1] // cnt, acc[2] // cnt)))
                    next_mask[y][x] = True
        for x, y, col in updates:
            tpx[x, y] = col
        fg_mask = next_mask
        if not updates:
            break

    return canvas, tex


def prepare_reference_image(image_path: Path, out_dir: Path) -> PreparedImage:
    """Auto-crop multi-view turnaround grids and prepare clean texture projection when backdrop is uniform."""
    im = Image.open(image_path).convert("RGB")
    w, h = im.size
    if w < 256 or h < 256:
        return PreparedImage(
            path=image_path,
            original_path=image_path,
            was_grid_cropped=False,
            grid_shape=(1, 1),
            notes="Image small; used as-is",
        )

    if not _uniform_borders(im):
        return PreparedImage(
            path=image_path,
            original_path=image_path,
            was_grid_cropped=False,
            grid_shape=(1, 1),
            notes="Non-uniform background; treated as single photo",
        )

    px = im.load()
    step_x = max(1, w // 240)
    step_y = max(1, h // 240)

    # 1. Detect horizontal gutters across interior 20%..80% height
    h_gutter_rows = [
        y for y in range(int(h * 0.20), int(h * 0.80)) if _row_is_uniform(px, y, w, step_x)
    ]
    h_gutters = _contiguous_spans(h_gutter_rows, min_len=max(6, int(h * 0.008)))
    row_bounds: list[tuple[int, int]] = []
    prev_y = 0
    for g0, g1 in h_gutters:
        if g0 - prev_y > int(h * 0.18):
            row_bounds.append((prev_y, g0))
        prev_y = g1
    if h - prev_y > int(h * 0.18):
        row_bounds.append((prev_y, h))
    if not row_bounds:
        row_bounds = [(0, h)]

    # 2. Detect vertical gutters within the first row
    ry0, ry1 = row_bounds[0]
    v_gutter_cols = [
        x for x in range(int(w * 0.12), int(w * 0.88)) if _col_is_bg(px, x, ry0, ry1, step_y)
    ]
    v_gutters = _contiguous_spans(v_gutter_cols, min_len=max(6, int(w * 0.006)))
    col_bounds: list[tuple[int, int]] = []
    prev_x = 0
    for g0, g1 in v_gutters:
        if g0 - prev_x > int(w * 0.12):
            col_bounds.append((prev_x, g0))
        prev_x = g1
    if w - prev_x > int(w * 0.12):
        col_bounds.append((prev_x, w))
    if not col_bounds:
        col_bounds = [(0, w)]

    rows = len(row_bounds)
    cols = len(col_bounds)
    cx0, cx1 = col_bounds[0]
    panel = im.crop((cx0, ry0, cx1, ry1))
    cleaned, texproj = _strip_label_islands_and_tight_crop(panel)

    out_dir.mkdir(parents=True, exist_ok=True)
    texproj_path = out_dir / f"{image_path.stem}_texproj.png"
    texproj.save(texproj_path, format="PNG")

    if rows == 1 and cols == 1:
        return PreparedImage(
            path=image_path,
            original_path=image_path,
            was_grid_cropped=False,
            grid_shape=(1, 1),
            notes="Single studio photo detected",
            texproj_path=texproj_path,
        )

    out_path = out_dir / f"{image_path.stem}_autocrop.png"
    cleaned.save(out_path, format="PNG")
    return PreparedImage(
        path=out_path,
        original_path=image_path,
        was_grid_cropped=True,
        grid_shape=(rows, cols),
        notes=f"Auto-cropped {cols}x{rows} multi-view sheet to hero single view ({cleaned.width}x{cleaned.height})",
        texproj_path=texproj_path,
    )
