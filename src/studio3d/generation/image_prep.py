"""Reference image preprocessing: auto-crop multi-view turnaround sheets and prep projection."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import json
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
            if not _is_close(px[x, y], row_bg, tol=28):
                misses += 1
        if total > 0 and (misses / total) > 0.025:
            fg_rows.append(y)

    spans = _contiguous_spans(fg_rows, min_len=max(10, int(ph * 0.09)))
    y0, y1 = max(spans, key=lambda s: s[1] - s[0]) if spans else (0, ph)

    fg_cols: list[int] = []
    step_y = max(1, (y1 - y0) // 160)
    for x in range(pw):
        misses = 0
        total = 0
        for y in range(y0, y1, step_y):
            total += 1
            if not _is_close(px[x, y], px[2, y], tol=28):
                misses += 1
        if total > 0 and (misses / total) > 0.025:
            fg_cols.append(x)

    x0, x1 = (fg_cols[0], fg_cols[-1] + 1) if fg_cols else (0, pw)
    return x0, y0, x1, y1


def _score_panel(tight: Image.Image, row_idx: int, col_idx: int) -> float:
    """Prefer colored, wide profile/3Q subjects over grayscale wireframes or tiny banners."""
    w, h = tight.size
    if w < 60 or h < 60:
        return -1.0
    sample = tight.copy()
    sample.thumbnail((96, 96), Image.Resampling.BILINEAR)
    px = sample.load()
    sw, sh = sample.size
    chroma_sum = 0.0
    dark_count = 0
    total = sw * sh
    for y in range(sh):
        for x in range(sw):
            r, g, b = px[x, y]
            chroma_sum += abs(r - g) + abs(g - b) + abs(r - b)
            if max(r, g, b) < 110:
                dark_count += 1
    chroma_mean = chroma_sum / max(1, total)
    dark_frac = dark_count / max(1, total)
    aspect_bonus = 1.15 if 1.05 <= (w / max(1, h)) <= 2.4 else 0.9
    # Solid textured objects have rich dark+color mass; line wireframes stay bright & desaturated.
    pos_tiebreak = 0.02 if (row_idx == 0 and col_idx == 0) else 0.0
    return (chroma_mean * 1.5 + dark_frac * 35.0) * aspect_bonus + pos_tiebreak


def _strip_label_islands_and_tight_crop(panel: Image.Image) -> tuple[Image.Image, Image.Image, Image.Image]:
    """Return (tight_crop, padded_ai_input, tight_texproj_bleed_image)."""
    pw, ph = panel.size
    px = panel.load()
    x0, y0, x1, y1 = _extract_subject_bounds(panel)
    tight = panel.crop((x0, y0, x1, y1))
    # Measure whether the subject's tall/front end (head, ears, mirrors) sits on the left vs right
    t_px = tight.load()
    tw_orig, th_orig = tight.size
    step_tx = max(1, tw_orig // 40)
    step_ty = max(1, th_orig // 24)
    left_fg = sum(
        1
        for yy in range(0, int(th_orig * 0.28), step_ty)
        for xx in range(0, int(tw_orig * 0.35), step_tx)
        if not _is_close(t_px[xx, yy], px[2, y0], tol=24)
    )
    right_fg = sum(
        1
        for yy in range(0, int(th_orig * 0.28), step_ty)
        for xx in range(int(tw_orig * 0.65), tw_orig, step_tx)
        if not _is_close(t_px[xx, yy], px[2, y0], tol=24)
    )
    tall_at_left = left_fg >= right_fg

    bg = px[2, max(0, min(ph - 1, (y0 + y1) // 2))]
    pad = max(16, int(max(x1 - x0, y1 - y0) * 0.06))
    canvas = Image.new("RGB", (tight.width + 2 * pad, tight.height + 2 * pad), bg)
    canvas.paste(tight, (pad, pad))

    # Tight foreground texture-projection map: BFS flood-fill nearest subject pixel into ALL backdrop
    # gaps (spokes, mirror arms, white background cutouts) so no white/gray stripes bleed onto mesh.
    tex = tight.copy()
    tex.thumbnail((384, 384), Image.Resampling.LANCZOS)
    tw, th = tex.size
    tpx = tex.load()
    visited = [[False] * tw for _ in range(th)]
    queue: deque[tuple[int, int]] = deque()
    for y in range(th):
        for x in range(tw):
            if not _is_close(tpx[x, y], bg, tol=24):
                visited[y][x] = True
                queue.append((x, y))
    while queue:
        cx, cy = queue.popleft()
        col = tpx[cx, cy]
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < tw and 0 <= ny < th and not visited[ny][nx]:
                visited[ny][nx] = True
                tpx[nx, ny] = col
                queue.append((nx, ny))

    return tight, canvas, tex, tall_at_left


def _detect_row_columns(px: object, w: int, ry0: int, ry1: int, step_y: int) -> list[tuple[int, int]]:
    """Detect column spans inside one horizontal row band."""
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
    return col_bounds or [(0, w)]


def prepare_reference_image(image_path: Path, out_dir: Path) -> PreparedImage:
    """Auto-crop multi-view turnaround grids (preferring colored profile/3Q over wireframe)."""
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

    h_gutter_rows = [
        y for y in range(int(h * 0.12), int(h * 0.88)) if _row_is_uniform(px, y, w, step_x)
    ]
    h_gutters = _contiguous_spans(h_gutter_rows, min_len=max(6, int(h * 0.008)))
    row_bounds: list[tuple[int, int]] = []
    prev_y = 0
    for g0, g1 in h_gutters:
        if g0 - prev_y > int(h * 0.15):
            row_bounds.append((prev_y, g0))
        prev_y = g1
    if h - prev_y > int(h * 0.15):
        row_bounds.append((prev_y, h))
    if not row_bounds:
        row_bounds = [(0, h)]

    all_cells: list[tuple[int, int, tuple[int, int], tuple[int, int]]] = []
    max_cols = 1
    for r_idx, (ry0, ry1) in enumerate(row_bounds):
        cols_in_row = _detect_row_columns(px, w, ry0, ry1, step_y)
        max_cols = max(max_cols, len(cols_in_row))
        for c_idx, (cx0, cx1) in enumerate(cols_in_row):
            all_cells.append((r_idx, c_idx, (cx0, cx1), (ry0, ry1)))

    rows = len(row_bounds)
    if rows == 1 and max_cols == 1:
        _, cleaned, texproj, tall_at_left = _strip_label_islands_and_tight_crop(im)
        out_dir.mkdir(parents=True, exist_ok=True)
        texproj_path = out_dir / f"{image_path.stem}_texproj.png"
        texproj.save(texproj_path, format="PNG")
        texproj_path.with_suffix(".json").write_text(
            json.dumps({"tall_at_left": tall_at_left}), encoding="utf-8"
        )
        return PreparedImage(
            path=image_path,
            original_path=image_path,
            was_grid_cropped=False,
            grid_shape=(1, 1),
            notes="Single studio photo detected",
            texproj_path=texproj_path,
        )

    # Score every cell and choose the richest colored/solid profile/3Q panel
    best_score = -1e9
    best_pair: tuple[Image.Image, Image.Image, int, int, bool] | None = None
    for r_idx, c_idx, (cx0, cx1), (ry0, ry1) in all_cells:
        panel = im.crop((cx0, ry0, cx1, ry1))
        tight, cleaned, texproj, cell_tall_left = _strip_label_islands_and_tight_crop(panel)
        score = _score_panel(tight, r_idx, c_idx)
        if score > best_score:
            best_score = score
            best_pair = (cleaned, texproj, r_idx, c_idx, cell_tall_left)

    assert best_pair is not None
    cleaned, texproj, picked_r, picked_c, tall_at_left = best_pair
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{image_path.stem}_autocrop.png"
    texproj_path = out_dir / f"{image_path.stem}_texproj.png"
    cleaned.save(out_path, format="PNG")
    texproj.save(texproj_path, format="PNG")
    texproj_path.with_suffix(".json").write_text(
        json.dumps({"tall_at_left": tall_at_left}), encoding="utf-8"
    )
    return PreparedImage(
        path=out_path,
        original_path=image_path,
        was_grid_cropped=True,
        grid_shape=(rows, max_cols),
        notes=(
            f"Auto-cropped {max_cols}x{rows} multi-view sheet (selected rich panel r{picked_r+1},c{picked_c+1}: "
            f"{cleaned.width}x{cleaned.height})"
        ),
        texproj_path=texproj_path,
    )
