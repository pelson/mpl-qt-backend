import matplotlib.backend_bases as backend_bases
import numpy as np


import math
import threading
import zlib

from PyQt6 import QtCore, QtGui, sip


def _polygon_from_verts(verts):
    """Build a QPolygonF whose points are the rows of `verts` (float64, (N,2)).

    Rather than N Python-level QPointF allocations, allocate a QPolygonF of
    the right size and memcpy the numpy buffer straight into its internal
    storage. QPolygonF is a QVector<QPointF>, QPointF is `{double x, double
    y}`, so its memory layout is exactly the same as an (N, 2) float64
    array. This was measured at ~300x faster than the list-comp form on
    2000-pt polylines and dominates the many-lines workload.
    """
    n = verts.shape[0]
    # PyQt6's QPolygonF no longer exposes the int-arg constructor, but the
    # underlying QList<QPointF> supports resize(), which preallocates the
    # backing storage we then memcpy into. Same net effect as the old
    # QPolygonF(n) form.
    poly = QtGui.QPolygonF()
    poly.resize(n)
    buf = sip.voidptr(int(poly.data()), 16 * n, True)
    view = np.frombuffer(buf, dtype=np.float64).reshape(n, 2)
    view[:] = verts
    return poly


class RegionImage(np.ndarray):
    def __new__(cls, *, array, bounds):
        obj = np.asarray(array).view(cls)
        obj._bounds = bounds
        return obj

    def __array_finalize__(self, obj):
        if obj is None:
            return
        self._bounds = getattr(obj, "_bounds", None)

    def get_bounds(self):
        return self._bounds


import numpy as np


