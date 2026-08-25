# mpl-qt-backend

A matplotlib backend that renders directly to Qt via `QPainter` — no Agg buffer,
no intermediate raster. The goal is to make interactive line-heavy plots
noticeably faster than `qtagg` by letting Qt drive the paint pipeline.

Status: **experimental**. Correct for the common line/marker/text/image paths;
several less-common paths still fall through to defaults or are missing entirely
(see [Known limitations](#known-limitations)).

## Install

```bash
pip install mpl-qt-backend         # bring your own Qt
pip install mpl-qt-backend[pyqt5]  # or PyQt5
pip install mpl-qt-backend[pyqt6]  # or PyQt6
```

## Use

```python
import matplotlib
matplotlib.use("module://backend_qtqt")

import matplotlib.pyplot as plt
fig, ax = plt.subplots()
ax.plot(range(1000))
plt.show()
```

Or via env var:

```bash
MPLBACKEND=module://backend_qtqt python your_script.py
```

## Why

Matplotlib's default Qt backend (`qtagg`) rasterises into an Agg buffer on the
CPU, then blits the buffer to a Qt widget. That's fine for static plots, but
for interactive line-heavy workloads (live signals, large scientific traces)
the Agg step dominates and can't take advantage of Qt's cached polylines or
GPU-backed painter.

This backend skips the Agg step. `QPainter.drawPolyline` handles the vertices,
polygons are cached in data coordinates, and repeat draws with unchanged data
hit the cache directly.

Measured on `use_case/demo_large.py` (4 lines × 200k points, roll-update per
frame, offscreen, 30 frames):

| Backend           | first-paint | frame mean |
| ----------------- | ----------: | ---------: |
| qtagg             |     288 ms  |    247 ms  |
| **module://backend_qtqt** | **108 ms** | **97 ms** |

Roughly 2.5× faster to first paint, 2.5× faster per frame on this workload.
See `use_case/` for the scripts.

## Demos

```bash
python use_case/demo_large.py qtqt --fast          # 4 x 200k lines
python use_case/demo_large_sync.py qtqt --fast     # 2 stacked axes, 2 x 60k each
python use_case/demo_large_markers.py qtqt --fast  # 4 x 20k markers
python use_case/demo_many_lines.py                 # 2500 short lines
```

Each script accepts `qtqt` or `qtagg` as its first argument for side-by-side
comparison, and takes `--frames N` to run headless for benchmarking.

## Advanced: parallel polygon prebuild

`figure_canvas_qt.PARALLEL_PREBUILD_ENABLED` is a module-level toggle that
fans per-line polygon rebuilds across a `ThreadPoolExecutor` before the main
draw walk. It is **off by default and should stay off for stock matplotlib**.

Enabling it only helps if you're running against a matplotlib built with a
local patch that releases the GIL around `Py_cleanup_path` (not upstream at
the time of writing). Without that patch the workers serialise on the GIL
and you pay thread-pool overhead for no gain. See the comment block in
`figure_canvas_qt.py` for the current guidance.

## Known limitations

Reasonably well-supported: line drawing (with data-coord polygon cache),
markers (via a pre-rasterised `QPixmap` stamp), text (via Qt's font system),
images, path clipping, `copy_from_bbox`/`restore_region` for blitting.

Not yet supported / known incorrect:

- `_rgb_to_qcolor` swaps to BGR order — colours currently render mismatched
  vs Agg.
- `restore_region` asserts `bbox is None and xy is None`; widgets that
  request a partial blit will fail.
- `restore_region` prints `BOUNDS ...` to stdout on every call.
- `draw_image` uses `Format_ARGB32` but matplotlib hands over RGBA; there is
  an endianness bug that interacts with the colour issue above.
- No `draw_path_collection`, `draw_quad_mesh`, or `draw_gouraud_triangles`
  overrides yet — these fall back to the RendererBase Python implementations
  and will be slow.
- `get_text_width_height_descent` is not overridden; it uses FT2Font metrics
  but Qt actually draws the text, so label placement can be off by a couple
  of pixels.
- Marker rendering is a Python-side `drawPixmap` per point. Scales linearly
  with marker count and is slower than Agg's C-side `draw_markers` for
  workloads with hundreds of thousands of markers.

