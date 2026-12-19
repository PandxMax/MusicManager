"""Lista de canciones: navegar por carpetas, vistas (iconos/lista/detalles), orden, miniaturas, búsqueda y marcas.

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


class ListMixin:

    def reload_all(self):
        find_folder_image.cache_clear()
        self.meta.clear()
        self.tags_cache.clear()
        TECH_MEM.clear()
        self.refresh_trees()
        self.load_folder(self.current_dir)

    # ---------------------------------------------------- Lista de canciones
    def toggle_view(self):
        self.set_view_mode({"icons": "list", "list": "details", "details": "icons"}[getattr(self, "view_mode", "icons")])

    def set_view(self, icons):
        self.set_view_mode("icons" if icons else "list", save=False)

    def set_view_mode(self, mode, save=True):
        """«icons» = iconos grandes · «list» = lista · «details» = lista con columnas (ordenables)."""
        mode = mode if mode in ("icons", "list", "details") else "icons"
        self.view_mode = mode
        self.icons_mode = mode == "icons"
        if mode == "icons":
            self.list.setViewMode(QListView.ViewMode.IconMode)
            self.list.setIconSize(QSize(self.icon_px, self.icon_px))
            self.list.setGridSize(QSize(self.icon_px + 44, self.icon_px + 74))   # 3 líneas para el nombre
            self.list.setSpacing(6)
            self.list.setWordWrap(True)
        else:
            self.list.setViewMode(QListView.ViewMode.ListMode)
            self.list.setIconSize(QSize(20, 20) if mode == "details" else QSize(self.list_px, self.list_px))
            self.list.setGridSize(QSize())
            self.list.setSpacing(0 if mode == "details" else 2)
            self.list.setWordWrap(False)
        if getattr(self, "details", None) is not None:
            self.details.set_enabled(mode == "details")
        nxt = {"icons": "☰ Lista", "list": "▤ Detalles", "details": "🔳 Iconos"}[mode]
        self.act_view.setText(nxt)
        i18n.deco(self.act_view)
        for m_, b_ in getattr(self, "view_btns", {}).items():
            b_.setChecked(m_ == mode)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.verticalScrollBar().setSingleStep(ROW_STEP if mode == "details" else 48)
        if save:
            self.cfg.setValue("view_mode", mode)

    def set_sort(self, key, desc=False):
        self.sort_key, self.sort_desc = key, bool(desc)
        self.cfg.setValue("sort_key", key)
        self.cfg.setValue("sort_desc", 1 if desc else 0)
        if getattr(self, "details", None) is not None:
            self.details.update_indicator()
        if self.current_dir:
            self.load_folder(self.current_dir, select=self.selected_paths() or None)

    def sort_files(self, files):
        import details
        key = getattr(self, "sort_key", "file")
        if key == "file":
            out = sorted(files, key=lambda f: os.path.basename(f).lower())
        else:
            need_tags = key in details.TAG_KEYS or key in ("date", "tracknumber", "discnumber")
            if key == "mtime":
                missing = 0
            elif need_tags:
                missing = sum(1 for f in files if f not in self.tags_cache)
            else:
                missing = sum(1 for f in files if tech_cached(f) is None)
            if missing > 150:
                # carpeta grande sin leer: se ordena por nombre ya y se reordena sola cuando terminen de leerse
                self._resort_pending = True
                out = sorted(files, key=lambda f: os.path.basename(f).lower())
            else:
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                try:
                    out = sorted(files, key=lambda f: (details.sort_value(self, f, key, tech_info), os.path.basename(f).lower()))
                finally:
                    QApplication.restoreOverrideCursor()
        return list(reversed(out)) if getattr(self, "sort_desc", False) else out

    def add_view_menus(self, m):
        vm = m.addMenu(icons.vicon("eye", ctx="menu"), T("Vista y orden"))
        for mode, label in (("icons", "Iconos"), ("list", "Lista"), ("details", "Lista con detalles")):
            a = vm.addAction(T(label))
            a.setCheckable(True)
            a.setChecked(self.view_mode == mode)
            a.triggered.connect(lambda _=False, m_=mode: self.set_view_mode(m_))
        vm.addSeparator()
        import details
        sm = vm.addMenu(icons.vicon("sort", ctx="menu"), T("Ordenar por"))
        for key, label in details.SORTS:
            a = sm.addAction(T(label))
            a.setCheckable(True)
            a.setChecked(self.sort_key == key)
            a.triggered.connect(lambda _=False, k=key: self.set_sort(k, self.sort_desc))
        sm.addSeparator()
        for desc, label in ((False, "Ascendente (A → Z, menor → mayor)"), (True, "Descendente (Z → A, mayor → menor)")):
            a = sm.addAction(T(label))
            a.setCheckable(True)
            a.setChecked(self.sort_desc == desc)
            a.triggered.connect(lambda _=False, d=desc: self.set_sort(self.sort_key, d))

    def update_nav(self):
        self.btn_back.setEnabled(bool(self.back_stack))
        self.btn_fwd.setEnabled(bool(self.fwd_stack))
        self.btn_up.setEnabled(bool(self.current_dir) and os.path.dirname(self.current_dir) != self.current_dir)
        self.path_lbl.setText(self.current_dir or "")   # ElidedLabel: recorta al ancho real y pone el tooltip (F1-09)

    def nav_to(self, path):
        self._nav_busy = True
        try:
            if not self.active_tree.reveal(path) or self.current_dir != path:
                self.load_folder(path)
        finally:
            self._nav_busy = False
        self.update_nav()

    def nav_back(self):
        while self.back_stack:
            p = self.back_stack.pop()
            if os.path.isdir(p):
                if self.current_dir:
                    self.fwd_stack.append(self.current_dir)
                self.nav_to(p)
                return
        self.update_nav()

    def nav_fwd(self):
        while self.fwd_stack:
            p = self.fwd_stack.pop()
            if os.path.isdir(p):
                if self.current_dir:
                    self.back_stack.append(self.current_dir)
                self.nav_to(p)
                return
        self.update_nav()

    def refresh_dir(self):
        """Vuelve a leer la carpeta (para ver archivos añadidos desde fuera) y los árboles."""
        if not self.current_dir or not os.path.isdir(self.current_dir):
            return
        for p in [p for p in list(self.meta) if os.path.dirname(p) == self.current_dir and not os.path.exists(p)]:
            self.meta.pop(p, None)
        find_folder_image.cache_clear()
        self.load_folder(self.current_dir, select=self.selected_paths() or None)
        self.statusBar().showMessage("Carpeta actualizada.")

    def nav_up(self):
        par = os.path.dirname(self.current_dir.rstrip("\\/")) if self.current_dir else ""
        if par and par != self.current_dir and os.path.isdir(par):
            self.open_dir(par)

    def load_folder(self, path, keep=True, select=None):
        if not path or not os.path.isdir(path):
            return
        if getattr(self, "_walking", False):   # aún se están buscando canciones en subcarpetas: se hace al terminar
            QTimer.singleShot(300, lambda: self.load_folder(path, keep, select))
            return
        if self.current_dir and os.path.normpath(path) != os.path.normpath(self.current_dir):
            if any(self.pending.values()) or self.edited or self.lyrics_edited:
                if not self.ask_unsaved():
                    return
        if not self._nav_busy and self.current_dir and os.path.normpath(path) != os.path.normpath(self.current_dir):
            if not self.back_stack or self.back_stack[-1] != self.current_dir:
                self.back_stack.append(self.current_dir)
            self.fwd_stack.clear()
            del self.back_stack[:-100]
        self.cfg.setValue("last_dir", path)
        if self.current_dir and os.path.normcase(os.path.normpath(path)) != os.path.normcase(os.path.normpath(self.current_dir)) \
                and self.search.text():
            # como en el Explorador: al cambiar de carpeta se quita la búsqueda (si no, la carpeta nueva sale casi vacía)
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        keep_paths = set(select) if select else (
            set(self.selected_paths()) if keep and path == self.current_dir else set())
        self.current_dir = path
        self._resort_pending = False
        if self.chk_sub.isChecked():
            files = self.walk_audio(path)
        else:
            files = []
            try:   # scandir ya sabe si es archivo (sin preguntar al disco por cada uno: mucho más rápido en Windows)
                with os.scandir(path) as it_:
                    for e in it_:
                        if os.path.splitext(e.name)[1].lower() in AUDIO_EXT and e.is_file():
                            files.append(e.path)
            except OSError:
                files = []
        if getattr(self, "details", None) is not None:
            self.details.gone.clear()   # «Detalles»: vuelve a intentar leer lo que antes no se pudo
        self.dir_snapshot = (path, self.dir_signature(path))
        files = self.sort_files(files)
        self.gen += 1
        self.thumb_queue = []
        same_dir = bool(self.current_dir) and getattr(self, "_listed_dir", None) == path
        keep_v = self.list.verticalScrollBar().value() if same_dir else 0
        self._listed_dir = path
        self._loading_dir = True
        # la búsqueda no oculta filas (con miles de canciones Qt se vuelve lentísimo y la lista parpadea):
        # la lista se llena solo con lo que coincide
        self._all_dirs = [] if self.chk_sub.isChecked() else list(subdirs(path))
        self._all_files = files
        self.thumb_queue = [f for f in files if self.meta.get(f) is None]
        self._filter_t = (self.search.text() or "").strip().lower()
        self.fill_list()
        self._loading_dir = False
        self._thumb_left = len(self.thumb_queue)
        if keep_v:   # misma carpeta (tras borrar, mover, renombrar…): la lista se queda donde estaba
            sb = self.list.verticalScrollBar()
            for ms in (0, 60, 200):
                QTimer.singleShot(ms, lambda v=keep_v: sb.setValue(min(v, sb.maximum())))
        self.update_nav()
        if keep_paths:
            self.list.blockSignals(True)
            for p in keep_paths:
                if p in self.row_index:
                    self.list.item(self.row_index[p]).setSelected(True)
            self.list.blockSignals(False)
            self.on_select()
        elif set(self.selected_paths()) != set(self.cur_paths):
            # carpeta nueva (o nada que volver a marcar): el editor ya no apunta a canciones de la lista anterior
            self.on_select()
        self.mark_items()
        self.list.overlay.setText("Aquí no hay música todavía.\n\nElige otra carpeta a la izquierda o pega archivos con Ctrl+V.")
        self.list.overlay.setGeometry(self.list.viewport().rect())
        self.list.overlay.setVisible(self.list.count() == 0)
        self.thumbs.request(self.gen, self.thumb_queue)
        self.apply_filter(self.search.text())
        self.update_sel_count()
        self.statusBar().showMessage(f"{os.path.basename(os.path.normpath(path)) or path}")
        if self._resort_pending and not self._thumb_left:
            self._resort_pending = False
        self.update_watch()

    def walk_audio(self, path):
        """Canciones de la carpeta y de todas sus subcarpetas («Incluir subcarpetas»). Si tarda (miles de carpetas)
        avisa abajo y la ventana se sigue pintando (no sale «No responde»); los clics esperan a que termine."""
        files, t0, last, busy = [], time.monotonic(), 0.0, False
        self._walking = True
        try:
            for dp, _dn, fn in os.walk(path):   # os.walk usa scandir: no pregunta al disco por cada archivo
                for f in fn:
                    if os.path.splitext(f)[1].lower() in AUDIO_EXT:
                        files.append(os.path.join(dp, f))
                now = time.monotonic()
                if now - t0 > 0.4 and now - last > 0.25:
                    if not busy:
                        busy = True
                        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                    last = now
                    self.statusBar().showMessage(T(f"Buscando canciones en subcarpetas… {len(files)} encontradas"))
                    QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        finally:
            self._walking = False
            if busy:
                QApplication.restoreOverrideCursor()
        return files

    def on_thumb(self, gen, f, img, lyrics, tags):
        """Las miniaturas llegan muy seguidas (cientos por segundo desde la caché): se juntan y se ponen por tandas,
        así la lista no se repinta cientos de veces."""
        buf = getattr(self, "_thumb_buf", None)
        if buf is None:
            buf = self._thumb_buf = []
            self._thumb_flush = QTimer(self)
            self._thumb_flush.setSingleShot(True)
            self._thumb_flush.setInterval(120)
            self._thumb_flush.timeout.connect(self.flush_thumbs)
        buf.append((gen, f, img, lyrics, tags))
        if not self._thumb_flush.isActive():
            self._thumb_flush.start()

    def flush_thumbs(self):
        buf, self._thumb_buf = self._thumb_buf, []
        if not buf:
            return
        self.list.setUpdatesEnabled(False)
        try:
            for args in buf:
                self.apply_thumb(*args)
        finally:
            self.list.setUpdatesEnabled(True)
        if getattr(self, "view_mode", "") == "details":   # las columnas que se pintaron vacías ya tienen datos
            self.list.viewport().update()
        if getattr(self, "_resort_pending", False) and getattr(self, "_thumb_left", 1) <= 0 and self.current_dir:
            self._resort_pending = False   # ya se leyó todo: ahora sí se ordena por la columna elegida
            self.load_folder(self.current_dir, select=self.selected_paths() or None)

    def apply_thumb(self, gen, f, img, lyrics, tags):
        """Llega una miniatura generada (o leída de la caché) en segundo plano."""
        if gen == self.gen:
            self._thumb_left = getattr(self, "_thumb_left", 1) - 1
        icon = QIcon(QPixmap.fromImage(img)) if img is not None and not img.isNull() else None
        self.meta[f] = {"icon": icon, "has_lyrics": bool(lyrics)}
        if tags and "_tech" in tags:
            tags = dict(tags)
            tech = tags.pop("_tech")
            if isinstance(tech, (list, tuple)) and len(tech) == 2 and isinstance(tech[1], dict) and f not in TECH_MEM:
                TECH_MEM[f] = (tech[0], tech[1], 0)   # la primera vez que se use solo se comprueba la fecha
        if tags and f not in self.tags_cache:
            self.tags_cache[f] = tags
        if gen != self.gen:
            return
        r = self.row_index.get(f)
        if icon is not None and r is not None and r < self.list.count():
            it = self.list.item(r)
            if it is not None and it.data(PATH_ROLE) == f:
                it.setIcon(icon)

    def rebuild_index(self):
        """Por si algo se ve raro: olvida todo lo guardado (índice y miniaturas) y lo vuelve a leer."""
        import libindex
        q = QMessageBox.question(self, T("Volver a leer todas las canciones"), T(
            "Se vaciará el índice de la biblioteca y las miniaturas guardadas. Las canciones se volverán a leer de "
            "los archivos (la primera vez irá algo más lento).\n\n¿Seguir?"))
        if q != QMessageBox.StandardButton.Yes:
            return
        try:
            self.thumbs.request(self.gen, [])
        except Exception:
            note_quiet()
        libindex.clear()
        thumbs.clear_all()
        TECH_MEM.clear()
        self.meta.clear()
        self.tags_cache.clear()
        self.reload_all()
        self.statusBar().showMessage(T("Índice vaciado: las canciones se están volviendo a leer."))

    def clean_thumbs(self):
        """Borra (en segundo plano) las miniaturas que no se usaron en el último mes y guarda el índice pendiente."""
        import threading
        import libindex

        def work():
            thumbs.cleanup()
            libindex.flush()
            libindex.prune()
        threading.Thread(target=work, daemon=True).start()

    def selected_paths(self):
        return [i.data(PATH_ROLE) for i in self.list.selectedItems() if i.data(KIND_ROLE) != "dir"]

    def current_path(self):
        it = self.list.currentItem()
        if it is not None and it.isSelected() and it.data(KIND_ROLE) != "dir":
            return it.data(PATH_ROLE)
        if not getattr(self, "_filter_t", ""):
            return self.cur_paths[0] if self.cur_paths else None
        ri = getattr(self, "row_index", None) or {}
        for p in self.cur_paths:   # con una búsqueda: nunca una canción que la búsqueda ocultó
            if p in ri:
                return p
        return None

    def mark_items(self):
        for r in range(self.list.count()):
            it = self.list.item(r)
            p = it.data(PATH_ROLE)
            st = (bool(self.pending.get(p)), p == self.playing_path)
            if it.data(MARK_ROLE) == st or (it.data(MARK_ROLE) is None and st == (False, False)):
                continue   # nada cambió: no se repinta ni se recoloca la lista
            it.setData(MARK_ROLE, st)
            f = it.font()
            if self.pending.get(p):
                it.setForeground(QBrush(QColor("#e67e00")))
                f.setBold(True)
            else:
                it.setData(Qt.ItemDataRole.ForegroundRole, None)
                f.setBold(False)
            it.setFont(f)
            if p == self.playing_path:
                it.setBackground(QBrush(QColor(70, 130, 220, 70)))
            else:
                it.setData(Qt.ItemDataRole.BackgroundRole, None)
        self.update_dirty()
        n = sum(1 for v in self.pending.values() if v)
        self.pend_lbl.setText(f"●  {n} {i18n.pick(n, 'archivo', 'archivos')} con cambios sin guardar · Ctrl+S" if n else "")
        self.pend_lbl.setStyleSheet("color: #e67e00; padding-right: 10px; font-weight: 600;")

    def on_list_double(self, item):
        if item.data(KIND_ROLE) == "dir":
            self.open_dir(item.data(PATH_ROLE))
        else:
            self.play_item(item)

    def play_current(self):
        it = self.list.currentItem()
        if it is not None:
            self.on_list_double(it)

    def selected_all_paths(self):
        return [i.data(PATH_ROLE) for i in self.list.selectedItems()]

    def selected_dir_paths(self):
        return [i.data(PATH_ROLE) for i in self.list.selectedItems() if i.data(KIND_ROLE) == "dir"]

    def search_hay(self, f):
        tags = self.tags_cache.get(f) or {}
        return (os.path.splitext(os.path.basename(f))[0] + " " +
                " ".join(v for v in tags.values() if isinstance(v, str))).lower()

    def fill_list(self):
        """Llena la lista con las canciones de la carpeta (solo las que coinciden si hay una búsqueda)."""
        t = getattr(self, "_filter_t", "")
        files = self._all_files
        if t:
            files = [f for f in files if t in self.search_hay(f)]
        self.list.setUpdatesEnabled(False)   # se llena de una vez y se pinta al final (no canción por canción)
        self.list.clear()
        if not t:
            for name, dp in self._all_dirs:
                di = QListWidgetItem(self.folder_icon, name)
                di.setData(PATH_ROLE, dp)
                di.setData(KIND_ROLE, "dir")
                di.setToolTip(dp)
                self.list.addItem(di)
        for f in files:
            it = QListWidgetItem(os.path.splitext(os.path.basename(f))[0])
            it.setData(PATH_ROLE, f)
            it.setToolTip(f)
            m = self.meta.get(f)
            it.setIcon(m["icon"] if m and m["icon"] else self.default_icon)
            self.list.addItem(it)
        self.row_index = {self.list.item(r).data(PATH_ROLE): r for r in range(self.list.count())}
        self.list.setUpdatesEnabled(True)
        return files

    def apply_filter(self, text=""):
        t = (text or "").strip().lower()
        if getattr(self, "_all_files", None) is None:
            return
        if t != getattr(self, "_filter_t", ""):
            # lo que se estaba escribiendo va a las canciones que se veían seleccionadas, antes de cambiar la lista
            self.apply_form()
            sel = set(self.selected_paths())
            cur = self.list.currentItem()
            cur_p = cur.data(PATH_ROLE) if cur is not None else None
            self._filter_t = t
            self._loading_dir = True
            self.list.blockSignals(True)
            try:
                found = self.fill_list()
                for p in sel:   # lo que estaba seleccionado y sigue en la lista, sigue seleccionado
                    r = self.row_index.get(p)
                    if r is not None:
                        self.list.item(r).setSelected(True)
                if cur_p in self.row_index:
                    self.list.setCurrentItem(self.list.item(self.row_index[cur_p]),
                                             QItemSelectionModel.SelectionFlag.NoUpdate)
            finally:
                self.list.blockSignals(False)
            try:
                # el editor pasa a ser SOLO de lo seleccionado que se ve: las canciones que la búsqueda ocultó ya no
                # reciben lo que escribas, ni portadas, ni lo que pegues
                if set(self.selected_paths()) != set(self.cur_paths):
                    self.on_select()
            finally:
                self._loading_dir = False
            self.mark_items()
            self.list.verticalScrollBar().setValue(0)
            missing = [p for p in found if self.meta.get(p) is None] if t else []
            if missing:   # primero las miniaturas de lo encontrado
                ms = set(missing)
                rest = [p for p in getattr(self, "thumb_queue", []) if self.meta.get(p) is None and p not in ms]
                try:
                    self.thumbs.request(self.gen, missing + rest)
                except Exception:
                    note_quiet()
        self._filtered = bool(t)
        if t:
            shown = sum(1 for r in range(self.list.count()) if self.list.item(r).data(KIND_ROLE) != "dir")
            total = len(self._all_files)
            self.filter_lbl.setText("🔍  " + T(f"Mostrando {shown} de {total} canciones · búsqueda «{text.strip()}»"))
            self.filter_bar.show()
            self.list.overlay.setText(T(f"Ninguna canción de esta carpeta coincide con «{text.strip()}».") if not shown else "")
            self.list.overlay.setGeometry(self.list.viewport().rect())
            self.list.overlay.setVisible(shown == 0)
        else:
            self.filter_bar.hide()
            self.list.overlay.setText("Aquí no hay música todavía.\n\nElige otra carpeta a la izquierda o pega archivos con Ctrl+V.")
            self.list.overlay.setVisible(self.list.count() == 0)
        self.update_sel_count()

    def update_sel_count(self):
        """Abajo, siempre: «🎵 38 de 120 seleccionadas» (o «120 canciones» si no hay ninguna elegida)."""
        if not hasattr(self, "_sb_refresh"):
            return
        total = sel = 0
        for r in range(self.list.count()):
            it = self.list.item(r)
            if it.isHidden() or it.data(KIND_ROLE) == "dir":
                continue
            total += 1
            if it.isSelected():
                sel += 1
        # F1-07: «1 de 5 seleccionada», «1 canción» / «3 canciones» (y en inglés/ruso, que antes no casaba)
        if sel:
            txt = "🎵 " + T(f"{sel} de {total} {i18n.pick(sel, 'seleccionada', 'seleccionadas')}")
        else:
            txt = ("🎵 " + i18n.plural(total, "canción")) if total else ""
        if txt != self._sel_text:
            self._sel_text = txt
            self._sb_refresh()

    def schedule_select(self):
        """Espera a que termines de seleccionar antes de leer datos (evita la lentitud)."""
        if self.list.selecting:
            return
        self.sel_timer.start()

    def go_to_row(self, r):
        it = self.list.item(r)
        self.list.clearSelection()
        it.setSelected(True)
        self.list.setCurrentItem(it)
        self.list.scrollToItem(it)
