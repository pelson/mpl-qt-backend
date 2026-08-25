import zlib
from contextlib import nullcontext


from matplotlib.backend_bases import FigureCanvasBase
from matplotlib.lines import Line2D


from renderer_qt import MyRenderer


# --- Runtime patch of matplotlib.lines.Line2D --------------------------------
# On every geometry change, compute a CRC32 of the resulting vertex bytes
# and stash it on the Line2D as `_geom_hash`. It's a content hash, not a
# monotonic counter: identical geometry yields the same value, so any
# backend keying a cache on it gets:
#   - unchanged data -> hit (no hashing on the draw path itself)
#   - in-place set_ydata -> new hash -> miss -> rebuild
#   - cyclic data (A -> B -> A) -> A rehits on return
#
# Also stash the source Line2D on the transformed path in Line2D.draw so
# a downstream renderer can walk back from the path handed to draw_path,
# without any identity heuristic.
if not getattr(Line2D, "_geom_hash_patched", False):
    # Only patch `recache` — set_ydata/set_xdata/set_data all just set
    # _invalidx/_invalidy and defer the rebuild to the next draw's
    # recache(). Hooking there catches every geometry change, including
    # direct writes to _xorig/_yorig, in exactly one place.
    _orig_recache = Line2D.recache

    def _recache_and_hash(self, *args, **kwargs):
        r = _orig_recache(self, *args, **kwargs)
        v = getattr(self, "_xy", None)
        if v is not None and v.size:
            # ~7us per 2000-pt line; runs at most once per geometry change.
            self._geom_hash = zlib.crc32(memoryview(v).cast("B"))
        return r

    Line2D.recache = _recache_and_hash

    # Hook `_transform_path` — the internal method mpl calls at the start
    # of Line2D.draw and to which the current subslice is passed. That
    # gives us the subslice bounds without re-implementing the
    # searchsorted logic ourselves, and it's the same place mpl builds
    # the TransformedPath the backend will see.
    _orig_transform_path = Line2D._transform_path

    def _transform_path_stash(self, subslice=None):
        r = _orig_transform_path(self, subslice)
        tp = self._transformed_path
        if tp is not None:
            # Force _revalidate so tp._transformed_path (the Path handed
            # to renderer.draw_path) exists, then annotate that inner
            # Path. Annotating tp alone isn't enough because draw_path
            # receives the inner Path, not the TransformedPath.
            try:
                tpath, _ = tp.get_transformed_path_and_affine()
            except Exception:
                tpath = None
            subslice_pair = (
                (subslice.start, subslice.stop) if subslice is not None else None
            )
            for obj in (tp, tpath):
                if obj is None:
                    continue
                obj._line_ref = self
                obj._geom_hash = getattr(self, "_geom_hash", 0)
                obj._subslice = subslice_pair
        return r

    Line2D._transform_path = _transform_path_stash

    # Line2D.draw only calls _transform_path when subslice is active.
    # Wrap draw to also ensure the annotation exists in the non-subslice
    # case (where _transform_path is triggered lazily via
    # _get_transformed_path).
    _orig_draw = Line2D.draw

    def _draw_annotate(self, renderer):
        # Force _get_transformed_path so our hook fires, then annotate
        # the TransformedPath the backend will actually receive.
        tp = self._get_transformed_path()
        try:
            tpath, _ = tp.get_transformed_path_and_affine()
            tpath._line_ref = self
            tpath._geom_hash = getattr(self, "_geom_hash", 0)
            # subslice attribute may have been set by our _transform_path
            # hook; carry it through, else mark as None.
            if not hasattr(tpath, "_subslice"):
                tpath._subslice = None
        except Exception:
            pass
        return _orig_draw(self, renderer)

    Line2D.draw = _draw_annotate
    Line2D._geom_hash_patched = True


class FigureCanvas_QtRenderer(FigureCanvasBase):
    _lastKey = None  # Overwritten per-instance on the first draw.

    def copy_from_bbox(self, bbox):
        renderer = self.get_renderer()
        return renderer.copy_from_bbox(bbox)

    def restore_region(self, region, bbox=None, xy=None):
        renderer = self.get_renderer()
        return renderer.restore_region(region, bbox, xy)

    def draw(self):
        # When running from a qt renderer, is it convenient if renderer is just
        # another QWidget, and we declare it as a child?

        # docstring inherited
        self.renderer = self.get_renderer()
        self.renderer.clear()
        # Acquire a lock on the shared font cache.
        with self.toolbar._wait_cursor_for_draw_cm() if self.toolbar else nullcontext():
            self.figure.draw(self.renderer)
            # A GUI class may be need to update a window using this draw, so
            # don't forget to call the superclass.
            super().draw()

    def get_renderer(self):
        w, h = self.figure.bbox.size
        key = w, h, self.figure.dpi
        reuse_renderer = self._lastKey == key
        if not reuse_renderer:
            self.renderer = MyRenderer(w, h, self.figure.dpi)
            self._lastKey = key
        return self.renderer

    def tostring_argb(self):
        """
        Get the image as ARGB `bytes`.

        `draw` must be called at least once before this function will work and
        to update the renderer for any subsequent changes to the Figure.
        """
        return self.renderer.tostring_argb()

    def buffer_rgba(self):
        """
        Get the image as a `memoryview` to the renderer's buffer.

        `draw` must be called at least once before this function will work and
        to update the renderer for any subsequent changes to the Figure.
        """
        return self.renderer.buffer_rgba()
