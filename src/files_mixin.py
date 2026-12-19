"""Operaciones con archivos: mover, copiar, pegar, borrar, renombrar, deshacer (Ctrl+Z) y rehacer (Ctrl+Y) y trabajos por lotes en segundo plano.

Parte de la ventana principal (clase Main en music_manager.py): Main hereda de esta clase."""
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
from core import _clean_title, _main_artist  # noqa: F401
from workers import *  # noqa: F401,F403
from widgets import *  # noqa: F401,F403
from hotkeys import *  # noqa: F401,F403


# ------------------------------------------------------------------ mover sin sorpresas
class PartialMove(Exception):
    """Carpeta movida a otra unidad: la copia quedó completa en el destino, pero no se pudo borrar todo el original."""
    def __init__(self, src, dst, err):
        super().__init__(str(err))
        self.src, self.dst, self.err = src, dst, err


def same_path(a, b):
    """¿Es el mismo archivo o carpeta? (en Windows «abba» y «ABBA» son lo mismo)."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def other_exists(src, dst):
    """¿Hay en «dst» algo que NO es «src»? Renombrar solo cambiando mayúsculas (abba → ABBA): en Windows exists()
    dice que «ABBA» ya existe porque es la misma carpeta; eso no cuenta como «ya existe otro»."""
    return os.path.lexists(dst) and not same_path(src, dst)


def _cross_device(e):
    import errno
    return getattr(e, "errno", None) == errno.EXDEV or getattr(e, "winerror", None) == 17


def safe_move(src, dst, pump=None, tries=20):
    """Mueve «src» exactamente a «dst» (la ruta completa, nunca «dentro de» dst) sin sobrescribir nada.
    Si el archivo está «en uso» un instante (miniatura, antivirus…) se reintenta unos 3 segundos, pero solo el paso que
    falló: antes se repetía el shutil.move entero y, con una carpeta entre dos unidades (copiar + borrar), el segundo
    intento metía la carpeta dentro de la copia («destino/Nombre/Nombre»).
    Entre unidades distintas: se copia, y luego se borra el original (reintentando solo el borrado). Un archivo que no se
    puede borrar del original se deja como estaba (se quita la copia). Una carpeta que quedó copiada pero no se pudo
    borrar entera del original da PartialMove (para avisar exactamente de lo que pasó).
    pump: función que se llama entre reintentos (por ejemplo QApplication.processEvents), o None en segundo plano."""
    def retry(fn, *a):
        for attempt in range(tries):
            try:
                return fn(*a)
            except PermissionError:
                if attempt == tries - 1:
                    raise
                if pump:
                    pump()
                time.sleep(0.15)

    if other_exists(src, dst):
        raise FileExistsError(T(f"Ya existe «{os.path.basename(dst)}» en el destino."))
    try:
        retry(os.rename, src, dst)
        return dst
    except OSError as e:
        if not _cross_device(e) or same_path(src, dst):
            raise
    # otra unidad: copiar y después borrar el original
    if os.path.isdir(src):
        try:
            shutil.copytree(src, dst, symlinks=True)
        except BaseException:
            shutil.rmtree(dst, ignore_errors=True)   # solo la copia a medias (el destino no existía): el original sigue entero
            raise

        def rm_rest(p):
            if os.path.lexists(p):
                shutil.rmtree(p)
        try:
            retry(rm_rest, src)
        except Exception as e:
            raise PartialMove(src, dst, e)
    else:
        try:
            retry(shutil.copy2, src, dst)
        except BaseException:
            try:
                os.remove(dst)
            except OSError:
                pass
            raise
        try:
            retry(os.remove, src)
        except Exception:
            try:   # el original no se pudo quitar: se quita la copia y todo queda como estaba (sin duplicados)
                os.remove(dst)
            except OSError:
                pass
            raise
    return dst


def partial_move_text(e):
    return T(f"«{os.path.basename(e.src)}» se copió entera a «{e.dst}», pero no se pudo borrar todo del original "
             f"({e.err}). Revisa «{e.src}» y borra lo que sobre.")


def has_recycle_bin(path):
    """¿Windows manda a la papelera lo que se borra en esta unidad? En memorias USB, tarjetas SD y discos de red
    NO hay papelera: lo que se «manda a la papelera» se borra para siempre, sin avisar."""
    if sys.platform != "win32":
        return True
    p = os.path.abspath(path)
    if p.startswith("\\\\?\\"):   # «\\?\C:\…» (rutas largas) / «\\?\UNC\servidor\…»
        p = p[4:]
        if p[:4].upper() == "UNC\\":
            return False
    if p.startswith("\\\\") or p.startswith("//"):   # \\servidor\carpeta (red)
        return False
    drive = os.path.splitdrive(p)[0]
    if len(drive) != 2 or drive[1] != ":":
        return False
    root = drive + "\\"
    try:
        import ctypes
        kind = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))
    except Exception:
        kind = 3
    # Solo los discos FIJOS (C:, D: interno, disco USB grande) tienen papelera. No se mira si existe «$Recycle.Bin»:
    # Windows la crea la primera vez que se borra algo en esa unidad, así que en un disco D: donde nunca se borró nada
    # no existe todavía, pero el borrado SÍ va a la papelera.
    # 0 desconocida, 1 sin raíz, 2 extraíble (USB / SD), 4 red, 5 CD/DVD, 6 disco en memoria (RAM): sin papelera.
    return kind == 3


class FilesMixin:

    def after_fs_change(self, _=None):
        while self.current_dir and not os.path.isdir(self.current_dir):
            self.current_dir = os.path.dirname(self.current_dir)
        self.refresh_trees()
        self.load_folder(self.current_dir, keep=False)

    def retarget(self, old, new):
        """Cuando un archivo o una CARPETA cambia de ruta, conserva sus cambios pendientes y cachés (los de la carpeta:
        los de todas las canciones que hay dentro), y también lo que Ctrl+Z / Ctrl+Y tienen guardado de sus etiquetas."""
        if not old or not new or old == new:
            return
        if not os.path.isdir(new):
            # un ARCHIVO: basta mirar su clave exacta (rápido). Revisar todas las claves en cada archivo hacía muy lento
            # mover o deshacer 1500 canciones (1500 × miles de claves).
            for name in ("pending", "meta", "tags_cache", "suggestions", "chats"):
                d = getattr(self, name, None)
                if isinstance(d, dict) and old in d:
                    d[new] = d.pop(old)
            ch = getattr(self, "chosen", None)
            if ch is not None and old in ch:
                ch.discard(old)
                ch.add(new)
            try:
                import tagundo
                with tagundo._lock:
                    groups = list(tagundo._groups)
                groups += [data for kind, _l, data in getattr(self, "redo_stack", []) if kind == "tags"]
                for g in groups:
                    items = getattr(g, "items", None)
                    if isinstance(items, dict) and old in items:
                        items[new] = items.pop(old)
            except Exception:
                note_quiet()
            return
        pre = os.path.normcase(old.rstrip("\\/")) + os.sep

        def moved(k):
            """La ruta nueva de «k», o None si no estaba en lo que se movió."""
            if not isinstance(k, str):
                return None
            nk = os.path.normcase(k)
            if k == old or nk == pre[:-1]:
                return new
            if nk.startswith(pre):
                return new.rstrip("\\/") + os.sep + k[len(pre):]
            return None

        def move_keys(d):
            for k in [k for k in d if moved(k) is not None]:
                d[moved(k)] = d.pop(k)

        for name in ("pending", "meta", "tags_cache", "suggestions", "chats"):
            d = getattr(self, name, None)
            if isinstance(d, dict) and d:
                move_keys(d)
        ch = getattr(self, "chosen", None)
        if ch:
            for k in [k for k in ch if moved(k) is not None]:
                ch.discard(k)
                ch.add(moved(k))
        # copias de etiquetas para deshacer / rehacer «Guardar» (A9): que sigan a la canción
        try:
            import tagundo
            with tagundo._lock:
                groups = list(tagundo._groups)
            groups += [data for kind, _l, data in getattr(self, "redo_stack", []) if kind == "tags"]
            for g in groups:
                items = getattr(g, "items", None)
                if isinstance(items, dict) and items:
                    move_keys(items)
        except Exception:
            note_quiet()

    def release_if(self, paths, keep=False):
        """Windows bloquea el archivo que se está reproduciendo: lo suelta antes de tocarlo. También deja de vigilar
        las carpetas que se van a borrar, mover o renombrar (vigilar una carpeta la deja «en uso» y Windows no
        puede llevarla a la papelera: el programa se quedaba colgado).
        keep=True (guardar etiquetas, renombrar): solo la suelta un momento y devuelve cómo estaba, para que
        resume_after_file la vuelva a poner en el mismo punto. Así guardar la canción que suena no la corta."""
        self.unwatch(paths)
        if keep:
            return self.pause_for_file(paths)
        if self.player is None or not self.playing_path:
            return None
        pp = os.path.normcase(os.path.normpath(self.playing_path))
        for p in paths:
            q = os.path.normcase(os.path.normpath(p))
            if pp == q or pp.startswith(q + os.sep):
                self._held_file = None
                self.player.stop()
                self.player.setSource(QUrl())
                self.playing_path = None
                self.now_lbl.setText(T("Reproducción detenida para modificar el archivo."))
                self.mark_items()
                return None
        return None

    def fs_retry(self, fn, *args):
        """Windows deja un archivo «en uso» un instante si algo lo está leyendo (miniatura, tonalidad, antivirus…):
        se reintenta durante unos 3 segundos antes de darlo por fallido."""
        for attempt in range(20):
            try:
                return fn(*args)
            except PermissionError:
                if attempt == 19:
                    raise
                QApplication.processEvents()
                time.sleep(0.15)

    def run_batch(self, title, items, fn):
        """Ejecuta fn(elemento) para cada uno en segundo plano, con una barra de progreso. La ventana sigue viva
        (no sale «No responde») pero no deja tocar nada más hasta terminar. Devuelve [(elemento, resultado, error)]."""
        items = list(items)
        w = BatchWorker(items, fn)
        dlg = QProgressDialog(T(title), None, 0, len(items), self)
        dlg.setWindowTitle(T(title))
        dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
        dlg.setMinimumDuration(0)   # enseguida: así no se puede pulsar Ctrl+Z o Supr a mitad del trabajo
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setMinimumWidth(380)   # F1-04: ancho fijo mínimo; el nombre se recorta por el medio y la ventana no salta
        n = len(items)
        fm = QFontMetrics(dlg.font())

        def name_of(it):
            x = it[0] if isinstance(it, (tuple, list)) and it else it
            nm = os.path.basename(x) if isinstance(x, str) else ""
            return fm.elidedText(nm, Qt.TextElideMode.ElideMiddle, 320) if nm else ""

        def on_step(i):   # «12 de 20 · Canción.mp3»: se ve que avanza y en qué va
            dlg.setValue(i)
            nxt = name_of(items[i]) if i < n else ""
            dlg.setLabelText(T(title) + "\n" + f"{min(i + 1, n)} / {n}" + (f" · {nxt}" if nxt else ""))
        w.step.connect(on_step)
        on_step(0)
        loop = QEventLoop()
        w.finished.connect(loop.quit)
        w.start()
        if w.isRunning():
            loop.exec()
        w.wait()
        dlg.close()
        dlg.deleteLater()
        return w.results

    def push_undo(self, label, pairs, ask_dirs=True):
        """Guarda (dónde está ahora, dónde estaba) de lo último que se movió o renombró.
        ask_dirs=False: al deshacer, si la carpeta original ya no existe se vuelve a crear sin preguntar (por ejemplo
        «unir carpetas», que borra las carpetas que quedan vacías)."""
        pairs = [(a, b) for a, b in pairs if a != b]
        if pairs:
            self.fs_undo.append((label, pairs, time.time(), 0, ask_dirs))   # (…, intentos, preguntar carpetas)
            del self.fs_undo[:-20]
            self.clear_redo()

    # ---- deshacer / rehacer (Ctrl+Z / Ctrl+Y) -------------------------------------------------------------
    def clear_redo(self):
        """Algo nuevo después de deshacer: lo deshecho ya no se puede rehacer (como en cualquier programa)."""
        if not getattr(self, "_redoing", False):
            for kind, _label, data in getattr(self, "redo_stack", []):
                if kind == "tags":
                    data.drop()
            self.redo_stack = []

    def next_undo(self):
        """(tipo, descripción) de lo que deshará Ctrl+Z, o None."""
        import tagundo
        t_tags = tagundo.latest_time()
        t_fs = self.fs_undo[-1][2] if self.fs_undo and len(self.fs_undo[-1]) > 2 else (0 if self.fs_undo else None)
        tu = getattr(self, "trash_undo", [])
        t_del = tu[-1][2] if tu else None
        cands = [(t, k) for t, k in ((t_tags, "tags"), (t_fs, "fs"), (t_del, "del")) if t is not None]
        if not cands:
            return None
        kind = max(cands)[1]
        label = (tagundo._groups[-1].label if kind == "tags" else tu[-1][0] if kind == "del" else self.fs_undo[-1][0])
        return kind, label

    def next_redo(self):
        rs = getattr(self, "redo_stack", [])
        return (rs[-1][0], rs[-1][1]) if rs else None

    def undo_fs(self):
        """Ctrl+Z: deshace lo último que se hizo: mover/renombrar, guardar etiquetas o eliminar (a la papelera)."""
        nxt = self.next_undo()
        if nxt is None:
            self.statusBar().showMessage(T("No hay nada que deshacer."))
            return
        kind = nxt[0]
        if kind == "tags":
            return self.undo_tags()
        if kind == "del":
            return self.undo_delete()
        entry = self.fs_undo.pop()
        label, pairs = entry[:2]
        tries = entry[3] if len(entry) > 3 else 0
        ask_dirs = entry[4] if len(entry) > 4 else True
        try:
            self.thumbs.request(self.gen, [])   # que las miniaturas no estén leyendo estos archivos
        except Exception:
            note_quiet()
        self.release_if([a for a, _ in pairs])
        order = [(now, before) for now, before in reversed(pairs)]   # de lo último a lo primero
        res = self._move_pairs(order, f"Deshaciendo {len(order)} elementos…", ask_dirs)
        ok, errors, redo_pairs, back = 0, [], [], []
        for (now, before), r, err in res:
            name = os.path.basename(now)
            if err is None and r == "ok":
                self.retarget(now, before)
                ok += 1
                redo_pairs.append((before, now))   # para rehacer: volver a llevarlo de «before» a «now»
            elif isinstance(err, PartialMove):
                self.retarget(now, before)
                errors.append(partial_move_text(err))
            elif err is None and r == "missing":
                errors.append(T(f"«{name}» ya no está donde quedó."))
            elif err is None and r == "nodir":
                errors.append(T(f"«{name}» se queda donde está: su carpeta original ya no existe."))
            elif err is None and r == "clash":
                errors.append(T(f"Ya hay otro «{os.path.basename(before)}» en el lugar original."))
                back.append((now, before))
            else:
                errors.append(f"{name}: {err}")
                back.append((now, before))
        if redo_pairs:
            self.redo_stack = getattr(self, "redo_stack", []) + [("fs", label, list(reversed(redo_pairs)))]
        if back:
            # lo que no se pudo deshacer (en uso, ya había otro…) vuelve a Ctrl+Z para intentarlo otra vez. Si un
            # segundo intento no consigue nada, se quita, para no quedar atascado sin poder deshacer lo anterior.
            if ok or not tries:
                self.fs_undo.append((label, list(reversed(back)), entry[2] if len(entry) > 2 else time.time(),
                                     tries + 1, ask_dirs))
                errors.append("\n" + T("Lo que no se pudo deshacer sigue en Ctrl+Z: puedes intentarlo otra vez."))
            else:
                errors.append("\n" + T("Tampoco se pudo esta vez: se quita de Ctrl+Z para poder deshacer lo anterior."))
        self._follow_dir([(now, before) for before, now in redo_pairs])
        self.after_fs_change()
        self.statusBar().showMessage(T(f"Deshecho: {label} ({ok} elemento(s) devueltos a su sitio)."))
        if errors:
            QMessageBox.warning(self, T("No se pudo deshacer todo"), "\n".join(errors[:20]))

    def _follow_dir(self, pairs):
        """Si estabas dentro de algo que se movió o renombró, sigues dentro (en su sitio nuevo)."""
        cd = self.current_dir
        if cd:
            ncd = os.path.normcase(os.path.normpath(cd))
            for a, b in pairs:
                na = os.path.normcase(os.path.normpath(a))
                if ncd == na or ncd.startswith(na.rstrip(os.sep) + os.sep):
                    cd = os.path.normpath(b) + os.path.normpath(cd)[len(na):]
                    ncd = os.path.normcase(os.path.normpath(cd))
        while cd and not os.path.isdir(cd):
            up = os.path.dirname(cd)
            if up == cd:
                break
            cd = up
        self.current_dir = cd

    def _move_pairs(self, pairs, title, ask_dirs=True, dlg_title="Deshacer"):
        """Mueve cada (desde, hasta) en orden, para deshacer / rehacer. Nunca sobrescribe. Devuelve
        [((desde, hasta), resultado, error)] con resultado «ok», «missing» (ya no está), «clash» (ya hay otro) o
        «nodir» (su carpeta ya no existe y se eligió no crearla). Con 12 o más, en segundo plano con barra de progreso."""
        made = [os.path.normcase(os.path.normpath(d)) for _s, d in pairs]
        missing, seen = [], set()
        for _s, dst in pairs:   # carpetas de destino que ya no existen (y que no crea otro paso de esta lista)
            d = os.path.dirname(dst)
            nd = os.path.normcase(os.path.normpath(d)) if d else ""
            if not d or nd in seen or os.path.isdir(d):
                continue
            if any(nd == m or nd.startswith(m.rstrip(os.sep) + os.sep) for m in made):
                continue
            seen.add(nd)
            missing.append(d)
        skip = set()
        if missing and ask_dirs:
            # antes se creaba una carpeta vacía con el nombre viejo (si la habías renombrado, el álbum quedaba partido)
            names = "\n".join(missing[:8]) + ("\n…" if len(missing) > 8 else "")
            q = QMessageBox.question(
                self, T(dlg_title),
                T("La carpeta original ya no existe (quizá la renombraste, la moviste o la borraste):") + "\n\n" + names
                + "\n\n" + T("¿Crearla de nuevo y devolver ahí los archivos? Si eliges «No», esos archivos se quedan "
                              "donde están ahora."),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if q != QMessageBox.StandardButton.Yes:
                skip = {os.path.normcase(os.path.normpath(d)) for d in missing}

        def one(pair, pump=None):
            src, dst = pair
            if not os.path.lexists(src):
                return "missing"
            if other_exists(src, dst):   # (renombrar solo mayúsculas no cuenta como «ya existe»)
                return "clash"
            d = os.path.dirname(dst)
            if d and not os.path.isdir(d):
                if os.path.normcase(os.path.normpath(d)) in skip:
                    return "nodir"
                os.makedirs(d, exist_ok=True)
            safe_move(src, dst, pump)
            return "ok"

        if len(pairs) >= 12:   # muchos: en segundo plano, con barra de progreso (la ventana no se congela)
            return self.run_batch(title, pairs, one)
        out = []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for pair in pairs:
                try:
                    out.append((pair, one(pair, QApplication.processEvents), None))
                except Exception as e:
                    out.append((pair, None, e))
        finally:
            QApplication.restoreOverrideCursor()
        return out

    def undo_delete(self):
        """Saca de la Papelera de Windows lo último que se eliminó y lo deja donde estaba."""
        import trashundo
        label, paths, _t = self.trash_undo.pop()
        self.statusBar().showMessage(T(f"Recuperando de la papelera {len(paths)} elemento(s)…"))
        QApplication.processEvents()
        self._watch_paused_until = time.monotonic() + 60
        try:
            ok, errors = trashundo.restore(paths, _t)
        except Exception as e:
            ok, errors = 0, [str(e)]
        back_all = [p for p in paths if os.path.exists(p)]
        if back_all:   # rehacer = volver a mandarlo a la papelera
            self.redo_stack = getattr(self, "redo_stack", []) + [("del", label, back_all)]
        self._watch_paused_until = 0
        self.after_fs_change()
        self.update_watch()
        back = [p for p in paths if os.path.isfile(p)]
        if back and self.current_dir and os.path.normcase(os.path.dirname(back[0])) == os.path.normcase(self.current_dir):
            self.load_folder(self.current_dir, select=back)
        self.statusBar().showMessage(T(f"Deshecho: {label} ({ok} elemento(s) recuperados de la papelera)."))
        if errors:
            QMessageBox.warning(self, T("No se pudo recuperar todo"), "\n".join(errors[:20]))

    def undo_tags(self):
        """Deja las etiquetas (y portada y letra) como estaban antes del último «Guardar»."""
        import tagundo
        import libindex
        g = tagundo.pop()
        if g is None:
            return
        paths = list(g.items)
        if any(self.pending.get(p) for p in paths):
            q = QMessageBox.question(self, T("Deshacer"), T(
                "Algunas de esas canciones tienen cambios sin guardar (en naranja). Al deshacer se pierden.\n\n¿Seguir?"))
            if q != QMessageBox.StandardButton.Yes:
                with tagundo._lock:
                    tagundo._groups.append(g)
                return
        self.release_if(paths)
        try:
            self.thumbs.request(self.gen, [])
        except Exception:
            note_quiet()
        from core import _save
        # antes de dejarlas como estaban, se copia cómo están ahora: así Ctrl+Y (rehacer) puede volver a esto
        redo_g = tagundo.Group(g.label)
        if len(paths) >= 6:
            self.run_batch(f"Preparando deshacer de {len(paths)} canciones…", paths, redo_g.add)
        else:
            for p in paths:
                redo_g.add(p)
        if len(paths) >= 6:   # muchas: en segundo plano con barra de progreso
            res = self.run_batch(f"Deshaciendo {len(paths)} canciones…", list(g.items.items()),
                                 lambda it: tagundo.undo_one(it, _save))
            g.drop()
            ok = sum(1 for _it, _r, err in res if err is None)
            errors = [f"{os.path.basename(it[0])}: {err}" for it, _r, err in res if err is not None]
        else:
            ok, errors = tagundo.undo_group(g, _save)
        for p in paths:
            libindex.forget(p)
            self.pending.pop(p, None)
            self.meta.pop(p, None)
            self.tags_cache.pop(p, None)
            TECH_MEM.pop(p, None)
        self.refresh_shell(paths)
        if self.current_dir:
            self.load_folder(self.current_dir, select=self.selected_paths() or None)
        if redo_g.items:
            self.redo_stack = getattr(self, "redo_stack", []) + [("tags", g.label, redo_g)]
        else:
            redo_g.drop()
        self.statusBar().showMessage(T(f"Deshecho: {g.label} ({ok} canción(es) con sus etiquetas de antes)."))
        if errors:
            QMessageBox.warning(self, T("No se pudo deshacer todo"), "\n".join(errors[:20]))

    def redo_fs(self):
        """Ctrl+Y: vuelve a hacer lo último que se deshizo."""
        rs = getattr(self, "redo_stack", [])
        if not rs:
            self.statusBar().showMessage(T("No hay nada que rehacer."))
            return
        kind, label, data = rs.pop()
        self._redoing = True
        try:
            if kind == "fs":
                self._redo_moves(label, data)
            elif kind == "del":
                self.delete_paths(data, confirm=False, label=label)
            elif kind == "tags":
                self._redo_tags(label, data)
        finally:
            self._redoing = False

    def _redo_moves(self, label, pairs):
        try:
            self.thumbs.request(self.gen, [])
        except Exception:
            note_quiet()
        self.release_if([a for a, _ in pairs])
        res = self._move_pairs(list(pairs), f"Rehaciendo {len(pairs)} elementos…", dlg_title="Rehacer")
        ok, errors, undo = 0, [], []
        for (src, dst), r, err in res:
            name = os.path.basename(src)
            if err is None and r == "ok":
                self.retarget(src, dst)
                undo.append((dst, src))
                ok += 1
            elif isinstance(err, PartialMove):
                self.retarget(src, dst)
                errors.append(partial_move_text(err))
            elif err is None and r == "missing":
                errors.append(T(f"«{name}» ya no está donde quedó."))
            elif err is None and r == "nodir":
                errors.append(T(f"«{name}» se queda donde está: su carpeta original ya no existe."))
            elif err is None and r == "clash":
                errors.append(T(f"Ya hay otro «{os.path.basename(dst)}» en ese lugar."))
            else:
                errors.append(f"{name}: {err}")
        self.push_undo(label, undo)   # Ctrl+Z lo vuelve a deshacer
        self._follow_dir([(b, a) for a, b in undo])
        self.after_fs_change()
        self.statusBar().showMessage(T(f"Rehecho: {label} ({ok} elemento(s))."))
        if errors:
            QMessageBox.warning(self, T("No se pudo rehacer todo"), "\n".join(errors[:20]))

    def _redo_tags(self, label, grp):
        import tagundo
        import libindex
        from core import _save
        paths = list(grp.items)
        if any(self.pending.get(p) for p in paths):
            q = QMessageBox.question(self, T("Rehacer"), T(
                "Algunas de esas canciones tienen cambios sin guardar (en naranja). Al rehacer se pierden.\n\n¿Seguir?"))
            if q != QMessageBox.StandardButton.Yes:
                self.redo_stack.append(("tags", label, grp))
                return
        self.release_if(paths)
        undo = tagundo.begin(label)   # para que Ctrl+Z pueda deshacerlo otra vez
        items = list(grp.items.items())

        def one(it):
            undo.add(it[0])
            tagundo.undo_one(it, _save)
        if len(items) >= 6:
            res = self.run_batch(f"Rehaciendo {len(items)} canciones…", items, one)
            ok = sum(1 for _it, _r, err in res if err is None)
            errors = [f"{os.path.basename(it[0])}: {err}" for it, _r, err in res if err is not None]
        else:
            ok, errors = 0, []
            for it in items:
                try:
                    one(it)
                    ok += 1
                except Exception as e:
                    errors.append(f"{os.path.basename(it[0])}: {e}")
        grp.drop()
        tagundo.discard_if_empty(undo)
        for p in paths:
            libindex.forget(p)
            self.pending.pop(p, None)
            self.meta.pop(p, None)
            self.tags_cache.pop(p, None)
            TECH_MEM.pop(p, None)
        self.refresh_shell(paths)
        if self.current_dir:
            self.load_folder(self.current_dir, select=self.selected_paths() or None)
        self.statusBar().showMessage(T(f"Rehecho: {label} ({ok} canción(es))."))
        if errors:
            QMessageBox.warning(self, T("No se pudo rehacer todo"), "\n".join(errors[:20]))

    def add_undo_actions(self, m):
        """«Deshacer …» y «Rehacer …» con lo que harían, para el menú del clic derecho."""
        u, r = self.next_undo(), self.next_redo()
        a = m.addAction(T("↩ Deshacer") + (f": {u[1]}" if u else "") + "\tCtrl+Z", self.undo_fs)
        a.setEnabled(u is not None)
        b = m.addAction(T("↪ Rehacer") + (f": {r[1]}" if r else "") + "\tCtrl+Y", self.redo_fs)
        b.setEnabled(r is not None)

    def move_items(self, paths, target):
        target = os.path.normpath(target)
        moved, errors, failed = 0, [], []
        undo = []
        if len(paths) >= 12:   # muchos: en segundo plano con barra de progreso
            return self.move_items_bg(paths, target)
        try:
            self.thumbs.request(self.gen, [])   # que las miniaturas no estén leyendo estos archivos mientras se mueven
        except Exception:
            note_quiet()
        self.release_if(list(paths))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        for i, src in enumerate(paths):
            if i % 10 == 0:
                self.statusBar().showMessage(T(f"Moviendo {i + 1} de {len(paths)}…"))
                QApplication.processEvents()
            src = os.path.normpath(src)
            if not os.path.exists(src):
                continue
            name = os.path.basename(src)
            if os.path.isdir(src) and self.is_protected(src):
                errors.append(f"«{name}» es una carpeta principal y no se puede mover.")
                continue
            if os.path.normpath(os.path.dirname(src)) == target:
                continue  # ya está ahí
            if os.path.isdir(src) and (target == src or target.startswith(src + os.sep)):
                errors.append(f"No puedes mover «{name}» dentro de sí misma.")
                continue
            dst = os.path.join(target, name)
            if os.path.exists(dst):  # nunca sobrescribe: crea "nombre (2)"
                root, ext = os.path.splitext(dst) if os.path.isfile(src) else (dst, "")
                n = 2
                while os.path.exists(f"{root} ({n}){ext}"):
                    n += 1
                dst = f"{root} ({n}){ext}"
            try:
                safe_move(src, dst, QApplication.processEvents)   # nunca «dentro de» otra copia ni sobrescribiendo
                moved += 1
                undo.append((dst, src))
                self.retarget(src, dst)   # archivo o carpeta (con todas sus canciones)
            except PartialMove as e:   # carpeta a otra unidad: copiada, pero el original no se pudo borrar entero
                self.retarget(src, dst)
                errors.append(partial_move_text(e))
            except Exception as e:
                errors.append(f"{name}: {e}")
                failed.append(src)
        QApplication.restoreOverrideCursor()
        self.push_undo(T("mover"), undo)
        self.statusBar().showMessage(f"{moved} elemento(s) movido(s) a {target}")
        if errors:
            QMessageBox.warning(self, "Algunos elementos no se movieron", "\n".join(errors[:20]))
        QApplication.processEvents()
        self.after_fs_change()
        if failed:   # solo quedan marcadas las que no se pudieron mover
            self.load_folder(self.current_dir, select=failed)

    def move_items_bg(self, paths, target):
        """Mover muchos elementos: mismo comportamiento (nunca sobrescribe, reintenta si está en uso) pero en segundo
        plano, con barra de progreso y sin dejar la ventana congelada."""
        try:
            self.thumbs.request(self.gen, [])
        except Exception:
            note_quiet()
        self.release_if(list(paths))
        errors, jobs = [], []
        for src in paths:
            src = os.path.normpath(src)
            if not os.path.exists(src):
                continue
            name = os.path.basename(src)
            if os.path.isdir(src) and self.is_protected(src):
                errors.append(f"«{name}» es una carpeta principal y no se puede mover.")
            elif os.path.normpath(os.path.dirname(src)) == target:
                continue
            elif os.path.isdir(src) and (target == src or target.startswith(src + os.sep)):
                errors.append(f"No puedes mover «{name}» dentro de sí misma.")
            else:
                jobs.append(src)

        def one(src):
            dst = os.path.join(target, os.path.basename(src))
            if os.path.exists(dst):   # nunca sobrescribe: crea "nombre (2)"
                root, ext = os.path.splitext(dst) if os.path.isfile(src) else (dst, "")
                n = 2
                while os.path.exists(f"{root} ({n}){ext}"):
                    n += 1
                dst = f"{root} ({n}){ext}"
            return safe_move(src, dst)   # «en uso» un instante: reintenta ~3 s solo el paso que falló

        res = self.run_batch(f"Moviendo {len(jobs)} elementos…", jobs, one) if jobs else []
        moved, failed, undo = 0, [], []
        for src, dst, err in res:
            if isinstance(err, PartialMove):
                self.retarget(src, err.dst)
                errors.append(partial_move_text(err))
                continue
            if err is not None or not dst:
                errors.append(f"{os.path.basename(src)}: {err}")
                failed.append(src)
                continue
            moved += 1
            undo.append((dst, src))
            self.retarget(src, dst)
        self.push_undo(T("mover"), undo)
        self.statusBar().showMessage(f"{moved} elemento(s) movido(s) a {target}")
        if errors:
            QMessageBox.warning(self, "Algunos elementos no se movieron", "\n".join(errors[:20]))
        self.after_fs_change()
        if failed:
            self.load_folder(self.current_dir, select=failed)

    # ------------------------------------------------- Renombrar archivos
    def pattern_name(self, p, pat):
        a, t = self.val(p, "artist"), self.val(p, "title")
        al = self.val(p, "album")
        tr = self.val(p, "tracknumber").split("/")[0].strip()
        tr = tr.zfill(2) if tr.isdigit() else tr
        parts = {"Artista - Título": [a, t], "Pista - Título": [tr, t],
                 "Álbum - Título": [al, t], "Título": [t]}[pat]
        if not all(parts):
            return ""
        return safe_filename(" - ".join(parts))

    def rename_selected(self):
        it = self.list.currentItem()
        if it is not None and it.isSelected() and it.data(KIND_ROLE) == "dir" and not self.cur_paths:
            self.rename_folder(it.data(PATH_ROLE))   # una carpeta de la lista: se renombra ahí mismo
            return
        self.apply_form()
        paths = list(self.cur_paths)
        if not paths:
            return
        if len(paths) == 1:
            p = paths[0]
            r = self.row_index.get(p)
            if r is not None:   # se edita el nombre ahí mismo, como en el Explorador
                self.start_inline_rename(self.list.item(r), p)
                return
            base, ext = os.path.splitext(os.path.basename(p))
            new, ok = QInputDialog.getText(self, "Renombrar archivo", f"Nuevo nombre (sin «{ext}»):", text=base)
            if not ok:
                return
            res = [(p, safe_filename(new))]
        else:
            pat, ok = QInputDialog.getItem(self, "Renombrar varias canciones",
                                           f"Nombrar los {len(paths)} archivos como:", PATTERNS, 0, False)
            if not ok:
                return
            res = [(p, self.pattern_name(p, pat)) for p in paths]
        self.do_renames(res)

    @staticmethod
    def strip_parens(text, square=True):
        """«Summer (Official Video) [HD]» → «Summer». Quita lo que va entre paréntesis (y corchetes), también anidado,
        y la marca de «explícito» que ponen algunas tiendas (🅴, Ⓔ, 🄴)."""
        t, prev = re.sub(r"\s*[\U0001F174\u24BA\U0001F134\U0001F150]\ufe0f?", "", text or ""), None
        while t != prev:
            prev = t
            t = re.sub(r"\s*\([^()]*\)", "", t)
            t = re.sub(r"\s*（[^（）]*）", "", t)
            if square:
                t = re.sub(r"\s*\[[^\[\]]*\]", "", t)
        t = re.sub(r"\s{2,}", " ", t)
        t = re.sub(r"(\s*-\s*){2,}", " - ", t)   # «Artista -  - Título»
        return t.strip(" -_.,")

    @staticmethod
    def strip_numbering(text, track=None):
        """«8. Canción» / «8.1 Canción» / «08 - Canción» / «8) Canción» / «2-09. Canción» → «Canción».
        No toca títulos que empiezan con un número de verdad («7 Rings», «99 Luftballons», «9-1-1», «50 Cent - In Da
        Club», «3 Doors Down - Kryptonite»). track: el número de pista de las etiquetas (si se sabe)."""
        t = text or ""
        m = re.match(r"\s*\d{1,2}\s*[-–_]\s*\d{1,3}\s*[.)\-–_]?\s+"     # disco-pista: «2-09. Canción»
                     r"|\s*\d{1,3}\.\d{1,2}\s*[.)\-–_]?\s+"                  # «8.1 Canción»
                     r"|\s*\d{1,3}\s*[.)\-–_]\s*", t)                        # «8. Canción», «08 - Canción»
        if not m:
            # solo un espacio detrás del número: «03 Grupo Néctar - El Arbolito». Se quita si lleva cero delante
            # («03») o si el número es el de la pista de la canción (etiquetas). Así «7 Rings», «99 Luftballons»,
            # «50 Cent - In Da Club» o «3 Doors Down - Kryptonite» no se tocan.
            m2 = re.match(r"\s*(\d{1,3})\s+", t)
            if m2:
                num = m2.group(1)
                tr_ = str(track or "").split("/")[0].strip()
                same_track = tr_.isdigit() and int(tr_) > 0 and int(tr_) == int(num)
                if (num.startswith("0") and len(num) > 1) or same_track:
                    m = m2
        if m:
            # «311 - Amber», «112 - Peaches & Cream»: un número de 3 cifras sin cero delante seguido de guion suele ser
            # el nombre del grupo. Solo se quita si coincide con la pista (8 → «108 - …» o «8 - …» en disco 1).
            g3 = re.match(r"\s*([1-9]\d{2})\s*[-–_]", t)
            if g3:
                tr3 = str(track or "").split("/")[0].strip()
                n3 = int(g3.group(1))
                if not (tr3.isdigit() and int(tr3) > 0 and (int(tr3) == n3 or int(tr3) == n3 % 100)):
                    return t
        if not m:
            return t
        rest = t[m.end():].strip()
        if not rest:
            return t
        # ¿lo que queda empieza con otro número suelto? («9-1-1», «1 2 3…»): entonces no era una numeración.
        # Pero un nombre que empieza con cifra y sigue con letras sí se acepta («09. 3BallMTY…», «01. 2Pac…»),
        # y con un número con cero delante y punto («09. 50 Cent…») está claro que es la pista.
        strong = re.match(r"\s*0\d\s*[.)]", t) or re.match(r"\s*\d{1,2}\s*[-–_]\s*\d{1,3}\s*[.)]", t)
        if not strong and re.match(r"\d+(?:[\s.,:\-–_)]|$)", rest):
            return t
        return rest

    def open_strip_parens(self, paths):
        paths = [p for p in paths if p and os.path.isfile(p)]
        if not paths:
            self.statusBar().showMessage(T("Selecciona una o varias canciones."))
            return
        self.apply_form()
        dlg = QDialog(self)
        dlg.setWindowTitle(T("Quitar paréntesis"))
        scr = (self.screen() or QApplication.primaryScreen()).availableGeometry()
        dlg.resize(min(1180, scr.width() - 60),   # que quepa en pantallas pequeñas
                   min(540, max(380, 300 + 34 * len(paths)), scr.height() - 80))   # pocas canciones: sin medio cuadro vacío
        v = QVBoxLayout(dlg)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(10)
        try:
            from picard_tools import dialog_header, nice_table
        except Exception:
            dialog_header = nice_table = None
        if dialog_header:
            dialog_header(v, T("🧹 Quitar paréntesis"), T("Quita lo que va entre paréntesis (y si quieres entre corchetes) "
                                                        "y la marca de explícito 🅴 en el nombre del archivo, el título y el "
                                                        "álbum: «Summer (Official Video) 🅴» → «Summer»."))
        opts = QHBoxLayout()
        c_file = QCheckBox(T("En el nombre del archivo"))
        c_title = QCheckBox(T("En el título de la canción"))
        c_album = QCheckBox(T("En el álbum"))
        c_sq = QCheckBox(T("También lo que va entre corchetes [ ]"))
        c_num = QCheckBox(T("Numeración al principio (03. / 8.1)"))
        c_num.setToolTip(T("Quita números como «03.», «8.1» u «08 -» al principio del nombre del archivo, el título "
                           "y el álbum (en los que estén marcados)."))
        boxes = {"file": c_file, "title": c_title, "album": c_album, "sq": c_sq, "num": c_num}
        for k, c in boxes.items():   # recuerda cómo las dejaste la última vez
            c.setChecked(str(self.cfg.value("parens_" + k, "1")) == "1")
            opts.addWidget(c)
        opts.setSpacing(14)
        opts.addStretch(1)
        v.addLayout(opts)
        tb = QTableWidget(0, 6)
        tb.setHorizontalHeaderLabels([T("Archivo"), T("Nuevo nombre"), T("Título"), T("Nuevo título"),
                                      T("Álbum"), T("Nuevo álbum")])
        tb.verticalHeader().setVisible(False)
        tb.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tb.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        for c in range(6):
            tb.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
        if nice_table:
            nice_table(tb)
        v.addWidget(tb, 1)
        status = QLabel("")
        status.setObjectName("dlgsub")
        v.addWidget(status)
        br = QHBoxLayout()
        br.addStretch(1)
        go = QPushButton(T("🧹 Quitar paréntesis"))
        go.setObjectName("accent")
        cancel = QPushButton(T("Cerrar"))   # no hay nada pendiente que descartar: «Cerrar», como en las demás herramientas
        br.addWidget(go)
        br.addWidget(cancel)
        v.addLayout(br)
        plan = []

        def preview():
            plan.clear()
            tb.setRowCount(0)
            taken, clashes = {}, 0   # nombres nuevos ya usados en esta misma tanda
            for p in paths:
                stem = os.path.splitext(os.path.basename(p))[0]
                title = self.val(p, "title")
                album = self.val(p, "album")
                try:
                    track = self.val(p, "tracknumber")   # «8 Canción» con pista 8: ese 8 sí es la numeración
                except Exception:
                    track = None
                nstem = self.strip_parens(stem, c_sq.isChecked()) if c_file.isChecked() else stem
                if c_num.isChecked() and c_file.isChecked():
                    nstem = self.strip_numbering(nstem, track)
                ntitle = self.strip_parens(title, c_sq.isChecked()) if (c_title.isChecked() and title) else title
                nalbum = self.strip_parens(album, c_sq.isChecked()) if (c_album.isChecked() and album) else album
                if c_num.isChecked():
                    ntitle = self.strip_numbering(ntitle, track) if (c_title.isChecked() and ntitle) else ntitle
                    nalbum = self.strip_numbering(nalbum) if (c_album.isChecked() and nalbum) else nalbum
                nstem = safe_filename(nstem) or stem
                ntitle = ntitle or title
                nalbum = nalbum or album
                clash = ""
                if nstem != stem:
                    # ¿ya hay otro archivo con ese nombre? Entonces no se renombra (sería la misma canción repetida o
                    # dos versiones, como «X» y «X (Remix)»); el título y el álbum sí se limpian.
                    newp = os.path.join(os.path.dirname(p), nstem + os.path.splitext(p)[1])
                    key = os.path.normcase(unicodedata.normalize("NFC", newp))
                    try:
                        exists = os.path.exists(newp) and not os.path.samefile(p, newp)
                    except OSError:
                        exists = False
                    if exists:
                        clash = os.path.basename(newp)
                    elif key in taken:
                        clash = os.path.basename(taken[key])
                    else:
                        taken[key] = p
                    if clash:
                        clashes += 1
                if nstem == stem and ntitle == title and nalbum == album:
                    continue
                plan.append((p, nstem if (nstem != stem and not clash) else None, ntitle if ntitle != title else None,
                             nalbum if nalbum != album else None))
                r = tb.rowCount()
                tb.insertRow(r)
                for c_, txt in enumerate((stem, (T("⚠ Ya existe «%s»") % clash) if clash else
                                          (nstem if nstem != stem else "—"), title, ntitle if ntitle != title else "—",
                                          album, nalbum if nalbum != album else "—")):
                    it_ = QTableWidgetItem(txt)
                    if clash and c_ == 1:
                        it_.setForeground(QColor("#F59E0B"))
                        it_.setToolTip(T("No se cambia el nombre de este archivo porque ya hay otro con ese nombre en la "
                                         "carpeta. Suele ser la misma canción repetida: compáralas y borra la que sobre "
                                         "(Herramientas → Buscar canciones repetidas)."))
                    tb.setItem(r, c_, it_)
            n_f = sum(1 for x in plan if x[1])
            n_t = sum(1 for x in plan if x[2])
            n_a = sum(1 for x in plan if x[3])
            status.setText((T(f"{len(plan)} de {len(paths)} {i18n.pick(len(paths), 'canción cambia', 'canciones cambian')}")
                            + " · " + T(f"{n_f} {i18n.pick(n_f, 'nombre de archivo', 'nombres de archivo')}")   # F1-07
                            + " · " + T(f"{n_t} {i18n.pick(n_t, 'título', 'títulos')}")
                            + " · " + T(f"{n_a} {i18n.pick(n_a, 'álbum', 'álbumes')}") + "."
                            if plan else T("Ninguna de estas canciones tiene paréntesis ni numeración que quitar."))
                           + ("\n" + T(f"⚠ {clashes} archivo(s) no se renombran porque ya existe otro con ese nombre "
                                        f"(probablemente la misma canción repetida).") if clashes else ""))
            go.setEnabled(bool(plan))

        for c in (c_file, c_title, c_album, c_sq, c_num):
            c.toggled.connect(preview)
        cancel.clicked.connect(dlg.reject)
        go.clicked.connect(dlg.accept)
        preview()
        i18n.retranslate(dlg)
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        for k, c in boxes.items():
            self.cfg.setValue("parens_" + k, "1" if c.isChecked() else "0")
        if not ok or not plan:
            return
        for p, _f, title, album in plan:   # título y álbum: quedan pendientes de guardar (en naranja)
            if title:
                self.pending.setdefault(p, {})["title"] = title
            if album:
                self.pending.setdefault(p, {})["album"] = album
        renames = [(p, f) for p, f, _t, _a in plan if f]
        if renames:
            self.do_renames(renames)   # los cambios pendientes pasan al nombre nuevo
        else:
            self.mark_items()
            self.on_select()
        self.statusBar().showMessage(T(f"Paréntesis quitados en {len(plan)} canción(es). Los títulos y álbumes están "
                                       f"pendientes de guardar (Ctrl+S)."))

    def start_inline_rename(self, it, path):
        if not getattr(self, "_inline_hooked", False):
            self._inline_hooked = True
            self.list.itemChanged.connect(self.inline_changed)
            for d in {self.list.itemDelegate(), getattr(getattr(self, "details", None), "delegate", None),
                      getattr(getattr(self, "details", None), "normal_delegate", None)}:
                if d is not None:
                    d.closeEditor.connect(lambda *_: QTimer.singleShot(0, self.inline_end))
        self._inline = (it, path, it.text())
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        self.list.scrollToItem(it)
        self.list.setCurrentItem(it)
        self.list.editItem(it)

    def inline_changed(self, it):
        info = getattr(self, "_inline", None)
        if not info or it is not info[0] or it.text() == info[2]:
            return
        self._inline = None
        it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
        new = safe_filename(it.text().strip())
        old_path = info[1]
        if not new:
            it.setText(info[2])
            return
        if it.data(KIND_ROLE) == "dir":
            QTimer.singleShot(0, lambda: self.do_rename_folder(old_path, new))
            return
        QTimer.singleShot(0, lambda: self.do_renames([(old_path, new)]))

    def inline_end(self):
        info = getattr(self, "_inline", None)
        if info:   # se canceló (Esc) o no cambió nada
            self._inline = None
            try:
                info[0].setFlags(info[0].flags() & ~Qt.ItemFlag.ItemIsEditable)
            except RuntimeError:
                pass

    def do_renames(self, res):
        if len(res) >= 12:   # muchos: en segundo plano con barra de progreso (antes la ventana quedaba «No responde»)
            return self.do_renames_bg(res)
        done, errors, newpaths = 0, [], []
        undo = []
        for old, nb in res:
            oname = os.path.basename(old)
            if not nb:
                errors.append(f"{oname}: nombre vacío o faltan datos (artista/título).")
                newpaths.append(old)
                continue
            new = os.path.join(os.path.dirname(old), nb + os.path.splitext(old)[1])
            if new == old:
                newpaths.append(old)
                continue
            if os.path.exists(new) and not os.path.samefile(old, new):
                errors.append(f"{oname}: ya existe «{os.path.basename(new)}».")
                newpaths.append(old)
                continue
            try:
                self.release_if([old])
                for attempt in range(8):   # el archivo puede estar abierto un instante (miniatura, tonalidad…)
                    try:
                        os.rename(old, new)
                        break
                    except PermissionError:
                        if attempt == 7:
                            raise
                        QApplication.processEvents()
                        time.sleep(0.15)
                self.retarget(old, new)
                newpaths.append(new)
                undo.append((new, old))
                done += 1
            except Exception as e:
                errors.append(f"{oname}: {e}")
                newpaths.append(old)
        self.push_undo(T("renombrar"), undo)
        if done:
            self.load_folder(self.current_dir, select=newpaths)
            self.statusBar().showMessage(f"{done} archivo(s) renombrado(s).")
        if errors:
            QMessageBox.warning(self, "No se renombraron algunos archivos", "\n".join(errors))

    def do_renames_bg(self, res):
        errors, newpaths, jobs, taken = [], [], [], set()
        for old, nb in res:
            oname = os.path.basename(old)
            if not nb:
                errors.append(f"{oname}: nombre vacío o faltan datos (artista/título).")
                newpaths.append(old)
                continue
            new = os.path.join(os.path.dirname(old), nb + os.path.splitext(old)[1])
            if new == old:
                newpaths.append(old)
                continue
            if (os.path.exists(new) and not os.path.samefile(old, new)) or os.path.normcase(new) in taken:
                errors.append(f"{oname}: ya existe «{os.path.basename(new)}».")
                newpaths.append(old)
                continue
            taken.add(os.path.normcase(new))
            jobs.append((old, new))
        self.release_if([o for o, _ in jobs])

        def one(job):
            old, new = job
            for attempt in range(8):   # el archivo puede estar abierto un instante (miniatura, tonalidad…)
                try:
                    os.rename(old, new)
                    return new
                except PermissionError:
                    if attempt == 7:
                        raise
                    time.sleep(0.15)

        out = self.run_batch(T(f"Renombrando {len(jobs)} archivos…"), jobs, one) if jobs else []
        undo, done = [], 0
        for (old, new), got, err in out:
            if err is not None:
                errors.append(f"{os.path.basename(old)}: {err}")
                newpaths.append(old)
                continue
            self.retarget(old, new)
            newpaths.append(new)
            undo.append((new, old))
            done += 1
        self.push_undo(T("renombrar"), undo)
        if done:
            self.load_folder(self.current_dir, select=newpaths)
            self.statusBar().showMessage(f"{done} archivo(s) renombrado(s).")
        if errors:
            QMessageBox.warning(self, "No se renombraron algunos archivos", "\n".join(errors[:30]))

    # ------------------------------------------- Copiar / cortar / pegar / eliminar
    def selection_paths(self):
        """Lo que está seleccionado en el panel que tiene el foco (árbol o lista)."""
        fw = QApplication.focusWidget()
        if fw is self.tree or fw is self.tree2:
            return fw.selected_dirs()
        if self._list_focused(fw):   # en la lista sin nada marcado: nada (no la carpeta abierta del árbol)
            return self.selected_all_paths()
        return self.selected_all_paths() or self.active_tree.selected_dirs()

    def _list_focused(self, fw=None):
        """¿El foco está en la lista de canciones (o en algo dentro de ella, como el cuadro de renombrar)?"""
        fw = fw if fw is not None else QApplication.focusWidget()
        lst = getattr(self, "list", None)
        if fw is None or lst is None:
            return False
        try:
            return fw is lst or lst.isAncestorOf(fw)
        except RuntimeError:
            return False

    def clip_set(self, mode):
        paths = self.selection_paths()
        if mode == "cut":
            paths = [p for p in paths if not (os.path.isdir(p) and self.is_protected(p))]
        if not paths:
            self.statusBar().showMessage("No hay nada seleccionado (o es una carpeta principal que no se puede cortar).")
            return
        self.clip = {"mode": mode, "paths": paths}
        self.set_cut_marks(paths if mode == "cut" else [])
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(p) for p in paths])
        QApplication.clipboard().setMimeData(md)
        self.statusBar().showMessage(
            f"{len(paths)} {i18n.pick(len(paths), 'elemento', 'elementos')} "   # F1-07
            f"{i18n.pick(len(paths), 'cortado', 'cortados') if mode == 'cut' else i18n.pick(len(paths), 'copiado', 'copiados')}. "
            "Elige la carpeta de destino y pega (Ctrl+V).")

    def set_cut_marks(self, paths):
        """Lo cortado se ve medio transparente hasta que se pega (o se copia/corta otra cosa)."""
        cut = set(paths or [])
        for w_ in (self.list, self.tree, self.tree2):
            w_.cut_paths = cut
            w_.viewport().update()
        if hasattr(self, "details") and getattr(self.details, "enabled", False):
            self.list.viewport().update()

    def paste_target(self):
        fw = QApplication.focusWidget()
        if fw is self.tree or fw is self.tree2:
            d = fw.selected_dirs()
            return d[0] if d else self.current_dir
        dirs = self.selected_dir_paths()
        return dirs[0] if len(dirs) == 1 else self.current_dir

    def paste_here(self):
        target = self.paste_target()
        if not target or not os.path.isdir(target):
            return
        md = QApplication.clipboard().mimeData()
        urls = [u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md and md.hasUrls() else []
        mode, paths = "copy", urls
        if self.clip:
            if not urls or {norm(u) for u in urls} == {norm(p) for p in self.clip["paths"]}:
                mode, paths = self.clip["mode"], self.clip["paths"]
        if not paths:
            self.statusBar().showMessage("No hay nada que pegar. Copia o corta algo primero.")
            return
        if mode == "cut":
            self.move_items(paths, target)
            self.clip = None
            self.set_cut_marks([])
            QApplication.clipboard().clear()
        else:
            self.copy_items(paths, target)

    def copy_items(self, paths, target):
        target = os.path.normpath(target)
        if len(paths) >= 12:   # muchos: en segundo plano con barra de progreso
            return self.copy_items_bg(paths, target)
        done, errors = 0, []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for src in paths:
                src = os.path.normpath(src)
                if not os.path.exists(src):
                    continue
                name = os.path.basename(src)
                if os.path.isdir(src) and (target == src or target.startswith(src + os.sep)):
                    errors.append(f"No puedes copiar «{name}» dentro de sí misma.")
                    continue
                dst = os.path.join(target, name)
                if os.path.exists(dst):  # nunca sobrescribe: "nombre - copia", "nombre - copia (2)"…
                    root, ext = os.path.splitext(dst) if os.path.isfile(src) else (dst, "")
                    n, cand = 1, f"{root} - copia{ext}"
                    while os.path.exists(cand):
                        n += 1
                        cand = f"{root} - copia ({n}){ext}"
                    dst = cand
                try:
                    shutil.copytree(src, dst) if os.path.isdir(src) else shutil.copy2(src, dst)
                    done += 1
                except Exception as e:
                    errors.append(f"{name}: {e}")
        finally:
            QApplication.restoreOverrideCursor()
        self.statusBar().showMessage(f"{done} elemento(s) copiado(s) a {target}")
        if errors:
            QMessageBox.warning(self, "Algunos elementos no se copiaron", "\n".join(errors))
        self.after_fs_change()

    def copy_items_bg(self, paths, target):
        errors, jobs = [], []
        for src in paths:
            src = os.path.normpath(src)
            if not os.path.exists(src):
                continue
            if os.path.isdir(src) and (target == src or target.startswith(src + os.sep)):
                errors.append(f"No puedes copiar «{os.path.basename(src)}» dentro de sí misma.")
                continue
            jobs.append(src)
        lock = threading.Lock()

        def one(src):
            dst = os.path.join(target, os.path.basename(src))
            with lock:   # nunca sobrescribe: "nombre - copia", "nombre - copia (2)"…
                if os.path.exists(dst):
                    root, ext = os.path.splitext(dst) if os.path.isfile(src) else (dst, "")
                    n, cand = 1, f"{root} - copia{ext}"
                    while os.path.exists(cand):
                        n += 1
                        cand = f"{root} - copia ({n}){ext}"
                    dst = cand
            shutil.copytree(src, dst) if os.path.isdir(src) else shutil.copy2(src, dst)
            return dst

        out = self.run_batch(T(f"Copiando {len(jobs)} elementos…"), jobs, one) if jobs else []
        done = sum(1 for _s, _d, e in out if e is None)
        errors += [f"{os.path.basename(s_)}: {e}" for s_, _d, e in out if e is not None]
        self.statusBar().showMessage(f"{done} elemento(s) copiado(s) a {target}")
        if errors:
            QMessageBox.warning(self, "Algunos elementos no se copiaron", "\n".join(errors[:30]))
        self.after_fs_change()

    def delete_paths(self, paths, confirm=True, label=None):
        paths = [p for p in paths if not (os.path.isdir(p) and self.is_protected(p))]
        if not paths:
            return
        if getattr(self, "_deleting", None) is not None and self._deleting.isRunning():
            self.statusBar().showMessage(T("Espera: todavía se están eliminando los anteriores…"))
            return
        paths = [os.path.normpath(p) for p in paths]
        # memorias USB, tarjetas SD y discos de red no tienen papelera: Windows lo borra PARA SIEMPRE sin avisar.
        # Se pregunta SIEMPRE (aunque esté apagado «confirmar al eliminar») y no se ofrece Ctrl+Z para esos.
        drive_ok = {}

        def bin_ok(p):
            k = os.path.splitdrive(os.path.abspath(p))[0].lower()
            if k not in drive_ok:
                try:
                    drive_ok[k] = has_recycle_bin(p)
                except Exception:
                    drive_ok[k] = False
            return drive_ok[k]
        nobin = [p for p in paths if not send2trash or not bin_ok(p)] if sys.platform == "win32" or not send2trash else []
        if nobin and send2trash:
            ntxt = "\n".join(os.path.basename(p) for p in nobin[:10]) + ("\n…" if len(nobin) > 10 else "")
            rest = len(paths) - len(nobin)
            mb = QMessageBox(self)
            mb.setIcon(QMessageBox.Icon.Warning)
            mb.setWindowTitle(T("Eliminar para siempre"))
            mb.setText(T("Estos archivos están en una memoria USB, una tarjeta o un disco de red: Windows no tiene "
                         "papelera ahí y se borrarán PARA SIEMPRE (no se podrán recuperar ni deshacer con Ctrl+Z).")
                       + "\n\n" + T("¿Seguir?"))
            mb.setInformativeText(ntxt + (("\n\n" + T(f"Los otros {rest} van a la papelera, como siempre.")) if rest else ""))
            yes = mb.addButton(T("Borrar para siempre"), QMessageBox.ButtonRole.DestructiveRole)
            no = mb.addButton(T("Cancelar"), QMessageBox.ButtonRole.RejectRole)
            mb.setDefaultButton(no)
            mb.setEscapeButton(no)
            mb.exec()
            if mb.clickedButton() is not yes:
                return
        else:
            txt = "\n".join(os.path.basename(p) for p in paths[:10]) + ("\n…" if len(paths) > 10 else "")
            how = "a la papelera" if send2trash else "de forma PERMANENTE"
            ask = (confirm and int(self.cfg.value("confirm_delete", 1) or 0)) or not send2trash  # sin papelera siempre
            if ask and QMessageBox.question(self, "Eliminar", f"¿Eliminar {how}?\n\n{txt}") != QMessageBox.StandardButton.Yes:
                return
        self.release_if(paths)
        self._watch_paused_until = time.monotonic() + 3600   # sin vigilar carpetas mientras se borra
        # se ocultan ya de la lista y los árboles (el borrado real sigue en segundo plano, sin trabar el programa)
        gone = {os.path.normcase(p) for p in paths}
        for r in range(self.list.count()):
            it = self.list.item(r)
            if os.path.normcase(os.path.normpath(it.data(PATH_ROLE) or "")) in gone:
                it.setHidden(True)
        for t in (self.tree, self.tree2):
            for it in t.all_items():
                pth = it.data(0, PATH_ROLE)
                if pth and os.path.normcase(os.path.normpath(pth)) in gone:
                    it.setHidden(True)
        self.update_sel_count()
        self.statusBar().showMessage(T(f"Eliminando {len(paths)} elemento(s)…"))
        w = DeleteWorker(paths, send2trash)
        redoing = getattr(self, "_redoing", False)
        nobin_set = set(nobin)
        w.done.connect(lambda ok, errors, paths=paths: self.delete_done(paths, ok, errors, label, redoing, nobin_set))
        self._deleting = w
        w.start()

    def delete_done(self, paths, ok, errors, label=None, redoing=False, nobin=()):
        self._watch_paused_until = 0
        gone_all = [p for p in paths if not os.path.exists(p)]
        gone = [p for p in gone_all if p not in nobin]   # sin papelera (USB, red…) no hay nada que recuperar
        if gone and send2trash and sys.platform == "win32":   # a la papelera: se puede deshacer con Ctrl+Z
            if not hasattr(self, "trash_undo"):
                self.trash_undo = []
            what = os.path.basename(gone[0]) if len(gone) == 1 else f"{len(gone)} elementos"
            label = label or (f"eliminar «{what}»" if len(gone) == 1 else f"eliminar {what}")
            self.trash_undo.append((label, gone, time.time()))
            del self.trash_undo[:-20]
            if not redoing:
                self.clear_redo()
        for p in paths:
            if not os.path.exists(p):
                for d in (self.pending, self.meta, self.tags_cache, self.suggestions):
                    d.pop(p, None)
                self.chosen.discard(p)
        self.after_fs_change()
        self.update_watch()
        if errors:
            self.statusBar().showMessage(T(f"{ok} eliminado(s), {len(errors)} con error."))
        elif gone and send2trash and sys.platform == "win32":
            self.statusBar().showMessage(T(f"{ok} elemento(s) eliminado(s). Ctrl+Z para deshacer."))
        else:
            self.statusBar().showMessage(T(f"{ok} elemento(s) eliminado(s) para siempre."))
        if errors:
            QMessageBox.warning(self, T("Eliminar"), "\n".join(errors[:15]))

    def delete_selected(self):
        self.delete_paths(self.active_tree.selected_dirs())

    def ask_dir_drop(self, dirs, target, copy):
        """Mover una carpeta arrastrándola es fácil de hacer sin querer (se suelta un poco más arriba o abajo):
        antes se pregunta, con la opción de no volver a preguntar."""
        if str(self.cfg.value("ask_dir_drop", "1")) != "1":
            return True
        names = ", ".join(f"«{os.path.basename(d.rstrip(os.sep))}»" for d in dirs[:3]) + ("…" if len(dirs) > 3 else "")
        tgt = os.path.basename(target.rstrip(os.sep)) or target
        mb = QMessageBox(self)
        mb.setWindowTitle(T("Copiar carpeta") if copy else T("Mover carpeta"))
        mb.setIcon(QMessageBox.Icon.Question)
        mb.setText(T(f"¿{'Copiar' if copy else 'Mover'} {names} dentro de «{tgt}»?"))
        mb.setInformativeText(target)
        yes = mb.addButton(T("Copiar") if copy else T("Mover"), QMessageBox.ButtonRole.AcceptRole)
        mb.addButton(T("Cancelar"), QMessageBox.ButtonRole.RejectRole)
        mb.setDefaultButton(yes)
        cb = QCheckBox(T("No volver a preguntar"))
        mb.setCheckBox(cb)
        mb.exec()
        ok = mb.clickedButton() is yes
        if ok and cb.isChecked():
            self.cfg.setValue("ask_dir_drop", "0")
        return ok

    def defer_move(self, paths, target):
        """Mueve (o copia, con Ctrl) cuando termina el arrastre, para no recargar la lista en pleno arrastre."""
        copy = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
        dirs = [p for p in paths if os.path.isdir(p)]
        if dirs:
            QTimer.singleShot(0, lambda: self.ask_dir_drop(dirs, target, copy) and (
                self.copy_items(paths, target) if copy else self.move_items(paths, target)))
            return
        if copy:
            QTimer.singleShot(0, lambda: self.copy_items(paths, target))
        else:
            QTimer.singleShot(0, lambda: self.move_items(paths, target))

    def open_dir(self, path):
        if not self.active_tree.reveal(path):
            self.load_folder(path)

    def go_to_folder(self, path):
        """Desde una búsqueda (o con «Incluir subcarpetas»): abre la carpeta donde está la canción, sin búsqueda,
        y la deja marcada y a la vista."""
        if self.search.text():
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self.apply_filter("")
        if self.chk_sub.isChecked():
            self.chk_sub.blockSignals(True)
            self.chk_sub.setChecked(False)   # solo esa carpeta, como en el Explorador
            self.chk_sub.blockSignals(False)
        folder = os.path.dirname(path)
        self.reveal_file(path)
        def center():
            r = self.row_index.get(path)
            if r is not None and self.list.item(r) is not None:
                self.list.scrollToItem(self.list.item(r), QAbstractItemView.ScrollHint.PositionAtCenter)
        center()
        QTimer.singleShot(150, center)   # otra vez cuando termine de colocar las tarjetas
        QTimer.singleShot(600, center)
        self.statusBar().showMessage(T(f"Carpeta: {folder}"))

    def show_in_explorer(self, path):
        if sys.platform == "win32":
            import subprocess
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))

    def reveal_file(self, path):
        """Abre la carpeta de esa canción en la lista y la deja seleccionada."""
        folder = os.path.dirname(path)
        if os.path.normpath(folder) != os.path.normpath(self.current_dir or ""):
            self.open_dir(folder)
        self.load_folder(folder, select=[path])
        self.raise_()
        self.activateWindow()

    def rename_current(self):
        fw = QApplication.focusWidget()
        if fw is self.tree or fw is self.tree2:
            self.rename_tree_current(fw)
        else:
            self.rename_selected()

    def delete_current(self):
        fw = QApplication.focusWidget()
        if fw is self.tree or fw is self.tree2:
            self.active_tree = fw
            self.delete_selected()
            return
        paths = self.selected_all_paths()
        if not paths and (fw is None or self._list_focused(fw)):
            # en la lista sin nada seleccionado: antes se borraba la carpeta abierta en el árbol (¡sin querer!)
            self.statusBar().showMessage(T("No hay nada seleccionado para eliminar."))
            return
        self.delete_paths(paths or self.active_tree.selected_dirs())
