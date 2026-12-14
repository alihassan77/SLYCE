"""SLYCE fast paths: numpy versions of the hottest pixel loops (transformed drawing for duplicates, alpha error,
area resize, MAE / SSIM, PNG unfiltering). Used automatically when numpy is installed (`install_skill.py` installs
it); without numpy SLYCE runs the pure-Python versions, which give the same sprites, only slower.

Every function mirrors its pure-Python twin operation for operation, so results match (floating point sums may
differ in the last bits, which no threshold notices; the regression test `slyce.py test` checks it).
"""
import math
import os

try:
    import numpy as np
except ImportError:   # pragma: no cover - the pure-Python path is used instead
    np = None

ENABLED = np is not None and not os.environ.get("SLYCE_PURE")   # SLYCE_PURE=1 forces the pure-Python path


def _arr(img):
    return np.frombuffer(bytes(img.px), dtype=np.uint8).reshape(img.h, img.w, 4)


def _img(arr, Img):
    out = Img(arr.shape[1], arr.shape[0])
    out.px[:] = np.ascontiguousarray(arr, dtype=np.uint8).tobytes()
    return out


def _draw(src, params, w, h):
    """slyce_imaging.draw_transformed for several (angle, scale, flip, ox, oy) at once: uint8 (B, h, w, 4).
    Every candidate gets exactly the arithmetic of a single call (cos and sin from math, as before)."""
    B = len(params)
    cos = np.array([math.cos(-math.radians(p[0])) for p in params])[:, None, None]
    sin = np.array([math.sin(-math.radians(p[0])) for p in params])[:, None, None]
    scale = np.array([float(p[1]) for p in params])[:, None, None]
    flip = np.array([bool(p[2]) for p in params])[:, None, None]
    tcx = np.array([w / 2.0 + p[3] for p in params])[:, None, None]
    tcy = np.array([h / 2.0 + p[4] for p in params])[:, None, None]
    scx, scy = src.w / 2.0, src.h / 2.0
    sw, sh = src.w, src.h
    S = _arr(src).astype(np.float64)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float64)
    dx, dy = (xs + 0.5)[None] - tcx, (ys + 0.5)[None] - tcy
    ux = (dx * cos - dy * sin) / scale
    uy = (dx * sin + dy * cos) / scale
    ux = np.where(flip, -ux, ux)
    fx_, fy_ = ux + scx - 0.5, uy + scy - 0.5
    valid = ~((fx_ < -1) | (fy_ < -1) | (fx_ > sw) | (fy_ > sh))
    x0, y0 = np.floor(fx_), np.floor(fy_)
    fx, fy = fx_ - x0, fy_ - y0
    x0, y0 = x0.astype(np.int64), y0.astype(np.int64)
    r = np.zeros((B, h, w))
    g = np.zeros((B, h, w))
    b = np.zeros((B, h, w))
    al = np.zeros((B, h, w))
    for j in (0, 1):
        py = y0 + j
        oky = valid & (py >= 0) & (py < sh)
        wy = (1 - fy) if j == 0 else fy
        pyc = np.clip(py, 0, sh - 1)
        for i in (0, 1):
            qx = x0 + i
            ok = oky & (qx >= 0) & (qx < sw)
            wx = (1 - fx) if i == 0 else fx
            s = S[pyc, np.clip(qx, 0, sw - 1)]
            pa = np.where(ok, s[..., 3] * wy * wx, 0.0)
            r += s[..., 0] * pa
            g += s[..., 1] * pa
            b += s[..., 2] * pa
            al += pa
    out = np.zeros((B, h, w, 4), dtype=np.uint8)
    m = al > 0.001
    safe = np.where(m, al, 1.0)
    for c, v in enumerate((r, g, b)):
        out[..., c] = np.where(m, np.minimum(255, np.round(v / safe)), 0)
    out[..., 3] = np.where(m, np.minimum(255, np.round(al)), 0)
    return out


def draw_transformed(src, angle, scale, flip, w, h, ox, oy, Img):
    """See slyce_imaging.draw_transformed: bilinear on premultiplied alpha, same arithmetic per pixel."""
    return _img(_draw(src, [(angle, scale, flip, ox, oy)], w, h)[0], Img)


