"""
Matplotlib equivalent of pydataviewer's demo_large_markers.py.

Single axes, 4 marker-only series x 20k points each, roll-update per frame.
Uses ax.plot(..., ls='None', marker='o') so it drives draw_markers (which is
the code path with the QPixmap-stamp fast path in renderer_qt).

Usage:
    python use_case/demo_large_markers.py qtqt --fast
    python use_case/demo_large_markers.py qtagg --fast
"""

import argparse
import os
import sys
import time
from datetime import datetime

import numpy as np


def _epoch_tick_formatter(x, _pos):
    return datetime.fromtimestamp(x).strftime("%H:%M:%S")


parser = argparse.ArgumentParser()
parser.add_argument("backend", choices=["qtqt", "qtagg"], nargs="?", default="qtqt")
parser.add_argument("--parallel", action="store_true")
parser.add_argument("--frames", type=int, default=0)
parser.add_argument("--fast", action="store_true")
parser.add_argument("--markersize", type=float, default=4.0)
parser.add_argument(
    "--buffer",
    type=int,
    default=20_000,
    help="Points per line (default 20000, pdv default).",
)
args = parser.parse_args()


import matplotlib

if args.backend == "qtqt":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    matplotlib.use("module://backend_qtqt")
    if args.parallel:
        import figure_canvas_qt

        figure_canvas_qt.PARALLEL_PREBUILD_ENABLED = True
        figure_canvas_qt.PARALLEL_PREBUILD_MIN_VERTICES = 1
else:
    matplotlib.use("qtagg")

import matplotlib.pyplot as plt
from matplotlib.backends.qt_compat import QtCore, QtWidgets

BUFFER = args.buffer
DT = 1.0
NAN_SLICE = slice(3000, 8000)

PATTERNS = [
    lambda t: np.sin(t * 0.0005) + 0.2 * np.sin(t * 0.05),
    lambda t: np.cos(t * 0.003) + 0.3 * np.cos(t * 0.005),
    lambda t: np.sin(t * 0.0007) * np.cos(t * 0.0002),
    lambda t: 0.5 * np.sin(t * 0.0004) + 0.5 * np.sin(t * 0.0011),
]


def build_figure():
    fig, ax = plt.subplots(figsize=(12, 8))
    now = time.time()
    x = np.linspace(now - BUFFER * DT, now, BUFFER)
    lines = []
    for i, pat in enumerate(PATTERNS):
        y = pat(x) + np.random.normal(0, 0.02, BUFFER)
        y[NAN_SLICE] = np.nan
        (line,) = ax.plot(
            x.copy(),
            y,
            linestyle="None",
            marker="o",
            markersize=args.markersize,
            markeredgewidth=0,
            label=f"Signal {i+1}",
        )
        lines.append((line, pat))
    ax.set_ylabel("Signal")
    ax.set_xlabel("Time (local)")
    ax.grid(True, alpha=0.3)
    ax.xaxis.set_major_formatter(_epoch_tick_formatter)
    fig.autofmt_xdate()
    fig.suptitle(
        f"demo_large_markers — backend={args.backend}"
        f"{' +parallel' if args.parallel else ''}"
        f" — 4x{BUFFER:,} markers"
    )
    fps_text = fig.text(
        0.995,
        0.995,
        "warming up…",
        ha="right",
        va="top",
        family="monospace",
        fontsize=11,
        bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="black", alpha=0.85),
    )
    return fig, lines, fps_text


def roll_update(lines):
    now = time.time()
    for line, pat in lines:
        x = np.roll(line.get_xdata(), -1)
        y = np.roll(line.get_ydata(), -1)
        x[-1] = now
        y[-1] = pat(now) + np.random.normal(0, 0.02)
        line.set_data(x, y)


def main():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    fig, lines, fps_text = build_figure()

    t0 = time.perf_counter()
    fig.canvas.draw()
    first_paint_ms = (time.perf_counter() - t0) * 1000.0
    tag = f"{args.backend}{'+par' if args.parallel else ''}"
    print(f"[{tag}] first-paint: {first_paint_ms:7.1f} ms")

    fig.show()

    frame_times = []
    wall_stamps = [time.perf_counter()]

    def tick():
        roll_update(lines)
        recent = frame_times[-10:] if frame_times else [0.0]
        wall_recent = wall_stamps[-11:]
        wall_fps = (
            ((len(wall_recent) - 1) / (wall_recent[-1] - wall_recent[0]))
            if len(wall_recent) > 1
            else 0.0
        )
        draw_fps = 1000.0 / np.mean(recent) if recent and recent[0] else 0.0
        fps_text.set_text(
            f"{tag}\n"
            f"draw {np.mean(recent):6.1f} ms  → {draw_fps:5.1f} FPS max\n"
            f"wall {wall_fps:5.1f} FPS (over last {len(wall_recent)-1})"
        )
        t = time.perf_counter()
        fig.canvas.draw()
        dt_ms = (time.perf_counter() - t) * 1000.0
        frame_times.append(dt_ms)
        wall_stamps.append(time.perf_counter())
        n = len(frame_times)
        recent = frame_times[-10:]
        print(
            f"[{tag}] frame {n:3d}: {dt_ms:7.1f} ms  "
            f"(last10 mean {np.mean(recent):6.1f} ms, "
            f"min {np.min(recent):6.1f}, max {np.max(recent):6.1f})",
            flush=True,
        )
        if args.frames and n >= args.frames:
            arr = np.array(frame_times)
            print(
                f"\nSUMMARY [{tag}] first-paint {first_paint_ms:.1f} ms | "
                f"frames n={n} mean={arr.mean():.1f} median={np.median(arr):.1f} "
                f"p95={np.percentile(arr, 95):.1f} min={arr.min():.1f}"
            )
            app.quit()

    if args.frames:
        interval = 50
    elif args.fast:
        interval = 0
    else:
        interval = int(DT * 1000)
    timer = QtCore.QTimer()
    timer.timeout.connect(tick)
    timer.start(interval)

    app.exec() if hasattr(app, "exec") else app.exec_()


if __name__ == "__main__":
    main()
