"""Controles visuales propios: árbol de carpetas, lista de canciones, barras, botones, visualizador…"""
import sys, os, json, re, shutil, time, threading, unicodedata, base64, html, urllib.request, urllib.error, urllib.parse
import secret
from functools import lru_cache
from urllib.parse import quote_plus, quote

from PyQt6.QtCore import QItemSelectionModel, QEventLoop, QAbstractNativeEventFilter
from PyQt6.QtCore import (QAbstractNativeEventFilter, QCoreApplication, Qt, QSettings, QThread, pyqtSignal, QMimeData, QUrl, QSize,
                          QTimer, QRectF, QStandardPaths, QPropertyAnimation, QEasingCurve, QPoint, QRect, QBuffer, QByteArray, QIODevice, QEvent, QPointF, QPersistentModelIndex, QObject)
from PyQt6.QtGui import (QFontMetrics, QAction, QColor, QBrush, QIcon, QPixmap, QPainter, QImage,
                         QFont, QDesktopServices, QShortcut, QKeySequence, QDrag, QPalette, QLinearGradient, QPainterPath, QPolygonF, QCursor, QMouseEvent, QPen, QTextOption, QActionGroup)
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QSplitter, QTreeWidget, QTreeWidgetItem,
    QListWidget, QListWidgetItem, QListView, QAbstractItemView, QVBoxLayout,
    QHBoxLayout, QGridLayout, QFormLayout, QLabel, QLineEdit, QPlainTextEdit, QTextEdit,
    QPushButton, QComboBox, QGroupBox, QCheckBox, QFileDialog, QMessageBox,
    QInputDialog, QGraphicsDropShadowEffect, QToolTip, QStackedWidget, QStyle, QStyleOptionSlider, QHeaderView, QMenu, QToolBar, QTabWidget, QColorDialog, QSizePolicy, QScrollArea, QFileIconProvider, QFrame, QSlider, QDialog, QTextBrowser, QProgressDialog, QKeySequenceEdit, QAbstractSpinBox, QLayout, QRubberBand, QSplashScreen, QToolButton, QAbstractScrollArea, QStyledItemDelegate, QStyleOptionViewItem, QAbstractItemDelegate, QTableWidget, QTableWidgetItem, QRadioButton, QButtonGroup,
)
import mutagen
import i18n
import icons
import thumbs
import i18n_more
from i18n import tr as T
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.flac import FLAC, Picture
from mutagen.id3 import USLT, APIC, SYLT, COMM
from mutagen.easyid3 import EasyID3
from core import *  # noqa: F401,F403
from workers import *  # noqa: F401,F403


# Hilos (QThread) que siguen trabajando aunque se cierre la ventana que los lanzó. Si solo los guardaba la ventana y
# esta se borraba (WA_DeleteOnClose), Python destruía el hilo en marcha y el programa se cerraba de golpe
# («QThread: Destroyed while thread is still running»). Aquí se guardan hasta que terminan de verdad.
_LIVE_THREADS = set()


def _prune_threads():
    for t_ in list(_LIVE_THREADS):
        try:
            done_ = t_.isFinished()
        except RuntimeError:   # ya no existe
            done_ = True
        if done_:
            _LIVE_THREADS.discard(t_)
    if _LIVE_THREADS:   # «finished» llega un instante antes de que el hilo acabe del todo: se vuelve a mirar luego
        QTimer.singleShot(500, _prune_threads)


def keep_thread_alive(th):
    """Guarda el hilo hasta que termine (aunque se cierre la ventana que lo lanzó)."""
    _LIVE_THREADS.add(th)
    th.finished.connect(lambda: QTimer.singleShot(50, _prune_threads))
    return th


def detach_thread(th, *signals):
    """La ventana se cierra con el hilo todavía trabajando: se le quitan las conexiones a la ventana (que va a
    desaparecer) para que, al terminar, no intente tocar algo que ya no existe. El hilo sigue guardado hasta acabar."""
    if th is None:
        return
    for sig in signals:
        try:
            sig.disconnect()
        except (TypeError, RuntimeError):
            pass


class TMenu(QMenu):
    """Menú contextual que traduce sus textos según el idioma elegido."""
    def addAction(self, *a):
        if a and isinstance(a[0], str):
            a = (T(a[0]),) + a[1:]
        return super().addAction(*a)


class DragWheelFilter(QAbstractNativeEventFilter):
    """Mientras arrastras archivos, Windows no deja que la rueda del ratón desplace las listas: aquí se hace a mano
    sobre el árbol o la lista que está debajo del cursor."""
    def nativeEventFilter(self, etype, message):
        if not DRAG_ACTIVE[0] or sys.platform != "win32":
            return False, 0
        try:
            import ctypes
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
            if msg.message not in (0x020A, 0x020E):   # WM_MOUSEWHEEL / WM_MOUSEHWHEEL
                return False, 0
            delta = ctypes.c_short((msg.wParam >> 16) & 0xFFFF).value
            w = QApplication.widgetAt(QCursor.pos())
            while w is not None and not isinstance(w, QAbstractScrollArea):
                w = w.parentWidget()
            if w is None:
                return False, 0
            sb = w.verticalScrollBar() if msg.message == 0x020A else w.horizontalScrollBar()
            step = max(20, sb.singleStep() * 3)
            sb.setValue(sb.value() - int(delta / 120 * step))
            return True, 0
        except Exception:
            return False, 0


class ChipLabel(QLabel):
    """Etiqueta técnica que recorta el texto con «…» si no cabe (nunca empuja a las demás)."""
    def __init__(self):
        super().__init__("")
        self._full = ""
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(40)

    def set_full(self, text, tip=""):
        self._full = text
        self.setToolTip(tip or text)
        self._fit()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    SHORT = ((" kbps", "k"), (" kHz", "k"), ("MPEG-1 L3", "L3"), ("MPEG-2 L3", "L3"),
             ("MPEG-2.5 L3", "L3"), ("ID3v", "v"), ("Estéreo", "Est."), ("Stereo", "St."), ("Joint stereo", "JS"),
             ("Sin etiquetas", "—"), ("‹varios›", "‹…›"), ("<varios>", "‹…›"), ("‹various›", "‹…›"))

    @classmethod
    def shorten(cls, text):
        """«MPEG-1 L3» → «L3», «44.1 kHz» → «44.1k», «Abm · 1A» → «1A»…: lo mismo en menos sitio."""
        for a, b in cls.SHORT:
            text = text.replace(a, b)
        if " · " in text:   # tonalidad «Abm · 1A»: se queda la notación corta
            text = text.split(" · ")[-1]
        return text

    peers = None   # F1-12: chips del mismo grupo (link); si uno tiene que quitar su iconito, lo quitan todos

    @staticmethod
    def link(chips):
        chips = list(chips)
        for c in chips:
            c.peers = chips

    def _icon_fits(self):
        """¿Cabe este chip con su iconito (entero o en forma corta)?"""
        w = max(10, self.width() - 18)
        fm = self.fontMetrics()
        icon, _, rest = self._full.partition(" ")
        if not (rest and not any(c.isalnum() for c in icon)):
            return True   # sin iconito: no obliga a los demás
        return min(fm.horizontalAdvance(self._full), fm.horizontalAdvance(icon + " " + self.shorten(rest))) <= w

    def _fit(self, allow_icon=None):
        """Si no cabe entero: primero la forma corta, luego sin el iconito y, solo al final, con «…».
        Con grupo (link), el iconito se quita en TODOS a la vez: nunca uno sin icono entre los demás."""
        if allow_icon is None and self.peers:
            ok = all(c._icon_fits() for c in self.peers if c.isVisible() or c is self)
            for c in self.peers:
                c._fit(ok)
            return
        w = max(10, self.width() - 18)
        fm = self.fontMetrics()
        full = self._full
        icon, _, rest = full.partition(" ")
        has_icon = bool(rest) and not any(c.isalnum() for c in icon)
        short_rest = self.shorten(rest) if has_icon else self.shorten(full)
        cands = (full, (icon + " " + short_rest) if has_icon else short_rest, short_rest)
        if allow_icon is False and has_icon:
            cands = (rest, short_rest)
        for cand in cands:
            if fm.horizontalAdvance(cand) <= w:
                super().setText(cand)
                return
        super().setText(fm.elidedText(short_rest, Qt.TextElideMode.ElideRight, w))


class CoverChooser(QDialog):
    """Muestra varias portadas candidatas para que elijas una."""
    def __init__(self, parent, title, cands, remaining=0):
        super().__init__(parent)
        self.setWindowTitle("✨ Elige una portada")
        self.resize(760, 520)
        self.choice, self.take_first = None, False
        v = QVBoxLayout(self)
        v.addWidget(QLabel(f"Opciones para «{title}». Doble clic o selecciona una y pulsa «Usar esta»."))
        self.lw = QListWidget()
        self.lw.setViewMode(QListView.ViewMode.IconMode)
        self.lw.setIconSize(QSize(150, 150))
        self.lw.setGridSize(QSize(185, 235))
        self.lw.setResizeMode(QListView.ResizeMode.Adjust)
        self.lw.setMovement(QListView.Movement.Static)
        self.lw.setWordWrap(True)
        self.lw.setSpacing(6)
        for c in cands:
            pm = QPixmap()
            pm.loadFromData(c["data"])
            it = QListWidgetItem(QIcon(pm.scaled(150, 150, Qt.AspectRatioMode.KeepAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation)),
                                 f"{c['src']} · {c['w']}×{c['h']}\n{c['label']}")
            it.setData(Qt.ItemDataRole.UserRole, c["data"])
            it.setToolTip(c["label"])
            self.lw.addItem(it)
        self.lw.setCurrentRow(0)
        self.lw.itemDoubleClicked.connect(lambda _: self.use())
        v.addWidget(self.lw, 1)
        row = QHBoxLayout()
        ok = QPushButton("✔ Usar esta")
        ok.setObjectName("accent")
        ok.clicked.connect(self.use)
        skip = QPushButton("Omitir")
        skip.clicked.connect(self.reject)
        row.addStretch(1)
        if remaining:
            allb = QPushButton(f"Usar la primera opción en las {remaining} restantes")
            allb.clicked.connect(self.first_all)
            row.addWidget(allb)
        row.addWidget(skip)
        row.addWidget(ok)
        v.addLayout(row)

    def use(self):
        it = self.lw.currentItem()
        if it is not None:
            self.choice = it.data(Qt.ItemDataRole.UserRole)
            self.accept()

    def first_all(self):
        self.take_first = True
        self.lw.setCurrentRow(self.lw.currentRow() if self.lw.currentRow() >= 0 else 0)
        self.use()


