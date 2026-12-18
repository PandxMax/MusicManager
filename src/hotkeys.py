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

# Programas en los que las teclas de música funcionan aunque no estén a pantalla completa (se puede cambiar en la
# configuración: claves «hk_game_exes» y «hk_never_exes», nombres separados por «;»). «League of Legends.exe» es la
# partida; «LeagueClientUx.exe» es el cliente (la sala de espera).
GAME_EXES = "League of Legends.exe;LeagueClientUx.exe"
# Programas en los que NUNCA actúan, aunque estén a pantalla completa (presentaciones, vídeos en el navegador…):
# ahí AvPág/RePág sirven para pasar diapositivas o páginas.
NEVER_EXES = ("POWERPNT.EXE;soffice.bin;Acrobat.exe;AcroRd32.exe;chrome.exe;msedge.exe;brave.exe;firefox.exe;"
              "opera.exe;vlc.exe;Teams.exe;ms-teams.exe;Zoom.exe;Discord.exe;EXCEL.EXE;WINWORD.EXE")


def _exe_set(text):
    return {x.strip().lower() for x in re.split(r"[;,\n]", str(text or "")) if x.strip()}


# Ventanas que siempre son de un juego, aunque no se pueda leer el nombre del programa (el antitrampas Vanguard
# puede negar el acceso al proceso): «RiotWindowClass» es la ventana de la partida de League of Legends.
GAME_CLASSES = ("RiotWindowClass",)
# escritorio, barra de tareas, menú Inicio, Alt+Tab: nunca son un juego
SHELL_CLASSES = ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow",
                 "MultitaskingViewFrame", "XamlExplorerHostIslandWindow", "ForegroundStaging")


def _foreground_window():
    """Datos de la ventana que está delante en Windows: {pid, exe, cls, full, covers}. None si no hay ninguna.
    Cada dato se averigua por separado: si uno falla (p. ej. Windows no deja abrir el proceso de un juego con
    antitrampas) los demás siguen sirviendo. exe = "" si no se pudo saber el nombre del programa.
    Las medidas de la ventana y del monitor salen de las mismas funciones de Windows con el mismo modo de escala
    (el programa es «DPI-aware»), así que se pueden comparar directamente con cualquier escala de pantalla."""
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32")      # copias propias: cambiar restype aquí no afecta a otras partes del programa
    k32 = ctypes.WinDLL("kernel32")
    u32.GetForegroundWindow.restype = wintypes.HWND
    hwnd = u32.GetForegroundWindow()
    if not hwnd:
        return None
    info = {"pid": None, "exe": "", "full": False, "covers": False, "cls": ""}
    try:
        pid = wintypes.DWORD(0)
        u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        info["pid"] = int(pid.value) or None
    except Exception:
        note_quiet()
    try:
        cb = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u32.GetClassNameW(hwnd, cb, 256)
        info["cls"] = cb.value
    except Exception:
        note_quiet()
    # nombre del programa (League of Legends.exe…). Si Windows niega el acceso, exe queda vacío.
    if info["pid"]:
        try:
            k32.OpenProcess.restype = wintypes.HANDLE
            k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            h = k32.OpenProcess(0x1000, False, info["pid"])   # PROCESS_QUERY_LIMITED_INFORMATION
            if h:
                try:
                    buf = ctypes.create_unicode_buffer(1024)
                    n = wintypes.DWORD(1024)
                    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                               ctypes.POINTER(wintypes.DWORD)]
                    if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                        info["exe"] = os.path.basename(buf.value)
                finally:
                    k32.CloseHandle.argtypes = [wintypes.HANDLE]
                    k32.CloseHandle(h)
        except Exception:
            note_quiet()
    # ¿ocupa todo el monitor? (pantalla completa o ventana sin bordes del tamaño de la pantalla)
    try:
        r = wintypes.RECT()
        u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        if u32.GetWindowRect(hwnd, ctypes.byref(r)):
            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                            ("dwFlags", wintypes.DWORD)]
            u32.MonitorFromWindow.restype = wintypes.HANDLE
            u32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
            mon = u32.MonitorFromWindow(hwnd, 2)   # MONITOR_DEFAULTTONEAREST
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            u32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
            if mon and u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
                m = mi.rcMonitor
                tol = 2   # un par de píxeles de margen por redondeos de escala
                covers = lambda a: (a.left <= m.left + tol and a.top <= m.top + tol and a.right >= m.right - tol
                                    and a.bottom >= m.bottom - tol)
                info["covers"] = covers(r)
                # zona de dibujo (sin barra de título ni bordes) en coordenadas de pantalla
                c = wintypes.RECT()
                u32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
                u32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
                client_covers = False
                if u32.GetClientRect(hwnd, ctypes.byref(c)):
                    p1, p2 = wintypes.POINT(c.left, c.top), wintypes.POINT(c.right, c.bottom)
                    if u32.ClientToScreen(hwnd, ctypes.byref(p1)) and u32.ClientToScreen(hwnd, ctypes.byref(p2)):
                        client_covers = covers(wintypes.RECT(p1.x, p1.y, p2.x, p2.y))
                u32.GetWindowLongW.restype = ctypes.c_long
                u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
                style = u32.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF   # GWL_STYLE
                has_caption = (style & 0x00C00000) == 0x00C00000      # WS_CAPTION: ventana normal con barra de título
                u32.IsZoomed.argtypes = [wintypes.HWND]
                zoomed = bool(u32.IsZoomed(hwnd))
                # Pantalla completa = lo que se dibuja ocupa todo el monitor (pantalla completa exclusiva o «sin
                # bordes»), o la ventana entera lo ocupa y no tiene barra de título. Una ventana MAXIMIZADA no
                # cuenta (con la barra de tareas oculta, VS Code, Discord… taparían la pantalla igual): los
                # juegos no se maximizan, ocupan la pantalla con su propio tamaño.
                info["full"] = bool(not zoomed and (client_covers or (info["covers"] and not has_caption)))
    except Exception:
        note_quiet()
    return info


