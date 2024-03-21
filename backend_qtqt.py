"""
Render to qt from qt.
"""

import numpy as np

from matplotlib.backends.qt_compat import QtGui
from figure_canvas_qt import FigureCanvas_QtRenderer
from matplotlib.backends.backend_qt import _BackendQT, FigureCanvasQT
from matplotlib.backends.backend_qt import (  # noqa: F401 # pylint: disable=W0611
    FigureManagerQT,
    NavigationToolbar2QT,
)
from matplotlib.transforms import Bbox
from matplotlib.backend_bases import _Backend


class FigureCanvasQtQt(FigureCanvas_QtRenderer, FigureCanvasQT):
    def paintEvent(self, event):
        """
        Copy the image from the canvas to the qt.drawable.

        In Qt, all drawing should be done inside of here when a widget is
        shown onscreen.
        """
        self._draw_idle()  # Only does something if a draw is pending.

        # If the canvas does not have a renderer, then give up and wait for
        # FigureCanvasAgg.draw(self) to be called.
        if not hasattr(self, "renderer"):
            return

        painter = QtGui.QPainter(self)
        try:
            # See documentation of QRect: bottom() and right() are off
            # by 1, so use left() + width() and top() + height().
            rect = event.rect()
            # scale rect dimensions using the screen dpi ratio to get
            # correct values for the Figure coordinates (rather than
            # QT5's coords)
            width = rect.width() * self.device_pixel_ratio
            height = rect.height() * self.device_pixel_ratio
            left, top = self.mouseEventCoords(rect.topLeft())
            # shift the "top" by the height of the image to get the
            # correct corner for our coordinate system
            bottom = top - height
            # same with the right side of the image
            right = left + width
            # create a buffer using the image bounding box
            bbox = Bbox([[left, bottom], [right, top]])
            img = np.asarray(self.copy_from_bbox(bbox), dtype=np.uint8)

            # Clear the widget canvas, to avoid issues as seen in
            # https://github.com/matplotlib/matplotlib/issues/13012
            painter.eraseRect(rect)

            qimage = QtGui.QImage(
                img,
                img.shape[1],
                img.shape[0],
                QtGui.QImage.Format.Format_RGBA8888,
            )
            qimage.setDevicePixelRatio(self.device_pixel_ratio)
            # set origin using original QT coordinates
            painter.drawImage(rect.topLeft(), qimage)

            self._draw_rect_callback(painter)
        finally:
            painter.end()

    def print_figure(self, *args, **kwargs):
        super().print_figure(*args, **kwargs)
        # In some cases, Qt will itself trigger a paint event after closing the file
        # save dialog. When that happens, we need to be sure that the internal canvas is
        # re-drawn. However, if the user is using an automatically-chosen Qt backend but
        # saving with a different backend (such as pgf), we do not want to trigger a
        # full draw in Qt, so just set the flag for next time.
        self._draw_pending = True


@_Backend.export
class _BackendQtQt(_BackendQT):
    FigureCanvas = FigureCanvasQtQt