def tint_color(w):
    """Color con el que se pinta un control del reproductor: su propio tinte (el de la portada, lo pone
    tint_player) o, si no tiene, el color de acento de la paleta. El tinte se guarda en el propio control porque la
    paleta de la barra no llega a los botones y el setStyleSheet de la barra se la devuelve."""
    t = getattr(w, "tint", None)
    return QColor(t) if t is not None else w.palette().color(QPalette.ColorRole.Highlight)


def _set_tint(self, col):
    """col = QColor/«#rrggbb» del tinte de la portada, o None para volver al color de acento."""
    self.tint = QColor(col) if isinstance(col, QColor) or col else None
    self.update()


class SpinDisc(QWidget):
    """Disco que gira con la portada de la canción que suena."""
    def __init__(self, size=40):
        super().__init__()
        self.setFixedSize(size, size)
        self.pm, self.angle, self.playing = None, 0.0, False
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.tick)
        self.setToolTip("Disco: gira mientras suena la música")

    def set_cover(self, pm):
        self.pm = pm.scaled(self.width(), self.height(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                            Qt.TransformationMode.SmoothTransformation) if pm is not None and not pm.isNull() else None
        self.update()

    def set_playing(self, on):
        self.playing = on
        if on:
            self.timer.start()
        else:
            self.timer.stop()
        self.update()

    def tick(self):
        self.angle = (self.angle + 4) % 360
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = self.width() / 2
        p.translate(r, r)
        p.rotate(self.angle)
        path = QPainterPath()
        path.addEllipse(QPointF(0, 0), r - 1, r - 1)
        p.setClipPath(path)
        if self.pm is not None:
            p.drawPixmap(int(-self.pm.width() / 2), int(-self.pm.height() / 2), self.pm)
        else:
            # sin portada: el color de las superficies del tema (en el tema claro ya no sale un círculo negro)
            pal = self.palette()
            p.fillRect(QRectF(-r, -r, 2 * r, 2 * r), pal.color(QPalette.ColorRole.ToolTipBase))   # = surface2
            p.setPen(pal.color(QPalette.ColorRole.PlaceholderText))
            p.drawText(QRectF(-r, -r, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter, "♪")
        p.setClipping(False)
        ring = QColor(0, 0, 0, 120)
        if self.pm is None:   # sin portada, borde suave del tema en lugar de negro
            ring = QColor(self.palette().color(QPalette.ColorRole.PlaceholderText))
            ring.setAlpha(110)
        p.setPen(QPen(ring, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(0, 0), r - 1, r - 1)
        hole = self.palette().color(QPalette.ColorRole.Base) if self.pm is None else QColor("#111218")
        p.setBrush(hole)
        p.setPen(QPen(QColor(255, 255, 255, 90) if self.pm is not None else self.palette().color(QPalette.ColorRole.PlaceholderText), 1))
        p.drawEllipse(QPointF(0, 0), r * 0.17, r * 0.17)


class VolBox(QWidget):
    """Botón de volumen; al pasar el ratón aparece hacia ARRIBA una barra vertical flotante (no mueve nada)."""
    def __init__(self, btn, slider):
        super().__init__()
        self.btn, self.slider = btn, slider
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(btn)
        self.pop = QFrame(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.pop.setObjectName("volpop")
        self.pop.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        pl = QVBoxLayout(self.pop)
        pl.setContentsMargins(10, 10, 10, 10)
        pl.addWidget(slider, 0, Qt.AlignmentFlag.AlignHCenter)
        slider.setFixedHeight(110)
        slider.setFixedWidth(24)
        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.check)
        btn.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        btn.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if obj is self.btn and ev.type() == QEvent.Type.Enter:
            self.open_it()
        return super().eventFilter(obj, ev)

    def open_it(self):
        self.pop.adjustSize()
        g = self.btn.mapToGlobal(QPoint(self.btn.width() // 2, 0))
        self.pop.move(g.x() - self.pop.width() // 2, g.y() - self.pop.height() - 2)
        self.pop.show()
        self.pop.raise_()
        self.timer.start()

    def check(self):
        pos = QCursor.pos()
        near = self.btn.rect().adjusted(-6, -6, 6, 6)
        over_btn = near.contains(self.btn.mapFromGlobal(pos))
        pr = self.pop.geometry().adjusted(-6, -10, 6, 14)
        if self.slider.isSliderDown() or over_btn or pr.contains(pos):
            return
        self.pop.hide()
        self.timer.stop()


class VizBar(QWidget):
    """Cuadritos de fondo que bailan con la música; al parar, caen y desaparecen."""
    COLS, SQ, GAP = 32, 6, 2

    tint = None
    set_tint = _set_tint

    def __init__(self, pos_fn):
        super().__init__()
        cell = self.SQ + self.GAP
        self.cell = cell
        self.setFixedSize(self.COLS * cell + 4, 38)
        self.rows = (self.height() - 4) // cell
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.pos_fn, self.data, self.fps, self.state = pos_fn, None, 25, "stopped"
        self.lvl = [0.0] * self.COLS
        self.parts = []
        self.t = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.tick)

    def set_data(self, arr, fps):
        self.data, self.fps = arr, fps

    def set_width(self, px):
        """Pantallas grandes: más cuadritos (la barra de progreso se alarga con ellos)."""
        cols = max(32, (int(px) - 4) // self.cell)
        if cols == self.COLS:
            return
        self.COLS = cols
        self.lvl = (self.lvl + [0.0] * cols)[:cols]
        self.parts = []
        self.setFixedSize(cols * self.cell + 4, 38)

    def set_state(self, st):
        import random
        if st == self.state:
            return
        prev, self.state = self.state, st
        if st == "stopped":
            bottom = self.height() - 2
            for c, v in enumerate(self.lvl):
                for r in range(int(v + 0.5)):
                    self.parts.append([c * self.cell + 2, bottom - (r + 1) * self.cell + self.GAP,
                                       random.uniform(-10, 40), 1.0, random.uniform(-20, 20)])
                self.lvl[c] = 0.0
            self.data = None
        if st == "playing" or self.parts:
            self.timer.start()

    def tick(self):
        import math, random
        dt = 0.033
        self.t += dt
        if self.state == "playing":
            row = None
            if self.data is not None and len(self.data):
                i = min(len(self.data) - 1, max(0, int(self.pos_fn() / 1000.0 * self.fps)))
                row = self.data[i]
            for c in range(self.COLS):
                if row is not None:
                    tgt = float(row[c * len(row) // self.COLS]) ** 1.4 * self.rows
                else:   # mientras se analiza la canción: movimiento suave
                    tgt = (0.25 + 0.2 * math.sin(self.t * 4 + c * 0.6) + 0.15 * math.sin(self.t * 7 + c)) * self.rows
                self.lvl[c] = tgt if tgt > self.lvl[c] else max(tgt, self.lvl[c] - 9 * dt)
        gone = []
        for p in self.parts:
            p[2] += 900 * dt
            p[1] += p[2] * dt
            p[0] += p[4] * dt
            p[3] -= 1.6 * dt
            if p[3] <= 0 or p[1] > self.height():
                gone.append(p)
        for p in gone:
            self.parts.remove(p)
        if self.state != "playing" and not self.parts:
            self.timer.stop()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = tint_color(self)
        bottom = self.height() - 2
        p.setPen(Qt.PenStyle.NoPen)
        for c, v in enumerate(self.lvl):
            for r in range(int(v + 0.5)):
                a = 70 + int(60 * r / max(1, self.rows - 1))
                p.setBrush(QColor(base.red(), base.green(), base.blue(), a))
                p.drawRoundedRect(QRectF(c * self.cell + 2, bottom - (r + 1) * self.cell + self.GAP, self.SQ, self.SQ), 1.5, 1.5)
        for x, y, _vy, al, _vx in self.parts:
            p.setBrush(QColor(base.red(), base.green(), base.blue(), int(110 * max(0, al))))
            p.drawRoundedRect(QRectF(x, y, self.SQ, self.SQ), 1.5, 1.5)


class WideViz(QWidget):
    """Barra inferior con cuadritos a todo lo ancho que bailan al ritmo de la canción (en espejo: graves al centro).
    Se dibuja detrás de los mensajes de la barra de estado, que se pintan encima para que se sigan leyendo."""
    SQ, GAP = 7, 3

    tint = None
    set_tint = _set_tint

    def __init__(self, status_bar, src_viz):
        super().__init__(status_bar)
        self.sb, self.src = status_bar, src_viz
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.lvl, self.peak, self.t = [], [], 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.tick)
        status_bar.installEventFilter(self)
        status_bar.messageChanged.connect(lambda _m: self.update())
        self.hide()

    def eventFilter(self, obj, ev):
        if obj is self.sb and ev.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.setGeometry(self.sb.rect())
            self.lower()
        return False

    def cols(self):
        return max(8, (self.width() - 8) // (self.SQ + self.GAP))

    def rows(self):
        return max(2, (self.height() - 8) // (self.SQ + self.GAP))

    def start(self):
        if not self.timer.isActive():
            self.timer.start()

    def tick(self):
        import math
        dt = 0.033
        self.t += dt
        n, rows = self.cols(), self.rows()
        if len(self.lvl) != n:
            self.lvl, self.peak = [0.0] * n, [0.0] * n
        src = self.src
        playing = src.state == "playing"
        row = None
        if playing and src.data is not None and len(src.data):
            i = min(len(src.data) - 1, max(0, int(src.pos_fn() / 1000.0 * src.fps)))
            row = src.data[i]
        half = (n + 1) // 2
        for c in range(n):
            d = abs(c - (n - 1) / 2.0) / max(1.0, (n - 1) / 2.0)     # 0 en el centro, 1 en los bordes
            if row is not None:
                pos = d * (len(row) - 1)
                k = int(pos)
                f = pos - k
                v = float(row[k]) * (1 - f) + float(row[min(k + 1, len(row) - 1)]) * f
                tgt = (v ** 1.5) * rows * (1.0 - 0.25 * d)
            elif playing:   # mientras se analiza la canción: ola suave
                tgt = (0.3 + 0.22 * math.sin(self.t * 3 + c * 0.35) + 0.12 * math.sin(self.t * 5.3 + c * 0.9)) * rows * (1 - 0.4 * d)
            else:
                tgt = 0.0
            self.lvl[c] = tgt if tgt > self.lvl[c] else max(tgt, self.lvl[c] - 10 * dt)
            self.peak[c] = self.lvl[c] if self.lvl[c] > self.peak[c] else max(0.0, self.peak[c] - 3.2 * dt)
        if not playing and max(self.peak or [0]) <= 0.01:
            self.timer.stop()
        w = self.window()
        if w.isMinimized() or not self.isVisible():
            return   # con la ventana minimizada no se pinta nada
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = tint_color(self)
        hi = base.lighter(160)
        cell = self.SQ + self.GAP
        n, rows = self.cols(), self.rows()
        x0 = (self.width() - n * cell + self.GAP) / 2
        bottom = self.height() - 4
        p.setPen(Qt.PenStyle.NoPen)
        # «pantalla LED» apagada: se dibuja una sola vez en una imagen y luego solo se copia (mucho más ligero)
        bkey = (self.width(), self.height(), n, rows, base.rgba(), self.devicePixelRatioF())
        if getattr(self, "_bg_key", None) != bkey:
            dpr = self.devicePixelRatioF()
            bg = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
            bg.setDevicePixelRatio(dpr)
            bg.fill(Qt.GlobalColor.transparent)
            bp = QPainter(bg)
            bp.setRenderHint(QPainter.RenderHint.Antialiasing)
            bp.setPen(Qt.PenStyle.NoPen)
            bp.setBrush(QColor(base.red(), base.green(), base.blue(), 18))
            for c in range(n):
                for r in range(rows):
                    bp.drawRoundedRect(QRectF(x0 + c * cell, bottom - (r + 1) * cell + self.GAP, self.SQ, self.SQ), 2, 2)
            bp.end()
            self._bg, self._bg_key = bg, bkey
            self._cols_cache = {}
        p.drawPixmap(0, 0, self._bg)
        ccache = getattr(self, "_cols_cache", {})
        for c in range(n):
            v = self.lvl[c] if c < len(self.lvl) else 0.0
            pk = self.peak[c] if c < len(self.peak) else 0.0
            x = x0 + c * cell
            for r in range(min(rows, int(v + 0.5))):
                y = bottom - (r + 1) * cell + self.GAP
                col = ccache.get(r)
                if col is None:
                    t = r / max(1, rows - 1)
                    col = QColor(int(base.red() + (hi.red() - base.red()) * t), int(base.green() + (hi.green() - base.green()) * t),
                                 int(base.blue() + (hi.blue() - base.blue()) * t), 150 + int(80 * t))
                    ccache[r] = col
                p.setBrush(col)
                p.drawRoundedRect(QRectF(x, y, self.SQ, self.SQ), 2, 2)
            if pk > 0.6:   # tapita que cae despacio
                r = min(rows - 1, int(pk + 0.5))
                p.setBrush(QColor(255, 255, 255, 170))
                p.drawRoundedRect(QRectF(x, bottom - (r + 1) * cell + self.GAP + self.SQ - 2, self.SQ, 2), 1, 1)
        msg = self.sb.currentMessage()
        if msg:   # el mensaje, en una «pastilla» discreta con los colores del tema (rutas largas se recortan por el medio)
            f = QFont(p.font())
            f.setPointSizeF(max(8.0, f.pointSizeF() - 0.5))
            p.setFont(f)
            fm = QFontMetrics(f)
            text = fm.elidedText(msg, Qt.TextElideMode.ElideMiddle, max(80, int(self.width() * 0.45)))
            w = fm.horizontalAdvance(text) + 34
            h = fm.height() + 10
            r = QRectF(10, (self.height() - h) / 2, w, h)
            pal = self.palette()
            bg = QColor(pal.color(QPalette.ColorRole.Window))
            bg.setAlpha(225)
            p.setPen(QPen(QColor(base.red(), base.green(), base.blue(), 110), 1))
            p.setBrush(bg)
            p.drawRoundedRect(r, h / 2, h / 2)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(base)
            p.drawEllipse(QPointF(r.x() + 13, r.center().y()), 3, 3)
            p.setPen(pal.color(QPalette.ColorRole.WindowText))
            p.drawText(QRectF(r.x() + 23, r.y(), w - 28, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)


class PlaylistList(QListWidget):
    """Lista de reproducción: acepta canciones arrastradas desde el explorador y se reordena arrastrando."""
    dropped = pyqtSignal(list)
    reordered = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setObjectName("pl")
        self.setSpacing(3)
        self.setUniformItemSizes(True)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.source() is self:
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        e.acceptProposedAction()

    def dropEvent(self, e):
        if e.source() is self:
            super().dropEvent(e)
            self.reordered.emit()
        elif e.mimeData().hasUrls():
            self.dropped.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
            e.acceptProposedAction()


# ------------------------------------------------------------------ Widgets


class ClickSlider(QSlider):
    """Barra en la que un clic salta directamente a ese punto (y también se puede arrastrar).
    Muestra un globo con el valor al pasar el ratón y, si wheel_step > 0, se mueve con la rueda."""
    seekTo = pyqtSignal(int)

    def __init__(self, *a):
        super().__init__(*a)
        self.tip_fn, self.wheel_step = None, 0
        self.setMouseTracking(True)

    def _handle(self):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        return self.style().subControlRect(QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderHandle, self)

    def value_at(self, x, y=None):
        h = self._handle()
        if self.orientation() == Qt.Orientation.Vertical and y is not None:
            span = max(1, self.height() - h.height())
            py = max(0, min(span, int(y) - h.height() // 2))
            return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), py, span, True)
        span = max(1, self.width() - h.width())
        px = max(0, min(span, int(x) - h.width() // 2))
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), px, span)

    def show_tip(self, value, gpos):
        if self.tip_fn:
            QToolTip.showText(gpos, self.tip_fn(value), self)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and not self._handle().contains(e.position().toPoint()):
            v = self.value_at(e.position().x(), e.position().y())
            self.setValue(v)
            self.seekTo.emit(v)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        self.show_tip(self.value_at(e.position().x(), e.position().y()), e.globalPosition().toPoint())

    def leaveEvent(self, e):
        QToolTip.hideText()
        super().leaveEvent(e)

    def wheelEvent(self, e):
        if self.wheel_step:
            d = e.angleDelta().y()
            if d:
                self.setValue(self.value() + (self.wheel_step if d > 0 else -self.wheel_step))
                self.show_tip(self.value(), e.globalPosition().toPoint())
            e.accept()
        else:
            super().wheelEvent(e)


class PlayButton(QPushButton):
    """Botón de reproducir/pausa dibujado a mano: círculo con degradado y brillo al pasar el ratón."""
    tint = None
    set_tint = _set_tint

    def __init__(self):
        super().__init__()
        self.setFixedSize(36, 36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setObjectName("playbtn2")
        self.setFlat(True)
        self.playing = False

    def set_playing(self, on):
        self.playing = bool(on)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = tint_color(self)
        full = QRectF(self.rect())
        if self.underMouse() and self.isEnabled():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(base.red(), base.green(), base.blue(), 70))
            p.drawEllipse(full)
        r = full.adjusted(3, 3, -3, -3)
        if self.isDown():
            r = r.adjusted(1, 1, -1, -1)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, base.lighter(135))
        g.setColorAt(1, base.darker(120))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g if self.isEnabled() else QColor(120, 120, 130)))
        p.drawEllipse(r)
        p.setBrush(QColor("white"))
        c = r.center()
        if self.playing:
            p.drawRoundedRect(QRectF(c.x() - 5.5, c.y() - 6, 4, 12), 1.5, 1.5)
            p.drawRoundedRect(QRectF(c.x() + 1.5, c.y() - 6, 4, 12), 1.5, 1.5)
        else:
            p.drawPolygon(QPolygonF([QPointF(c.x() - 4, c.y() - 7), QPointF(c.x() - 4, c.y() + 7),
                                     QPointF(c.x() + 7, c.y())]))


class GlyphButton(QPushButton):
    """Botones del reproductor dibujados a mano (anterior, siguiente, detener, lista) con el color del programa,
    para que cambien junto con el botón de reproducir."""
    tint = None
    set_tint = _set_tint

    def __init__(self, kind, size=30):
        super().__init__()
        self.kind = kind
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFlat(True)

    def set_kind(self, kind):
        """Cambia el dibujo (por ejemplo el altavoz vol0…vol3 según el volumen)."""
        if kind != self.kind:
            self.kind = kind
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = tint_color(self)
        full = QRectF(self.rect())
        on = self.isEnabled()
        if self.underMouse() and on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(base.red(), base.green(), base.blue(), 70))
            p.drawEllipse(full)
        col = base.lighter(125) if on else QColor(120, 120, 130)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        c = full.center()
        if self.isDown():
            c = QPointF(c.x() + 0.8, c.y() + 0.8)
        x, y = c.x(), c.y()
        k = self.kind
        if k == "prev":
            p.drawRoundedRect(QRectF(x - 7, y - 6, 2.6, 12), 1, 1)
            p.drawPolygon(QPolygonF([QPointF(x + 7, y - 6.5), QPointF(x + 7, y + 6.5), QPointF(x - 3.5, y)]))
        elif k == "next":
            p.drawRoundedRect(QRectF(x + 4.4, y - 6, 2.6, 12), 1, 1)
            p.drawPolygon(QPolygonF([QPointF(x - 7, y - 6.5), QPointF(x - 7, y + 6.5), QPointF(x + 3.5, y)]))
        elif k == "stop":
            p.drawRoundedRect(QRectF(x - 5.5, y - 5.5, 11, 11), 2, 2)
        elif k != "list":   # el resto de iconos vienen de icons.py (por ejemplo «fx»)
            p.save()
            icons.draw_glyph(p, k, full.adjusted(5, 5, -5, -5), col)
            p.restore()
        else:   # lista
            for dy in (-5, 0, 5):
                p.drawRoundedRect(QRectF(x - 7, y + dy - 1.3, 14, 2.6), 1.3, 1.3)


class TreeEditDelegate(QStyledItemDelegate):
    """Cuadro para renombrar carpetas en el árbol: del alto de la fila, con borde de color y el nombre seleccionado."""
    def paint(self, p, option, index):
        tree = self.parent()
        if index.data(PATH_ROLE) in getattr(tree, "cut_paths", ()):
            p.save()
            p.setOpacity(0.42)
            super().paint(p, option, index)
            p.restore()
            return
        super().paint(p, option, index)

    def createEditor(self, parent, option, index):
        ed = super().createEditor(parent, option, index)
        if isinstance(ed, QLineEdit):
            ed.setObjectName("treeedit")
        return ed

    def setEditorData(self, editor, index):
        super().setEditorData(editor, index)
        if isinstance(editor, QLineEdit):
            editor.selectAll()

    def updateEditorGeometry(self, editor, option, index):
        r = option.rect
        vp = editor.parentWidget().rect() if editor.parentWidget() else r
        x = r.x() + option.decorationSize.width() + 6
        w = max(220, min(vp.width() - x - 4, r.width() + 120))
        editor.setGeometry(QRect(x, r.y() - 1, w, r.height() + 2))


class ClickGuard:
    """Filtra los temblores de un clic y los rebotes del botón (que abrían cosas «solas» con doble clic)."""

    def guard_press(self, e):
        self._g_org = e.position().toPoint() if e.button() == Qt.MouseButton.LeftButton else None
        self._g_free = False

    def guard_move(self, e):
        """True si este movimiento todavía es temblor de un clic y hay que ignorarlo."""
        org = getattr(self, "_g_org", None)
        if org is None or getattr(self, "_g_free", True) or not (e.buttons() & Qt.MouseButton.LeftButton):
            return False
        if (e.position().toPoint() - org).manhattanLength() < click_slop():
            return True
        self._g_free = True
        return False

    def guard_release(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._g_rel = (self.ev_ms(e), e.position().toPoint())
        self._g_org = None

    def guard_bounce(self, e):
        """True si este «doble clic» es en realidad un rebote del botón (llega demasiado rápido)."""
        last = getattr(self, "_g_rel", None)
        return last is not None and 0 <= self.ev_ms(e) - last[0] < CHATTER_MS

    @staticmethod
    def ev_ms(e):
        return e.timestamp()   # hora del evento en ms, la que da Windows (no la de cuando se procesa)


class FolderTree(ClickGuard, QTreeWidget):
    """Árbol de carpetas. Arrastra carpetas o canciones y suéltalas en otra carpeta,
    incluso desde un árbol hacia el otro."""
    dropped = pyqtSignal(list, str)

    def __init__(self, folder_icon):
        super().__init__()
        self.folder_icon = folder_icon
        self.setHeaderHidden(True)
        # barra horizontal: la columna crece con los nombres largos / carpetas muy anidadas
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.setAutoScrollMargin(40)
        self.setIndentation(16)
        self._hl = None
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)   # en su lugar se resalta la carpeta destino
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setAutoExpandDelay(-1)   # no abre carpetas por sí solo al arrastrar
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.itemExpanded.connect(self.on_expand)
        # desplazamiento suave propio mientras se arrastra algo encima (el de Qt iba a saltos y cada vez más rápido)
        self._ds_dir, self._ds_depth, self._ds_since, self._ds_auto = 0, 0.0, 0.0, None
        self._ds_timer = QTimer(self)
        self._ds_timer.setInterval(30)
        self._ds_timer.timeout.connect(self._ds_tick)
        self.setItemDelegate(TreeEditDelegate(self))

    def viewportEvent(self, e):
        # la columna mide al menos lo que el árbol: la carpeta elegida se resalta en toda la fila (como en la lista),
        # no solo hasta donde acaba el nombre más largo. Con nombres más largos sigue saliendo la barra horizontal.
        if e.type() == QEvent.Type.Resize:
            w = self.viewport().width()
            if w > 0 and self.header().minimumSectionSize() != w:
                self.header().setMinimumSectionSize(w)
        return super().viewportEvent(e)

    # ---- sombrear varias carpetas (arrastrando hacia arriba/abajo desde una no elegida) o arrastrarlas
    def mousePressEvent(self, e):
        it = self.itemAt(e.position().toPoint())
        left = e.button() == Qt.MouseButton.LeftButton
        self._t_press = e.position().toPoint() if left else None
        self._t_item = it
        # Qt decide «arrastrar» ya en el primer movimiento: si pulsas una carpeta no elegida, de entrada se sombrea;
        # si luego mueves hacia un lado, la arrastramos nosotros
        self._t_free = left and it is not None and not it.isSelected() and not (
            e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
        if self._t_free:
            self.setDragEnabled(False)
        self.guard_press(e)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.guard_bounce(e):   # rebote del botón: cuenta como un solo clic
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def mouseMoveEvent(self, e):
        if self.guard_move(e):   # temblor de la mano durante el clic
            e.accept()
            return
        pp = getattr(self, "_t_press", None)
        if pp is not None and getattr(self, "_t_free", False) and e.buttons() & Qt.MouseButton.LeftButton:
            d = e.position().toPoint() - pp
            if d.manhattanLength() >= click_slop():
                self._t_free = False
                if abs(d.x()) > abs(d.y()) and self._t_item is not None:   # hacia un lado: arrastrar esa carpeta
                    it = self._t_item
                    self._t_press = None
                    self.setState(QAbstractItemView.State.NoState)
                    self.clearSelection()
                    it.setSelected(True)
                    self.setCurrentItem(it)
                    self.setDragEnabled(True)
                    self.startDrag(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction)
                    return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self.guard_release(e)
        super().mouseReleaseEvent(e)
        self._t_press, self._t_free = None, False
        if not self.dragEnabled():
            self.setDragEnabled(True)

    # ---- arrastrar y soltar
    def mimeData(self, items):
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(i.data(0, PATH_ROLE)) for i in items if i.data(0, PATH_ROLE)])
        return md

    def startDrag(self, supportedActions):
        items = self.selectedItems()
        if not items:
            return
        drag = QDrag(self)
        drag.setMimeData(self.mimeData(items))
        drag.setPixmap(self.folder_icon.pixmap(QSize(32, 32)))
        DRAG_ACTIVE[0] = True
        try:
            drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, Qt.DropAction.CopyAction)
        finally:
            DRAG_ACTIVE[0] = False

    def dragEnterEvent(self, e):
        if self._ds_auto is None:
            self._ds_auto = self.hasAutoScroll()
            self.setAutoScroll(False)
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    DS_MARGIN = 34      # px desde el borde en los que el árbol empieza a desplazarse
    DS_WAIT = 0.35      # s que hay que quedarse en el borde antes de que se mueva
    DS_MAX = 7          # px por paso (cada 30 ms) en el mismo borde: ~230 px/s como mucho

    def drag_edge(self, y):
        """Decide si el árbol debe desplazarse según dónde está el ratón al arrastrar: solo cerca del borde, después
        de una pequeña espera, y más rápido cuanto más pegado al borde."""
        h, m = self.viewport().height(), self.DS_MARGIN
        if y < m:
            d, depth = -1, (m - y) / m
        elif y > h - m:
            d, depth = 1, (y - (h - m)) / m
        else:
            d, depth = 0, 0.0
        if d != self._ds_dir:
            self._ds_since = time.monotonic()
        self._ds_dir, self._ds_depth = d, max(0.0, min(1.0, depth))
        if d and not self._ds_timer.isActive():
            self._ds_timer.start()
        elif not d:
            self._ds_timer.stop()

    def _ds_tick(self):
        if not self._ds_dir:
            self._ds_timer.stop()
            return
        if time.monotonic() - self._ds_since < self.DS_WAIT:
            return
        sb = self.verticalScrollBar()
        sb.setValue(sb.value() + self._ds_dir * max(1, round(self._ds_depth * self.DS_MAX)))
        it = self.itemAt(self.viewport().mapFromGlobal(QCursor.pos()))
        self.set_highlight(it if it is not None and it.data(0, PATH_ROLE) else None)

    def _ds_stop(self):
        self._ds_timer.stop()
        self._ds_dir = 0
        if self._ds_auto is not None:
            self.setAutoScroll(self._ds_auto)
            self._ds_auto = None

    def set_highlight(self, it):
        if it is self._hl:
            return
        if self._hl is not None:
            try:
                self._hl.setBackground(0, QBrush())
            except RuntimeError:
                pass
        self._hl = it
        if it is not None:
            c = QColor(self.palette().color(QPalette.ColorRole.Highlight))
            c.setAlpha(120)
            it.setBackground(0, QBrush(c))

    def dragMoveEvent(self, e):
        super().dragMoveEvent(e)
        self.drag_edge(e.position().y())
        it = self.itemAt(e.position().toPoint())
        self.set_highlight(it if it is not None and it.data(0, PATH_ROLE) else None)
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self.set_highlight(None)
        self._ds_stop()
        super().dragLeaveEvent(e)

    def dropEvent(self, e):
        self.set_highlight(None)
        self._ds_stop()
        it = self.itemAt(e.position().toPoint())
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        e.setDropAction(Qt.DropAction.CopyAction)  # evita que la vista borre nada por su cuenta
        e.accept()
        self.setState(QAbstractItemView.State.NoState)
        self.viewport().update()
        if it is not None and it.data(0, PATH_ROLE):
            self.dropped.emit(paths, it.data(0, PATH_ROLE))

    # ---- contenido (carga perezosa de subcarpetas)
    def make_item(self, path, text=None):
        it = QTreeWidgetItem([text or os.path.basename(path) or path])
        it.setData(0, PATH_ROLE, path)
        it.setIcon(0, self.folder_icon)
        return it

    def add_placeholder(self, item):
        if has_subdirs(item.data(0, PATH_ROLE)):
            ph = QTreeWidgetItem(["…"])
            ph.setFlags(Qt.ItemFlag.ItemIsEnabled)   # no se puede seleccionar ni marcar
            item.addChild(ph)

    def build(self, entries):
        self.clear()
        for name, p, kind in entries:
            it = self.make_item(p, name)
            it.setData(0, KIND_ROLE, kind)
            self.addTopLevelItem(it)
            self.add_placeholder(it)

    def on_expand(self, item):
        if item.childCount() == 1 and item.child(0).data(0, PATH_ROLE) is None:
            self.rebuild_children(item, set())

    def rebuild_children(self, item, exp):
        item.takeChildren()
        for name, p in subdirs(item.data(0, PATH_ROLE)):
            ch = self.make_item(p, name)
            item.addChild(ch)
            if p in exp:
                self.rebuild_children(ch, exp)
                ch.setExpanded(True)
            else:
                self.add_placeholder(ch)

    def all_items(self):
        stack = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
        while stack:
            it = stack.pop()
            yield it
            stack.extend(it.child(i) for i in range(it.childCount()))

    def keep_scroll(self):
        """Devuelve una función que deja el árbol desplazado donde estaba (al refrescar no salta abajo)."""
        vs, hs = self.verticalScrollBar().value(), self.horizontalScrollBar().value()

        def back():
            self.verticalScrollBar().setValue(vs)
            self.horizontalScrollBar().setValue(hs)
        return back

    def refresh(self):
        back = self.keep_scroll()
        exp = {it.data(0, PATH_ROLE) for it in self.all_items() if it.isExpanded()}
        cur = self.currentItem()
        curp = cur.data(0, PATH_ROLE) if cur else None
        self.setUpdatesEnabled(False)
        auto = self.hasAutoScroll()
        self.setAutoScroll(False)   # elegir la carpeta actual no debe mover el árbol
        self.blockSignals(True)
        for i in range(self.topLevelItemCount()):
            top = self.topLevelItem(i)
            if top.isExpanded():
                self.rebuild_children(top, exp)
            else:
                top.takeChildren()
                self.add_placeholder(top)
        for it in self.all_items():
            if it.data(0, PATH_ROLE) == curp:
                self.setCurrentItem(it)
                break
        for it in self.all_items():          # al seleccionar, Qt abre las carpetas padre: deja cada una como estaba
            p = it.data(0, PATH_ROLE)
            if p is not None and it.isExpanded() != (p in exp) and it.childCount():
                it.setExpanded(p in exp)
        self.blockSignals(False)
        self.setAutoScroll(auto)
        back()
        self.setUpdatesEnabled(True)
        QTimer.singleShot(0, back)

    def reveal(self, path):
        """Expande el árbol hasta la carpeta indicada y la selecciona."""
        npath = norm(path)
        for i in range(self.topLevelItemCount()):
            item = self.topLevelItem(i)
            tp = norm(item.data(0, PATH_ROLE))
            # «D:\» (raíz de una unidad) ya termina en la barra: no se le añade otra
            if not (npath == tp or npath.startswith(tp.rstrip(os.sep) + os.sep)):
                continue
            while norm(item.data(0, PATH_ROLE)) != npath:
                item.setExpanded(True)  # carga sus subcarpetas
                nxt = None
                for j in range(item.childCount()):
                    cp = item.child(j).data(0, PATH_ROLE)
                    if cp and (npath == norm(cp) or npath.startswith(norm(cp).rstrip(os.sep) + os.sep)):
                        nxt = item.child(j)
                        break
                if nxt is None:
                    return False
                item = nxt
            self.setCurrentItem(item)
            self.scrollToItem(item)
            return True
        return False

    def selected_dirs(self):
        return [i.data(0, PATH_ROLE) for i in self.selectedItems() if i.data(0, PATH_ROLE)]


class MetaAIDialog(QDialog):
    def __init__(self, main, path, settings):
        super().__init__(main)
        self.main, self.path, self.settings, self.worker = main, path, settings, None
        self.setWindowTitle("✨ Rellenar metadatos con IA")
        self.resize(520, 520)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Escribe el nombre de la canción y el artista. La IA buscará los datos y podrás revisarlos "
                           "antes de aplicarlos. Puede equivocarse: comprueba lo importante."))
        v.itemAt(0).widget().setWordWrap(True)
        base = os.path.splitext(os.path.basename(path))[0]
        title, artist = main.val(path, "title"), main.val(path, "artist")
        if not title and " - " in base:
            artist, title = [x.strip() for x in base.split(" - ", 1)]
        if not title:
            title = base
        f = QFormLayout()
        self.t_le, self.a_le = QLineEdit(title), QLineEdit(artist)
        f.addRow("Canción", self.t_le)
        f.addRow("Artista", self.a_le)
        v.addLayout(f)
        self.go = QPushButton("🔎 Buscar con IA")
        self.go.setObjectName("accent")
        self.go.clicked.connect(self.search)
        v.addWidget(self.go)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        self.res_box = QGroupBox("Resultado (puedes corregirlo)")
        rf = QFormLayout(self.res_box)
        self.res = {}
        for k, n in FIELDS:
            cb = QComboBox()
            cb.setEditable(True)            # se puede elegir una opción o escribir otra
            cb.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            cb.setMinimumContentsLength(18)
            self.res[k] = cb
            rf.addRow(n, cb)
        self.res_box.setEnabled(False)
        v.addWidget(self.res_box, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.apply_btn = QPushButton("✔ Aplicar a la canción")
        self.apply_btn.setObjectName("accent")
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self.apply)
        cl = QPushButton("Cerrar")
        cl.clicked.connect(self.reject)
        row.addWidget(self.apply_btn)
        row.addWidget(cl)
        v.addLayout(row)

    def search(self):
        t, a = self.t_le.text().strip(), self.a_le.text().strip()
        if not t:
            self.status.setText("Escribe el nombre de la canción.")
            return
        self.go.setEnabled(False)
        self.status.setText("Buscando en iTunes, Deezer, MusicBrainz, Discogs y con la IA…")
        prov, model, key = self.settings
        tok = secret.get(self.main.cfg, "discogs_token")
        self.worker = keep_thread_alive(MetaAIWorker(prov, model, key, t, a, tok))
        self.worker.result.connect(self.on_result)
        self.worker.failed.connect(self.on_fail)
        self.worker.start()

    def done(self, r):
        # se cierra con la búsqueda en marcha: el hilo sigue guardado hasta acabar, pero ya no avisa a esta ventana
        w, self.worker = self.worker, None
        if w is not None:
            detach_thread(w, w.result, w.failed)
        super().done(r)

    def on_fail(self, msg):
        self.go.setEnabled(True)
        self.status.setText("No se pudo: " + msg)

    def on_result(self, data):
        self.go.setEnabled(True)
        if not data:
            self.status.setText("La IA no encontró datos fiables de esa canción. Prueba a escribir mejor el título o el artista.")
            return
        opts = data.pop("_options", {})
        for k, cb in self.res.items():
            try:
                cb.activated.disconnect()
            except TypeError:
                pass
            cb.clear()
            best = data.get(k, "")
            choices = [(v_, list(srcs_)) for v_, srcs_ in opts.get(k, [])]
            if best and all(best.lower() != v_.lower() for v_, _ in choices):
                choices.insert(0, (best, ["IA"]))
            for v_, srcs_ in choices:   # cada opción dice de dónde salió
                cb.addItem(f"{v_}     ←  {', '.join(T(x) for x in srcs_)}", v_)
                cb.setItemData(cb.count() - 1, T("Fuente: ") + ", ".join(T(x) for x in srcs_), Qt.ItemDataRole.ToolTipRole)
            # al elegir una opción, en el cuadro queda solo el valor (sin el nombre de la fuente)
            cb.activated.connect(lambda i, cb=cb: cb.setEditText(str(cb.itemData(i) or "")))
            cb.setEditText(best)
            n_ = len(choices)
            cb.setToolTip(T(f"{n_} opciones: ") + " · ".join(f"{v_} ({', '.join(srcs_)})" for v_, srcs_ in choices) if n_ else "")
            cb.setStyleSheet("QComboBox { border: 1px solid palette(highlight); }" if n_ > 1 else "")
        srcs = sorted({src for lst in opts.values() for _, srcs_ in lst for src in srcs_})
        self.res_box.setEnabled(True)
        self.apply_btn.setEnabled(True)
        self.status.setText(T("Fuentes: ") + (", ".join(srcs) or "IA") + ". " +
                            T("Los campos con borde de color tienen varias opciones: ábrelos para elegir. Solo se aplican los campos que no estén vacíos."))

    def apply(self):
        vals = {k: cb.currentText().strip() for k, cb in self.res.items() if cb.currentText().strip()}
        self.main.apply_ai_meta(self.path, vals)
        self.accept()


class GenreChat(QDialog):
    """Ventana para conversar con la IA y cuestionar/repensar el género de una canción."""
    QUICK = ["¿Estás seguro de esa decisión?",
             "Compara las opciones y dime cuál encaja mejor",
             "Dame más subgéneros posibles"]

    def __init__(self, main, path, settings):
        super().__init__(main)
        self.main, self.path, self.settings = main, path, settings
        self.history = main.chats.setdefault(path, [])
        self.worker, self.last_text = None, ""
        name = os.path.splitext(os.path.basename(path))[0]
        self.setWindowTitle(f"Hablar con la IA — {name}")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(580, 580)
        lay = QVBoxLayout(self)
        self.view = QTextBrowser()
        lay.addWidget(self.view, 1)
        qrow = QHBoxLayout()
        for t in self.QUICK:
            b = QPushButton(t)
            b.clicked.connect(lambda _=False, t=t: self.send(t))
            qrow.addWidget(b)
        lay.addLayout(qrow)
        irow = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("Escribe tu duda o tu opinión… (Enter para enviar)")
        self.input.returnPressed.connect(self.send)
        self.btn_send = QPushButton("Enviar")
        self.btn_send.clicked.connect(self.send)
        irow.addWidget(self.input, 1)
        irow.addWidget(self.btn_send)
        lay.addLayout(irow)
        arow = QHBoxLayout()
        arow.addWidget(QLabel("Género a aplicar:"))
        self.apply_le = QLineEdit(main.val(path, "genre"))
        btn_apply = QPushButton("✔ Aplicar a la canción")
        btn_apply.clicked.connect(self.apply)
        arow.addWidget(self.apply_le, 1)
        arow.addWidget(btn_apply)
        lay.addLayout(arow)
        self.render()

    def system_prompt(self):
        m, p = self.main, self.path
        opts = ", ".join(v for _, v in m.suggestions.get(p, [])) or "(ninguna todavía)"
        return (
            "Eres un experto en música que ayuda a elegir el género o subgénero correcto para "
            "etiquetar una canción. "
            f"Canción: «{m.val(p, 'title') or os.path.splitext(os.path.basename(p))[0]}» · "
            f"artista: {m.val(p, 'artist') or 'desconocido'} · álbum: {m.val(p, 'album') or 'desconocido'} · "
            f"año: {m.val(p, 'date') or 'desconocido'}. Género actual: {m.val(p, 'genre') or 'ninguno'}. "
            f"Opciones sugeridas antes: {opts}. "
            "Responde en español, breve y razonado. Si la persona cuestiona la decisión, evalúala con "
            "honestidad: reconoce si te equivocaste y, si no, explica por qué la mantienes. No inventes "
            "datos: si no estás seguro, dilo. Cuando tengas una recomendación final, termina con una "
            "línea exacta: GÉNERO_SUGERIDO: <género o subgénero>")

    def render(self, thinking=False):
        parts = []
        if not self.history:
            parts.append("<p><i>Pregúntale lo que quieras sobre el género de esta canción: si está bien "
                         "elegido, por qué ese subgénero, o pídele alternativas.</i></p>")
        for m in self.history:
            if m["role"] == "user":
                parts.append("<p><b>Tú:</b> " + html.escape(m["content"]).replace("\n", "<br>") + "</p>")
            else:
                txt = re.sub(r"\n?GÉNERO_SUGERIDO:.*", "", m["content"]).strip()
                parts.append("<p><b>IA:</b> " + html.escape(txt).replace("\n", "<br>") + "</p>")
        if thinking:
            parts.append("<p><i>La IA está pensando…</i></p>")
        self.view.setHtml("".join(parts))
        sb = self.view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def send(self, text=None):
        text = (text if isinstance(text, str) else self.input.text()).strip()
        if not text or self.worker is not None:
            return
        self.last_text = text
        self.input.clear()
        self.history.append({"role": "user", "content": text})
        self.render(thinking=True)
        self.btn_send.setEnabled(False)
        prov, model, key = self.settings
        self.worker = keep_thread_alive(ChatWorker(prov, model, key, list(self.history), self.system_prompt()))
        self.worker.reply.connect(self.on_reply)
        self.worker.failed.connect(self.on_fail)
        self.worker.start()

    def _stop_listening(self):
        """La ventana se cierra (y se borra) con la IA todavía pensando: el hilo sigue guardado hasta acabar, pero
        ya no avisa a esta ventana. La pregunta sin respuesta se quita de la conversación."""
        w, self.worker = self.worker, None
        if w is None:
            return
        detach_thread(w, w.reply, w.failed)
        if self.history and self.history[-1]["role"] == "user":
            self.history.pop()

    def done(self, r):
        self._stop_listening()
        super().done(r)

    def closeEvent(self, e):
        self._stop_listening()
        super().closeEvent(e)

    def on_reply(self, text):
        self.worker = None
        self.btn_send.setEnabled(True)
        self.history.append({"role": "assistant", "content": text})
        m = re.search(r"GÉNERO_SUGERIDO:\s*(.+)", text)
        if m:
            self.apply_le.setText(m.group(1).strip().strip("«»\"'*. "))
        self.render()

    def on_fail(self, msg):
        self.worker = None
        self.btn_send.setEnabled(True)
        if self.history and self.history[-1]["role"] == "user":
            self.history.pop()
        self.input.setText(self.last_text)  # para reintentar sin volver a escribir
        self.render()
        QMessageBox.warning(self, "Error de IA", msg)

    def apply(self):
        self.main.apply_genre(self.path, self.apply_le.text().strip())


class RenameBox(QPlainTextEdit):
    """Cuadro para renombrar en modo iconos, como el Explorador de Windows: del ancho del icono, el nombre se parte
    en varias líneas y el cuadro crece hacia abajo. Enter guarda, Esc cancela."""
    done = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("renamebox")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(2)
        opt = self.document().defaultTextOption()
        opt.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.document().setDefaultTextOption(opt)
        self.textChanged.connect(self.fit)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.done.emit()
            return
        super().keyPressEvent(e)

    def insertFromMimeData(self, src):
        self.insertPlainText(src.text().replace("\r", " ").replace("\n", " "))

    def fit(self):
        """Mismo ancho que la tarjeta y alto según las líneas del nombre: si no cabe en la tarjeta, la tarjeta
        «crece» hacia abajo (el borde del cuadro es del mismo color que la tarjeta)."""
        fm = self.fontMetrics()
        b = 2 * self.frameWidth() + int(2 * self.document().documentMargin())
        inner = max(20, self.width() - b - 6)
        br = fm.boundingRect(QRect(0, 0, inner, 10000),
                             int(Qt.TextFlag.TextWrapAnywhere.value | Qt.AlignmentFlag.AlignHCenter.value),
                             self.toPlainText() or " ")
        h = max(getattr(self, "min_h", 30), br.height() + b + 6)
        if h != self.height():
            self.resize(self.width(), h)
        self.ensureCursorVisible()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self.fit)


class SongDelegate(QStyledItemDelegate):
    """Delegado de la lista en modo iconos/lista: los nombres largos se ven en varias líneas (no se cortan con «…»
    a la primera) y el cuadro para renombrar es ancho y se ve entero."""
    def __init__(self, lst):
        super().__init__(lst)
        self.lst = lst

    def _icons(self):
        return self.lst.viewMode() == QListView.ViewMode.IconMode and self.lst.gridSize().isValid()

    def sizeHint(self, option, index):
        if self._icons():   # todas del mismo tamaño que la cuadrícula: caben 3 líneas de nombre
            g = self.lst.gridSize()
            return QSize(g.width() - 6, g.height() - 6)
        return super().sizeHint(option, index)

    def paint(self, p, option, index):
        if index.data(PATH_ROLE) in getattr(self.lst, "cut_paths", ()):
            p.save()
            p.setOpacity(0.42)   # cortado (Ctrl+X): se ve medio transparente, como en el Explorador
            self._paint(p, option, index)
            p.restore()
            return
        self._paint(p, option, index)

    def _paint(self, p, option, index):
        ed = getattr(self, "editing", None)
        if ed is not None and ed.isValid() and ed == QPersistentModelIndex(index):
            # renombrando: la tarjeta de color se queda igual (mismo tamaño); solo se oculta el nombre, que se
            # escribe en el cuadro fijo que va dentro de la tarjeta, en el mismo sitio
            opt = QStyleOptionViewItem(option)
            self.initStyleOption(opt, index)
            opt.text = ""
            st = opt.widget.style() if opt.widget else QApplication.style()
            st.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, p, opt.widget)
        else:
            super().paint(p, option, index)
        if option.state & QStyle.StateFlag.State_Selected:
            # la portada de la canción elegida se ve con sus colores reales (sin el tinte de color encima)
            opt = QStyleOptionViewItem(option)
            self.initStyleOption(opt, index)
            if not opt.icon.isNull():
                st = (opt.widget.style() if opt.widget else QApplication.style())
                r = st.subElementRect(QStyle.SubElement.SE_ItemViewItemDecoration, opt, opt.widget)
                pm = opt.icon.pixmap(opt.decorationSize, QIcon.Mode.Normal)
                if not pm.isNull() and r.isValid():
                    sz = pm.deviceIndependentSize().toSize()
                    x = r.x() + (r.width() - sz.width()) // 2
                    y = r.y() + (r.height() - sz.height()) // 2
                    p.drawPixmap(x, y, pm)

    def createEditor(self, parent, option, index):
        if self._icons():
            ed = RenameBox(parent)
            ed.done.connect(lambda ed=ed: (self.commitData.emit(ed),
                                           self.closeEditor.emit(ed, QAbstractItemDelegate.EndEditHint.NoHint)))
            self.editing = QPersistentModelIndex(index)
            ed.destroyed.connect(self._edit_done)
            return ed
        ed = super().createEditor(parent, option, index)
        if isinstance(ed, QLineEdit):
            ed.setObjectName("renameedit")
            if self._icons():
                ed.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.editing = QPersistentModelIndex(index)   # mientras se escribe, el nombre de debajo no se pinta
            ed.destroyed.connect(self._edit_done)
        return ed

    def _edit_done(self, *_):
        self.editing = None
        try:
            self.lst.viewport().update()
        except RuntimeError:
            pass

    def setEditorData(self, editor, index):
        if isinstance(editor, RenameBox):
            editor.setPlainText(str(index.data(Qt.ItemDataRole.DisplayRole) or ""))
            editor.selectAll()
            editor.fit()
            return
        super().setEditorData(editor, index)
        if isinstance(editor, QLineEdit):
            editor.selectAll()

    def setModelData(self, editor, model, index):
        if isinstance(editor, RenameBox):
            model.setData(index, " ".join(editor.toPlainText().split()), Qt.ItemDataRole.EditRole)
            return
        super().setModelData(editor, model, index)

    def updateEditorGeometry(self, editor, option, index):
        r = option.rect
        vp = self.lst.viewport().rect()
        isz = self.lst.iconSize()
        if isinstance(editor, RenameBox):   # parte de abajo de la tarjeta: mismo ancho; crece si el nombre es largo
            y = r.top() + isz.height() + 2
            editor.min_h = max(30, r.bottom() - y + 1)
            editor.setGeometry(QRect(r.x(), y, r.width(), max(editor.min_h, editor.height())))
            editor.fit()
            return
        if self._icons():
            # cuadro compacto justo donde va el nombre (el nombre viejo se oculta mientras escribes)
            w = min(max(r.width() + 24, 190), vp.width() - 8)
            x = max(4, min(r.center().x() - w // 2, vp.width() - w - 4))
            h = 28
            y = min(r.top() + isz.height() + 8, vp.height() - h - 2)
            editor.setGeometry(QRect(x, y, w, h))
        else:
            x = r.x() + isz.width() + 10
            w = max(min(vp.width() - x - 6, 520), 220)
            h = max(r.height(), 28)
            editor.setGeometry(QRect(x, r.y() + (r.height() - h) // 2, w, h))


class SongList(ClickGuard, QListWidget):
    """Canciones (y subcarpetas) como en un explorador. El arrastre se maneja a mano para
    que funcione siempre: se puede soltar sobre una carpeta de esta lista o de los árboles."""
    dropped = pyqtSignal(list, str)
    selection_done = pyqtSignal()  # el usuario soltó el botón: ya terminó de seleccionar

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setDragEnabled(False)  # el arrastre lo iniciamos nosotros (más fiable en modo iconos)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self._press, self._press_item, self._hover = None, None, None
        self._selecting = False
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(48)
        self.overlay = QLabel(self.viewport())
        self.overlay.setObjectName("hint")
        self.overlay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.overlay.setWordWrap(True)
        self.overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.overlay.hide()
        self._auto = QTimer(self)
        self._auto.setInterval(30)
        self._auto.timeout.connect(self._auto_tick)

    def _auto_tick(self):
        """Al sombrear y llevar el ratón por debajo (o encima) de la lista, se desplaza rápido: más lejos = más rápido."""
        if not self.selecting:
            self._auto.stop()
            return
        lp = self.viewport().mapFromGlobal(QCursor.pos())
        h = self.viewport().height()
        edge = 28
        if lp.y() > h - edge:
            dist = lp.y() - (h - edge)
        elif lp.y() < edge:
            dist = lp.y() - edge
        else:
            return
        step = int(max(10, min(140, abs(dist) * 0.9))) * (1 if dist > 0 else -1)
        sb = self.verticalScrollBar()
        old = sb.value()
        sb.setValue(old + step)
        if sb.value() != old:
            self._nudge()   # que la selección siga al ratón

    @property
    def selecting(self):
        """True mientras se mantiene apretado el botón izquierdo (arrastrando el recuadro de selección)."""
        return self._selecting and bool(QApplication.mouseButtons() & Qt.MouseButton.LeftButton)

    def wheelEvent(self, e):
        super().wheelEvent(e)
        if self.selecting:  # sigue seleccionando mientras bajas con la rueda
            QTimer.singleShot(0, self._nudge)

    def _nudge(self):
        if not self.selecting:
            return
        try:
            gp = QCursor.pos()
            lp = self.viewport().mapFromGlobal(gp)
            ev = QMouseEvent(QEvent.Type.MouseMove, QPointF(lp), QPointF(gp), Qt.MouseButton.NoButton,
                             QApplication.mouseButtons(), QApplication.keyboardModifiers())
            QApplication.sendEvent(self.viewport(), ev)  # hace que el recuadro y la selección se actualicen
        except Exception:
            note_quiet()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.overlay.setGeometry(self.viewport().rect())

    def mimeData(self, items):
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(i.data(PATH_ROLE)) for i in items])
        return md

    def _clear_band(self):
        """El arrastre se «come» el soltar del ratón y la lista se quedaba con el recuadro de selección pintado.
        Se le envía un «soltar» de mentira para que lo borre."""
        try:
            lp = self.viewport().mapFromGlobal(QCursor.pos())
            ev = QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(lp), QPointF(QCursor.pos()), Qt.MouseButton.LeftButton,
                             Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
            sel = [self.item(r) for r in range(self.count()) if self.item(r).isSelected()]
            self.blockSignals(True)
            QListWidget.mouseReleaseEvent(self, ev)
            for it in sel:   # que el «soltar» falso no cambie lo que estaba elegido
                it.setSelected(True)
            self.blockSignals(False)
            self.viewport().update()
        except Exception:
            self.blockSignals(False)

    def reset_state(self):
        """Tras un arrastre propio, Qt puede quedarse «seleccionando» (recuadro fantasma y selección pegada). Lo limpia."""
        try:
            self.setState(QAbstractItemView.State.NoState)
        except Exception:
            note_quiet()
        for rb in self.findChildren(QRubberBand):
            rb.hide()
        self._selecting = False
        self.viewport().update()

    # ---- iniciar el arrastre
    def mousePressEvent(self, e):
        if not (QApplication.mouseButtons() & ~Qt.MouseButton.LeftButton) and self.state() != QAbstractItemView.State.NoState:
            self.reset_state()
        self._keep_multi = None
        self.guard_press(e)
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.position().toPoint()
            self._press_item = self.itemAt(self._press)
            self._press_unsel = self._press_item is not None and not self._press_item.isSelected()
            self._band_from = None
            self._selecting = True
            self._auto.start()
            it = self._press_item
            if it is not None and it.isSelected() and len(self.selectedItems()) > 1:
                # pulsas sobre una de varias ya elegidas (aunque tengas Shift o Ctrl apretado): la selección no se toca
                # hasta saber si es un clic o un arrastre; así se arrastran TODAS las elegidas
                self._keep_multi = it
                self._keep_sel = list(self.selectedItems())
                self._keep_ev = e.clone() if hasattr(e, "clone") else None
                self._selecting = False
                return
        else:
            self._press, self._press_item = None, None
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.guard_move(e):   # temblor de la mano durante el clic: ni sombrea ni arrastra
            e.accept()
            return
        if (self._press is not None and self._press_item is not None
                and e.buttons() & Qt.MouseButton.LeftButton
                and (e.position().toPoint() - self._press).manhattanLength() >= click_slop()):
            d = e.position().toPoint() - self._press
            if (self.viewMode() == QListView.ViewMode.ListMode and getattr(self, "_press_unsel", False)
                    and abs(d.y()) >= 2 * abs(d.x())):
                # modo lista/detalles: arrastrar claramente hacia arriba/abajo desde una canción no elegida = sombrear
                # varias. Si después el ratón sale de la lista por un lado (hacia las carpetas), se convierte en arrastre.
                self._band_from = (self._press_item, self._press)
                self._press, self._press_item = None, None
                super().mouseMoveEvent(e)
                return
            item, self._press, self._press_item = self._press_item, None, None
            snap = getattr(self, "_keep_sel", None) if self._keep_multi is not None else None
            self._keep_multi, self._keep_sel, self._keep_ev = None, None, None
            if snap:   # por si algo cambió la selección entre el clic y el arrastre: se vuelven a marcar todas
                for x in snap:
                    try:
                        x.setSelected(True)
                    except RuntimeError:
                        pass
            self.begin_drag(item)
            return
        bf = getattr(self, "_band_from", None)
        if bf is not None and e.buttons() & Qt.MouseButton.LeftButton:
            p = e.position().toPoint()
            if p.x() < 0 or p.x() > self.viewport().width():   # sale por un lado: querías mover, no sombrear
                item, p0 = bf
                self._band_from = None
                try:
                    many = abs(p.y() - p0.y()) >= 2.5 * max(18, self.visualItemRect(item).height())
                except RuntimeError:
                    return
                keep = list(self.selectedItems()) if many else [item]
                self.reset_state()
                self._clear_band()
                self.blockSignals(True)
                self.clearSelection()
                for x in keep:   # sombreado largo: se mueven todas; un poco sin querer: solo la que agarraste
                    x.setSelected(True)
                self.setCurrentItem(item)
                self.blockSignals(False)
                self.itemSelectionChanged.emit()
                self.begin_drag(item)
                return
        super().mouseMoveEvent(e)

    def mouseDoubleClickEvent(self, e):
        # el doble clic siempre abre/reproduce lo que está bajo el cursor (aunque antes hubiera varias elegidas)
        if e.button() == Qt.MouseButton.LeftButton and self.guard_bounce(e):
            e.accept()   # rebote del botón del ratón: no abre ni reproduce nada
            return
        it = self.itemAt(e.position().toPoint())
        if e.button() == Qt.MouseButton.LeftButton and it is not None:
            self._keep_multi = None
            self.clearSelection()
            it.setSelected(True)
            self.setCurrentItem(it)
            self.itemDoubleClicked.emit(it)
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def mouseReleaseEvent(self, e):
        self._band_from = None
        self.guard_release(e)
        self._press, self._press_item = None, None
        keep = getattr(self, "_keep_multi", None)
        self._keep_multi = None
        if keep is not None and e.button() == Qt.MouseButton.LeftButton:
            # fue un clic (no un arrastre)
            pe = getattr(self, "_keep_ev", None)
            self._keep_ev = None
            if pe is not None and pe.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
                super().mousePressEvent(pe)   # con Ctrl/Shift: se comporta como siempre (quitar / ampliar)
                super().mouseReleaseEvent(e)
            else:   # sin teclas: ahora sí queda elegida solo esa
                self.clearSelection()
                keep.setSelected(True)
                self.setCurrentItem(keep)
            self.selection_done.emit()
            return
        super().mouseReleaseEvent(e)
        if e.button() == Qt.MouseButton.LeftButton:
            self._selecting = False
            self.reset_state()
            self.selection_done.emit()

    def begin_drag(self, item):
        if not item.isSelected():
            self.clearSelection()
            item.setSelected(True)
        items = self.selectedItems()
        if not items:
            return
        # Ya no se está sombreando: sin esto, durante el arrastre el desplazamiento automático y el «empujón» del
        # recuadro seguían activos (el botón sigue apretado), la lista bajaba sola y se elegían más canciones.
        self._selecting = False
        self._band_from = None
        self._auto.stop()
        self.reset_state()
        drag = QDrag(self)
        drag.setMimeData(self.mimeData(items))
        drag.setPixmap(item.icon().pixmap(QSize(72, 72)))
        paths = [i.data(PATH_ROLE) for i in items]
        # resalta la carpeta de esta lista que está bajo el cursor mientras arrastras (no depende de los eventos de Qt)
        hover_timer = QTimer(self)
        hover_timer.setInterval(50)

        def hover_tick():
            lp = self.viewport().mapFromGlobal(QCursor.pos())
            it = self._dir_at(lp) if self.viewport().rect().contains(lp) else None
            if it is not None and it.data(PATH_ROLE) in paths:
                it = None
            self._set_hover(it)
        hover_timer.timeout.connect(hover_tick)
        hover_timer.start()
        result = Qt.DropAction.IgnoreAction
        try:
            DRAG_ACTIVE[0] = True
            result = drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, Qt.DropAction.MoveAction)
            DRAG_ACTIVE[0] = False
            hover_timer.stop()
            if result == Qt.DropAction.IgnoreAction:   # Qt no aceptó el soltar: lo resolvemos nosotros
                lp = self.viewport().mapFromGlobal(QCursor.pos())
                it = self._dir_at(lp) if self.viewport().rect().contains(lp) else None
                if it is not None and it.data(PATH_ROLE) not in paths:
                    self.dropped.emit(paths, it.data(PATH_ROLE))
        finally:
            DRAG_ACTIVE[0] = False
            hover_timer.stop()
            self._selecting = False
            self._clear_band()
            self._set_hover(None)
            self.reset_state()
            QTimer.singleShot(0, self.reset_state)   # y otra vez cuando termina el evento, por si Qt lo vuelve a activar

    # ---- recibir: solo se puede soltar sobre una carpeta de la lista
    def _dir_at(self, pos):
        it = self.itemAt(pos)
        return it if it is not None and it.data(KIND_ROLE) == "dir" else None

    def _set_hover(self, it):
        if self._hover is not it:
            self._hover = it
            self.viewport().update()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._hover is not None:   # resalta la carpeta de destino (se dibuja a mano: no depende de los estilos)
            try:
                r = QRectF(self.visualItemRect(self._hover)).adjusted(1, 1, -1, -1)
                p = QPainter(self.viewport())
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                base = self.palette().color(QPalette.ColorRole.Highlight)
                p.setBrush(QColor(base.red(), base.green(), base.blue(), 95))
                p.setPen(QPen(base, 2))
                p.drawRoundedRect(r, 10, 10)
                p.end()
            except RuntimeError:
                self._hover = None

    def _cursor_dir(self):
        lp = self.viewport().mapFromGlobal(QCursor.pos())
        return self._dir_at(lp) if self.viewport().rect().contains(lp) else None

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        # se acepta siempre (así no sale el signo de «prohibido»); solo se resalta y se suelta sobre las carpetas
        self._set_hover(self._cursor_dir())
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self._set_hover(None)
        e.accept()

    def dropEvent(self, e):
        it = self._cursor_dir()
        self._set_hover(None)
        # siempre «copiar» para quien arrastra: si se acepta «mover», el Explorador de Windows borra el original
        # por su cuenta mientras el programa también lo está moviendo (lo mueve el programa, como en el árbol)
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        if it is None:
            return
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if it.data(PATH_ROLE) in paths:
            return
        self.dropped.emit(paths, it.data(PATH_ROLE))


class DialogPolish(QObject):
    """Todas las ventanas de herramientas con el mismo aspecto: márgenes amplios y el título arriba en grande."""
    SKIP = ("QMessageBox", "QFileDialog", "QInputDialog", "QProgressDialog", "QColorDialog", "QFontDialog")

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Show and isinstance(obj, QDialog) and obj.isWindow() \
                and not obj.property("_polished") and type(obj).__name__ not in self.SKIP:
            obj.setProperty("_polished", True)
            try:
                self.polish(obj)
            except Exception:
                note_quiet()
        return False

    def polish(self, dlg):
        lay = dlg.layout()
        if lay is None:
            return
        m = lay.contentsMargins()
        if m.left() < 14:
            lay.setContentsMargins(18, 14, 18, 14)
        if lay.spacing() < 8:
            lay.setSpacing(10)
        title = dlg.windowTitle().strip()
        has_head = any(l.objectName() in ("dlgtitle", "title") or "<h" in (l.text() or "")
                       for l in dlg.findChildren(QLabel))
        if title and not has_head and isinstance(lay, QVBoxLayout) and dlg.windowTitle() not in ("Ajustes", T("Ajustes")):
            head = QLabel(title)
            head.setObjectName("dlgtitle")
            lay.insertWidget(0, head)


class FitDialogs(QObject):
    """Ninguna ventana de diálogo más grande que la pantalla: en portátiles de 1366×768 algunas medían más de alto que
    la pantalla y los botones de abajo («Guardar», «Recortar y poner»…) quedaban fuera."""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Show and isinstance(obj, QDialog) and obj.isWindow():
            try:
                scr = obj.screen() or QApplication.primaryScreen()
                ag = scr.availableGeometry()
                fr = obj.frameGeometry()
                extra_w, extra_h = fr.width() - obj.width(), fr.height() - obj.height()
                w = min(obj.width(), ag.width() - extra_w - 8)
                h = min(obj.height(), ag.height() - extra_h - 8)
                if (w, h) != (obj.width(), obj.height()):
                    obj.resize(max(w, 200), max(h, 150))
                g = obj.frameGeometry()
                x = min(max(g.x(), ag.x()), ag.right() - g.width() + 1)
                y = min(max(g.y(), ag.y()), ag.bottom() - g.height() + 1)
                if (x, y) != (g.x(), g.y()):
                    obj.move(x, y)
            except Exception:
                pass
        return False


class HangWatch(QObject):
    """Si la ventana se queda congelada («No responde») más de 6 s, anota en «bloqueos.txt» en qué línea del programa
    estaba atascada (con faulthandler, que lo escribe desde fuera aunque el programa esté trabado). Así un cuelgue que
    no se puede repetir a voluntad deja su rastro para corregirlo; «Ayuda → Reportar un problema» lo incluye."""

    def __init__(self, parent=None):
        super().__init__(parent)
        import faulthandler
        self.fh, self.fileobj = faulthandler, None
        try:
            path = os.path.join(os.path.dirname(error_log_path()), "bloqueos.txt")
            try:
                if os.path.getsize(path) > 300_000:   # que no crezca sin fin
                    os.replace(path, path + ".old")
            except OSError:
                pass
            self.fileobj = open(path, "a", encoding="utf-8")
            self.fileobj.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M')} · Music Manager {APP_VERSION} abierto ---\n")
            self.fileobj.flush()
        except OSError:
            return
        self.t = QTimer(self)
        self.t.setInterval(1000)
        self.t.timeout.connect(self.beat)
        self.t.start()
        self.beat()

    def beat(self):
        try:
            self.fh.cancel_dump_traceback_later()   # la ventana sigue viva: se aplaza el volcado otros 6 s
            self.fh.dump_traceback_later(6, repeat=False, file=self.fileobj)
        except Exception:
            pass


class ElidedLabel(QLabel):
    """F1-09/F1-19: etiqueta de una línea que recorta su texto con «…» al ancho que tenga EN CADA MOMENTO (vuelve a
    recortar al cambiar de tamaño, sin mínimo fijo) y pone el texto completo como tooltip solo cuando no cabe.
    El texto que recibe ya debe venir traducido: lleva no_i18n (suele mostrar rutas y nombres de la usuaria)."""
    def __init__(self, text="", mode=Qt.TextElideMode.ElideMiddle, parent=None):
        super().__init__(parent)
        self.setProperty("no_i18n", True)
        self.setTextFormat(Qt.TextFormat.PlainText)   # un nombre de archivo con «<» no debe leerse como HTML
        self._full, self._mode, self._tip = "", mode, False
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(1)
        self.setText(text)

    def setText(self, text):
        self._full = text or ""
        self._refit()

    def fullText(self):
        return self._full

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._refit()

    def _refit(self):
        w = self.contentsRect().width() - 2
        shown = self.fontMetrics().elidedText(self._full, self._mode, w) if w > 8 else self._full
        if shown != self.text():
            super().setText(shown)
        cut = shown != self._full
        if cut or self._tip:
            self.setToolTip(self._full if cut else "")
            self._tip = cut


class GeometryWatch(QObject):
    """F1-08: llama a fn (una vez por vuelta del bucle) cuando alguno de los controles cambia de tamaño, se mueve, se
    muestra o se oculta. Sirve para volver a recortar textos que dependen del sitio libre.
    tip (opcional): tip(pos) → (texto, QRect) o None; da el tooltip del PRIMER control solo en esa zona (la barra de
    estado no tiene un QLabel propio: así el aviso recortado enseña su texto entero sin que salga sobre el reproductor)."""
    def __init__(self, fn, *widgets, tip=None):
        super().__init__(widgets[0] if widgets else None)
        self.fn, self._queued, self.tip = fn, False, tip
        self._tip_w = widgets[0] if widgets else None
        for w_ in widgets:
            if w_ is not None:
                w_.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if self.tip is not None and obj is self._tip_w and ev.type() == QEvent.Type.ToolTip:
            try:
                got = self.tip(ev.pos())
            except Exception:
                got = None
            if got:
                QToolTip.showText(ev.globalPos(), got[0], obj, got[1])
                return True
            return False
        if ev.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show, QEvent.Type.Hide) and not self._queued:
            self._queued = True
            QTimer.singleShot(0, self._run)
        return False

    def _run(self):
        self._queued = False
        try:
            self.fn()
        except Exception:
            pass