def game_in_front(fg, own_pid, game_exes, never_exes):
    """¿Deben actuar las teclas de música leídas directamente del teclado? Solo si delante hay OTRO programa que
    es un juego conocido (lista game_exes o ventana de League of Legends) o que ocupa toda la pantalla (juego a
    pantalla completa o sin bordes). Nunca en el propio programa (ahí se encarga eventFilter), en el escritorio ni
    en los programas de never_exes. Si no se puede saber qué programa es (el antitrampas no deja mirarlo) y ocupa
    todo el monitor, se actúa: casi seguro es el juego."""
    if not fg:
        return False
    pid = fg.get("pid")
    if pid is None or pid == own_pid:
        return False
    cls = fg.get("cls") or ""
    if cls in GAME_CLASSES:
        return True
    exe = (fg.get("exe") or "").lower()
    if exe and exe in game_exes:
        return True
    if exe and exe in never_exes:
        return False
    if cls in SHELL_CLASSES:
        return False   # escritorio, barra de tareas, menú Inicio
    if not exe and fg.get("covers"):
        return True    # programa que no deja mirar su nombre y tapa todo el monitor: un juego con antitrampas
    return bool(fg.get("full"))


class MusicKeys(QObject):
    """Atajos de música que funcionan en todas las ventanas del programa (editor, reproductor y ventanita):
    siguiente, anterior y pausa. Se configuran en Ajustes → Atajos de música. No actúan mientras se escribe.

    Fuera del programa: las teclas SIN modificadores (AvPág, RePág, Pausa, F9…) no se reservan en Windows (así no
    se las quitamos al navegador, Excel o Discord); se leen directamente del teclado y solo actúan si delante hay
    un juego a pantalla completa o un programa de la lista de juegos (League of Legends). Las combinaciones con
    Ctrl/Alt/Mayús/Win y las teclas multimedia sí se reservan en todo Windows (no molestan a nadie)."""

    VK = {Qt.Key.Key_PageUp: 0x21, Qt.Key.Key_PageDown: 0x22, Qt.Key.Key_End: 0x23, Qt.Key.Key_Home: 0x24,
          Qt.Key.Key_Left: 0x25, Qt.Key.Key_Up: 0x26, Qt.Key.Key_Right: 0x27, Qt.Key.Key_Down: 0x28,
          Qt.Key.Key_Insert: 0x2D, Qt.Key.Key_Delete: 0x2E, Qt.Key.Key_Space: 0x20, Qt.Key.Key_Pause: 0x13,
          Qt.Key.Key_MediaNext: 0xB0, Qt.Key.Key_MediaPrevious: 0xB1, Qt.Key.Key_MediaStop: 0xB2,
          Qt.Key.Key_MediaPlay: 0xB3, Qt.Key.Key_MediaTogglePlayPause: 0xB3}
    MEDIA_VK = (0xB0, 0xB1, 0xB2, 0xB3)
    MEDIA_QT = (Qt.Key.Key_MediaNext, Qt.Key.Key_MediaPrevious, Qt.Key.Key_MediaStop, Qt.Key.Key_MediaPlay,
                Qt.Key.Key_MediaTogglePlayPause, Qt.Key.Key_MediaPause)
    IDS = {"hk_next": 0xB101, "hk_prev": 0xB102, "hk_pause": 0xB103}

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.registered = {}     # atajos activos en todo Windows: {acción: (modificadores, tecla)}
        self.failed = []         # los que Windows no dejó registrar (ya los usa otro programa)
        self.native = None
        self.watch = {}          # teclas que se leen directamente: {acción: (modificadores, tecla)}
        self.down, self.last_fire = {}, {}
        self.poll = None
        self.own_pid = os.getpid()
        # al cambiar de canción el reproductor pasa por «detenido» un instante: se espera medio segundo antes de
        # soltar o volver a reservar las teclas (antes se hacía en cada cambio y una tecla mantenida saltaba varias)
        self._refresh_t = QTimer(self)
        self._refresh_t.setSingleShot(True)
        self._refresh_t.setInterval(500)
        self._refresh_t.timeout.connect(self.apply_global)
        self.load()

    def load(self):
        self.map = {}
        for key, default, _lab in HOTKEYS:
            seq = str(self.main.cfg.value(key, default) or "").strip()
            if seq:
                self.map[QKeySequence(seq).toString(QKeySequence.SequenceFormat.PortableText)] = key
        self.game_exes = _exe_set(self.main.cfg.value("hk_game_exes", GAME_EXES))
        self.never_exes = _exe_set(self.main.cfg.value("hk_never_exes", NEVER_EXES)) - self.game_exes
        self.apply_global()   # al cambiar los ajustes se aplica enseguida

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

    def smtc_ok(self):
        """True si las teclas multimedia ya llegan por los controles multimedia de Windows (smtc.py)."""
        return getattr(getattr(self.main, "media", None), "ok", None) is True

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

    @staticmethod
    def split_global(want, smtc_ok):
        """Reparte los atajos: (los que se reservan en Windows, los que se leen del teclado).
        · Con Ctrl/Alt/Mayús/Win: se reservan (no molestan) y además se leen (por si un juego bloquea la reserva).
        · Teclas multimedia: si ya llegan por los controles multimedia de Windows, ni se reservan ni se leen
          (si no, cada pulsación saltaba dos canciones); si no, se reservan.
        · Sin modificadores (AvPág, RePág, Pausa, F9…): NO se reservan; solo se leen, y la lectura solo actúa
          con un juego delante."""
        reg, poll = {}, {}
        for act, (m, vk) in want.items():
            if vk in MusicKeys.MEDIA_VK:
                if not smtc_ok:
                    reg[act] = (m, vk)
                continue
            if m & 0xF:
                reg[act] = (m, vk)
            poll[act] = (m, vk)
        return reg, poll

    def refresh_global(self):
        """Se llama en cada cambio de estado del reproductor: se aplica medio segundo después (ver __init__)."""
        if sys.platform != "win32":
            return
        self._refresh_t.start()

    def apply_global(self):
        if sys.platform != "win32":
            return
        reg_want, poll_want = self.split_global(self.want_global(), self.smtc_ok())
        self.watch = poll_want
        self.start_poll(bool(poll_want))
        if reg_want == self.registered:
            return
        try:
            import ctypes
            u32 = ctypes.windll.user32
            hwnd = int(self.main.winId())
            for act in self.registered:
                u32.UnregisterHotKey(hwnd, self.IDS[act])
            self.registered, self.failed = {}, []
            if reg_want and self.native is None:
                self.native = HotkeyFilter(self)
                QApplication.instance().installNativeEventFilter(self.native)
            for act, (m, vk) in reg_want.items():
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
        if self.poll is None:
            self.poll = QTimer(self)
            self.poll.setInterval(35)
            self.poll.timeout.connect(self.poll_keys)
        if on and not self.poll.isActive():
            # se apunta cómo están las teclas AHORA: si una seguía pulsada al volver a empezar no cuenta como otra
            # pulsación, y si se soltó mientras tanto la próxima pulsación sí cuenta
            self.poll_keys(prime=True)
            self.poll.start()
        elif not on and self.poll.isActive():
            self.poll.stop()

    def poll_keys(self, prime=False):
        try:
            import ctypes
            gk = ctypes.windll.user32.GetAsyncKeyState
            held = lambda vk: bool(gk(vk) & 0x8000)
            mods_now = (1 if held(0x12) else 0) | (2 if held(0x11) else 0) | (4 if held(0x10) else 0) | \
                       (8 if (held(0x5B) or held(0x5C)) else 0)
            for act, (m, vk) in self.watch.items():
                is_down = held(vk) and (m & 0xF) == mods_now
                was = self.down.get(act, False)
                self.down[act] = is_down
                if is_down and not was and not prime and self.poll_allowed():
                    self.fire(act)
        except Exception:
            note_quiet()

    def poll_allowed(self):
        """La lectura directa solo actúa con un juego delante (ver game_in_front). Se mira solo al pulsar."""
        try:
            fg = _foreground_window()
        except Exception:
            note_quiet()
            return False
        return game_in_front(fg, self.own_pid, self.game_exes, self.never_exes)

    def fire(self, act):
        """Una pulsación = una acción, venga por el registro de Windows, por la lectura directa o por las dos."""
        now = time.monotonic()
        if now - self.last_fire.get(act, 0) < 0.30:
            return False
        self.last_fire[act] = now
        self.run_action(act)
        return True

    def release_global(self):
        self._refresh_t.stop()
        if self.poll is not None:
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

    def music_loaded(self):
        """Hay una canción puesta (sonando o en pausa)."""
        pl = getattr(self.main, "player", None)
        return bool(pl is not None and getattr(self.main, "playing_path", None)
                    and pl.playbackState() != QMediaPlayer.PlaybackState.StoppedState)

    def player_window_focused(self):
        """El foco está en el reproductor (ventana aparte, ventanita de la portada o panel grande del editor)."""
        aw = QApplication.activeWindow()
        mini = getattr(self.main, "mini", None)
        if mini is not None and aw is not None and (aw is mini or aw is getattr(mini, "compact", None)):
            return True
        fw = QApplication.focusWidget()
        mob = getattr(self.main, "mobile", None)
        return bool(mob is not None and fw is not None and (fw is mob or mob.isAncestorOf(fw)))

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
        if not self.music_loaded():
            # sin música puesta: AvPág/RePág siguen bajando y subiendo listas y árboles; solo actúan si estás
            # en el reproductor y no en una de sus listas
            if not self.player_window_focused() or isinstance(fw, (QAbstractItemView, QAbstractScrollArea)):
                return False
        if not ev.isAutoRepeat():
            self.fire(act)   # si también llega por otra vía, cuenta una sola vez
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
