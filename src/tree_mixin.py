"""Árbol de carpetas «De» y «A»: cargar, vigilar cambios, enviar/copiar entre árboles, fijar, crear y renombrar carpetas.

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


class TreeMixin:

    def tree_roots(self):
        """Las carpetas principales del árbol (Música y las que agregaste), tal como se ven a la izquierda."""
        ents = [(n, p) for n, p in main_folders()]
        ents += [("📌 " + (os.path.basename(p) or p), p) for p in self.pinned() if os.path.isdir(p)]
        return ents

    def root_badge_icon(self, glyph):
        """F1-20: icono de carpeta con una marca dibujada abajo a la derecha (chincheta = fijada, nota = Música), en
        vez de «📌 »/«🎵 » como texto delante del nombre (salían detrás del icono amarillo). La marca va sobre un
        círculo del color de fondo para que se siga viendo en la fila elegida (fondo morado)."""
        pal = QApplication.palette()
        bg, fg = pal.color(QPalette.ColorRole.Base), pal.color(QPalette.ColorRole.Highlight)
        ic = QIcon()
        for sz in (16, 20, 24, 32):
            pm = self.folder_icon.pixmap(sz, sz)
            if pm.isNull():
                continue
            pm = pm.copy()
            dpr = pm.devicePixelRatio() or 1.0
            lw, lh = pm.width() / dpr, pm.height() / dpr   # tamaño lógico real (puede no ser el pedido)
            s = min(lw, lh) * 0.62
            r = QRectF(lw - s, lh - s, s, s)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawEllipse(r)
            p.end()
            p = QPainter(pm)
            icons.draw_glyph(p, glyph, r.adjusted(s * 0.12, s * 0.12, -s * 0.12, -s * 0.12), fg)
            p.end()
            pm.setDevicePixelRatio(dpr)
            for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected, QIcon.Mode.Active):
                ic.addPixmap(pm, mode)
        return ic if not ic.isNull() else self.folder_icon

    def build_trees(self):
        ents = [(n, p, "main") for n, p in main_folders()]
        ents += [("📌 " + (os.path.basename(p) or p), p, "pinned")
                 for p in self.pinned() if os.path.isdir(p)]
        self.protected = {os.path.normcase(os.path.normpath(p)) for _, p, _ in ents}
        # F1-20: «📌 »/«🎵 » dejan de ser texto: se quitan del nombre y pasan a ser una marca dibujada en el icono
        marks = {"📌": "pin", "🎵": "note"}
        badge, clean = {}, []
        for n, p, kind in ents:
            head, _, rest = n.partition(" ")
            if head in marks and rest:
                badge[p] = marks[head]
                n = rest
            clean.append((n, p, kind))
        ents = clean
        self.tree2.build(ents)
        self.tree.build(ents)
        icons_ = {g: self.root_badge_icon(g) for g in set(badge.values())}
        for t in (self.tree, self.tree2):
            for i in range(t.topLevelItemCount()):
                it = t.topLevelItem(i)
                g = badge.get(it.data(0, PATH_ROLE))
                if g:
                    it.setIcon(0, icons_[g])
        self.active_tree = self.tree
        if self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def refresh_trees(self):
        self.tree.refresh()
        self.tree2.refresh()
        self.update_watch()

    @staticmethod
    def dir_signature(path):
        """Qué hay en una carpeta (subcarpetas y canciones): para saber si de verdad cambió algo."""
        try:
            with os.scandir(path) as it:
                return frozenset((e.name, e.is_dir(follow_symlinks=False)) for e in it
                                 if e.is_dir(follow_symlinks=False) or os.path.splitext(e.name)[1].lower() in AUDIO_EXT)
        except OSError:
            return None

    def setup_watch(self):
        """Vigila las carpetas abiertas en los árboles y la carpeta actual: si se crea, borra o renombra algo
        (aquí o desde el Explorador de Windows), los árboles y la lista se actualizan solos."""
        from PyQt6.QtCore import QFileSystemWatcher
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(self.on_dir_changed)
        self._watch_changed = set()
        self._watch_timer = QTimer(self)
        self._watch_timer.setSingleShot(True)
        self._watch_timer.setInterval(450)
        self._watch_timer.timeout.connect(self.apply_dir_changes)
        self._tree_sigs = {}
        for t in (self.tree, self.tree2):
            t.itemExpanded.connect(lambda *_: QTimer.singleShot(0, self.update_watch))
            t.itemCollapsed.connect(lambda *_: QTimer.singleShot(0, self.update_watch))
        QTimer.singleShot(500, self.update_watch)

    def update_watch(self):
        w = getattr(self, "watcher", None)
        if w is None or time.monotonic() < getattr(self, "_watch_paused_until", 0):
            return
        want = set()
        for t in (self.tree, self.tree2):
            for i in range(t.topLevelItemCount()):
                p = t.topLevelItem(i).data(0, PATH_ROLE)
                if p:
                    want.add(p)
            for it in t.all_items():
                p = it.data(0, PATH_ROLE)
                if p and it.isExpanded():
                    want.add(p)
                    for j in range(min(it.childCount(), 200)):   # las carpetas visibles también (para su flechita)
                        cp = it.child(j).data(0, PATH_ROLE)
                        if cp:
                            want.add(cp)
        want = set(sorted(want, key=len)[:400])
        if self.current_dir:
            want.add(self.current_dir)
        want = {p for p in want if os.path.isdir(p)}
        have = set(w.directories())
        if have - want:
            w.removePaths(list(have - want))
        if want - have:
            w.addPaths(list(want - have))
        for p in want:
            if p not in self._tree_sigs:
                self._tree_sigs[p] = self.dir_signature(p)

    def unwatch(self, paths):
        w = getattr(self, "watcher", None)
        if w is None or not paths:
            return
        roots = [os.path.normcase(os.path.normpath(p)) for p in paths if p]
        drop = []
        for d in w.directories():
            nd = os.path.normcase(os.path.normpath(d))
            if any(nd == r or nd.startswith(r + os.sep) for r in roots):
                drop.append(d)
                self._tree_sigs.pop(d, None)
        if drop:
            w.removePaths(drop)
        self._watch_paused_until = time.monotonic() + 3   # mientras se trabaja con los archivos no se vigila de nuevo
        QTimer.singleShot(3200, self.update_watch)

    def on_dir_changed(self, path):
        self._watch_changed.add(path)
        self._watch_timer.start()

    def apply_dir_changes(self):
        if DRAG_ACTIVE[0] or QApplication.mouseButtons() != Qt.MouseButton.NoButton or QApplication.activeModalWidget():
            self._watch_timer.start()   # estás arrastrando o en una ventana: se actualiza en cuanto termines
            return
        changed, self._watch_changed = self._watch_changed, set()
        trees_dirty = False
        for p in changed:
            sig = self.dir_signature(p)
            if sig != self._tree_sigs.get(p):   # solo si cambiaron carpetas o canciones (no al guardar etiquetas)
                old = self._tree_sigs.get(p) or frozenset()
                self._tree_sigs[p] = sig
                if {n for n, d in (sig or ()) if d} != {n for n, d in old if d}:
                    trees_dirty = True
        if trees_dirty:
            self.refresh_trees()
        cd = self.current_dir
        if cd and any(os.path.normcase(os.path.normpath(p)) == os.path.normcase(os.path.normpath(cd)) for p in changed):
            snap = getattr(self, "dir_snapshot", None)
            if snap and snap[0] == cd and self.dir_signature(cd) != snap[1] and not self.list.selecting \
                    and QApplication.mouseButtons() == Qt.MouseButton.NoButton and not DRAG_ACTIVE[0]:
                self.load_folder(cd, select=self.selected_paths() or None)
        self.update_watch()

    # ---------------------------------------------- pasar entre árboles sin arrastrar (como Kodi)
    def build_xfer_bar(self):
        """Con dos árboles: el de «De» es el origen y el de «A» el destino. Abajo: qué se envía, «Enviar» e «Invertir»."""
        self.xfer_src = self.tree   # árbol de origen («De»); el otro es el destino («A»)
        bar = QFrame()
        bar.setObjectName("xfer")
        v = QVBoxLayout(bar)
        v.setContentsMargins(8, 6, 8, 6)
        v.setSpacing(5)
        # F1-19: una línea por fila («De» / «A») y el nombre recortado por el medio con «…» al ancho que haya (antes
        # se partía a media palabra: «…Really… / emastered.mp3»). Un nombre largo nunca impone su ancho a la columna.
        g_ = QGridLayout()
        g_.setContentsMargins(0, 0, 0, 0)
        g_.setHorizontalSpacing(6)
        g_.setVerticalSpacing(2)
        self.xfer_head_de, self.xfer_head_a = QLabel(""), QLabel("")
        self.xfer_lbl, self.xfer_lbl_a = ElidedLabel(""), ElidedLabel("")   # xfer_lbl = fila «De» (nombre de antes)
        for r_, (h_, l_) in enumerate(((self.xfer_head_de, self.xfer_lbl), (self.xfer_head_a, self.xfer_lbl_a))):
            h_.setTextFormat(Qt.TextFormat.RichText)
            h_.setProperty("no_i18n", True)
            g_.addWidget(h_, r_, 0)
            g_.addWidget(l_, r_, 1)
        g_.setColumnStretch(1, 1)
        v.addLayout(g_)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.xfer_swap = QPushButton("⇄ Invertir")
        self.xfer_swap.setToolTip("Cambia el sentido: el árbol de «De» pasa a ser «A» y al revés")
        self.xfer_swap.clicked.connect(self.xfer_invert)
        self.xfer_copy = QPushButton("📋 Copiar")
        self.xfer_copy.setToolTip("Copia lo elegido en «De» a la carpeta elegida en «A» (F7)")
        self.xfer_copy.clicked.connect(lambda: self.xfer(False))
        self.xfer_move = QPushButton("➡ Enviar")
        self.xfer_move.setObjectName("accent")
        self.xfer_move.setToolTip("Mueve lo elegido en «De» a la carpeta elegida en «A» (F6)")
        self.xfer_move.clicked.connect(lambda: self.xfer(True))
        for b_ in (self.xfer_swap, self.xfer_copy, self.xfer_move):
            b_.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addWidget(self.xfer_swap)
        row.addWidget(self.xfer_copy)
        row.addWidget(self.xfer_move, 1)
        v.addLayout(row)
        bar.hide()
        self.xfer_bar = bar
        QShortcut(QKeySequence("F6"), self, activated=lambda: self.xfer(True))
        QShortcut(QKeySequence("F7"), self, activated=lambda: self.xfer(False))
        self.xfer_timer = QTimer(self)
        self.xfer_timer.setSingleShot(True)
        self.xfer_timer.setInterval(120)
        self.xfer_timer.timeout.connect(self.update_xfer)
        return bar

    def xfer_dst_tree(self):
        return self.tree2 if self.xfer_src is self.tree else self.tree

    def update_tree_titles(self):
        titles = getattr(self, "pane_titles", {})
        two = self.tree2_box.isVisible()
        for t, lbl in titles.items():
            if not two:
                txt = "📁 Carpetas" if t is self.tree else "📁 Árbol 2"
            elif t is self.xfer_src:
                txt = "📤 De:  elige lo que vas a enviar"
            else:
                txt = "📥 A:  elige a dónde se envía"
            lbl.setText(txt)
            lbl.setStyleSheet("" if not two else ("color: palette(highlight);" if t is self.xfer_src else ""))

    def xfer_invert(self):
        self.xfer_src = self.xfer_dst_tree()
        self.update_tree_titles()
        self.update_xfer()

    def xfer_plan(self):
        """(qué se envía, a dónde, descripción). De = canciones elegidas en la lista (si la lista muestra la carpeta
        de «De») o la carpeta elegida en el árbol «De». A = carpeta elegida en el árbol «A»."""
        if not self.tree2_box.isVisible():
            return [], None, ""
        src_tree, dst_tree = self.xfer_src, self.xfer_dst_tree()
        dc = dst_tree.currentItem()
        dst = dc.data(0, PATH_ROLE) if dc is not None else None
        sc = src_tree.currentItem()
        src_dir = sc.data(0, PATH_ROLE) if sc is not None else None
        files = [p for p in self.selected_paths() if p and os.path.isfile(p)]
        if files and src_dir and self.current_dir and \
                os.path.normcase(os.path.normpath(self.current_dir)) == os.path.normcase(os.path.normpath(src_dir)):
            what = i18n.plural(len(files), "canción") if len(files) > 1 else f"«{os.path.basename(files[0])}»"
            return files, dst, what
        dirs = [d for d in src_tree.selected_dirs() if d]
        if dirs:
            what = (f"«{os.path.basename(dirs[0].rstrip(os.sep)) or dirs[0]}»" if len(dirs) == 1   # F1-19: sin 📁
                    else i18n.plural(len(dirs), "carpeta"))
            return dirs, dst, what
        return [], dst, ""

    def update_xfer(self):
        if not getattr(self, "xfer_bar", None):
            return
        on = self.tree2_box.isVisible()
        self.xfer_bar.setVisible(on)
        self.update_tree_titles()
        if not on:
            return
        srcs, dst, what = self.xfer_plan()
        dname = (os.path.basename(dst.rstrip(os.sep)) or dst) if dst else ""
        # F1-19: cada fila en una línea; el nombre se recorta por el medio (ElidedLabel) y entero en el tooltip
        self.xfer_head_de.setText(f"<b>{html.escape(T('De'))}:</b>")
        self.xfer_head_a.setText(f"<b>{html.escape(T('A'))}:</b>")
        for l_, txt_, empty_ in ((self.xfer_lbl, what, T('elige en «De»')), (self.xfer_lbl_a, dname, T('elige en «A»'))):
            f_ = l_.font()
            f_.setItalic(not txt_)
            f_.setBold(bool(txt_) and l_ is self.xfer_lbl_a)   # el destino en negrita, como antes
            l_.setFont(f_)
            l_.setText(txt_ or empty_)
        ok = bool(srcs and dst)
        self.xfer_copy.setEnabled(ok)
        self.xfer_move.setEnabled(ok)

    def xfer(self, move):
        srcs, dst, what = self.xfer_plan()
        if not srcs or not dst:
            self.update_xfer()
            return
        dn = os.path.normcase(os.path.normpath(dst))
        srcs = [p for p in srcs if os.path.normcase(os.path.dirname(os.path.normpath(p))) != dn]
        if not srcs:
            self.statusBar().showMessage(T("Ya está en esa carpeta."))
            return
        (self.move_items if move else self.copy_items)(srcs, dst)
        self.update_xfer()

    def toggle_tree2(self, on):
        self.tree2_box.setVisible(on)
        if getattr(self, "tree_drawer", None):
            QTimer.singleShot(0, self.tree_drawer.place)
        QTimer.singleShot(0, self.update_xfer)
        self.cfg.setValue("tree2", 1 if on else 0)
        if on:
            self.left_split.setSizes([400, 400])
        elif self.active_tree is self.tree2:
            self.active_tree = self.tree
        self.statusBar().showMessage(
            "Segundo árbol activado: arrastra carpetas de un árbol al otro." if on else "Segundo árbol oculto.")

    def on_tree_current(self, tree, cur):
        """Se abre la carpeta un momento después (y solo al soltar el ratón): al sombrear varias carpetas o bajar
        con las flechas no se carga cada carpeta por la que pasas."""
        if getattr(self, "xfer_timer", None):
            self.xfer_timer.start()
        if cur is None:
            return
        self.active_tree = tree
        self._tree_pending = cur.data(0, PATH_ROLE)
        t = getattr(self, "_tree_timer", None)
        if t is None:
            t = self._tree_timer = QTimer(self)
            t.setSingleShot(True)
            t.setInterval(180)
            t.timeout.connect(self.tree_load_pending)
        t.start()

    def tree_load_pending(self):
        if QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            self._tree_timer.start()   # todavía estás sombreando o arrastrando
            return
        p = getattr(self, "_tree_pending", None)
        if p and p != self.current_dir:
            self.load_folder(p)

    def on_tree_click(self, tree, item):
        self.active_tree = tree
        if getattr(self, "xfer_timer", None):
            self.xfer_timer.start()
        p = item.data(0, PATH_ROLE)
        if p and p != self.current_dir:
            self.load_folder(p)

    def is_protected(self, p):
        return os.path.normcase(os.path.normpath(p)) in self.protected

    def pin_folder(self):
        p = QFileDialog.getExistingDirectory(self, "Agregar carpeta al árbol")
        if p:
            lst = self.pinned()
            if os.path.normpath(p) not in lst:
                lst.append(os.path.normpath(p))
                self.cfg.setValue("pinned", json.dumps(lst))
                self.build_trees()

    def unpin(self, p):
        lst = [x for x in self.pinned() if os.path.normpath(x) != os.path.normpath(p)]
        self.cfg.setValue("pinned", json.dumps(lst))
        self.build_trees()

    def new_folder(self, base=None):
        sel = self.active_tree.selected_dirs()
        base = base or (sel[0] if sel else (self.current_dir or ""))
        if not base:
            return
        name, ok = QInputDialog.getText(self, "Nueva carpeta", f"Nombre (dentro de {os.path.basename(base) or base}):")
        if ok and name.strip():
            new = os.path.join(base, safe_filename(name.strip()) or name.strip())
            try:
                os.makedirs(new, exist_ok=False)
            except Exception as e:
                QMessageBox.warning(self, "Error", str(e))
                return
            self.refresh_trees()
            for t in (self.tree, self.tree2):   # se ve enseguida: se abre la carpeta de arriba y se marca la nueva
                if t.isVisible():
                    t.blockSignals(True)
                    t.reveal(new)
                    t.blockSignals(False)
            if self.current_dir and os.path.normcase(os.path.normpath(base)) == os.path.normcase(os.path.normpath(self.current_dir)):
                self.load_folder(self.current_dir, select=self.selected_paths() or None)
            self.update_watch()

    def rename_folder(self, path, tree=None):
        """Renombrar una carpeta escribiendo directamente sobre su nombre (en el árbol o en la lista)."""
        if self.is_protected(path):
            QMessageBox.information(self, "Carpeta principal", "Las carpetas principales no se pueden renombrar.")
            return
        np_ = os.path.normcase(os.path.normpath(path))
        for t in ([tree] if tree is not None else [getattr(self, "active_tree", self.tree), self.tree, self.tree2]):
            if t is None or not t.isVisible():
                continue
            for it in t.all_items():
                p_ = it.data(0, PATH_ROLE)
                if p_ and it.parent() is not None and os.path.normcase(os.path.normpath(p_)) == np_:
                    self.start_tree_rename(t, it, path)
                    return
        r = self.row_index.get(path)
        if r is not None and self.list.item(r) is not None:
            self.start_inline_rename(self.list.item(r), path)
            return
        name, ok = QInputDialog.getText(self, "Renombrar carpeta", "Nuevo nombre:", text=os.path.basename(path))
        name = safe_filename(name)
        if ok and name and name != os.path.basename(path):
            # el mismo camino que al escribir sobre el nombre: se puede deshacer con Ctrl+Z y sigues dentro
            self.do_rename_folder(path, name)

    def start_tree_rename(self, t, it, path):
        if not getattr(t, "_ren_hooked", False):
            t._ren_hooked = True
            t.itemChanged.connect(lambda item, col, t=t: self.tree_rename_changed(t, item))
            t.itemDelegate().closeEditor.connect(lambda *_, t=t: QTimer.singleShot(0, lambda: self.tree_rename_end(t)))
        t._ren = (it, path, it.text(0))
        t.blockSignals(True)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        t.blockSignals(False)
        t.scrollToItem(it)
        t.editItem(it, 0)

    def tree_rename_changed(self, t, it):
        info = getattr(t, "_ren", None)
        if not info or it is not info[0] or it.text(0) == info[2]:
            return
        t._ren = None
        old_text = info[2]
        new = safe_filename(it.text(0).strip())
        t.blockSignals(True)
        it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
        if not new:
            it.setText(0, old_text)
        t.blockSignals(False)
        if new:
            QTimer.singleShot(0, lambda: self.do_rename_folder(info[1], new))

    def tree_rename_end(self, t):
        info = getattr(t, "_ren", None)
        if info:   # Esc o sin cambios
            t._ren = None
            try:
                t.blockSignals(True)
                info[0].setFlags(info[0].flags() & ~Qt.ItemFlag.ItemIsEditable)
                t.blockSignals(False)
            except RuntimeError:
                t.blockSignals(False)

    def do_rename_folder(self, path, name):
        from files_mixin import other_exists
        if name == os.path.basename(path):
            return
        new = os.path.join(os.path.dirname(path), name)
        # «abba» → «ABBA»: en Windows exists() dice que ya existe (es la misma carpeta); eso sí se deja
        if other_exists(path, new):
            QMessageBox.warning(self, T("Renombrar carpeta"), T(f"Ya existe una carpeta llamada «{name}»."))
            self.refresh_trees()
            return
        try:
            self.release_if([path])
            self.fs_retry(os.rename, path, new)
        except Exception as e:
            QMessageBox.warning(self, "Error", str(e))
            self.refresh_trees()
            return
        # primero: los cambios pendientes de sus canciones pasan a la ruta nueva; luego Ctrl+Z; luego seguir dentro;
        # y al final se recarga (así la lista ya se carga con los pendientes en su sitio)
        self.retarget(path, new)
        self.push_undo(T("renombrar carpeta"), [(new, path)])
        cd = self.current_dir or ""
        ncd, npath = os.path.normcase(os.path.normpath(cd)), os.path.normcase(os.path.normpath(path))
        if ncd == npath or ncd.startswith(npath + os.sep):   # estabas dentro: se sigue en la carpeta renombrada
            self.current_dir = os.path.normpath(new) + os.path.normpath(cd)[len(os.path.normpath(path)):]
        self.after_fs_change()
        self.statusBar().showMessage(T(f"Carpeta renombrada a «{name}»."))

    def rename_tree_current(self, tree):
        it = tree.currentItem()
        if it is not None and it.data(0, PATH_ROLE):
            self.rename_folder(it.data(0, PATH_ROLE), tree)

    def set_trees_mode(self, mode):
        """«normal» = árboles siempre a la izquierda · «drawer» = escondidos, salen con la flechita del borde izquierdo."""
        self.trees_mode = mode if mode in ("normal", "drawer") else "normal"
        self.cfg.setValue("trees_mode", self.trees_mode)
        self.tree_drawer.set_enabled(self.trees_mode == "drawer")
        self.layout_overlay()
