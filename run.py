import matplotlib

import matplotlib.backend_bases as backend_bases
from matplotlib.figure import Figure
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas








## FROM https://github.com/matplotlib/matplotlib/blob/main/lib/matplotlib/backends/backend_qt5agg.py
from matplotlib import backends

from matplotlib.backends.backend_qt5 import _BackendQT5
from matplotlib.backends.backend_qt import FigureCanvasQT


class MyFigureCanvas(FigureCanvasQT):
    def draw(self):
        # docstring inherited
        self.renderer = self.get_renderer()
        self.renderer.clear()
        # Acquire a lock on the shared font cache.
        # with (self.toolbar._wait_cursor_for_draw_cm() if self.toolbar
        #       else nullcontext()):
        # self.figure.draw(self.renderer)

        # super().draw()
        self.update()
        # A GUI class may be need to update a window using this draw, so
        # don't forget to call the superclass.
        # super().draw()
        print('IMAGE PRODUCED')
        # self.update()

    # def paintEvent(self, event):
    #     """
    #     Copy the image from the Agg canvas to the qt.drawable.

    #     In Qt, all drawing should be done inside of here when a widget is
    #     shown onscreen.
        
    #     """
    #     print('PAINT EVENT')
    #     # self._draw_idle()  # Only does something if a draw is pending.

    #     # If the canvas does not have a renderer, then give up and wait for
    #     # FigureCanvasAgg.draw(self) to be called.
    #     if not hasattr(self, 'renderer'):
    #         return

    #     buf = self.renderer.buffer_rgba()
    #     print('buf:', buf.shape)
    #     # print(buf.min(), buf.max())

    #     painter = QtGui.QPainter(self)
    #     try:
    #         # See documentation of QRect: bottom() and right() are off
    #         # by 1, so use left() + width() and top() + height().
    #         rect = event.rect()
    #         # scale rect dimensions using the screen dpi ratio to get
    #         # correct values for the Figure coordinates (rather than
    #         # QT5's coords)
    #         width = rect.width() * self.device_pixel_ratio
    #         height = rect.height() * self.device_pixel_ratio
    #         left, top = self.mouseEventCoords(rect.topLeft())
    #         # shift the "top" by the height of the image to get the
    #         # correct corner for our coordinate system
    #         bottom = top - height
    #         # same with the right side of the image
    #         right = left + width
    #         # create a buffer using the image bounding box
    #         bbox = Bbox([[left, bottom], [right, top]])
    #         buf = memoryview(self.copy_from_bbox(bbox))

    #         if QT_API == "PyQt6":
    #             from PyQt6 import sip
    #             ptr = int(sip.voidptr(buf))
    #         else:
    #             ptr = buf

    #         painter.eraseRect(rect)  # clear the widget canvas
    #         qimage = QtGui.QImage(ptr, buf.shape[1], buf.shape[0],
    #                               QtGui.QImage.Format.Format_RGBA8888)
    #         qimage.setDevicePixelRatio(self.device_pixel_ratio)
    #         # set origin using original QT coordinates
    #         origin = QtCore.QPoint(rect.left(), rect.top())
    #         painter.drawImage(origin, qimage)
    #         # Adjust the buf reference count to work around a memory
    #         # leak bug in QImage under PySide.
    #         if QT_API == "PySide2" and QtCore.__version_info__ < (5, 12):
    #             ctypes.c_long.from_address(id(buf)).value = 1

    #         self._draw_rect_callback(painter)
    #     finally:
    #         painter.end()

    def get_renderer(self):
        w, h = self.figure.bbox.size
        key = w, h, self.figure.dpi
        # TODO: This is cached for agg.
        self.renderer = MyRenderer(w, h, self.figure.dpi)

        return self.renderer


# END FROM



class MyBackend(_BackendQT5):
    def __init__(self):
        self.FigureCanvas = MyFigureCanvas
        super().__init__()

    def new_figure_manager(self, *args, **kwargs):
        # Create a new figure manager
        fig = Figure(*args, **kwargs)
        canvas = self.FigureCanvas(fig)
        manager = self.FigureManager(canvas, 1)
        return manager

from PyQt5 import QtCore, QtGui, QtWidgets, uic

