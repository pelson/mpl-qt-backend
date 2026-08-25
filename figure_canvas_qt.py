import os
import zlib
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import nullcontext


import numpy as np


from matplotlib.backend_bases import FigureCanvasBase
from matplotlib.lines import Line2D


from renderer_qt import MyRenderer


# --- Opt-in parallel polygon prebuild ---------------------------------------
#
# WARNING: leaving PARALLEL_PREBUILD_ENABLED = False is the right default for
# a stock matplotlib install. Turning it on only helps if you are running
# against a matplotlib build with the Py_cleanup_path GIL release (a local
# patch to src/_path_wrapper.cpp, not upstream at the time of writing).
# Without that patch the worker threads serialise on the GIL and you gain
# nothing, at the cost of thread-pool overhead.
#
# When to enable (with the patch applied):
#   - Few heavy lines (e.g. 4 x 200k pts, demo_large case). path.cleaned
#     dominates and scales near-linearly with workers. ~10-15% win measured.
#
# When to leave off:
#   - You're on stock matplotlib. This is the common case.
#   - Many short lines (e.g. 2500 x 2000 pts, demo_many_lines). Per-line
#     Python bookkeeping in mpl (Line2D.draw, transform pipeline, get_affine)
#     dominates over the C compute we could parallelise. Measured net-zero.
#   - Marker-only workloads (linestyle='None', marker='o'). No polyline to
#     rebuild, so the fan-out has nothing to do. Measured slight regression.
#
# `PARALLEL_PREBUILD_MIN_VERTICES` gates on total dirty vertex count, not
# line count: 4 lines x 60k pts (240k) triggers, 2500 lines x 20 pts (50k)
# doesn't. Adjust for your workload.
PARALLEL_PREBUILD_ENABLED = False
PARALLEL_PREBUILD_MIN_VERTICES = 100_000

# Lazily-constructed worker pool. Sized to (cpu_count - 1) so the GUI thread
# has a core to itself.
_PREBUILD_POOL: "ThreadPoolExecutor | None" = None


def _get_pool():
    global _PREBUILD_POOL
    if _PREBUILD_POOL is None:
        _PREBUILD_POOL = ThreadPoolExecutor(
            max_workers=max(1, (os.cpu_count() or 2) - 1),
            thread_name_prefix="mpl-qt-prebuild",
        )
    return _PREBUILD_POOL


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
        # Optionally fan per-line polygon rebuilds across the CPU pool
        # before the main draw walk. Off by default; see
        # PARALLEL_PREBUILD_ENABLED for when to turn it on.
        self._prebuild_line_polygons()
        # Acquire a lock on the shared font cache.
        with self.toolbar._wait_cursor_for_draw_cm() if self.toolbar else nullcontext():
            self.figure.draw(self.renderer)
            # A GUI class may be need to update a window using this draw, so
            # don't forget to call the superclass.
            super().draw()

    def _prebuild_line_polygons(self):
        # Fan per-line polygon rebuild across a worker pool BEFORE the
        # main draw walk. path.cleaned releases the GIL for its C loop
        # (matplotlib patch in src/_path_wrapper.cpp), so workers scale.
        # Opt-in; see PARALLEL_PREBUILD_ENABLED comment for guidance.
        if not PARALLEL_PREBUILD_ENABLED:
            return
        lines = self.figure.findobj(Line2D)
        dirty = []
        total_verts = 0
        for line in lines:
            if line._invalidx or line._invalidy or not hasattr(line, "_geom_hash"):
                dirty.append(line)
                # Cheap upper-bound estimate: len(_yorig) is O(1). Skip
                # if the shape isn't sensible.
                y = getattr(line, "_yorig", None)
                if y is not None:
                    try:
                        total_verts += len(y)
                    except TypeError:
                        pass
        if total_verts < PARALLEL_PREBUILD_MIN_VERTICES:
            return
        renderer = self.renderer
        pool = _get_pool()

        jobs = []
        for line in dirty:
            if line._invalidx or line._invalidy:
                line.recache()
            try:
                m = np.asarray(line.get_transform().get_affine().get_matrix())
            except Exception:
                continue
            jobs.append((line, m))

        if not jobs:
            return

        # Batch lines per worker so task-submission overhead is amortised.
        # ~4 batches per worker balances overhead against a straggler's
        # tail latency.
        n_workers = pool._max_workers
        n_batches = max(1, min(n_workers * 4, len(jobs)))
        batch_size = (len(jobs) + n_batches - 1) // n_batches

        def _process_batch(sub):
            for line, m in sub:
                renderer.prebuild_line_polygon(line, m)

        batches = [jobs[i : i + batch_size] for i in range(0, len(jobs), batch_size)]
        futures = [pool.submit(_process_batch, b) for b in batches]
        wait(futures)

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