class MyRenderer(backend_bases.RendererBase):
    def __init__(self, width, height, dpi):
        self.dpi = dpi
        # Renderer-local polygon cache. Keyed on (Line2D._geom_hash,
        # subslice). Values are QPolygonF objects. Discarded on renderer
        # replacement (resize); the resize path pays a full redraw cost
        # by design, keeping the abstraction clean.
        self._polygon_cache = {}
        # Lock protecting cache mutation (insert + evict). Reads are safe
        # under the GIL without the lock.
        self._polygon_cache_lock = threading.Lock()
        self._height = height
        self._width = width
        self.shape = (int(width), int(height))
        self.canvas = QtGui.QPixmap(*self.shape)
        self.painter = QtGui.QPainter(self.canvas)
        self.y_inversion = QtGui.QTransform()
        self.y_inversion.scale(1.0, -1.0)
        self.y_inversion.translate(0, -int(self._height))
        self.painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, on=True)

        super().__init__()

    def __del__(self):
        # Make sure we clear self.painter properly.
        self.painter.end()
        self.painter = self.canvas = None

    def points_to_pixels(self, points):
        # matplotlib expresses marker sizes, line widths and font sizes in
        # typographic points. The RendererBase default returns points
        # unchanged, which is only correct at 72 dpi. Without this override,
        # markers render at 72/dpi of their intended pixel size.
        return points * self.dpi / 72.0

    def _watermark(self):
        import matplotlib.font_manager as font_manager

        font_prop = font_manager.FontProperties(size=7)
        gc = self.new_gc()
        gc.set_foreground((0.25, 0.25, 0.25))
        self.draw_text(gc, self._width - 45, -10, "Qt Renderer", font_prop, 45)

    def close_group(self, name):
        if name == "figure":
            # Add a watermark.
            self._watermark()
        return super().close_group(name)

    def copy_from_bbox(self, bbox):
        fudge = 10
        fudge = 0
        width, height = int(bbox.width), int(bbox.height) + fudge
        bounds = int(bbox.x0), int(bbox.y0) + fudge, width, height
        # print('Copy:', bounds)
        arr = self.canvas.copy(*bounds)
        r = arr.toImage()
        b = r.bits()
        # Qt5's default pixmap format is Format_ARGB32 (enum value 5); Qt6's is
        # Format_ARGB32_Premultiplied (value 6) on some platforms and
        # Format_RGB32 (4) on others. All three are 32bpp so the byte
        # arithmetic below stays valid.
        assert r.format() in (
            QtGui.QImage.Format.Format_RGB32,
            QtGui.QImage.Format.Format_ARGB32,
            QtGui.QImage.Format.Format_ARGB32_Premultiplied,
        ), r.format()
        # Two things trip us up here and both must be handled:
        #   1. Row padding: QImage aligns rows to a platform-dependent
        #      boundary (often 16 bytes for SIMD), so bytesPerLine() can be
        #      larger than width*4. Reshaping with the wrong stride causes
        #      the diagonal-shear artefact on resize.
        #   2. Truncated copy: QPixmap.copy(rect) can return a pixmap
        #      smaller than the requested rect when the rect extends past
        #      the canvas edge (which happens during resize while a
        #      still-pending redraw hasn't yet grown the canvas). We must
        #      use the returned QImage's actual dimensions, not the
        #      requested width/height, or the final reshape fails.
        actual_w = r.width()
        actual_h = r.height()
        stride = r.bytesPerLine()
        b.setsize(stride * actual_h)
        raw = np.asarray(b, dtype=np.uint8).reshape(actual_h, stride)
        arr = raw[:, : actual_w * 4].reshape(actual_h, actual_w, 4).copy()
        # Report the bounds we actually captured (may be smaller than what
        # the caller asked for on a resize race).
        bounds = (bounds[0], bounds[1], actual_w, actual_h)
        region = RegionImage(array=arr, bounds=bounds)
        return region

    def restore_region(self, region, bbox=None, xy=None):
        # region is an image, aquired from copy_from_bounds.

        # bbox and xy not needed in the core of matplotlib, but has been used in other
        # places, such as
        # https://discourse.matplotlib.org/t/method-to-add-transparency-to-a-saved-bufferregion/23121.
        assert bbox is None and xy is None, "bbox and xy not supported in this renderer"

        self.painter.fillRect(
            *region.get_bounds(), QtGui.QBrush(QtCore.Qt.BrushStyle.SolidPattern)
        )

        im = region

        height, width = im.shape[:2]
        qimg = QtGui.QImage(im, width, height, QtGui.QImage.Format.Format_ARGB32)
        assert not qimg.isNull()
        x0, y0, _, _ = region.get_bounds()

        print("BOUNDS", region.get_bounds())
        qimg = qimg.mirrored(horizontal=False, vertical=False)
        # y = self._height - height - 0 - y
        domain = QtCore.QRectF(x0, y0 - self._height - height, width, height)
        domain = QtCore.QRectF(*region.get_bounds())
        # self.setup_clipping(gc)
        self.painter.drawImage(domain, qimg)
        # self.painter.setClipping(False)
        return

    def clear(self):
        self.painter.eraseRect(0, 0, int(self._width), int(self._height))

    def _q_painter_path(self, path, transform):
        # Fast path for pure polylines: use `path.cleaned` to bulk-produce the
        # already-simplified/clipped vertices and codes in C, then hand the
        # subpaths to Qt as QPolygonF objects. Avoids the Python-per-segment
        # cost of iter_segments for the dominant line-plot case.
        if path.codes is None and path.vertices.shape[0] >= 2:
            # Simple, common case: implicit polyline over path.vertices.
            cleaned = path.cleaned(
                transform=transform,
                remove_nans=True,
                clip=None,
                simplify=path.should_simplify,
                curves=False,
            )
            verts = cleaned.vertices
            codes = cleaned.codes
            # `cleaned` appends a trailing STOP; drop it.
            if codes is not None and codes[-1] == path.STOP:
                verts = verts[:-1]
                codes = codes[:-1]
            if verts.shape[0] >= 2:
                verts[:, 1] = int(self._height) - verts[:, 1]
                qpath = QtGui.QPainterPath()
                # Split into subpaths on each MOVETO (there may be several
                # after clipping); each becomes one addPolygon call.
                if codes is None:
                    starts = [0]
                else:
                    starts = np.flatnonzero(codes == path.MOVETO).tolist()
                    if not starts:
                        starts = [0]
                starts.append(len(verts))
                for a, b in zip(starts, starts[1:]):
                    if b - a < 2:
                        continue
                    sub = np.ascontiguousarray(verts[a:b], dtype=np.float64)
                    qpath.moveTo(sub[0, 0], sub[0, 1])
                    qpath.addPolygon(_polygon_from_verts(sub))
                return qpath

        qpath = QtGui.QPainterPath()
        for verts, code in path.iter_segments(transform):
            verts[1::2] = int(self._height) - verts[1::2]
            # print('verts:', verts)
            if code == path.MOVETO:
                # print('code:', code, verts)
                qpath.moveTo(*verts)
            elif code == path.LINETO:
                # print('code:', code, verts)
                qpath.lineTo(*verts)
            elif code == path.CLOSEPOLY:
                # qpath.lineTo(*verts)
                # Ignore the vert (todo: Is this safe?)
                qpath.closeSubpath()
                # Perhaps this should be pnt.fillPath(path, Qt.black) style here. We don't need the path to get big...
                pass
            elif code == path.CURVE3:
                # 2 verts. TODO
                # print('v:', verts)
                qpath.quadTo(
                    QtCore.QPointF(*verts[0:2]),
                    QtCore.QPointF(*verts[2:]),
                )
            elif code == path.CURVE4:
                # print('VERTS:', verts)
                qpath.cubicTo(
                    QtCore.QPointF(*verts[0:2]),
                    QtCore.QPointF(*verts[2:4]),
                    QtCore.QPointF(*verts[4:]),
                )
            else:
                raise NotImplementedError(f"Code {code} not handled for path")
        return qpath

    def setup_clipping(self, gc):
        clip_path, clip_p_transform = gc.get_clip_path()
        clip_rect = gc.get_clip_rectangle()
        if clip_rect is not None and clip_path is not None:
            clip_rect = None
            # TODO: Warn that we have both a rect and a path, and we can't do both.

        if clip_path is not None:
            qpth = self._q_painter_path(clip_path, clip_p_transform)
            self.painter.setClipPath(qpth)
        elif clip_rect is not None:
            # clip_rect is in matplotlib coords (y-up, origin bottom-left).
            # The QPainter target is y-down (origin top-left), so the Qt clip
            # rect's top-y is `self._height - clip_rect.y1`. Without this
            # flip the clip band sits in the wrong vertical slot and markers
            # can render outside the axes on animation.
            c_x = clip_rect.x0
            c_y = int(self._height) - clip_rect.y1
            c_width = clip_rect.width
            c_height = clip_rect.height
            self.painter.setClipRect(
                QtCore.QRectF(c_x, c_y, c_width, c_height),
            )
        # User must remember to disable clipping again after drawing.

    # Above this vertex count, we prefer to cache a *simplified* polygon in
    # scaled-data (device-linear) coords rather than raw data coords, since
    # sending N vertices to Qt is proportional in cost and simplification
    # can drop N by 10-100x for dense signals. Below this, the raw data-
    # coord cache is fine and avoids paying for path.cleaned() on every
    # zoom step.
    _SIMPLIFY_THRESHOLD = 500

    def _cache_evict_if_full(self):
        # Caller must hold self._polygon_cache_lock.
        cache = self._polygon_cache
        if len(cache) >= 20000:
            for k in list(cache)[: len(cache) // 2]:
                del cache[k]

    def prebuild_line_polygon(self, line, mpl_affine_matrix):
        """Build the tier-2 simplified polygon for `line` at the given
        3x3 affine matrix and insert it into the cache. Safe to call from
        a worker thread: path.cleaned releases the GIL for its C loop
        (matplotlib >= our patch), so multiple workers scale across
        cores.
        """
        xy = line._xy
        if xy is None or xy.size == 0:
            return
        h = getattr(line, "_geom_hash", None)
        if h is None:
            h = zlib.crc32(memoryview(xy).cast("B"))
            line._geom_hash = h

        subslice = None
        if line._subslice and line.axes is not None:
            try:
                x0, x1 = line.axes.get_xbound()
                i0 = line._x_filled.searchsorted(x0, "left")
                i1 = line._x_filled.searchsorted(x1, "right")
                subslice = (max(i0 - 1, 0), i1 + 1)
            except Exception:
                subslice = None

        m = mpl_affine_matrix
        if abs(m[0, 1]) > 1e-6 * (abs(m[0, 0]) + 1) or abs(m[1, 0]) > 1e-6 * (
            abs(m[1, 1]) + 1
        ):
            return
        sx, sy = float(m[0, 0]), float(m[1, 1])
        if sx == 0.0 or sy == 0.0:
            return
        q = self._SCALE_LOG2_QUANTUM
        bx = round(math.log2(abs(sx)) / q)
        by = round(math.log2(abs(sy)) / q)
        cx = math.copysign(2.0 ** (bx * q), sx)
        cy = math.copysign(2.0 ** (by * q), sy)

        base_key = (h, subslice)
        key = ("sim", bx, by, math.copysign(1.0, sx), math.copysign(1.0, sy)) + base_key
        if key in self._polygon_cache:
            return

        from matplotlib.path import Path
        from matplotlib.transforms import Affine2D

        if subslice is not None:
            src_path = Path(xy[subslice[0] : subslice[1]])
        else:
            src_path = line._path

        linear = Affine2D()
        linear.set_matrix(
            np.array(
                [
                    [cx, 0.0, 0.0],
                    [0.0, cy, 0.0],
                    [0.0, 0.0, 1.0],
                ]
            )
        )
        cleaned = src_path.cleaned(
            transform=linear,
            remove_nans=True,
            clip=None,
            simplify=True,
            curves=False,
        )
        verts = cleaned.vertices
        codes = cleaned.codes
        if codes is not None and codes[-1] == cleaned.STOP:
            verts = verts[:-1]
        if verts.shape[0] < 2:
            return
        poly = _polygon_from_verts(np.ascontiguousarray(verts, dtype=np.float64))
        with self._polygon_cache_lock:
            self._cache_evict_if_full()
            self._polygon_cache[key] = poly

    def _line_key(self, path):
        h = getattr(path, "_geom_hash", None)
        if h is not None:
            return (h, getattr(path, "_subslice", None)), True
        return (zlib.crc32(memoryview(path.vertices).cast("B")),), False

    def _cached_polygon(self, path):
        # Tier 1: raw data-coord cache. Value is a QPolygonF whose vertex
        # coords match `path.vertices` directly. The QPainter transform
        # handles the whole affine on draw. Used for low-vertex paths and
        # non-Line2D fallbacks.
        key = ("raw",) + self._line_key(path)[0]
        cache = self._polygon_cache
        poly = cache.get(key)
        if poly is None:
            poly = _polygon_from_verts(
                np.ascontiguousarray(path.vertices, dtype=np.float64)
            )
            with self._polygon_cache_lock:
                self._cache_evict_if_full()
                cache[key] = poly
        return poly

    # log2 bucket granularity for the simplified-cache scale key.
    # 0.25 means one bucket per ~1.19x scale change, so a zoom of up to
    # ~19% reuses the previously simplified polygon (the QPainter then
    # applies the delta scale, so visual output is correct; the
    # simplification threshold is only ~19% off ideal, which is
    # invisible). Smaller values narrow the bucket and rebuild more often
    # but track simplification more precisely.
    _SCALE_LOG2_QUANTUM = 0.25

    def _cached_simplified_polygon(self, path, transform, matrix=None):
        # Tier 2: simplified polygon in "canonical device-linear" coords.
        # Bake a QUANTIZED linear affine into the polygon (canonical for
        # the current scale bucket), run matplotlib's line simplification
        # against it, and store the QPolygonF. On draw, the QPainter
        # applies the delta scale between the canonical and current
        # scales + translation + y-flip.
        #
        # Keying on the bucketed linear signature means:
        #   - pan: linear unchanged -> hit.
        #   - zoom by less than the bucket size (~19%): same bucket -> hit,
        #     QPainter scales the delta, simplification is a hair stale
        #     but visually indistinguishable.
        #   - larger zoom: new bucket -> miss, rebuild.
        m = matrix if matrix is not None else transform.get_matrix()
        # Only take this path when the affine is (near-)axis-aligned; a
        # significant off-diagonal (rotation/shear) would need a richer
        # bucketing scheme.
        if abs(m[0, 1]) > 1e-6 * (abs(m[0, 0]) + 1) or abs(m[1, 0]) > 1e-6 * (
            abs(m[1, 1]) + 1
        ):
            return None, None

        sx, sy = float(m[0, 0]), float(m[1, 1])
        if sx == 0.0 or sy == 0.0:
            return None, None
        # Bucket each axis independently in log2 space.
        q = self._SCALE_LOG2_QUANTUM
        bx = round(math.log2(abs(sx)) / q)
        by = round(math.log2(abs(sy)) / q)
        # Canonical scales for this bucket. Preserve the sign of the
        # actual scale so orientation is retained.
        cx = math.copysign(2.0 ** (bx * q), sx)
        cy = math.copysign(2.0 ** (by * q), sy)

        base_key, _ = self._line_key(path)
        key = ("sim", bx, by, math.copysign(1.0, sx), math.copysign(1.0, sy)) + base_key

        cache = self._polygon_cache
        poly = cache.get(key)
        if poly is None:
            # Simplify against the canonical linear transform for this
            # bucket. Result is in canonical-device coords (still mpl y-up
            # convention).
            from matplotlib.transforms import Affine2D

            linear = Affine2D()
            linear.set_matrix(
                np.array(
                    [
                        [cx, 0.0, 0.0],
                        [0.0, cy, 0.0],
                        [0.0, 0.0, 1.0],
                    ]
                )
            )
            cleaned = path.cleaned(
                transform=linear,
                remove_nans=True,
                clip=None,
                simplify=True,
                curves=False,
            )
            verts = cleaned.vertices
            codes = cleaned.codes
            if codes is not None and codes[-1] == path.STOP:
                verts = verts[:-1]
            if verts.shape[0] < 2:
                return None, None
            poly = _polygon_from_verts(np.ascontiguousarray(verts, dtype=np.float64))
            with self._polygon_cache_lock:
                self._cache_evict_if_full()
                cache[key] = poly
        return poly, (cx, cy)

    def _mpl_transform_to_qt(self, transform, matrix=None):
        # Convert an mpl affine to a QTransform that also flips y so the
        # painter target's y-down system lines up with mpl's y-up.
        # QTransform elements: (m11, m12, m21, m22, dx, dy).
        m = matrix if matrix is not None else transform.get_matrix()
        return QtGui.QTransform(
            m[0, 0],
            -m[1, 0],
            m[0, 1],
            -m[1, 1],
            m[0, 2],
            int(self._height) - m[1, 2],
        )

    def draw_path(self, gc, path, transform, rgbFace=None):
        # Fast interactive path: cache the polygon in data coords once, and
        # let QPainter do the affine per draw. On pan/zoom / any redraw
        # where the mpl Path object hasn't been replaced this reduces per-
        # line work to: cache lookup + setTransform + drawPolyline.
        # Confine to unfilled pure polylines to keep clipping and fill
        # semantics unchanged from the slow path.
        if rgbFace is None and path.codes is None and path.vertices.shape[0] >= 2:
            painter = self.painter
            lw = gc.get_linewidth()
            if lw <= 0.0:
                return

            # Fetch the affine matrix once and thread it through the
            # helpers below; each get_matrix() call goes through the mpl
            # transform stack (get_affine) and is not cheap on a
            # many-lines workload.
            m = transform.get_matrix()

            # For dense polylines that mpl wants simplified, use tier 2
            # (simplified device-linear cache). For everything else, use
            # tier 1 (raw data-coord cache).
            poly = None
            qt_transform = None
            if (
                path.should_simplify
                and path.vertices.shape[0] > self._SIMPLIFY_THRESHOLD
            ):
                poly, canonical = self._cached_simplified_polygon(
                    path, transform, matrix=m
                )
                if poly is not None:
                    # Cached polygon is in canonical-device coords (mpl y-up).
                    # For axis-aligned (m01=m10=0) the final device transform
                    # is: scale by (sx/cx, sy/cy), translate, y-flip.
                    cx, cy = canonical
                    qt_transform = QtGui.QTransform(
                        m[0, 0] / cx,
                        0.0,
                        0.0,
                        -m[1, 1] / cy,
                        m[0, 2],
                        int(self._height) - m[1, 2],
                    )

            if poly is None:
                poly = self._cached_polygon(path)
                qt_transform = self._mpl_transform_to_qt(transform, matrix=m)

            painter.save()
            # Clip must be set in *device* coordinates. Set clipping BEFORE
            # applying the data->device transform, so it stays interpreted
            # in device coords (mpl already gives us the clip rect in
            # device coords).
            self.setup_clipping(gc)
            painter.setTransform(qt_transform, combine=True)
            # Cosmetic pen: stroke width stays in device pixels regardless
            # of the painter transform, which is what mpl users expect for
            # a linewidth (it should not scale with zoom).
            pen = QtGui.QPen(
                self._rgb_to_qcolor(gc.get_rgb()),
                lw,
                QtCore.Qt.PenStyle.SolidLine,
                QtCore.Qt.PenCapStyle.FlatCap,
                QtCore.Qt.PenJoinStyle.MiterJoin,
            )
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawPolyline(poly)
            painter.restore()
            return

        qpath = self._q_painter_path(path, transform)
        qpath.setFillRule(QtCore.Qt.FillRule.WindingFill)

        self.setup_clipping(gc)

        lw = gc.get_linewidth()
        if lw > 0.0:
            color = self._rgb_to_qcolor(gc.get_rgb())
            self.painter.setPen(
                QtGui.QPen(
                    QtGui.QColor(color),
                    lw,
                    QtCore.Qt.PenStyle.SolidLine,
                    QtCore.Qt.PenCapStyle.FlatCap,
                    QtCore.Qt.PenJoinStyle.MiterJoin,
                )
            )
            self.painter.drawPath(qpath)
            self.painter.setPen(QtCore.Qt.PenStyle.NoPen)

        if rgbFace is not None:
            color = self._rgb_to_qcolor(rgbFace)
            self.painter.setBrush(
                QtGui.QBrush(
                    color,
                )
            )
            self.painter.drawPath(qpath)
            self.painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)

        self.painter.setClipping(False)

    def _q_marker_path(self, marker_path, marker_trans):
        # Build a QPainterPath for a marker in Qt-local coords (relative to
        # the marker centre). The only coord-system detail vs the canvas is
        # that Qt's y grows down, so we negate y directly (no self._height
        # offset, because this path will be placed by translating to each
        # marker location).
        qpath = QtGui.QPainterPath()
        for verts, code in marker_path.iter_segments(marker_trans, simplify=False):
            verts = verts.copy()
            verts[1::2] = -verts[1::2]
            if code == marker_path.MOVETO:
                qpath.moveTo(*verts)
            elif code == marker_path.LINETO:
                qpath.lineTo(*verts)
            elif code == marker_path.CLOSEPOLY:
                qpath.closeSubpath()
            elif code == marker_path.CURVE3:
                qpath.quadTo(
                    QtCore.QPointF(*verts[0:2]),
                    QtCore.QPointF(*verts[2:]),
                )
            elif code == marker_path.CURVE4:
                qpath.cubicTo(
                    QtCore.QPointF(*verts[0:2]),
                    QtCore.QPointF(*verts[2:4]),
                    QtCore.QPointF(*verts[4:]),
                )
            else:
                raise NotImplementedError(f"Code {code} not handled for marker path")
        qpath.setFillRule(QtCore.Qt.FillRule.WindingFill)
        return qpath

    def _rasterize_marker(self, marker_qpath, pen, brush):
        # Rasterise the marker path once into a small QPixmap. Returns the
        # pixmap plus the (ox, oy) offset from a marker location to the
        # top-left of where the pixmap should be stamped, so that the marker
        # origin lands exactly on the location.
        bounds = marker_qpath.boundingRect()
        lw = pen.widthF() if isinstance(pen, QtGui.QPen) else 0.0
        # Pad for stroke halo + antialiasing overshoot.
        pad = int(np.ceil(lw / 2.0 + 1.0))
        w = int(np.ceil(bounds.width())) + 2 * pad
        h = int(np.ceil(bounds.height())) + 2 * pad
        if w <= 0 or h <= 0:
            return None, 0.0, 0.0
        pm = QtGui.QPixmap(w, h)
        pm.fill(QtCore.Qt.GlobalColor.transparent)
        p = QtGui.QPainter(pm)
        try:
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
            # Place the marker's local origin so that its bbox sits `pad`
            # pixels in from the top-left of the pixmap.
            p.translate(pad - bounds.x(), pad - bounds.y())
            p.setPen(pen)
            p.setBrush(brush)
            p.drawPath(marker_qpath)
        finally:
            p.end()
        # A marker at canvas location (x, y) is drawn by stamping the pixmap
        # at (x + ox, y + oy) so that the marker's local origin coincides
        # with (x, y).
        ox = bounds.x() - pad
        oy = bounds.y() - pad
        return pm, ox, oy

    def draw_markers(self, gc, marker_path, marker_trans, path, trans, rgbFace=None):
        # Rasterise the marker into a tiny QPixmap once, then stamp it at
        # every location. This is how AGG stays fast for large N: the marker
        # glyph is drawn only once regardless of marker count.
        marker_qpath = self._q_marker_path(marker_path, marker_trans)

        # Bulk-compute marker locations.
        if path.codes is None:
            pts = trans.transform(path.vertices)
            finite = np.isfinite(pts).all(axis=1)
            if not finite.all():
                pts = pts[finite]
        else:
            pts = np.array(
                [
                    v[-2:]
                    for v, _ in path.iter_segments(trans, simplify=False)
                    if len(v)
                ],
                dtype=np.float64,
            )
            if pts.size == 0:
                pts = pts.reshape(0, 2)

        if pts.shape[0] == 0:
            return

        pts[:, 1] = int(self._height) - pts[:, 1]

        lw = gc.get_linewidth()
        edge_pen = QtCore.Qt.PenStyle.NoPen
        if lw > 0.0:
            edge_pen = QtGui.QPen(
                self._rgb_to_qcolor(gc.get_rgb()),
                lw,
                QtCore.Qt.PenStyle.SolidLine,
                QtCore.Qt.PenCapStyle.FlatCap,
                QtCore.Qt.PenJoinStyle.MiterJoin,
            )
        brush = QtCore.Qt.BrushStyle.NoBrush
        if rgbFace is not None:
            brush = QtGui.QBrush(self._rgb_to_qcolor(rgbFace))

        stamp, ox, oy = self._rasterize_marker(marker_qpath, edge_pen, brush)
        if stamp is None:
            return

        self.setup_clipping(gc)
        painter = self.painter
        # Hot loop: one drawPixmap per marker location. We round to integer
        # coords once, in bulk, so Qt's raster engine takes its fast integer
        # blit path instead of the sub-pixel path. QPainter.drawPixmapFragments
        # was tried here and was slower: it still requires a
        # PixmapFragment.create() Python call per point, and its per-fragment
        # code path is fatter (supports scale/rotation/opacity).
        # Convert to Python int lists in bulk so the hot loop marshals
        # native ints (not numpy scalars, not QPoint objects) into Qt.
        ipts = np.rint(pts).astype(np.int32)
        xs = (ipts[:, 0] + int(round(ox))).tolist()
        ys = (ipts[:, 1] + int(round(oy))).tolist()
        draw = painter.drawPixmap
        for x, y in zip(xs, ys):
            draw(x, y, stamp)
        painter.setClipping(False)

    def _rgb_to_qcolor(self, rgba):
        # Not clear why, but RGB in QColor is in BGR (despite the method name).
        # I can't find any literature why this would be the case though :(
        bgra = tuple(rgba[2::-1]) + (rgba[3],)
        return QtGui.QColor.fromRgbF(*bgra)

    def draw_text(
        self,
        gc,
        x,
        y,
        s,
        prop,
        angle,
        ismath=False,
        mtext=None,
    ):
        if ismath:
            return self._draw_text_as_path(gc, x, y, s, prop, angle, ismath=ismath)

        color = self._rgb_to_qcolor(gc.get_rgb())
        y = y + self._height
        # from pprint import pprint
        # pprint([s, ismath, mtext, prop.__dict__])

        qfont = QtGui.QFont(prop.get_family()[0], int(prop.get_size_in_points()))
        weight = prop.get_weight()
        qt_weights = {
            "light": QtGui.QFont.Weight.Thin,
            "normal": QtGui.QFont.Weight.Normal,
            "regular": QtGui.QFont.Weight.Normal,
            "book": QtGui.QFont.Weight.Normal,
            "medium": QtGui.QFont.Weight.Medium,
            "roman": QtGui.QFont.Weight.Normal,
            "semibold": QtGui.QFont.Weight.DemiBold,
            "demibold": QtGui.QFont.Weight.DemiBold,
            "demi": QtGui.QFont.Weight.DemiBold,
            "bold": QtGui.QFont.Weight.Bold,
            "heavy": QtGui.QFont.Weight.ExtraBold,
            "extra bold": QtGui.QFont.Weight.ExtraBold,
            "black": QtGui.QFont.Weight.Black,
        }
        weight = qt_weights.get(weight, weight)
        qfont.setWeight(weight)

        self.painter.setFont(qfont)
        self.painter.setPen(
            QtGui.QPen(
                color,
                gc.get_linewidth(),
                QtCore.Qt.PenStyle.SolidLine,
                QtCore.Qt.PenCapStyle.FlatCap,
                QtCore.Qt.PenJoinStyle.MiterJoin,
            )
        )

        if angle:
            self.painter.translate(int(x), int(y))
            self.painter.rotate(-angle)

            self.painter.drawText(0, 0, s)
            # Undo the transform
            self.painter.rotate(angle)
            self.painter.translate(-int(x), -int(y))
        else:
            self.painter.drawText(int(x), int(y), s)

    def draw_image(
        self,
        gc,
        x,
        y,
        im,
        transform=None,
    ) -> None:
        height, width = im.shape[:2]
        qimg = QtGui.QImage(im, width, height, QtGui.QImage.Format.Format_ARGB32)
        assert not qimg.isNull()
        qimg = qimg.mirrored(horizontal=False, vertical=True)
        y = self._height - height - 0 - y
        domain = QtCore.QRectF(x, y, width, height)
        self.setup_clipping(gc)
        self.painter.drawImage(domain, qimg)
        self.painter.setClipping(False)