import numpy as np
from matplotlib.backends.backend_agg import RendererAgg
# class MyRenderer(backend_bases.RendererBase):
class MyRenderer(backend_bases.RendererBase):
    def __init__(self, width, height, dpi):
        self._height = height
        self._width = width
        self.shape = (int(width), int(height)) 
        self.canvas = QtGui.QPixmap(*self.shape)
        print('size:', self.canvas.size())
        self.painter = QtGui.QPainter(self.canvas)
        self.y_inversion = QtGui.QTransform()
        self.y_inversion.scale(1., -1.)
        self.y_inversion.translate(0, -int(self._height))
        # self.painter.setTransform(y_inversion)
        self.painter.setRenderHint(QtGui.QPainter.Antialiasing, on=True)
        super().__init__()

    def copy_from_bbox(self, bbox):
        bounds = int(bbox.x0), int(bbox.y0), int(bbox.width), int(bbox.height)
        arr = self.canvas.copy(*bounds)
        r = arr.toImage()
        b = r.bits()
        assert r.format() == 4  # https://doc.qt.io/qt-6/qimage.html#Format-enum
        # sip.voidptr must know size to support python buffer interface
        bit_size = 4
        b.setsize(int(bbox.width)*int(bbox.height)*bit_size)
        arr = np.frombuffer(b, np.uint32).reshape((int(bbox.height), int(bbox.width)))
        arr = arr[::, :].copy()
        return arr

    # def restore_region(self, region, bbox=None, xy=None):
    #     renderer = self.get_renderer()
    #     return renderer.restore_region(region, bbox, xy)

    def draw(self):
        super().draw()
        # self.painter.end()

    def clear(self):
        pass
        # self.painter.end()

    def draw_path(self, gc, path, transform, rgbFace=None):
        print('drawssss!', gc, path)
        # self.painter.drawLine(10, 10, 300, 200)
        qpath = QtGui.QPainterPath()
        qpath.setFillRule(QtCore.Qt.WindingFill)     
        
        stroker = QtGui.QPainterPathStroker()
        stroker.setWidth(12)

        for verts, code in path.iter_segments(transform):
            verts[1::2] = int(self._height) - verts[1::2]
            if code == path.MOVETO:
                print('code:', code, verts)
                # print('re:', repr(verts))
                qpath.moveTo(*verts)
            elif code == path.LINETO:
                print('code:', code, verts)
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
            else:
                raise NotImplementedError(f"Code {code} not handled for path")
        
        lw = gc.get_linewidth()
        if lw > 0.:
            color = self._rgb_to_qcolor(gc.get_rgb())
            self.painter.setPen(
                QtGui.QPen(
                    QtGui.QColor(color),
                    lw,
                    QtCore.Qt.SolidLine,
                    QtCore.Qt.FlatCap,
                    QtCore.Qt.MiterJoin,
                )
            )
            self.painter.drawPath(qpath)
        
        if rgbFace:

            # self.painter.setRenderHint(QtGui.QPainter.Antialiasing, False)
            print('FILL!', lw, rgbFace)
            # self.painter.
            self.painter.setPen(QtCore.Qt.NoPen)
            
            print(self.painter.pen())
            # qpath.closeSubpath()
            fill_color = (np.array(rgbFace) * 255).astype(np.int64)
            print('cOl:', fill_color)
            color = QtGui.QColor()
            # color.setRgb(*fill_color)
            # if 0 in fill_color:
            #     color.setRgb(0, 0, 255)
            color = self._rgb_to_qcolor(rgbFace)

            self.painter.setBrush(
                QtGui.QBrush(
                    color,
                    # QtCore.Qt.SolidColor,
                    # QtGui.QColor(255, 255, 255, 255),
                )
            )
            # qpath = stroker.createStroke(qpath)
            # self.painter.setBrush(QtGui.QColor(*color))
            self.painter.drawPath(qpath)
            self.painter.setBrush(QtCore.Qt.NoBrush)

    def _rgb_to_qcolor(self, rgba):
        # Not clear why, but RGB in QColor is in BGR (despite the method name).
        # I can't find any literature why this would be the case though :(
        bgra = tuple(rgba[2::-1]) + (rgba[3], )
        return QtGui.QColor.fromRgbF(*bgra)

    def draw_text(
            self,
            gc, x, y, s, prop, angle, ismath=False, mtext=None,
    ):
        rgb = gc.get_rgb()
        color = (np.array(rgb) * 255.).astype(np.int64)
        print('color', rgb, color)

        # y =  self._height - y
        y = y + self._height

        print('xy:', x, y, s)
        # self.painter.shear(180)
        # self.painter.translate(0, -self._height)

        # qfont = QtGui.QFont('Ubuntu', 9)
        # self.painter.setFont(qfont)
        self.painter.setPen(
            QtGui.QPen(
                QtGui.QColor(*color[:3]),
                gc.get_linewidth(),
                QtCore.Qt.SolidLine,
                QtCore.Qt.FlatCap,
                QtCore.Qt.MiterJoin,
            )
        )
        self.painter.drawText(int(x), int(y), s)
        # self.painter.transform().translate(0, 300)
        # self.painter.shear(180)
        # self.painter.translate(0, +self._height)



import matplotlib.backends.backend_agg
matplotlib.backends.backend_agg.RendererAgg = MyRenderer



matplotlib.use('qt5agg')
# Now you can use this backend with pyplot
import matplotlib.pyplot as plt

# plt.
# backend = MyBackend()
# fig_man = backend.new_figure_manager()
# fig = fig_man.canvas.figure
fig = plt.figure()
ax = fig.add_axes([0.1, 0.1, 0.8, 0.8])
ax.plot([1, 2, 3, 4], [1, 4, 2, 3])

from matplotlib.lines import Line2D   
fig.add_artist(Line2D([0.1, 0.9], [0.1, 0.9], color='pink', transform=fig.transFigure, lw=4))


from matplotlib.patches import Rectangle, Ellipse

fig.add_artist(Rectangle((0.2, 0.25), 0.6, 0.4,
                         transform=fig.transFigure, facecolor='yellow', alpha=0.5,
                         ))
# ax.relim()


if True:
    # fig_man.canvas.draw()
    # fig_man.show()
    # fig_man.start_main_loop()
    plt.show()
else:

    import sys
    from PyQt5.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QWidget

    class MainWindow(QMainWindow):
        def __init__(self, fig_man):
            super().__init__()

            # Store the figure manager instance
            self.fig_man = fig_man

            # Create a central widget to hold the figure canvas
            central_widget = QWidget()
            self.setCentralWidget(central_widget)

            # Create a layout for the central widget
            layout = QVBoxLayout(central_widget)

            # Create a canvas for the figure using your custom backend
            canvas = fig_man.canvas

            # Add the canvas to the layout
            layout.addWidget(canvas)

            # Optionally, perform any setup or configuration for the figure
            # For example, you can call fig_man.draw() to draw the figure


    if __name__ == "__main__":
        # Create a Qt application
        app = QApplication(sys.argv)

        # Create and show the main window
        window = MainWindow(fig_man)
        window.show()

        # Draw the figure
        fig_man.canvas.draw()

        window.show()

        # Start the Qt event loop
        sys.exit(app.exec_())

