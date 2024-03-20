import matplotlib

import matplotlib.backend_bases as backend_bases
from matplotlib.figure import Figure
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
import numpy as np


## FROM https://github.com/matplotlib/matplotlib/blob/main/lib/matplotlib/backends/backend_qt5agg.py
from matplotlib import backends

from matplotlib.backends.backend_qt5 import _BackendQT5
from matplotlib.backends.backend_qt import FigureCanvasQT
from matplotlib.transforms import Affine2DBase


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

class RegionImage(np.ndarray):
    def __new__(cls, *, array, bounds):
        obj = np.asarray(array).view(cls)
        obj._bounds = bounds
        return obj

    def __array_finalize__(self, obj):
        if obj is None: return
        self._bounds = getattr(obj, '_bounds', None)

    def get_bounds(self):
        return self._bounds


import numpy as np
from matplotlib.backends.backend_agg import RendererAgg
# class MyRenderer(backend_bases.RendererBase):
class MyRenderer(backend_bases.RendererBase):
    def __init__(self, width, height, dpi):
        self._height = height
        self._width = width
        self.shape = (int(width), int(height)) 
        self.canvas = QtGui.QPixmap(*self.shape)
        self.painter = QtGui.QPainter(self.canvas)
        self.y_inversion = QtGui.QTransform()
        self.y_inversion.scale(1., -1.)
        self.y_inversion.translate(0, -int(self._height))
        self.painter.setRenderHint(QtGui.QPainter.Antialiasing, on=True)
        super().__init__()

    def __del__(self):
        # Make sure we clear self.painter properly.
        self.painter.end()
        self.painter = self.canvas = None

    def copy_from_bbox(self, bbox):
        fudge = 10
        fudge = 0
        width, height = int(bbox.width), int(bbox.height) + fudge
        bounds = int(bbox.x0), int(bbox.y0) + fudge, width, height
        # print('Copy:', bounds)
        arr = self.canvas.copy(*bounds)
        r = arr.toImage()
        b = r.bits()
        assert r.format() == 4  # https://doc.qt.io/qt-6/qimage.html#Format-enum
        # sip.voidptr must know size to support python buffer interface
        shape = height, width, 4
        b.setsize(int(np.prod(shape)))
        arr = np.asarray(b, dtype=np.uint8).reshape(shape)
        region = RegionImage(array=arr.copy(), bounds=bounds)
        return region

    def restore_region(self, region, bbox=None, xy=None):
        # region is an image, aquired from copy_from_bounds.

        # bbox and xy not needed in the core of matplotlib, but has been used in other
        # places, such as
        # https://discourse.matplotlib.org/t/method-to-add-transparency-to-a-saved-bufferregion/23121.
        assert bbox is None and xy is None, 'bbox and xy not supported in this renderer'

        self.painter.fillRect(*region.get_bounds(), QtGui.QBrush(QtCore.Qt.SolidPattern))

        im = region

        height, width = im.shape[:2]
        qimg = QtGui.QImage(im, width, height, QtGui.QImage.Format_ARGB32)
        assert not qimg.isNull()
        x0, y0, _, _ = region.get_bounds()
    
        print('BOUNDS', region.get_bounds())
        qimg = qimg.mirrored(horizontal=False, vertical=False)
        # y = self._height - height - 0 - y
        domain = QtCore.QRectF(x0, y0 - self._height - height, width, height)
        domain = QtCore.QRectF(*region.get_bounds())
        # self.setup_clipping(gc)
        self.painter.drawImage(domain, qimg)
        # self.painter.setClipping(False)
        return


        bbox = region.get_extents()
        print('t:', type(region)) 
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

    def clear(self):
        self.painter.eraseRect(0, 0, int(self._width), int(self._height))
        pass
        # self.painter.end()

    def _q_painter_path(self, path, transform):
        qpath = QtGui.QPainterPath()
        
        for verts, code in path.iter_segments(transform):
            verts[1::2] = int(self._height) - verts[1::2]
            if code == path.MOVETO:
                # print('code:', code, verts)
                # print('re:', repr(verts))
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
            c_x = clip_rect.x0
            c_y = clip_rect.y0
            c_width = clip_rect.width
            c_height = clip_rect.height
            self.painter.setClipRect(
                QtCore.QRectF(c_x, c_y, c_width, c_height),
            )
        # User must remember to disable clipping again after drawing.

    def draw_path(self, gc, path, transform, rgbFace=None):
        # print('drawssss!', gc, path)
        # self.painter.drawLine(10, 10, 300, 200)
        
        qpath = self._q_painter_path(path, transform)
        qpath.setFillRule(QtCore.Qt.WindingFill)

        self.setup_clipping(gc)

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
            self.painter.setPen(QtCore.Qt.NoPen)
        
        if rgbFace is not None:
            color = self._rgb_to_qcolor(rgbFace)
            self.painter.setBrush(
                QtGui.QBrush(
                    color,
                    # QtCore.Qt.SolidColor,
                    # QtGui.QColor(255, 255, 255, 255),
                )
            )
            self.painter.drawPath(qpath)
            self.painter.setBrush(QtCore.Qt.NoBrush)
        
        self.painter.setClipping(False)

    def _rgb_to_qcolor(self, rgba):
        # Not clear why, but RGB in QColor is in BGR (despite the method name).
        # I can't find any literature why this would be the case though :(
        bgra = tuple(rgba[2::-1]) + (rgba[3], )
        return QtGui.QColor.fromRgbF(*bgra)

    def draw_text(
            self,
            gc, x, y, s, prop, angle, ismath=False, mtext=None,
    ):
        color = self._rgb_to_qcolor(gc.get_rgb())
        y = y + self._height
        from pprint import pprint
        # pprint([s, ismath, mtext, prop.__dict__])

        if ismath:
            print('Mathtext not yet supported')
            # return self.draw_mathtext(gc, x, y, s, prop, angle)

        qfont = QtGui.QFont(prop.get_family()[0], int(prop.get_size_in_points()))
        weight = prop.get_weight()
        qt_weights = {
            'light': QtGui.QFont.Thin,
            'normal': QtGui.QFont.Normal,
            'regular': QtGui.QFont.Normal,
            'book': QtGui.QFont.Normal,
            'medium': QtGui.QFont.Medium,
            'roman': QtGui.QFont.Normal,
            'semibold': QtGui.QFont.DemiBold,
            'demibold': QtGui.QFont.DemiBold,
            'demi': QtGui.QFont.DemiBold,
            'bold': QtGui.QFont.Bold,
            'heavy': QtGui.QFont.ExtraBold,
            'extra bold': QtGui.QFont.ExtraBold,
            'black': QtGui.QFont.Black,
        }
        weight = qt_weights.get(weight, weight)
        qfont.setWeight(weight)

        self.painter.setFont(qfont)
        self.painter.setPen(
            QtGui.QPen(
                color,
                gc.get_linewidth(),
                QtCore.Qt.SolidLine,
                QtCore.Qt.FlatCap,
                QtCore.Qt.MiterJoin,
            )
        )

        if angle:
            self.painter.translate(int(x), int(y));
            self.painter.rotate(-angle)

            self.painter.drawText(0, 0, s)
            # Undo the transform
            self.painter.rotate(angle)
            self.painter.translate(-int(x), -int(y));
            
        else:
            self.painter.drawText(int(x), int(y), s)

    def draw_image(
            self,
            gc,
            x, y,
            im,
            transform=None,
    ) -> None:
        height, width = im.shape[:2]
        qimg = QtGui.QImage(im, width, height, QtGui.QImage.Format_ARGB32)
        assert not qimg.isNull()
        qimg = qimg.mirrored(horizontal=False, vertical=True)
        y = self._height - height - 0 - y
        domain = QtCore.QRectF(x, y, width, height)
        self.setup_clipping(gc)
        self.painter.drawImage(domain, qimg)
        self.painter.setClipping(False)


import matplotlib.backends.backend_agg

orig = matplotlib.backends.backend_agg.RendererAgg

matplotlib.backends.backend_agg.RendererAgg = MyRenderer

def restore_agg():
    matplotlib.backends.backend_agg.RendererAgg = orig