def _alpha_error_arr(A, B):
    la = 0.299 * A[..., 0] + 0.587 * A[..., 1] + 0.114 * A[..., 2]
    lb = 0.299 * B[..., 0] + 0.587 * B[..., 1] + 0.114 * B[..., 2]
    s = np.abs(A[..., 3] - B[..., 3]) + np.abs(la * A[..., 3] - lb * B[..., 3]) / 255.0
    n = A.shape[0] * A.shape[1] or 1
    return float(s.sum()) / n


def draw_errors(src, params, w, h, target):
    """[_alpha_error(draw_transformed(src, *p, w, h), target) for p in params], drawn as one batch. Each sum
    runs over its own contiguous image, as a single call's does, so every error is bit-identical."""
    out = []
    T = _arr(target).astype(np.float64)
    for k in range(0, len(params), 64):
        D = _draw(src, params[k:k + 64], w, h).astype(np.float64)
        out += [_alpha_error_arr(D[i], T) for i in range(D.shape[0])]
    return out


def alpha_error(a, b):
    """See slyce_dupes._alpha_error."""
    return _alpha_error_arr(_arr(a).astype(np.float64), _arr(b).astype(np.float64))


def _weights(src, dst):
    W = np.zeros((dst, src))
    scale = src / float(dst)
    for i in range(dst):
        a_ = i * scale
        b_ = a_ + scale
        j = int(a_)
        while j < b_ and j < src:
            lo, hi = max(a_, j), min(b_, j + 1)
            if hi > lo:
                W[i, j] = (hi - lo) / scale
            j += 1
    return W


_SPARSE = {}


def _sparse(src, dst):
    """The area weights as, per output pixel, its few source pixels in ascending order (idx) and their weights
    (wt; 0 for padding). Cached: the same sizes come back many times in one run."""
    key = (src, dst)
    if key not in _SPARSE:
        W = _weights(src, dst)
        nz = [np.nonzero(row)[0] for row in W]
        k = max(1, max(len(z) for z in nz))
        idx = np.zeros((dst, k), dtype=np.int64)
        wt = np.zeros((dst, k))
        for i, z in enumerate(nz):
            idx[i, :len(z)] = z
            wt[i, :len(z)] = W[i, z]
        if len(_SPARSE) > 4096:
            _SPARSE.clear()
        _SPARSE[key] = (idx, wt)
    return _SPARSE[key]


def _apply(sp, a, axis):
    """sum_j W[o, j] * a[.., j, ..] along axis, adding the terms in ascending j like a plain loop over every j
    would (the skipped terms are exact zeros), so the result is bit-identical to the einsum SLYCE used before
    (`np.einsum("xj,yjc->yxc", W, a)`), only without visiting the zeros: ~15x faster."""
    idx, wt = sp
    acc = None
    for k in range(idx.shape[1]):
        if axis == 1:
            t = wt[None, :, k, None] * a[:, idx[:, k], :]
        else:
            t = wt[:, k, None, None] * a[idx[:, k]]
        acc = t if acc is None else acc + t
    return acc


def resize_area(img, nw, nh, Img):
    """See slyce_png.resize_area: area averaging on premultiplied alpha."""
    A = _arr(img).astype(np.float64)
    f = A[..., 3:4] / 255.0
    pre = np.concatenate([A[..., :3] * f, A[..., 3:4]], axis=2)
    tmp = _apply(_sparse(img.w, nw), pre, axis=1)    # columns: (h, nw, 4)
    res = _apply(_sparse(img.h, nh), tmp, axis=0)    # rows:    (nh, nw, 4)
    a = res[..., 3]
    m = a > 0.5
    k = np.where(m, 255.0 / np.where(m, a, 1.0), 0.0)
    out = np.zeros((nh, nw, 4), dtype=np.uint8)
    for c in range(3):
        out[..., c] = np.where(m, np.minimum(255, np.floor(res[..., c] * k + 0.5)), 0)
    out[..., 3] = np.where(m, np.minimum(255, np.floor(a + 0.5)), 0)
    return _img(out, Img)


def _flat(img, bg=(128, 128, 128)):
    A = _arr(img).astype(np.float64)
    a = A[..., 3:4] / 255.0
    return A[..., :3] * a + np.array(bg, dtype=np.float64) * (1 - a)


def mae(a, b):
    """See slyce_imaging.mae."""
    if a.w * a.h == 0:
        return 0.0
    return float(np.abs(_flat(a) - _flat(b)).sum()) / (a.w * a.h * 3.0)


