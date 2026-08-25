"""
Matplotlib equivalent of pydataviewer's demo_large_sync.py.

Two stacked axes (sharex), 2 lines each x 60k points, timer-driven roll+update
at 1 Hz. Prints per-frame draw time to stdout so you can compare backends.

Usage:
    # Custom Qt renderer
    python demo_large_sync.py qtqt
    python demo_large_sync.py qtqt --parallel   # enable prebuild fan-out

    # Stock qtagg for comparison
    python demo_large_sync.py qtagg
"""

import argparse
import sys
import time
import os
from datetime import datetime

import numpy as np


def _epoch_tick_formatter(x, _pos):
    return datetime.fromtimestamp(x).strftime("%H:%M:%S")


parser = argparse.ArgumentParser()
parser.add_argument("backend", choices=["qtqt", "qtagg"], nargs="?", default="qtqt")
parser.add_argument("--parallel", action="store_true")
parser.add_argument(
    "--frames",
    type=int,
    default=0,
    help="If >0, run headless-ish for N frames then exit.",
)
parser.add_argument(
    "--fast",
    action="store_true",
    help="Fire the update timer as fast as Qt lets it (0 ms).",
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

BUFFER = 60_000
DT = 1.0


def make_patterns():
    p1 = [
        lambda t: np.sin(t * 0.005) + 0.2 * np.sin(t * 0.005),
        lambda t: np.cos(t * 0.03) + 0.3 * np.cos(t * 0.05),
    ]
    p2 = [
        lambda t: np.sin(t * 0.007) * np.cos(t * 0.02),
        lambda t: 0.5 * np.sin(t * 0.0004) + 0.5 * np.sin(t * 0.11),
    ]
    return p1, p2


def build_figure():
    fig, (ax1, ax2) = plt.subplots(2, 1, sharex=True, figsize=(12, 8))
    now = time.time()
    x = np.linspace(now - BUFFER * DT, now, BUFFER)
    p1, p2 = make_patterns()
    lines = []
    for ax, patterns, prefix in [(ax1, p1, "chart1"), (ax2, p2, "chart2")]:
        for i, pat in enumerate(patterns):
            y = pat(x) + np.random.normal(0, 0.02, BUFFER)
            (line,) = ax.plot(x.copy(), y, lw=1, label=f"{prefix}/sig{i+1}")
            lines.append((line, pat))
        ax.set_ylabel("Signal")
        ax.grid(True, alpha=0.3)
    ax2.set_xlabel("Time (local)")
    ax2.xaxis.set_major_formatter(_epoch_tick_formatter)
    fig.autofmt_xdate()
    fig.suptitle(
        f"demo_large_sync — backend={args.backend}"
        f"{' +parallel' if args.parallel else ''}"
    )
    # On-figure FPS overlay. Placed in figure coords so it doesn't get
    # clipped by axes autoscale / pan.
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
    print(
        f"[{args.backend}{'+par' if args.parallel else ''}] "
        f"first-paint: {first_paint_ms:7.1f} ms"
    )

    fig.show()

    frame_times = []

    wall_stamps = [time.perf_counter()]

    def tick():
        roll_update(lines)
        t = time.perf_counter()
        recent = frame_times[-10:] if frame_times else [0.0]
        wall_recent = wall_stamps[-11:]
        wall_fps = (
            ((len(wall_recent) - 1) / (wall_recent[-1] - wall_recent[0]))
            if len(wall_recent) > 1
            else 0.0
        )
        draw_fps = 1000.0 / np.mean(recent) if recent and recent[0] else 0.0
        fps_text.set_text(
            f"{args.backend}{' +par' if args.parallel else ''}\n"
            f"draw {np.mean(recent):5.1f} ms  → {draw_fps:5.1f} FPS max\n"
            f"wall {wall_fps:5.1f} FPS (over last {len(wall_recent)-1})"
        )
        fig.canvas.draw()
        dt_ms = (time.perf_counter() - t) * 1000.0
        frame_times.append(dt_ms)
        wall_stamps.append(time.perf_counter())
        n = len(frame_times)
        recent = frame_times[-10:]
        print(
            f"[{args.backend}{'+par' if args.parallel else ''}] "
            f"frame {n:3d}: {dt_ms:7.1f} ms  "
            f"(last10 mean {np.mean(recent):6.1f} ms, "
            f"min {np.min(recent):6.1f}, max {np.max(recent):6.1f})",
            flush=True,
        )
        if args.frames and n >= args.frames:
            arr = np.array(frame_times)
            print(
                f"\nSUMMARY [{args.backend}{'+par' if args.parallel else ''}] "
                f"first-paint {first_paint_ms:.1f} ms | "
                f"frames n={n} mean={arr.mean():.1f} median={np.median(arr):.1f} "
                f"p95={np.percentile(arr, 95):.1f} min={arr.min():.1f}"
            )
            app.quit()

    timer = QtCore.QTimer()
    timer.timeout.connect(tick)
    if args.frames:
        interval = 50
    elif args.fast:
        interval = 0
    else:
        interval = int(DT * 1000)
    timer.start(interval)

    if args.frames:
        app.exec() if hasattr(app, "exec") else app.exec_()
    else:
        app.exec() if hasattr(app, "exec") else app.exec_()


if __name__ == "__main__":
    main()
