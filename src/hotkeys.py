"""Atajos de teclado del reproductor, también en segundo plano (RegisterHotKey + lectura del teclado)."""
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
from widgets import *  # noqa: F401,F403


HOTKEYS = (("hk_next", "PgDown", "Siguiente canción"), ("hk_prev", "PgUp", "Canción anterior"),
           ("hk_pause", "Pause", "Reproducir / pausa"))


class MusicKeys(QObject):
    """Atajos de música que funcionan en todas las ventanas del programa (editor, reproductor y ventanita):
    siguiente, anterior y pausa. Se configuran en Ajustes → Atajos de música. No actúan mientras se escribe."""

    VK = {Qt.Key.Key_PageUp: 0x21, Qt.Key.Key_PageDown: 0x22, Qt.Key.Key_End: 0x23, Qt.Key.Key_Home: 0x24,
          Qt.Key.Key_Left: 0x25, Qt.Key.Key_Up: 0x26, Qt.Key.Key_Right: 0x27, Qt.Key.Key_Down: 0x28,
          Qt.Key.Key_Insert: 0x2D, Qt.Key.Key_Delete: 0x2E, Qt.Key.Key_Space: 0x20, Qt.Key.Key_Pause: 0x13,
          Qt.Key.Key_MediaNext: 0xB0, Qt.Key.Key_MediaPrevious: 0xB1, Qt.Key.Key_MediaStop: 0xB2,
          Qt.Key.Key_MediaPlay: 0xB3, Qt.Key.Key_MediaTogglePlayPause: 0xB3}
    IDS = {"hk_next": 0xB101, "hk_prev": 0xB102, "hk_pause": 0xB103}

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.registered = {}     # atajos activos en todo Windows: {acción: (modificadores, tecla)}
        self.failed = []         # los que Windows no dejó registrar (ya los usa otro programa)
        self.native = None
        self.load()

    def load(self):
        self.map = {}
        for key, default, _lab in HOTKEYS:
            seq = str(self.main.cfg.value(key, default) or "").strip()
            if seq:
                self.map[QKeySequence(seq).toString(QKeySequence.SequenceFormat.PortableText)] = key
        self.refresh_global()

    # ---- atajos en todo Windows (funcionan aunque estés en otro programa o jugando)
    def to_native(self, seq):
        ks = QKeySequence(seq)
        if ks.isEmpty():
            return None
        kc = ks[0]
        key, mods = kc.key(), kc.keyboardModifiers()
        kv = key.value if hasattr(key, "value") else int(key)
        vk = self.VK.get(key)
        if vk is None and Qt.Key.Key_F1.value <= kv <= Qt.Key.Key_F24.value:
            vk = 0x70 + kv - Qt.Key.Key_F1.value
        if vk is None and (0x30 <= kv <= 0x39 or 0x41 <= kv <= 0x5A):
            vk = kv
        if vk is None:
            return None
        m = 0x4000   # sin repetición al dejar pulsada
        if mods & Qt.KeyboardModifier.AltModifier:
            m |= 1
        if mods & Qt.KeyboardModifier.ControlModifier:
            m |= 2
        if mods & Qt.KeyboardModifier.ShiftModifier:
            m |= 4
        if mods & Qt.KeyboardModifier.MetaModifier:
            m |= 8
        return m, vk

    def want_global(self):
        """Solo mientras hay una canción puesta (sonando o en pausa): sin música, las teclas quedan libres."""
        if sys.platform != "win32" or not int(self.main.cfg.value("hk_global", 1) or 0):
            return {}
        pl = getattr(self.main, "player", None)
        if pl is None or pl.playbackState() == QMediaPlayer.PlaybackState.StoppedState:
            return {}
        out = {}
        for seq, act in self.map.items():
            nat = self.to_native(seq)
            if nat:
                out[act] = nat
        return out

    def refresh_global(self):
        if sys.platform != "win32":
            return
        want = self.want_global()
        self.watch = want
        self.start_poll(bool(want))
        if want == self.registered:
            return
        try:
            import ctypes
            u32 = ctypes.windll.user32
            hwnd = int(self.main.winId())
            for act in self.registered:
                u32.UnregisterHotKey(hwnd, self.IDS[act])
            self.registered, self.failed = {}, []
            if want and self.native is None:
                self.native = HotkeyFilter(self)
                QApplication.instance().installNativeEventFilter(self.native)
            for act, (m, vk) in want.items():
                if u32.RegisterHotKey(hwnd, self.IDS[act], m, vk):
                    self.registered[act] = (m, vk)
                else:
                    self.failed.append(act)
        except Exception:
            note_quiet()

    # ---- segunda vía: mirar el teclado directamente. Algunos juegos a pantalla completa (League of Legends y
    # otros) le piden a Windows que no avise de los atajos de los demás programas; ahí el registro normal no
    # llega, pero el estado de la tecla sí se puede leer. Si las dos vías ven la misma pulsación, cuenta una vez.
    def start_poll(self, on):
        if getattr(self, "poll", None) is None:
            self.poll = QTimer(self)
            self.poll.setInterval(35)
            self.poll.timeout.connect(self.poll_keys)
            self.down, self.last_fire = {}, {}
        if on and not self.poll.isActive():
            self.down = {}
            self.poll.start()
        elif not on and self.poll.isActive():
            self.poll.stop()

    def poll_keys(self):
        try:
            import ctypes
            gk = ctypes.windll.user32.GetAsyncKeyState
            held = lambda vk: bool(gk(vk) & 0x8000)
            mods_now = (1 if held(0x12) else 0) | (2 if held(0x11) else 0) | (4 if held(0x10) else 0) | \
                       (8 if (held(0x5B) or held(0x5C)) else 0)
            for act, (m, vk) in getattr(self, "watch", {}).items():
                is_down = held(vk) and (m & 0xF) == mods_now
                was = self.down.get(act, False)
                self.down[act] = is_down
                if is_down and not was:
                    self.fire(act)
        except Exception:
            note_quiet()

    def fire(self, act):
        """Una pulsación = una acción, venga por el registro de Windows, por la lectura directa o por las dos."""
        now = time.monotonic()
        if now - self.last_fire.get(act, 0) < 0.30:
            return
        self.last_fire[act] = now
        self.run_action(act)

    def release_global(self):
        if getattr(self, "poll", None) is not None:
            self.poll.stop()
        try:
            import ctypes
            hwnd = int(self.main.winId())
            for act in self.registered:
                ctypes.windll.user32.UnregisterHotKey(hwnd, self.IDS[act])
        except Exception:
            note_quiet()
        self.registered = {}

    def run_action(self, act):
        if self.main.player is None:
            return
        if act == "hk_next":
            self.main.step_play(1)
        elif act == "hk_prev":
            self.main.step_play(-1)
        else:
            self.main.toggle_play()

    def eventFilter(self, obj, ev):
        if ev.type() != QEvent.Type.KeyPress or not self.map or not isinstance(obj, QWidget):
            return False
        k = ev.key()
        if k in (Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_unknown, 0):
            return False
        fw = QApplication.focusWidget()
        if isinstance(fw, (QLineEdit, QTextEdit, QPlainTextEdit, QKeySequenceEdit, QAbstractSpinBox)) or \
                (isinstance(fw, QComboBox) and fw.isEditable()):
            return False   # se está escribiendo: la tecla es para el texto
        try:
            seq = QKeySequence(ev.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText)
        except Exception:
            return False
        act = self.map.get(seq)
        if act is None or self.main.player is None:
            return False
        if not ev.isAutoRepeat():
            if getattr(self, "poll", None) is not None and self.poll.isActive():
                self.fire(act)   # también la ve la lectura directa: que cuente una sola vez
            else:
                self.run_action(act)
        return True


class HotkeyFilter(QAbstractNativeEventFilter):
    """Recibe de Windows el aviso de que se pulsó un atajo de música registrado en todo el sistema."""

    def __init__(self, keys):
        super().__init__()
        self.keys = keys

    def nativeEventFilter(self, etype, message):
        try:
            if bytes(etype) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                from ctypes import wintypes
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == 0x0312:   # WM_HOTKEY
                    for act, hid in MusicKeys.IDS.items():
                        if msg.wParam == hid:
                            QTimer.singleShot(0, lambda a=act: self.keys.fire(a))
                            return True, 0
        except Exception:
            note_quiet()
        return False, 0