def ssim_luma(a, b):
    """See slyce_imaging.ssim (after its resize): mean SSIM over 8x8 windows, 4 px step."""
    w, h = a.w, a.h
    k = np.array([0.299, 0.587, 0.114])
    la = (_flat(a) * k).sum(axis=2)
    lb = (_flat(b) * k).sum(axis=2)
    c1, c2 = 6.5025, 58.5225
    win = min(8, w, h)
    if win <= 1:
        return 1.0
    step = max(1, win // 2)
    n = win * win
    total, count = 0.0, 0
    from numpy.lib.stride_tricks import sliding_window_view
    wa = sliding_window_view(la, (win, win))[::step, ::step]
    wb = sliding_window_view(lb, (win, win))[::step, ::step]
    if wa.size == 0:
        return 1.0
    ma = wa.mean(axis=(2, 3))
    mb = wb.mean(axis=(2, 3))
    da = wa - ma[..., None, None]
    db = wb - mb[..., None, None]
    va = (da * da).sum(axis=(2, 3)) / (n - 1)
    vb = (db * db).sum(axis=(2, 3)) / (n - 1)
    cov = (da * db).sum(axis=(2, 3)) / (n - 1)
    v = ((2 * ma * mb + c1) * (2 * cov + c2)) / ((ma * ma + mb * mb + c1) * (va + vb + c2))
    total, count = float(v.sum()), v.size
    return total / count if count else 1.0


def unfilter_rows(raw, h, stride, bpp, paeth_row):
    """See slyce_png._unfilter: None/Sub/Up rows vectorised; Average and Paeth rows fall back to the pure loop."""
    out = bytearray(h * stride)
    prev = np.zeros(stride, dtype=np.uint8)
    data = np.frombuffer(raw, dtype=np.uint8)
    pos = 0
    for y in range(h):
        ft = data[pos]
        line = data[pos + 1:pos + 1 + stride]
        pos += stride + 1
        if ft == 0:
            cur = line.copy()
        elif ft == 1:
            cur = (np.cumsum(line.reshape(-1, bpp).astype(np.uint32), axis=0) & 255).astype(np.uint8).reshape(-1)
        elif ft == 2:
            cur = (line.astype(np.uint16) + prev).astype(np.uint8)
        elif ft in (3, 4):
            cur = np.frombuffer(bytes(paeth_row(ft, bytearray(line.tobytes()), bytearray(prev.tobytes()), stride, bpp)), dtype=np.uint8)
        else:
            raise ValueError("bad PNG filter %d" % ft)
        out[y * stride:(y + 1) * stride] = cur.tobytes()
        prev = cur
    return out


# ---------- uniformity and slicing (see slyce_imaging: _px_diff, longest_run, max_difference, is_flat) ----------

def lines(img, axis):
    """The image as int32 lines: axis "y" gives rows (h, w, 4), "x" gives columns (w, h, 4), top to bottom."""
    A = _arr(img).astype(np.int32)
    return A if axis == "y" else A.transpose(1, 0, 2)


def px_diff(P, Q, lenient, faint_alpha, faint_tol):
    """slyce_imaging._px_diff for every pixel of P and Q (int32 arrays ending in RGBA)."""
    d = np.abs(P - Q)
    if not lenient:
        out = d.max(axis=-1)
    else:
        out = np.maximum(d[..., :3].max(axis=-1), d[..., 3] - 2)
        faint = (P[..., 3] <= faint_alpha) & (Q[..., 3] <= faint_alpha)
        if faint.any():
            dc = np.abs(P[..., :3] * P[..., 3:4] - Q[..., :3] * Q[..., 3:4]).max(axis=-1) // 255
            da = d[..., 3]
            out = np.where(faint, np.maximum(dc, np.where(da <= faint_tol, 0, da)), out)
    return np.where((P[..., 3] == 0) & (Q[..., 3] == 0), 0, out)


def longest_run(L, tol, lenient, faint_alpha, faint_tol):
    """slyce_imaging.longest_run over the lines of L: each run's lines are compared with its first line, a
    growing block at a time instead of one by one (the first line that differs ends the run, as before)."""
    n = L.shape[0]
    best = (0, 0)
    start = 1
    while start <= n - 2:
        ref = L[start][None]
        end = start
        step = 4
        while end + 1 <= n - 2:
            hi = min(n - 2, end + step)
            ok = (px_diff(L[end + 1:hi + 1], ref, lenient, faint_alpha, faint_tol) <= tol).all(axis=1)
            if ok.all():
                end = hi
                step *= 2
                continue
            end += int(np.argmin(ok))
            break
        if end - start + 1 > best[1]:
            best = (start, end - start + 1)
        start = end + 1
    return best


def line_step(L, i, j, lenient, faint_alpha, faint_tol):
    """slyce_imaging._line_step(line i, line j)."""
    return int(px_diff(L[i], L[j], lenient, faint_alpha, faint_tol).max(initial=0))


def max_difference(a, b, lenient, faint_alpha, faint_tol):
    """slyce_imaging.max_difference."""
    if a.w * a.h == 0:
        return 0
    return int(px_diff(_arr(a).astype(np.int32), _arr(b).astype(np.int32), lenient, faint_alpha, faint_tol).max())


def is_flat(img, tol, visible_alpha):
    """slyce_imaging.is_flat."""
    A = _arr(img).astype(np.int32).reshape(-1, 4)
    if A.shape[0] == 0 or A[:, 3].max() <= 0:
        return False, None
    best = int(np.argmax(A[:, 3]))          # first pixel with the highest alpha, as the loop picks it
    col = tuple(int(v) for v in A[best])
    V = A[A[:, 3] >= visible_alpha]
    visible = V.shape[0]
    off = int((np.abs(V[:, :3] - np.array(col[:3])) > tol).any(axis=1).sum())
    solid = int((np.abs(V[:, 3] - col[3]) <= tol).sum())
    return (visible > 0 and off <= visible * 0.002 and solid >= visible / 2.0), col


def draw_shape(shape, w, h, radius, col, Img):
    """slyce_imaging.draw_shape: the same coverage formula per pixel centre, in the same operation order."""
    out = np.zeros((h, w, 4), dtype=np.uint8)
    if w <= 0 or h <= 0:
        return _img(out, Img)
    hw, hh = w / 2.0, h / 2.0
    radius = min(radius or 0, hw, hh)
    py, px = np.mgrid[0:h, 0:w].astype(np.float64)
    px += 0.5
    py += 0.5
    with np.errstate(divide="ignore", invalid="ignore"):
        if shape == "ellipse":
            nx, ny = (px - hw) / hw, (py - hh) / hh
            ln = np.sqrt(nx * nx + ny * ny)
            edge = np.where(ln <= 0, -min(hw, hh), (ln - 1) * np.sqrt(nx * nx * hw * hw + ny * ny * hh * hh) / ln)
            cover = np.minimum(1.0, np.maximum(0.0, 0.5 - edge))
        elif shape == "roundedRect" and radius > 0:
            dx = np.maximum(0.0, np.abs(px - hw) - (hw - radius))
            dy = np.maximum(0.0, np.abs(py - hh) - (hh - radius))
            cover = np.minimum(1.0, np.maximum(0.0, radius + 0.5 - np.sqrt(dx * dx + dy * dy)))
        else:
            cover = np.ones((h, w))
    m = cover > 0
    for c in range(3):
        out[..., c] = np.where(m, col[c], 0)
    out[..., 3] = np.where(m, np.round(col[3] * cover), 0).astype(np.uint8)
    return _img(out, Img)


def take(img, idx, axis, Img):
    """The image with its columns (axis "x") or rows (axis "y") picked by idx, in order (collapse / expand)."""
    A = _arr(img)
    return _img(A[:, idx] if axis == "x" else A[idx], Img)


# ---------- shapes, moments, tints, composing, coverage ----------
# Float sums use np.add.accumulate, which adds left to right like the pure loops (np.sum adds pairwise and can
# differ in the last bits), so these give exactly the pure-Python results.

def _seq_sum(v):
    return float(np.add.accumulate(v)[-1]) if v.size else 0.0


def _alpha2d(img):
    return np.frombuffer(bytes(img.px[3::4]), dtype=np.uint8).reshape(img.h, img.w)


def exact_equal(a, b):
    """slyce_dupes._exact_equal."""
    A, B = _arr(a).astype(np.int16).reshape(-1, 4), _arr(b).astype(np.int16).reshape(-1, 4)
    limit = A.shape[0] // 1000
    both_clear = (A[:, 3] == 0) & (B[:, 3] == 0)
    off = (np.abs(A - B) > 2).any(axis=1) & ~both_clear
    return int(off.sum()) <= limit


def row_insets(img, thr):
    """slyce_shapes._row_insets."""
    a = _alpha2d(img)
    w = img.w
    m = a >= thr
    out = []
    any_ = m.any(axis=1)
    left = np.argmax(m, axis=1)
    right = np.argmax(m[:, ::-1], axis=1)
    for y in range(img.h):
        if not any_[y]:
            out.append(None)
            continue
        l, r = int(left[y]), int(right[y])
        out.append((l, r, bool(m[y, l:w - r].all())))
    return out


def _nonzero_alpha(img):
    a = _alpha2d(img)
    ys, xs = np.nonzero(a)            # row-major order, as the loops visit them
    return a[ys, xs].astype(np.float64), xs.astype(np.float64), ys.astype(np.float64)


def moments(img):
    """slyce_imaging.moments."""
    w, h = img.w, img.h
    v, xs, ys = _nonzero_alpha(img)
    f = v / 255.0
    m = _seq_sum(f)
    if m <= 0:
        return 0.0, 0.0, 0.0, 0.0, 0.0
    mx, my = _seq_sum(f * (xs + 0.5)) / m, _seq_sum(f * (ys + 0.5)) / m
    dx = xs + 0.5 - mx
    dy = ys + 0.5 - my
    u20 = _seq_sum(f * dx * dx)
    u02 = _seq_sum(f * dy * dy)
    u11 = _seq_sum(f * dx * dy)
    axis = 0.5 * math.degrees(math.atan2(2 * u11, u20 - u02))
    spread = u20 + u02
    aniso = 0.0 if spread <= 0 else math.sqrt((u20 - u02) ** 2 + 4 * u11 * u11) / spread
    return m, mx - w / 2.0, my - h / 2.0, axis, aniso


def radial_profile(img, ms):
    """slyce_imaging.radial_profile, given moments(img)."""
    m, cx, cy = ms[0], ms[1], ms[2]
    bins = [0.0] * 8
    if m <= 0:
        return bins
    v, xs, ys = _nonzero_alpha(img)
    mx, my = cx + img.w / 2.0, cy + img.h / 2.0
    dx, dy = xs + 0.5 - mx, ys + 0.5 - my
    d2 = dx * dx + dy * dy
    f = v / 255.0
    g = _seq_sum(f * d2)
    radius = max(0.5, math.sqrt(g / m) * 2)
    k = np.minimum(7, np.floor(np.sqrt(d2) / radius * 8)).astype(np.int64)
    share = f / m
    for b in range(8):
        bins[b] = _seq_sum(share[k == b])
    return bins


def tint_for(img, target):
    """slyce_dupes._tint_for."""
    A = _arr(img).astype(np.int32).reshape(-1, 4)
    T = _arr(target).astype(np.int32).reshape(-1, 4)
    vis = A[:, 3] >= 128
    visible = int(vis.sum())
    spread = A[:, :3].max(axis=1) - A[:, :3].min(axis=1)
    coloured = int((vis & (spread > 40)).sum())
    w = A[:, 3] / 255.0
    v = T[:, 3] / 255.0
    ir, ig, ib = (_seq_sum(A[:, c] * w) for c in range(3))
    tr, tg, tb = (_seq_sum(T[:, c] * v) for c in range(3))
    ia, ta = float(A[:, 3].sum()), float(T[:, 3].sum())
    if visible == 0 or coloured > visible / 10 or ia <= 0 or ta <= 0:
        return None
    iw, tw = ia / 255.0, ta / 255.0
    rgb = tuple(int(max(0, min(255, t / tw / max(1.0, i / iw) * 255))) for t, i in ((tr, ir), (tg, ig), (tb, ib)))
    return rgb + (int(max(0, min(255, ta / ia * 255))),)


def tinted(img, t, Img):
    """slyce_dupes._tinted."""
    A = _arr(img).astype(np.int32)
    return _img(A * np.array(t, dtype=np.int32) // 255, Img)


def alpha_over(dst, src, ox, oy):
    """slyce_imaging.alpha_over, in place on dst."""
    x0, y0 = max(0, ox), max(0, oy)
    x1, y1 = min(dst.w, ox + src.w), min(dst.h, oy + src.h)
    if x1 <= x0 or y1 <= y0:
        return
    D = np.frombuffer(dst.px, dtype=np.uint8).reshape(dst.h, dst.w, 4)   # a view: writes go into dst
    S = _arr(src)[y0 - oy:y1 - oy, x0 - ox:x1 - ox]
    R = D[y0:y1, x0:x1]
    sa = S[..., 3].astype(np.float64)
    fa = sa / 255.0
    fd = R[..., 3] / 255.0 * (1 - fa)
    oa = fa + fd
    part = (S[..., 3] > 0) & (S[..., 3] < 255)
    safe = np.where(part, oa, 1.0)
    new = np.empty(R.shape, dtype=np.uint8)
    for c in range(3):
        new[..., c] = np.minimum(255, np.round((S[..., c] * fa + R[..., c] * fd) / safe))
    new[..., 3] = np.minimum(255, np.round(oa * 255))
    new = np.where(part[..., None], new, R)
    new = np.where((S[..., 3] == 255)[..., None], S, new)
    R[...] = new


def covered_fraction(mask, cw, ch, img, x0, y0, visible_alpha):
    """slyce_process.Canvas.covered_fraction (mask: the canvas bytearray, cw x ch, origin already removed)."""
    a = _alpha2d(img)
    vis = a >= visible_alpha
    total = int(vis.sum())
    if not total:
        return 1.0
    M = np.frombuffer(mask, dtype=np.uint8).reshape(ch, cw)
    ys, xs = np.nonzero(vis)
    dx, dy = xs + x0, ys + y0
    inside = (dx >= 0) & (dx < cw) & (dy >= 0) & (dy < ch)
    under = int((~inside).sum()) + int((M[dy[inside], dx[inside]] != 0).sum())
    return under / float(total)


def add_opaque(mask, cw, ch, img, x0, y0, opaque_alpha):
    """slyce_process.Canvas.add: marks the opaque pixels on the canvas mask (a bytearray, written in place)."""
    a = _alpha2d(img)
    ys, xs = np.nonzero(a >= opaque_alpha)
    dx, dy = xs + x0, ys + y0
    ok = (dx >= 0) & (dx < cw) & (dy >= 0) & (dy < ch)
    M = np.frombuffer(mask, dtype=np.uint8).reshape(ch, cw)
    M[dy[ok], dx[ok]] = 1


def gradient_fill(w, h, fx, fy, mask, mx, my, colour_at, vertical, Img):
    """slyce_shapes.rebuild_gradient_box's fill: colour_at(d) gives (r, g, b, a) for a pixel centre at document
    coordinate d (y when vertical, else x), computed once per line by the same pure function."""
    out = np.zeros((h, w, 4), dtype=np.uint8)
    dys = [fy + y + 0.5 for y in range(h)]
    dxs = [fx + x + 0.5 for x in range(w)]
    my_ = np.array([int(math.floor(d - my)) for d in dys], dtype=np.int64)
    mx_ = np.array([int(math.floor(d - mx)) for d in dxs], dtype=np.int64)
    oky = (my_ >= 0) & (my_ < mask.h)
    okx = (mx_ >= 0) & (mx_ < mask.w)
    if not oky.any() or not okx.any():
        return _img(out, Img)
    M = _alpha2d(mask)
    cov = M[np.clip(my_, 0, mask.h - 1)][:, np.clip(mx_, 0, mask.w - 1)].astype(np.int64)
    cov = np.where(oky[:, None] & okx[None, :], cov, 0)
    on = cov > 0
    if vertical:
        cols = [colour_at(d) if oky[y] else (0, 0, 0, 0) for y, d in enumerate(dys)]
        C = np.array(cols, dtype=np.int64)[:, None, :]
    else:
        cols = [colour_at(d) if okx[x] else (0, 0, 0, 0) for x, d in enumerate(dxs)]
        C = np.array(cols, dtype=np.int64)[None, :, :]
    C = np.broadcast_to(C, (h, w, 4))
    for c in range(3):
        out[..., c] = np.where(on, C[..., c], 0)
    out[..., 3] = np.where(on, np.round(C[..., 3] * cov / 255.0), 0)
    return _img(out, Img)
