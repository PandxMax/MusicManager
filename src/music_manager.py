#!/usr/bin/env python3
"""
Music Manager: explorador de carpetas (arrastrar y soltar) + editor de metadatos
(con portada y letra) + sugerencia de géneros/subgéneros con Claude, ChatGPT o Gemini.

Instalación:   pip install PyQt6 mutagen send2trash
Ejecutar:      python src/music_manager.py
"""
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
from tree_mixin import TreeMixin
from files_mixin import FilesMixin
from list_mixin import ListMixin
from player_mixin import PlayerMixin
from edit_mixin import EditMixin
from ai_mixin import AIMixin
from tools_mixin import ToolsMixin
from app_mixin import AppMixin


class Main(TreeMixin, FilesMixin, ListMixin, PlayerMixin, EditMixin, AIMixin, ToolsMixin, AppMixin, QMainWindow):
    """Ventana principal. Cada área vive en su propio archivo (*_mixin.py); aquí quedan el armado de la ventana,
    los menús y lo que coordina todo."""
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Music Manager {APP_VERSION}")
        scr = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1500, scr.width() - 30), min(840, scr.height() - 30))   # nunca más grande que la pantalla
        self.setMinimumSize(min(1000, scr.width() - 30), min(620, scr.height() - 30))
        self.cfg = QSettings("MusicManager", "MusicManager")
        self.pending, self.edited, self.lyrics_edited, self._loading = {}, set(), False, False
        self.cur_paths, self.current_dir = [], ""
        self.gen, self.thumb_queue = 0, []
        self.meta, self.tags_cache = {}, {}
        # miniaturas en segundo plano + caché en disco (se limpia cada hora)
        self.thumbs = thumbs.ThumbWorker(THUMB_GEN, inspect_file, read_tags, find_folder_image, tech_compute)
        self.thumbs.ready.connect(self.on_thumb)
        self.thumbs.start()
        self.thumb_clean = QTimer(self)
        self.thumb_clean.setInterval(3600 * 1000)
        self.thumb_clean.timeout.connect(self.clean_thumbs)
        self.thumb_clean.start()
        QTimer.singleShot(15000, self.clean_thumbs)
        self.suggestions, self.chosen, self.ai_rows = {}, set(), []
        self.protected, self.worker, self.icons_mode = set(), None, True
        self.icon_px = max(40, min(160, int(self.cfg.value("icon_px", THUMB) or THUMB)))
        self.list_px = max(20, min(80, int(self.cfg.value("list_px", 44) or 44)))
        self.row_index = {}
        self.playing_path, self.lyr_worker, self.player = None, None, None
        self.playlist, self.pl_active, self.pl_lists, self.pl_name = [], False, {}, "Cola actual"
        self.pl_load()
        self.lyr_ok = self.lyr_total = 0
        self.chats = {}
        self.default_icon = note_icon()
        self.folder_icon = QFileIconProvider().icon(QFileIconProvider.IconType.Folder)
        try:   # F1-20: la carpeta elegida no se aclara (Qt usaba una versión desvaída en modo «Selected»)
            fi_ = QIcon()
            for sz_ in (16, 20, 24, 32, 48, 64):
                pm_ = self.folder_icon.pixmap(sz_, sz_)
                if not pm_.isNull():
                    for mode_ in (QIcon.Mode.Normal, QIcon.Mode.Selected, QIcon.Mode.Active):
                        fi_.addPixmap(pm_, mode_)
            if not fi_.isNull():
                self.folder_icon = fi_
        except Exception:
            note_quiet()
        self.clip = None
        self.back_stack, self.fwd_stack, self._nav_busy = [], [], False
        self.field_widgets = {}
        self.cover_max = parse_side(str(self.cfg.value("cover_size", "1200")))
        self.cover_clip, self.cover_clip_img = None, None
        self.theme = str(self.cfg.value("theme", "dark"))
        self.accent = str(self.cfg.value("accent", "") or "")
        apply_theme(QApplication.instance(), self.theme, self.accent or None)
        self.logo_pm = load_logo()
        self.setWindowIcon(QIcon(self.logo_pm))
        QApplication.instance().setWindowIcon(QIcon(self.logo_pm))
        self.build_ui()
        self.build_trees()
        g = self.cfg.value("geometry")
        if g:
            try:
                self.restoreGeometry(g)
            except Exception:
                note_quiet()
        self.fit_to_screen()
        self.apply_field_visibility()
        if not int(self.cfg.value("welcomed", 0) or 0) or int(self.cfg.value("guide_every", 0) or 0):
            self.cfg.setValue("welcomed", 1)  # primera vez (o si lo activas): muestra la guía rápida
            QTimer.singleShot(700, self.show_guide)
        last = str(self.cfg.value("last_dir", "") or "")
        if int(self.cfg.value("open_last", 1) or 0) and last and os.path.isdir(last):
            QTimer.singleShot(0, lambda: None if self.tree.reveal(last) else self.load_folder(last))

    # ---------------------------------------------------------------- UI
    def act(self, text, fn, tip="", checkable=False):
        a = QAction(text, self)
        if tip:
            a.setToolTip(tip)
            a.setStatusTip(tip)
        if checkable:
            a.setCheckable(True)
            a.toggled.connect(fn)
        else:
            a.triggered.connect(lambda _=False: fn())
        return a

    def bind(self, widget, seq, fn):
        sc = QShortcut(QKeySequence(seq), widget)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(fn)

    def build_ui(self):
        # ---------- sin barra de herramientas: todo vive en los menús (ahorra espacio)
        self.act_view = self.act("☰ Lista", self.toggle_view, "Cambiar entre iconos y lista")
        self.act_tree2 = self.act("🗂 2.º árbol", self.toggle_tree2, "Mostrar un segundo árbol de carpetas", True)
        self.act_orient = self.act("⇄ Árboles lado a lado", self.toggle_orient, "Colocar los árboles en vertical u horizontal")
        self.act_lyr = self.act("📝 Letra", self.toggle_lyr, "Cambiar el panel derecho entre géneros y letra", True)
        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍 Buscar canción…")
        self.search.setClearButtonEnabled(True)
        # F1-10: la búsqueda cede sitio a los menús en ventanas estrechas (fit_corner pone 150/210/260 según el ancho)
        self.search.setFixedWidth(210)
        self._search_timer = QTimer(self)   # se busca un instante después de dejar de escribir (no letra por letra)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(220)
        self._search_timer.timeout.connect(lambda: self.apply_filter(self.search.text()))
        self.search.textChanged.connect(lambda t: self._search_timer.start() if t else self.apply_filter(""))
        self.chk_sub = QCheckBox("Incluir subcarpetas")
        self.chk_sub.toggled.connect(lambda: self.load_folder(self.current_dir))
        self._corner = QWidget()
        cwl = QHBoxLayout(self._corner)
        cwl.setContentsMargins(0, 0, 6, 0)
        # selector de idioma con banderitas, siempre a la vista
        self.lang_btn = QToolButton()
        self.lang_btn.setObjectName("langbtn")
        self.lang_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.lang_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.lang_btn.setIconSize(QSize(22, 15))
        self.lang_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lang_btn.setToolTip("Cambiar idioma")
        lm = QMenu(self.lang_btn)
        for code, name in i18n.LANGS:
            a = lm.addAction(icons.flag_icon(code), name)
            a.triggered.connect(lambda _=False, c=code: self.set_language(c))
        self.lang_btn.setMenu(lm)
        cwl.addWidget(self.lang_btn)
        # aviso discreto de versión nueva («⬆ Actualización 2.xx disponible»): oculto hasta que haya una
        self.upd_btn = self.make_update_button()
        cwl.addWidget(self.upd_btn)
        self.kofi_btn = self.make_kofi_button("Apoyar")   # ☕ apoyar el programa en Ko-fi
        cwl.addWidget(self.kofi_btn)
        cwl.addWidget(self.search)
        cwl.addSpacing(8)   # F1-10: que la casilla no se pegue a la búsqueda
        cwl.addWidget(self.chk_sub)

        self.pend_lbl = QLabel("")
        # los mensajes de la barra de estado también se traducen
        self._sb = self.statusBar()
        _show_msg = self._sb.showMessage
        # a la izquierda, siempre delante del mensaje: cuántas canciones hay y cuántas están elegidas
        # («🎵 38 de 120 seleccionadas · 9 archivo(s) guardado(s).»). Ningún aviso lo tapa.
        self._sel_text, self._sb_msg, self._sb_busy, self._sb_until = "", "", False, 0.0
        # show_msg ya traduce el aviso: la barra no se vuelve a traducir entera (ni el contador ni nombres de canciones)
        self._sb.setProperty("no_i18n", True)

        def compose():
            a, b = self._sel_text, self._sb_msg
            return f"{a}   ·   {b}" if a and b else (a or b)

        def fitted(text):
            """F1-08: el aviso se recorta con «…» al sitio libre (hasta el primer control de la derecha − 12 px) en
            vez de cortarse a media letra; el texto completo queda en el tooltip de la barra."""
            sb = self._sb
            right = sb.width() - 12
            for w_ in (self.pend_lbl, getattr(self, "player_bar", None)):
                if w_ is not None and w_.isVisible() and w_.parent() is sb and w_.width() > 0:
                    right = min(right, w_.x() - 2)
            avail = right - 6 - 12
            shown = sb.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, avail) if avail > 20 else text
            # el texto entero sale como tooltip SOLO sobre la zona del aviso (GeometryWatch tip=…), no sobre el reproductor
            self._sb_tip = (text if shown != text else "", QRect(0, 0, max(0, right), sb.height()))
            self._sb_shown = (shown, text)
            return shown

        def put(t):
            self._sb_busy = True
            try:
                _show_msg(fitted(compose()), t)
            finally:
                self._sb_busy = False

        def show_msg(m, t=0):
            self._sb_msg = T(m) if m else ""
            # un aviso con tiempo recuerda cuándo caduca: si luego cambia la selección y se redibuja la barra, sigue
            # con el tiempo que le quedaba (antes se volvía permanente)
            self._sb_until = time.monotonic() + t / 1000 if (m and t and t > 0) else 0.0
            put(t)

        def refresh():   # cambió el contador de seleccionadas: se redibuja respetando el tiempo del aviso
            t = 0
            if self._sb_msg and self._sb_until:
                t = int((self._sb_until - time.monotonic()) * 1000)
                if t <= 0:
                    self._sb_msg, self._sb_until, t = "", 0.0, 0
            put(t)

        def on_msg_changed(m):   # el aviso caducó o se borró: queda el contador
            if m or self._sb_busy:
                return
            self._sb_msg, self._sb_until = "", 0.0
            if self._sel_text:
                put(0)
        self._sb.showMessage = show_msg
        _cur_msg = self._sb.currentMessage
        self._sb_shown, self._sb_tip = ("", ""), ("", QRect())

        def current_message():   # F1-08: quien lee el aviso (pruebas, modo celular) recibe el texto completo, no el recortado
            m = _cur_msg()
            return self._sb_shown[1] if m and m == self._sb_shown[0] else m
        self._sb.currentMessage = current_message
        self._sb.messageChanged.connect(on_msg_changed)
        self._sb_refresh = refresh
        self.statusBar().addPermanentWidget(self.pend_lbl)
        self._pend_added = True

        # ---------- árboles de carpetas (el segundo se activa desde la barra)
        self.tree = FolderTree(self.folder_icon)
        self.tree2 = FolderTree(self.folder_icon)
        for t in (self.tree, self.tree2):
            t.customContextMenuRequested.connect(lambda pos, t=t: self.tree_menu(t, pos))
            t.currentItemChanged.connect(lambda cur, _, t=t: self.on_tree_current(t, cur))
            t.itemClicked.connect(lambda item, _c, t=t: self.on_tree_click(t, item))
            t.dropped.connect(self.defer_move)
            self.bind(t, "F2", lambda t=t: self.rename_tree_current(t))
            self.bind(t, "Ctrl+C", lambda t=t: self.clip_set("copy"))
            self.bind(t, "Ctrl+X", lambda t=t: self.clip_set("cut"))
            self.bind(t, "Ctrl+V", self.paste_here)
            self.bind(t, "Delete", lambda t=t: (setattr(self, "active_tree", t), self.delete_selected()))
        self.active_tree = self.tree
        self.tree2_box = self.pane("📁 Árbol 2", self.tree2)
        self.left_split = QSplitter(Qt.Orientation.Vertical)
        self.left_split.addWidget(self.pane("📁 Carpetas", self.tree))
        self.left_split.addWidget(self.tree2_box)
        self.tree2_box.hide()

        # ---------- lista de canciones y carpetas (estilo explorador)
        self.list = SongList()
        self.list.setItemDelegate(SongDelegate(self.list))
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setUniformItemSizes(True)
        self.list.setLayoutMode(QListView.LayoutMode.Batched)   # carpetas grandes: se coloca por partes, sin trabarse
        self.list.setBatchSize(200)
        self.sel_timer = QTimer(self)
        self.sel_timer.setSingleShot(True)
        self.sel_timer.setInterval(150)
        self._sel_retry = QTimer(self)
        self._sel_retry.setSingleShot(True)
        self._sel_retry.setInterval(1500)
        self._sel_retry.timeout.connect(lambda: self.cur_paths and self.selected_paths() == self.cur_paths
                                        and not (self.edited or self.lyrics_edited) and self.on_select())
        self.sel_timer.timeout.connect(self.on_select)
        self.list.itemSelectionChanged.connect(self.schedule_select)
        self.list.itemSelectionChanged.connect(self.update_sel_count)
        self.list.itemSelectionChanged.connect(lambda: getattr(self, "xfer_timer", None) and self.xfer_timer.start())
        self.list.selection_done.connect(self.on_select)
        self.list.dropped.connect(self.defer_move)
        self.sort_key = str(self.cfg.value("sort_key", "file") or "file")
        self.sort_desc = bool(int(self.cfg.value("sort_desc", 0) or 0))
        import details
        self.details = details.DetailsView(self, self.list, tech_info)
        self.view_mode = "icons"
        self.set_view(True)
        self.list.itemDoubleClicked.connect(self.on_list_double)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.list_menu)
        self.bind(self.list, "F2", self.rename_selected)
        self.bind(self.list, "Ctrl+C", lambda: self.clip_set("copy"))
        self.bind(self.list, "Ctrl+X", lambda: self.clip_set("cut"))
        self.bind(self.list, "Ctrl+V", self.paste_here)
        self.bind(self.list, "Delete", lambda: self.delete_paths(self.selected_all_paths()))
        self.bind(self.list, "Return", self.play_current)
        self.bind(self.list, "Space", self.toggle_play)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save_all)
        self.player_bar = self.build_player_bar()

        # ---------- metadatos
        meta_box = QGroupBox()
        meta_box.setStyleSheet("QGroupBox { margin-top: 0px; padding-top: 10px; }")
        grid = QGridLayout(meta_box)
        self.inputs = {}
        for i, (k, n) in enumerate(FIELDS):
            r, c = divmod(i, 2)
            le = QLineEdit()
            le.textEdited.connect(lambda _, key=k: (self.edited.add(key), self.update_dirty()))
            self.inputs[k] = le
            le.setPlaceholderText("—")     # sin canción seleccionada: solo una línea, se rellena al elegir una
            le.setEnabled(False)
            lb = QLabel(n)
            self.field_widgets[k] = (lb, le)
            grid.addWidget(lb, r + 1, c * 2)
            grid.addWidget(le, r + 1, c * 2 + 1)
            if k in ('artist', 'albumartist', 'composer'):
                le.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                le.customContextMenuRequested.connect(lambda pos, le=le: self.person_menu(le, pos))
        # información técnica: etiquetas de solo lectura (chips) en la cabecera del cuadro
        self.tech = {}
        self.tech_bar = QWidget()
        tb_l = QHBoxLayout(self.tech_bar)
        tb_l.setContentsMargins(0, 0, 0, 4)
        tb_l.setSpacing(8)
        chips_w = QWidget()
        tbl = QGridLayout(chips_w)          # dos filas iguales: cada etiqueta tiene su sitio fijo
        tbl.setContentsMargins(0, 0, 0, 0)
        tbl.setHorizontalSpacing(6)
        tbl.setVerticalSpacing(6)
        order = (("codec", "enc", "tag", "bitrate", "freq"), ("ch", "dur", "mode", "size", "key"))
        for r_, row_keys in enumerate(order):
            for c_, k in enumerate(row_keys):
                chip = ChipLabel()
                chip.setObjectName("techchip")
                chip.setFixedHeight(28)
                self.tech[k] = chip
                tbl.addWidget(chip, r_, c_)
        for c_ in range(5):
            tbl.setColumnStretch(c_, 1)
        ChipLabel.link(self.tech.values())   # F1-12: o todos con iconito o ninguno
        self.key_cache, self.key_worker = {}, None
        self.fill_tech([])
        tb_l.addWidget(chips_w, 1)
        self.tech_chips = chips_w
        sp_c = chips_w.sizePolicy()
        sp_c.setRetainSizeWhenHidden(True)   # modo sencillo: sin datos técnicos, pero 💾 sigue en su sitio (a la derecha)
        chips_w.setSizePolicy(sp_c)
        self.save_btn = QPushButton("💾")
        self.save_btn.setObjectName("accent")
        self.save_btn.setToolTip("Guardar cambios (Ctrl+S)")
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.setFixedSize(44, 62)
        self.save_btn.setIconSize(QSize(20, 20))
        self.save_btn.clicked.connect(self.save_all)
        self.save_btn.setEnabled(False)
        tb_l.addWidget(self.save_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.tech_bar.setFixedHeight(68)      # dos filas fijas de etiquetas: nada de lo de abajo sube ni baja
        grid.addWidget(self.tech_bar, 0, 0, 1, 4)
        grid.setVerticalSpacing(6)
        grid.setContentsMargins(10, 8, 10, 8)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.dir_le = QLineEdit()
        self.dir_le.setReadOnly(True)
        self.dir_le.setPlaceholderText("-")
        dl = QLabel("Directorio")
        self.field_widgets["dir"] = (dl, self.dir_le)
        grid.addWidget(dl, 6, 0)
        dir_row = QHBoxLayout()
        dir_row.setSpacing(8)
        dir_row.addWidget(self.dir_le, 1)
        self.btn_ai_meta = QPushButton("✨ Rellenar con IA…")
        self.btn_ai_meta.setToolTip("Escribe el nombre y el artista y la IA busca y rellena los datos")
        self.btn_ai_meta.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ai_meta.clicked.connect(self.open_meta_ai)
        dir_row.addWidget(self.btn_ai_meta)
        grid.addLayout(dir_row, 6, 1, 1, 3)
        grid.setRowStretch(7, 1)          # el espacio que sobra va abajo, no entre las etiquetas y los campos

        # ---------- letra (oculta; se muestra con el botón «📝 Letra»)
        # F1-11: sin título propio (la pestaña «Letra» ya lo dice) y sin el hueco de arriba que dejaba el título
        self.lyr_box = QGroupBox()
        self.lyr_box.setStyleSheet("QGroupBox { margin-top: 0px; }")
        lv = QVBoxLayout(self.lyr_box)
        self.lyr_status = QLabel("")
        self.lyr_status.setWordWrap(True)
        self.lyr_status_ic = QLabel()          # ✔ / ✘ / ✎ dibujados (14 px, gris) en vez de símbolos de texto
        self.lyr_status_ic.setFixedSize(14, 14)
        self.lyr_status_ic.hide()
        lyr_st_row = QHBoxLayout()
        lyr_st_row.setSpacing(6)
        lyr_st_row.addWidget(self.lyr_status_ic, 0, Qt.AlignmentFlag.AlignVCenter)
        lyr_st_row.addWidget(self.lyr_status, 1)
        self.lyrics = QPlainTextEdit()
        self.lyrics.textChanged.connect(self.on_lyrics_edit)
        lv.addLayout(lyr_st_row)
        lv.addWidget(self.lyrics, 1)
        self.btn_lyr = QPushButton("🔎 Buscar letra (sincronizada)")
        self.btn_lyr.setToolTip("Busca en LRCLIB; si no está, en NetEase y lyrics.ovh. Reintenta solo si falla la conexión.")
        self.btn_lyr.clicked.connect(self.run_lyrics)
        lv.addWidget(self.btn_lyr)
        lyr_row = QHBoxLayout()
        lyr_row.setSpacing(6)
        self.btn_lyr_web = QPushButton("🌐 musica.com")   # F1-11: textos cortos (antes «Buscar en musica.co» cortado)
        self.btn_lyr_web.setToolTip("Abre la letra de esta canción en musica.com (copia la letra y pulsa «Pegar letra»)")
        self.btn_lyr_web.clicked.connect(lambda: self.lyrics_web("musica"))
        self.btn_lyr_paste = QPushButton("📋 Pegar")
        self.btn_lyr_paste.setToolTip("Pone como letra lo que copiaste (limpia espacios y líneas sobrantes)")
        self.btn_lyr_paste.clicked.connect(self.paste_lyrics)
        for b_ in (self.btn_lyr_web, self.btn_lyr_paste):
            b_.setCursor(Qt.CursorShape.PointingHandCursor)
            lyr_row.addWidget(b_, 1)
        lv.addLayout(lyr_row)

        def make_fold_btn():
            fb = QToolButton()
            fb.setObjectName("foldbar")
            fb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            fb.setCursor(Qt.CursorShape.PointingHandCursor)
            fb.setIconSize(QSize(14, 14))
            fb.setFixedHeight(24)
            fb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            fb.clicked.connect(lambda: self.set_meta_open(not self.meta_open))
            return fb
        self.fold_btn = make_fold_btn()    # encima de los metadatos: «Ocultar metadatos»
        self.fold_btn2 = make_fold_btn()   # debajo de la lista cuando están ocultos: «Mostrar metadatos»
        bottom = QWidget()
        self.bottom_w = bottom
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(meta_box)

        self.list_pane = QWidget()
        lpv = QVBoxLayout(self.list_pane)
        lpv.setContentsMargins(0, 0, 0, 0)
        lpv.setSpacing(4)
        navbar = QHBoxLayout()
        navbar.setSpacing(2)
        self.btn_back, self.btn_fwd, self.btn_up = QPushButton(), QPushButton(), QPushButton()
        self.btn_refresh = QPushButton()
        for b, ic in ((self.btn_back, "arrow_l"), (self.btn_fwd, "arrow_r"), (self.btn_up, "arrow_u"),
                      (self.btn_refresh, "refresh")):
            b.setIcon(icons.vicon(ic))
        for b, tip, fn in ((self.btn_back, "Atrás (Alt+←)", self.nav_back), (self.btn_fwd, "Adelante (Alt+→)", self.nav_fwd),
                           (self.btn_up, "Subir a la carpeta superior (Alt+↑)", self.nav_up),
                           (self.btn_refresh, "Actualizar la carpeta (F5)", self.refresh_dir)):
            b.setObjectName("tbtn")
            b.setFixedWidth(36)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(fn)
            navbar.addWidget(b)
        # F1-09: la ruta se recorta con «…» al ancho real que tenga (y otra vez al cambiar de tamaño la ventana)
        self.path_lbl = ElidedLabel("", Qt.TextElideMode.ElideMiddle)
        self.path_lbl.setObjectName("hint")
        self.path_lbl.setProperty("no_i18n", True)   # muestra la ruta de la carpeta: nombres de la usuaria, no se traducen
        self.path_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        navbar.addWidget(self.path_lbl, 1)
        navbar.addSpacing(8)
        self.btn_spec = None
        for src, text, tip in (("spec", "📊 Espectro", "Espectrograma y análisis de calidad de las canciones seleccionadas"),):
            # MusicBrainz y Discogs están ahora en Herramientas → Etiquetas y portadas
            b_ = QPushButton(text)
            b_.setObjectName("chipbtn")
            b_.setCursor(Qt.CursorShape.PointingHandCursor)
            b_.setToolTip(tip)
            if src == "spec":
                self.btn_spec = b_
                b_.clicked.connect(self.open_spectrum)
            else:
                b_.clicked.connect(lambda _=False, s_=src: self.open_tag_source(s_))
            navbar.addWidget(b_)
        navbar.addSpacing(8)
        self.view_btns = {}
        for mode, ic, tip in (("icons", "grid", "Ver como iconos"), ("list", "menu", "Ver como lista"),
                              ("details", "table", "Ver como lista con detalles (columnas que se pueden ordenar)")):
            vb = QToolButton()
            vb.setObjectName("viewbtn")
            vb.setCheckable(True)
            vb.setIcon(icons.vicon(ic, ctx="check"))
            vb.setIconSize(QSize(18, 18))
            vb.setToolTip(tip)
            vb.setCursor(Qt.CursorShape.PointingHandCursor)
            vb.clicked.connect(lambda _=False, m_=mode: self.set_view_mode(m_))
            self.view_btns[mode] = vb
            navbar.addWidget(vb)
        navbar.addSpacing(6)
        lpv.addLayout(navbar)
        # aviso cuando hay una búsqueda activa (si no, parece que las canciones desaparecieron)
        self.filter_bar = QFrame()
        self.filter_bar.setObjectName("keyok")
        fb_l = QHBoxLayout(self.filter_bar)
        fb_l.setContentsMargins(10, 3, 6, 3)
        self.filter_lbl = QLabel("")
        self.filter_lbl.setProperty("no_i18n", True)   # el texto ya llega traducido con T() y lleva lo que se buscó
        fb_l.addWidget(self.filter_lbl, 1)
        fb_clear = QPushButton(T("Quitar búsqueda"))
        fb_clear.setObjectName("link")
        fb_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        fb_clear.clicked.connect(self.search.clear)
        fb_l.addWidget(fb_clear)
        self.filter_bar.hide()
        lpv.addWidget(self.filter_bar)
        lpv.addWidget(self.list, 1)
        QShortcut(QKeySequence("Alt+Left"), self, activated=self.nav_back)
        QShortcut(QKeySequence("Alt+Right"), self, activated=self.nav_fwd)
        QShortcut(QKeySequence("Alt+Up"), self, activated=self.nav_up)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh_dir)
        self.list.viewport().installEventFilter(self)

        # ---------- columna derecha: portada + IA
        cover_box = QGroupBox()
        cover_box.setStyleSheet("QGroupBox { margin-top: 0px; padding: 6px 4px 4px 4px; }")
        cv = QVBoxLayout(cover_box)
        self.cover_lbl = QLabel("Selecciona una canción")
        self.cover_lbl.setObjectName("cover")
        self.cover_lbl.setFixedSize(COVER, COVER)
        self.cover_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.info_lbl = QLabel("")
        self.info_lbl.setWordWrap(True)
        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.cover_lbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.cover_lbl.customContextMenuRequested.connect(self.cover_menu)
        self.cover_lbl.setToolTip("Clic derecho: cambiar, quitar, copiar, pegar, guardar o redimensionar")
        ch = QHBoxLayout()
        ch.setSpacing(8)
        left = QVBoxLayout()
        left.setSpacing(4)
        for text, tip, fn in (("🖼", "Cambiar portada…", self.set_cover), ("✨", "Buscar portada automáticamente (alta calidad)", self.auto_cover), ("💾", "Guardar portada como imagen…", self.save_cover_as),
                              ("🗑", "Quitar portada", self.remove_cover), ("🔍", "Ver la portada en grande", self.view_cover)):
            b = QPushButton(text)
            b.setObjectName("iconbtn")
            b.setFixedSize(32, 32)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, f=fn: f())
            left.addWidget(b)
        left.addStretch(1)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(26)
        shadow.setOffset(0, 5)
        shadow.setColor(QColor(0, 0, 0, 140))
        self.cover_lbl.setGraphicsEffect(shadow)
        self.info_lbl.setObjectName("chip")
        self.info_lbl.setWordWrap(False)
        self.info_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.info_lbl.hide()
        # la etiqueta (JPEG · 1000×1000 px · 190 KB) va en su propia fila, centrada justo debajo de la portada
        # y con espacio para la sombra: nunca se monta encima de la imagen
        self.info_lbl.setFixedHeight(22)
        self.info_lbl.setMaximumWidth(COVER + 24)
        sp_i = self.info_lbl.sizePolicy()
        sp_i.setRetainSizeWhenHidden(True)      # su sitio queda reservado: la portada no se mueve ni se tapa
        self.info_lbl.setSizePolicy(sp_i)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.setContentsMargins(0, 0, 0, 0)
        col.addWidget(self.cover_lbl, 0, Qt.AlignmentFlag.AlignHCenter)
        col.addSpacing(14)
        col.addWidget(self.info_lbl, 0, Qt.AlignmentFlag.AlignHCenter)
        ch.addStretch(1)
        ch.addLayout(left)
        ch.addLayout(col)
        ch.addStretch(1)
        cv.setContentsMargins(6, 4, 6, 6)
        cv.setSpacing(3)
        cv.addLayout(ch)
        self.status_lbl.hide()
        cover_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        cover_box.setMinimumHeight(COVER + 14 + 22 + 22)   # no se puede encoger hasta tapar la portada
        self.cover_box, self.cover_px, self._cover_src = cover_box, COVER, None

        # F1-11: el título ya no flota sobre el marco: va dentro como texto gris (la pestaña dice «Géneros»)
        ai_box = QGroupBox()
        ai_box.setStyleSheet("QGroupBox { margin-top: 0px; }")
        self.ai_box = ai_box
        av = QVBoxLayout(ai_box)
        self.ai_hint = QLabel("Reconocer géneros con IA")
        self.ai_hint.setObjectName("hint")
        av.addWidget(self.ai_hint)
        self.ai_cfg = QWidget()
        ai = QFormLayout(self.ai_cfg)
        ai.setContentsMargins(0, 0, 0, 0)
        self.provider = QComboBox()
        self.provider.addItems(["Claude", "ChatGPT", "Gemini"])
        self.model_cb = QComboBox()
        self.model_cb.setEditable(True)
        self.provider.currentTextChanged.connect(self.on_provider)
        self.key_le = QLineEdit()
        self.key_le.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_le.setPlaceholderText("API key")
        ai.addRow("Proveedor", self.provider)
        ai.addRow("Modelo", self.model_cb)
        ai.addRow("API key", self.key_le)
        self.btn_ai = QPushButton("✨ Sugerir género (selección o todas)")
        self.btn_ai.setObjectName("accent")
        self.btn_ai.clicked.connect(self.run_ai)
        self.sug_label = QLabel("Pulsa «Sugerir género» para ver opciones.")
        self.sug_label.setWordWrap(True)
        self.sug_list = QListWidget()
        self.sug_list.setFixedHeight(130)
        self.sug_list.itemClicked.connect(self.pick_suggestion)
        # poner a mano un género a la canción o a todas las seleccionadas
        man = QHBoxLayout()
        self.genre_pick = QComboBox()
        self.genre_pick.setEditable(True)
        try:
            import genres as _g
            self.genre_pick.addItems(_g.COMMON)
        except Exception:
            note_quiet()
        self.genre_pick.setCurrentText("")
        self.genre_pick.lineEdit().setPlaceholderText("Otro género (escribe o elige)…")
        self.genre_pick.lineEdit().returnPressed.connect(self.put_manual_genre)
        self.btn_put_genre = QPushButton("✔ Poner")
        self.btn_put_genre.setToolTip("Pone este género a la canción o a todas las seleccionadas")
        self.btn_put_genre.clicked.connect(self.put_manual_genre)
        man.addWidget(self.genre_pick, 1)
        man.addWidget(self.btn_put_genre)
        self.btn_chat = QPushButton("💬 Hablar con la IA sobre este género")
        self.btn_chat.clicked.connect(self.open_chat)
        for w in (self.btn_ai, self.sug_label, self.sug_list):
            av.addWidget(w)
        av.addLayout(man)
        av.addWidget(self.btn_chat)
        self.provider.setCurrentText(self.cfg.value("provider", "Claude"))
        self.on_provider(self.provider.currentText())

        ai_scroll = QScrollArea()
        ai_scroll.setWidgetResizable(True)
        ai_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)   # F1-11: nunca barra de lado
        ai_scroll.setFrameShape(QFrame.Shape.NoFrame)
        ai_scroll.setMinimumHeight(180)
        ai_scroll.setWidget(ai_box)
        # parte baja de la columna derecha: pestañas Géneros / Letra
        rightlow = QWidget()
        rv = QVBoxLayout(rightlow)
        rv.setContentsMargins(4, 0, 4, 0)   # F1-11: mismo margen a la derecha que a la izquierda
        self.rightlow_lay = rv   # abajo deja sitio al botón redondo (☰) para que no tape «Poner» ni «Pegar»
        rv.setSpacing(4)
        tabs_row = QHBoxLayout()
        tabs_row.setSpacing(6)
        self.btn_tab_gen, self.btn_tab_lyr = QPushButton("🎼 Géneros"), QPushButton("📝 Letra")
        for i, b in enumerate((self.btn_tab_gen, self.btn_tab_lyr)):
            b.setCheckable(True)
            b.setObjectName("tabbtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=i: self.show_right_tab(i))
            tabs_row.addWidget(b, 1)
        self.btn_tab_gen.setChecked(True)
        self.btn_tab_gen.setToolTip("Sugerir géneros y subgéneros con IA")
        self.btn_tab_lyr.setToolTip("Ver, editar o buscar la letra de la canción")
        self.right_stack = QStackedWidget()
        self.right_stack.addWidget(ai_scroll)     # 0: géneros (se desplaza)
        self.right_stack.addWidget(self.lyr_box)  # 1: letra
        rv.addLayout(tabs_row)
        rv.addWidget(self.right_stack, 1)
        rightlow.setMinimumWidth(280)

        # la portada queda arriba a la derecha, siempre de su tamaño (no se estira)
        coverw = QWidget()
        cvw = QVBoxLayout(coverw)
        cvw.setContentsMargins(4, 0, 0, 0)
        cvw.setSpacing(0)
        cvw.addWidget(cover_box)
        # un solo botón con menú para buscar la canción fuera: nunca se monta sobre la portada ni se amontona
        self.web_btn = QToolButton()
        self.web_btn.setObjectName("webbtn")
        self.web_btn.setText("🌐 Buscar la canción en…")
        self.web_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.web_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.web_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        wm = QMenu(self.web_btn)
        for kind, label, tip in (("youtube", "▶ YouTube", "Buscar esta canción en YouTube"),
                                 ("spotify", "🎵 Spotify", "Buscar esta canción en Spotify"),
                                 ("tidal", "🎧 Tidal", "Buscar esta canción en Tidal"),
                                 ("qobuz", "💿 Qobuz", "Buscar esta canción en Qobuz"),
                                 ("wiki", "📖 Wikipedia", "Buscar esta canción o artista en Wikipedia")):
            a = wm.addAction(label)
            a.setToolTip(tip)
            a.triggered.connect(lambda _=False, k=kind: self.web_song(k))
        self.web_btn.setMenu(wm)
        web_row = QHBoxLayout()
        web_row.setContentsMargins(0, 6, 0, 0)
        web_row.addStretch(1)
        web_row.addWidget(self.web_btn)
        web_row.addStretch(1)
        cvw.addLayout(web_row)
        cvw.addStretch(1)
        coverw.setMinimumWidth(280)
        coverw.setMinimumHeight(cover_box.minimumHeight() + 46)   # la fila de arriba no puede aplastar la portada
        self.cover_extra = 46
        self.cover_col = coverw

        top_split = QSplitter(Qt.Orientation.Horizontal)       # fila de arriba: lista | portada
        top_split.addWidget(self.list_pane)
        top_split.addWidget(coverw)
        bottom_split = QSplitter(Qt.Orientation.Horizontal)    # fila de abajo: metadatos | géneros/letra
        meta_col = QWidget()
        mc_l = QVBoxLayout(meta_col)
        mc_l.setContentsMargins(0, 0, 0, 0)
        mc_l.setSpacing(0)
        mc_l.addWidget(bottom, 1)
        # el botón de ocultar va dentro de la fila de etiquetas técnicas: no quita altura a los campos
        self.fold_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.fold_btn.setObjectName("foldmini")
        self.fold_btn.setFixedSize(26, 62)
        self.fold_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.tech_bar.layout().insertWidget(0, self.fold_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        bottom_split.addWidget(meta_col)
        bottom_split.addWidget(rightlow)
        self.rightlow, self.cover_w = rightlow, coverw
        for sp in (top_split, bottom_split):
            sp.setStretchFactor(0, 1)
            sp.setStretchFactor(1, 0)
            sp.setCollapsible(0, False)
            sp.setCollapsible(1, False)
            sp.setSizes([900, 330])
        self._cols_sync = False

        def sync_cols(src, dst):
            if not self._cols_sync:
                self._cols_sync = True
                dst.setSizes(src.sizes())
                self._cols_sync = False
        top_split.splitterMoved.connect(lambda *a: (sync_cols(top_split, bottom_split), self.layout_overlay()))
        bottom_split.splitterMoved.connect(lambda *a: (sync_cols(bottom_split, top_split), self.layout_overlay()))
        self.top_split, self.bottom_split = top_split, bottom_split
        self.bottom_stack = QStackedWidget()                   # página 0: metadatos…; página 1: espectrograma a todo el ancho
        self.bottom_stack.addWidget(bottom_split)
        self.meta_open = True
        middle = QSplitter(Qt.Orientation.Vertical)
        middle.addWidget(top_split)
        middle.addWidget(self.bottom_stack)
        middle.setCollapsible(0, False)
        middle.setCollapsible(1, False)
        middle.setStretchFactor(0, 1)
        middle.setStretchFactor(1, 1)
        middle.setSizes([430, 300])

        main = QSplitter()
        left_box = QWidget()
        lb_l = QVBoxLayout(left_box)
        lb_l.setContentsMargins(0, 0, 0, 0)
        lb_l.setSpacing(4)
        lb_l.addWidget(self.left_split, 1)
        lb_l.addWidget(self.build_xfer_bar())
        main.addWidget(left_box)
        self.left_box = left_box
        # metadatos plegados: la lista llega hasta abajo; la portada y Géneros/Letra siguen a la derecha
        self.fold_split = QSplitter(Qt.Orientation.Horizontal)
        self.fold_left = QWidget()
        fl_l = QVBoxLayout(self.fold_left)
        fl_l.setContentsMargins(0, 0, 0, 0)
        fl_l.setSpacing(0)
        fl_l.addWidget(self.fold_btn2)
        self.fold_right = QWidget()
        fr_l = QVBoxLayout(self.fold_right)
        fr_l.setContentsMargins(0, 0, 0, 0)
        fr_l.setSpacing(0)
        self.fold_split.addWidget(self.fold_left)
        self.fold_split.addWidget(self.fold_right)
        self.fold_split.setStretchFactor(0, 1)
        self.fold_split.setStretchFactor(1, 0)
        self.fold_split.setCollapsible(0, False)
        self.fold_split.setCollapsible(1, False)
        self.center_stack = QStackedWidget()
        self.center_stack.addWidget(middle)
        self.center_stack.addWidget(self.fold_split)
        main.addWidget(self.center_stack)
        main.setStretchFactor(1, 1)
        self.left_split.setMinimumWidth(210)
        for i in range(2):
            main.setCollapsible(i, False)
        main.setSizes([280, 1230])
        self.main_split, self.mid_split = main, middle
        for sp in (main, middle, top_split, bottom_split, self.left_split, self.fold_split):
            self.style_splitter(sp)
        self.set_rows_locked(True)
        self.meta_fold = bool(int(self.cfg.value("meta_fold", 1) or 0))
        self.set_meta_open(True)   # textos/iconos de las barritas
        QTimer.singleShot(0, lambda: self.set_meta_open(bool(int(self.cfg.value("meta_open", 1) or 0))))
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(main, 1)   # sin barra general: el programa entero no se desplaza
        self._central_lay = cl
        import drawer
        self.tree_drawer = drawer.TreeDrawer(self, central, self.left_box, main)
        QTimer.singleShot(0, lambda: self.set_trees_mode(str(self.cfg.value("trees_mode", "normal"))))
        self.setup_watch()
        self.setCentralWidget(central)
        self.build_pl_panel(central)
        self.shuffle = bool(int(self.cfg.value("shuffle", 0) or 0))
        self.repeat = str(self.cfg.value("repeat", "off") or "off")
        self._shuffle_hist = []
        self.mobile = None
        self.mini = None   # modo reproductor (ventanita aparte; se crea la primera vez)
        self.mini_detached = False   # reproductor separado con el editor también abierto
        self.fs_undo = []  # últimos movimientos / renombrados, para poder deshacerlos
        self.music_keys = MusicKeys(self)
        QApplication.instance().installEventFilter(self.music_keys)
        self.media = None
        if self.player is not None:   # Windows (y Wallpaper Engine, pantalla de bloqueo…) sabe qué canción suena
            try:
                import smtc
                self.media = smtc.MediaSession(self)
                self.media.pressed.connect(self.on_media_button)
                self.player.playbackStateChanged.connect(self.media_state)
            except Exception:
                note_quiet()
        if self.player is not None:   # los atajos de todo Windows solo están activos mientras hay música puesta
            self.player.playbackStateChanged.connect(lambda _st: self.music_keys.refresh_global())
        if self.player is not None:
            import mobile
            self.mobile = mobile.MobilePlayer(self, central, inspect_file)
            try:   # el panel usa el mismo diseño que el modo reproductor
                import miniplayer
                self.mobile.attach_inner(miniplayer.MiniPlayer(self, inspect_file, tech_info, read_tags, AUDIO_EXT,
                                                               find_folder_image, parent=self.mobile))
            except Exception:
                import traceback
                traceback.print_exc()
            QTimer.singleShot(300, lambda: self.set_player_style("classic", first=True))
        self.statusBar().addPermanentWidget(self.player_bar)   # reproductor en la línea de estado, a la derecha
        self.statusBar().setSizeGripEnabled(False)
        # F1-08: al cambiar el sitio libre (ventana, aviso de cambios sin guardar, reproductor) se vuelve a recortar
        self._sb_watch = GeometryWatch(lambda: self._sb_refresh() if (self._sel_text or self._sb_msg) else None,
                                       self.statusBar(), self.pend_lbl, self.player_bar,
                                       tip=lambda pos: self._sb_tip if self._sb_tip[0] and self._sb_tip[1].contains(pos) else None)
        self.wide_viz = WideViz(self.statusBar(), self.viz)
        self.statusBar().showMessage("Arrastra carpetas o canciones sobre otra carpeta. Doble clic en una canción para reproducirla.")
        self.build_menus()
        if int(self.cfg.value("tree2", 0) or 0):
            self.act_tree2.setChecked(True)
        if int(self.cfg.value("show_lyr", 0) or 0):
            self.act_lyr.setChecked(True)
        if int(self.cfg.value("trees_h", 0) or 0):
            self.toggle_orient()
        try:
            for key, sp in (("split_main2", self.main_split), ("split_rows2", self.mid_split), ("split_cols2", self.top_split)):
                st = self.cfg.value(key)
                if st:
                    sp.restoreState(st)
            self.bottom_split.setSizes(self.top_split.sizes())
            sz = self.main_split.sizes()  # si una sesión anterior dejó el árbol aplastado, lo restaura
            if sz and sz[0] < 210:
                self.main_split.setSizes([290, max(600, sz[1] - 290 + sz[0])])
        except Exception:
            note_quiet()

    # ------------------------------------------------------------ Árboles
    def pane(self, title, tree):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        lbl = QLabel(title)
        f = lbl.font()
        f.setBold(True)
        lbl.setFont(f)
        lbl.setContentsMargins(8, 2, 0, 0)   # F1-20: alineada con el marco del árbol (antes pegada al borde, x = 3)
        v.addWidget(lbl)
        v.addWidget(tree)
        if not hasattr(self, "pane_titles"):
            self.pane_titles = {}
        self.pane_titles[tree] = lbl
        return w

    def pinned(self):
        try:
            return json.loads(self.cfg.value("pinned", "[]"))
        except Exception:
            return []

    def eventFilter(self, obj, ev):
        # botones laterales del ratón = atrás / adelante, como en el Explorador
        if obj is self.centralWidget() and ev.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.layout_overlay()
        if obj is self.list.viewport() and ev.type() == QEvent.Type.Wheel and (ev.modifiers() & Qt.KeyboardModifier.ControlModifier) \
                and getattr(self, "view_mode", "icons") != "details":
            d = ev.angleDelta().y()
            if d:
                step = 12 if self.icons_mode else 4
                if self.icons_mode:
                    self.icon_px = max(40, min(160, self.icon_px + (step if d > 0 else -step)))
                    self.cfg.setValue("icon_px", self.icon_px)
                else:
                    self.list_px = max(20, min(80, self.list_px + (step if d > 0 else -step)))
                    self.cfg.setValue("list_px", self.list_px)
                self.set_view_mode(self.view_mode)
                self.statusBar().showMessage(f"Tamaño de los archivos: {self.icon_px if self.icons_mode else self.list_px} px (Ctrl + rueda)", 2500)
            return True
        if obj is self.btn_mute and ev.type() == QEvent.Type.Wheel:
            self.vol.wheelEvent(ev)   # rueda sobre el altavoz = subir/bajar volumen
            return True
        if obj is self.list.viewport() and ev.type() == QEvent.Type.MouseButtonPress:
            if ev.button() == Qt.MouseButton.BackButton:
                self.nav_back()
                return True
            if ev.button() == Qt.MouseButton.ForwardButton:
                self.nav_fwd()
                return True
        return super().eventFilter(obj, ev)

    def layout_overlay(self):
        c = self.centralWidget()
        if c is None or getattr(self, "pl_panel", None) is None:
            return
        r = self.cover_col
        tl = r.mapTo(c, QPoint(0, 0))
        self.pl_panel.setGeometry(tl.x(), tl.y(), max(300, r.width()), max(200, c.height() - tl.y()))
        mob = getattr(self, "mobile", None)
        # el botón redondo va siempre en la esquina de abajo a la derecha; con el reproductor grande abierto se
        # esconde (ahí ya está «Cola»), en vez de quedar flotando en medio de la ventana
        panel_open = mob is not None and mob.isVisible()
        self.pl_fab.move(c.width() - self.pl_fab.width() - 16, c.height() - self.pl_fab.height() - 12)
        fab_on = not panel_open and self.player_bar.isVisible()
        self.pl_fab.setVisible(fab_on)
        rl = getattr(self, "rightlow_lay", None)
        if rl is not None:
            m_ = rl.contentsMargins()
            want = self.pl_fab.height() + 14 if fab_on else 0
            if m_.bottom() != want:
                rl.setContentsMargins(m_.left(), m_.top(), m_.right(), want)
        if self.pl_panel.isVisible():
            self.pl_panel.raise_()
        self.pl_fab.raise_()
        if mob is not None:
            mob.place()

    def toggle_orient(self):
        if getattr(self, "tree_drawer", None):
            QTimer.singleShot(0, self.tree_drawer.place)
        horiz = self.left_split.orientation() == Qt.Orientation.Vertical
        self.left_split.setOrientation(Qt.Orientation.Horizontal if horiz else Qt.Orientation.Vertical)
        self.cfg.setValue("trees_h", 1 if horiz else 0)
        self.act_orient.setText("⇅ Árboles apilados" if horiz else "⇄ Árboles lado a lado")
        i18n.deco(self.act_orient)
        sizes = self.main_split.sizes()
        left = 620 if (horiz and self.tree2_box.isVisible()) else 290
        self.main_split.setSizes([left, max(300, sum(sizes) - left)])

    # ------------------------------------------------------ Menús contextuales
    def tree_menu(self, tree, pos):
        tree.setFocus()
        it = tree.itemAt(pos)
        if it is not None and not it.isSelected():
            tree.setCurrentItem(it)
        self.active_tree = tree
        m = TMenu(self)
        if it is not None:
            p = it.data(0, PATH_ROLE)
            m.addAction("📂 Abrir en el Explorador", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(p)))
            if p and os.path.isdir(p):
                m.addAction("▶ Reproducir carpeta", lambda: self.play_folder(p))
                m.addAction("➕ Añadir carpeta a la lista", lambda: self.pl_add([p]))
            m.addSeparator()
            m.addAction("✂️ Cortar", lambda: self.clip_set("cut"))
            m.addAction("📋 Copiar", lambda: self.clip_set("copy"))
        m.addAction("📥 Pegar aquí", self.paste_here)
        m.addAction("➕ Nueva carpeta aquí", lambda: self.new_folder())
        if it is not None and it.data(0, PATH_ROLE) and os.path.isdir(it.data(0, PATH_ROLE)):
            m.addAction("🏷 Géneros en lote de esta carpeta…", lambda d=it.data(0, PATH_ROLE): self.open_batch_genres(folder=d))
            m.addAction(T("✂ Separar por artista…"), lambda d=it.data(0, PATH_ROLE): self.open_split_artist(d))
            m.addAction(T("🔀 Unir con la biblioteca por géneros…"), lambda d=it.data(0, PATH_ROLE): self.open_merge_folders(d))
        other = self.tree2 if tree is self.tree else self.tree
        oc = other.currentItem()
        if it is not None and self.tree2_box.isVisible() and oc is not None and oc.data(0, PATH_ROLE):
            srcs, dst = tree.selected_dirs(), oc.data(0, PATH_ROLE)
            m.addSeparator()
            m.addAction(f"➡ Mover al otro árbol  ({oc.text(0)})", lambda: self.move_items(srcs, dst))
            m.addAction(f"⧉ Copiar al otro árbol  ({oc.text(0)})", lambda: self.copy_items(srcs, dst))
        if it is not None:
            if it.data(0, KIND_ROLE) == "pinned":
                m.addSeparator()
                m.addAction("📌 Quitar de la lista", lambda: self.unpin(p))
            elif it.data(0, KIND_ROLE) is None:
                m.addSeparator()
                m.addAction("✏️ Renombrar (F2)", lambda: self.rename_folder(p, tree))
                m.addAction("🗑 Eliminar", self.delete_selected)
        m.addSeparator()
        self.add_undo_actions(m)
        m.exec(tree.viewport().mapToGlobal(pos))

    def list_menu(self, pos):
        """Menú contextual ordenado: lo de siempre arriba, lo demás agrupado en submenús."""
        self.list.setFocus()
        it = self.list.itemAt(pos)
        if it is not None and not it.isSelected():
            self.list.clearSelection()
            it.setSelected(True)
        m = TMenu(self)
        if it is not None and it.data(KIND_ROLE) == "dir":
            d = it.data(PATH_ROLE)
            m.addAction("📂 Abrir carpeta", lambda: self.open_dir(d))
            m.addAction("▶ Reproducir carpeta", lambda: self.play_folder(d))
            m.addAction("➕ Añadir carpeta a la lista", lambda: self.pl_add([d]))
            m.addAction(T("✂ Separar por artista…"), lambda: self.open_split_artist(d))
            m.addSeparator()
            m.addAction("✂️ Cortar (Ctrl+X)", lambda: self.clip_set("cut"))
            m.addAction("📋 Copiar (Ctrl+C)", lambda: self.clip_set("copy"))
            m.addAction("✏️ Renombrar (F2)", lambda: self.rename_folder(d))
            m.addAction("🗑 Eliminar (Supr)", lambda: self.delete_paths(self.selected_all_paths()))
            m.addSeparator()
            m.addAction("🏷 Géneros en lote de esta carpeta…", lambda: self.open_batch_genres(folder=d))
        elif it is not None:
            p = it.data(PATH_ROLE)
            n = len(self.selected_paths())
            m.addAction("▶ Reproducir", lambda: self.play_item(it))
            m.addAction("➕ Añadir a la lista de reproducción", lambda: self.pl_add(self.selected_paths()))
            m.addSeparator()
            m.addAction("✂️ Cortar (Ctrl+X)", lambda: self.clip_set("cut"))
            m.addAction("📋 Copiar (Ctrl+C)", lambda: self.clip_set("copy"))
            m.addAction("📥 Pegar aquí (Ctrl+V)", self.paste_here)
            sel1 = self.selected_paths()
            if len(sel1) == 1:   # útil sobre todo al buscar o con «Incluir subcarpetas»
                m.addAction(T("📂 Ir a la carpeta"), lambda p=sel1[0]: self.go_to_folder(p))
                m.addAction(T("🗂 Mostrar en el Explorador de Windows"), lambda p=sel1[0]: self.show_in_explorer(p))
                m.addSeparator()
            m.addAction("✏️ Renombrar (F2)", self.rename_selected)
            m.addAction(T("🧹 Quitar paréntesis del nombre…"), lambda: self.open_strip_parens(self.selected_paths()))
            m.addSeparator()
            a_cm = m.addAction(T("📋 Copiar metadatos") + "\tCtrl+Shift+C", self.copy_meta)
            a_cm.setEnabled(len(self.selected_paths()) == 1)
            a_pm = m.addAction(T("📥 Pegar metadatos…") + "\tCtrl+Shift+V", self.paste_meta)
            a_pm.setEnabled(bool(getattr(self, "meta_clip", None)))
            m.addAction("🗑 Eliminar (Supr)", lambda: self.delete_paths(self.selected_all_paths()))
            m.addSeparator()
            tools = m.addMenu(icons.vicon("tools", ctx="menu"), T("Herramientas"))
            tools.menuAction().setVisible(not self.simple_mode())   # modo sencillo: sin herramientas avanzadas
            for text, fn in (("📊 Espectrograma / calidad" + (" (comparar)" if n > 1 else ""), self.open_spectrum),
                             ("🎚 Ajustes de la canción…", self.open_fx),
                             ("🔄 Convertir formato…", self.convert_selected),
                             ("🏷 Géneros en lote…", self.open_batch_genres),
                             ("📁 Crear carpetas por… (intérprete, álbum, género…)", self.open_folders_by),
                             ("🎧 Identificar por sonido (AcoustID)…", self.open_acoustid),
                             ("💿 Emparejar álbum con MusicBrainz…", self.open_album_match),
                             ("▶️ Buscar en YouTube", lambda: self.open_youtube(p))):
                tools.addAction(T(text), fn)
            artist = self.val(p, "artist")
            if artist:
                am = m.addMenu(icons.vicon("person", ctx="menu"), artist if len(artist) < 40 else artist[:38] + "…")
                for text, kind in (("📖 Historia del artista (Wikipedia)", "wiki"), ("▶️ Buscar artista en YouTube", "youtube"),
                                   ("🟢 Buscar artista en Spotify", "spotify"), ("🌊 Buscar artista en Tidal", "tidal"),
                                   ("🎧 Buscar artista en Qobuz", "qobuz")):
                    am.addAction(T(text), lambda _=False, k=kind: self.web_artist(k, artist))
            if self.tree2_box.isVisible():
                _s, dst, _w = self.xfer_plan()
                if dst:
                    dn = os.path.basename(dst.rstrip(os.sep)) or dst
                    om = m.addMenu(icons.vicon("swap", ctx="menu"), T(f"Al otro árbol ({dn})"))
                    om.addAction(T("➡ Enviar (mover)"), lambda: self.xfer(True))
                    om.addAction(T("📋 Copiar"), lambda: self.xfer(False))
        else:   # clic derecho en el fondo (fuera de las canciones)
            self.add_undo_actions(m)
            m.addSeparator()
            m.addAction("📥 Pegar aquí (Ctrl+V)", self.paste_here)
            m.addAction("➕ Nueva carpeta aquí", lambda: self.new_folder(self.current_dir))
        m.addSeparator()
        self.add_view_menus(m)
        m.addAction("⟳ Actualizar (F5)", self.refresh_dir)
        m.addAction("📂 Mostrar carpeta en el Explorador",
                    lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.current_dir)))
        m.exec(self.list.viewport().mapToGlobal(pos))

    # ------------------------------------------------------- Apariencia / paneles
    def set_theme(self, name):
        self.theme = name
        self.cfg.setValue("theme", name)
        apply_theme(QApplication.instance(), name, self.accent or None)
        self.retint()

    def set_accent(self, color):
        self.accent = color or ""
        self.cfg.setValue("accent", self.accent)
        apply_theme(QApplication.instance(), self.theme, self.accent or None)
        self.retint()

    def retint(self):
        """Tras cambiar tema o acento: el reproductor vuelve a tomar el color de la portada que suena (o el normal)."""
        self._cur_tint = "x"
        p = self.playing_path
        playing = p and self.player is not None and self.player.playbackState() != QMediaPlayer.PlaybackState.StoppedState
        self.apply_cover_colors(self.cover_data_of(p) if playing else None)

    def show_right_tab(self, i):
        self.act_lyr.blockSignals(True)
        self.act_lyr.setChecked(i == 1)
        self.act_lyr.blockSignals(False)
        self.toggle_lyr(i == 1)

    def toggle_lyr(self, on):
        self.right_stack.setCurrentIndex(1 if on else 0)
        self.btn_tab_gen.setChecked(not on)
        self.btn_tab_lyr.setChecked(on)
        self.cfg.setValue("show_lyr", 1 if on else 0)

    def set_rows_locked(self, locked):
        """Con los metadatos a la vista, la división entre la fila de arriba y la de abajo no se estira (se ve mejor);
        solo se puede mover cuando está el espectrograma."""
        for sp in (self.top_split, self.bottom_split):   # la división de las columnas nunca se mueve
            hh = sp.handle(1)
            if hh is not None:
                hh.setEnabled(False)
                hh.setCursor(Qt.CursorShape.ArrowCursor)
        h = self.mid_split.handle(1)
        if h is not None:
            h.setEnabled(not locked)
            h.setCursor(Qt.CursorShape.ArrowCursor if locked else Qt.CursorShape.SplitVCursor)
        if locked:   # la fila de abajo mide siempre lo mismo: al volver de espectrograma queda exactamente en el mismo sitio
            hgt = self.bottom_row_h()
            self.bottom_stack.setFixedHeight(hgt)
        else:
            self.bottom_stack.setMinimumHeight(0)
            self.bottom_stack.setMaximumHeight(16777215)

    def bottom_row_h(self):
        # en ventanas altas la fila de abajo (metadatos, Géneros/Letra) gana algo de espacio
        return max(self.bottom_w.sizeHint().height() + 6, 290, int(self.height() * 0.3))

    def set_meta_fold(self, on):
        """Ajustes → General: permitir (o no) ocultar los metadatos con la barrita."""
        self.meta_fold = bool(on)
        self.cfg.setValue("meta_fold", 1 if on else 0)
        if not on:
            self.set_meta_open(True)
        self.fold_btn.setVisible(self.meta_fold)
        if getattr(self, "spec_pane", None) is None:
            self.set_rows_locked(True)

    def set_meta_open(self, on, animate=True):
        """Oculta / muestra SOLO los metadatos: la lista baja hasta abajo y la portada y Géneros/Letra se quedan."""
        on = bool(on) or not getattr(self, "meta_fold", True)
        self.fold_btn.setVisible(getattr(self, "meta_fold", True))
        for b in (self.fold_btn, self.fold_btn2):
            b.setIcon(icons.vicon("chevron_d" if on else "chevron_u"))
            b.setToolTip(T("Ocultar o mostrar los metadatos (se puede desactivar en Ajustes → General)"))
        self.fold_btn.setText(T("Ocultar metadatos"))
        self.fold_btn2.setText(T("Mostrar metadatos"))
        if on == self.meta_open and self.center_stack.currentIndex() == (0 if on else 1):
            return
        self.meta_open = on
        self.cfg.setValue("meta_open", 1 if on else 0)
        cols = self.top_split.sizes()
        if on:   # todo vuelve a su sitio de filas
            self.top_split.insertWidget(0, self.list_pane)
            self.top_split.insertWidget(1, self.cover_w)
            self.bottom_split.insertWidget(1, self.rightlow)
            self.rightlow.setMinimumHeight(0)
            self.rightlow.setMaximumHeight(16777215)
            self.center_stack.setCurrentIndex(0)
            fs = self.fold_split.sizes()
            if sum(fs) > 0:
                self.top_split.setSizes(fs)
                self.bottom_split.setSizes(fs)
            self.set_rows_locked(getattr(self, "spec_pane", None) is None)
        else:
            self.fold_left.layout().insertWidget(0, self.list_pane, 1)
            fr = self.fold_right.layout()
            fr.addWidget(self.cover_w, 1)
            fr.addWidget(self.rightlow)
            self.rightlow.setFixedHeight(self.bottom_row_h())   # Géneros/Letra con el mismo alto de siempre
            self.center_stack.setCurrentIndex(1)
            if sum(cols) > 0:
                self.fold_split.setSizes(cols)
        self.list_pane.show()
        self.cover_w.show()
        self.rightlow.show()
        QTimer.singleShot(0, self.layout_overlay)

    def style_splitter(self, sp):
        sp.setHandleWidth(9)
        sp.setChildrenCollapsible(False)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        t = getattr(self, "_adapt_t", None)
        if t is None:
            t = self._adapt_t = QTimer(self)
            t.setSingleShot(True)
            t.setInterval(60)
            t.timeout.connect(self.adapt_size)
        t.start()

    def fit_corner(self):
        """F1-10: con la ventana estrecha la esquina de la barra de menús (búsqueda + «Incluir subcarpetas») ocupa
        menos, para que no desaparezcan menús («Fuente de etiquetas», «Ajustes», «Ayuda») tras el «»»."""
        if not all(hasattr(self, a) for a in ("chk_sub", "search", "_corner")):
            return   # todavía construyendo la ventana
        mb = self.menuBar()
        W = self.width()
        # tope según el ancho de la ventana (150/210/260 y casilla solo con icono por debajo de 1200 px)…
        # (casilla solo icono, ancho de la búsqueda, «Apoyar» solo icono): el último escalón, solo si hace falta
        opts = [(False, 260, False), (False, 210, False), (False, 150, False), (True, 150, False), (True, 150, True)]
        opts = opts[0 if W >= 1600 else (1 if W >= 1200 else 3):]
        kofi = getattr(self, "kofi_btn", None)
        # …y si con ese tope aún no caben todos los menús (ruso, aviso de actualización visible), un escalón menos
        try:
            self._corner.layout().invalidate()   # medidas al día (aviso recién mostrado, idioma nuevo)
            fm = self.chk_sub.fontMetrics()
            cur_chk = self.chk_sub.sizeHint().width()
            rest = self._corner.sizeHint().width() - self.search.width() - cur_chk
            kofi_txt = (kofi.fontMetrics().horizontalAdvance(kofi.text()) + 6) if kofi is not None else 0
            if kofi is not None and kofi.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly:
                rest += kofi_txt   # medir como si «Apoyar» llevara texto
            items = mb.sizeHint().width() - self._corner.sizeHint().width()
            free = mb.width() - items - 12
            text_w = 16 + 8 + fm.horizontalAdvance(T("Incluir subcarpetas")) + 6
            icon_w = 16 + 8 + 16 + 6
            for compact, sw, kofi_icon in opts:
                if rest + sw + (icon_w if compact else text_w) - (kofi_txt if kofi_icon else 0) <= free:
                    break
        except Exception:
            compact, sw, kofi_icon = opts[-1]
        state = (compact, sw, kofi_icon)
        if getattr(self, "_corner_state", None) != state:
            self._corner_state = state
            self.search.setFixedWidth(sw)
            if kofi is not None:   # ventana muy estrecha (aviso de actualización, ruso): «Apoyar» queda solo con su icono
                kofi.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly if kofi_icon
                                        else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            if compact:   # solo la casilla con el icono de capas; el texto pasa al tooltip
                self.chk_sub.setText("")
                self.chk_sub.setIcon(icons.vicon("layers"))
                self.chk_sub.setToolTip("Incluir subcarpetas")
            else:
                self.chk_sub.setIcon(QIcon())
                self.chk_sub.setToolTip("")
                self.chk_sub.setText("Incluir subcarpetas")
        elif self._corner.width() == self._corner.sizeHint().width():
            return   # nada que recolocar (así no se repite en cada redimensionado)
        self._corner.adjustSize()
        # la barra de menús solo recoloca la esquina al cambiar de tamaño: se lo pedimos
        from PyQt6.QtGui import QResizeEvent
        QApplication.postEvent(mb, QResizeEvent(mb.size(), mb.size()))

    def adapt_size(self):
        """Pantallas grandes: la columna de la portada, la portada y la barra de progreso crecen con la ventana.
        Hasta ~1650 px de ancho todo queda exactamente como siempre."""
        self.fit_corner()
        if not hasattr(self, "cover_box"):
            return
        W, H = self.width(), self.height()
        # pantallas pequeñas (menos de ~1300 px): la columna y el árbol ceden sitio a los campos de texto
        colw = int(max(330, min(520, W * 0.2))) if W >= 1300 else int(max(280, 330 - (1300 - W) * 0.2))
        if W < 1300:
            ms = self.main_split.sizes()
            tw = int(max(210, W * 0.21))
            if len(ms) == 2 and ms[0] > tw and getattr(self, "_small_w", 0) != W:
                self._small_w = W
                self.main_split.setSizes([tw, sum(ms) - tw])
        side = int(max(COVER, min(380, colw - 130, H - 560)))
        if side != self.cover_px:
            self.cover_px = side
            self.cover_lbl.setFixedSize(side, side)
            self.info_lbl.setMaximumWidth(side + 24)
            self.cover_box.setMinimumHeight(side + 14 + 22 + 22)
            self.cover_w.setMinimumHeight(self.cover_box.minimumHeight() + self.cover_extra)
            self.show_cover_pm()
        if getattr(self, "_colw", 0) != colw:
            self._colw = colw
            sp = self.top_split if self.meta_open else self.fold_split
            tot = sum(sp.sizes())
            if tot > colw + 300:
                sizes = [tot - colw, colw]
                sp.setSizes(sizes)
                if self.meta_open:
                    self.bottom_split.setSizes(sizes)
        viz = getattr(self, "viz", None)
        if viz is not None:
            viz.set_width(max(260, min(620, 260 + (W - 1500) * 0.35)))
            if self.seek.width() != viz.width():
                self.seek.setFixedWidth(viz.width())
        hb = self.bottom_row_h()
        if getattr(self, "_rowh", 0) != hb:
            self._rowh = hb
            if getattr(self, "spec_pane", None) is None and self.meta_open:
                self.set_rows_locked(True)
            elif not self.meta_open:
                self.rightlow.setFixedHeight(hb)
        QTimer.singleShot(0, self.layout_overlay)

    def fit_to_screen(self):
        """Si la ventana (por tamaño guardado o cambio de pantalla) no cabe, la ajusta y la mete en la pantalla."""
        if self.isMaximized() or self.isFullScreen():
            return
        scr = (self.screen() or QApplication.primaryScreen()).availableGeometry()
        w, h = min(self.width(), scr.width()), min(self.height(), scr.height())
        if (w, h) != (self.width(), self.height()):
            self.resize(w, h)
        g = self.frameGeometry()
        x = max(scr.left(), min(g.x(), scr.right() - g.width() + 1))
        y = max(scr.top(), min(g.y(), scr.bottom() - g.height() + 1))
        if (x, y) != (g.x(), g.y()):
            self.move(x, y)

    def closeEvent(self, e):
        self.apply_form()
        if any(self.pending.values()):
            if self.yes_no_save():
                self.save_all()
        self.cfg.setValue("geometry", self.saveGeometry())
        self.cfg.setValue("split_main2", self.main_split.saveState())
        self.cfg.setValue("split_rows2", self.mid_split.saveState())
        self.cfg.setValue("split_cols2", (self.top_split if self.meta_open else self.fold_split).saveState())
        self._closing = True   # el reproductor separado no vuelve a abrir el editor mientras se cierra todo
        app_ = QApplication.instance()
        if app_ is not None:
            app_.setProperty("closing", True)
        if self.player is not None:
            self.player.stop()
        try:
            self.stop_viz_workers(1500)   # análisis del visualizador: que no queden hilos corriendo al salir
        except Exception:
            note_quiet()
        try:
            self.music_keys.release_global()
            if self.media is not None:
                self.media.close()
        except Exception:
            note_quiet()
        if getattr(self, "mini", None) is not None:
            try:
                self.mini.leave()   # reproductor separado abierto: se cierra con el editor
            except Exception:
                note_quiet()
            self.mini.shutdown()
        if getattr(getattr(self, "mobile", None), "inner", None) is not None:
            self.mobile.inner.shutdown()
        try:
            self.thumbs.stop()
        except Exception:
            note_quiet()
        try:
            import libindex
            import tagundo
            libindex.flush()
            tagundo.cleanup_all()   # las copias para deshacer etiquetas solo valen mientras el programa está abierto
        except Exception:
            note_quiet()
        super().closeEvent(e)

    # ------------------------------------------------------ Menús y ayuda
    def build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu("&Archivo")
        m.addAction(self.act("📌 Agregar carpeta al árbol…", self.pin_folder))
        m.addAction(self.act("➕ Nueva carpeta", lambda: self.new_folder()))
        m.addSeparator()
        sv = self.act("💾 Guardar cambios en los archivos\tCtrl+S", self.save_all)
        m.addAction(sv)
        m.addSeparator()
        m.addAction(self.act("Salir", self.close))

        e = mb.addMenu("&Edición")
        e.addAction(self.act("✂️ Cortar\tCtrl+X", lambda: self.clip_set("cut")))
        e.addAction(self.act("📋 Copiar\tCtrl+C", lambda: self.clip_set("copy")))
        e.addAction(self.act("📥 Pegar\tCtrl+V", self.paste_here))
        self.act_undo = self.act("↩ Deshacer\tCtrl+Z", self.undo_fs,
                                 "Deshace lo último: mover, renombrar, eliminar (lo saca de la papelera) o guardar etiquetas")
        self.act_redo = self.act("↪ Rehacer\tCtrl+Y", self.redo_fs, "Vuelve a hacer lo último que deshiciste")
        e.addAction(self.act_undo)
        e.addAction(self.act_redo)

        def upd_undo():   # el menú dice qué se deshará / rehará
            u, r = self.next_undo(), self.next_redo()
            self.act_undo.setText(T("↩ Deshacer") + (f": {u[1]}" if u else "") + "\tCtrl+Z")
            self.act_undo.setEnabled(u is not None)
            self.act_redo.setText(T("↪ Rehacer") + (f": {r[1]}" if r else "") + "\tCtrl+Y")
            self.act_redo.setEnabled(r is not None)
        e.aboutToShow.connect(upd_undo)
        e.addSeparator()
        e.addAction(self.act("📋 Copiar metadatos\tCtrl+Shift+C", self.copy_meta,
                             "Copia las etiquetas y la portada de la canción elegida"))
        e.addAction(self.act("📥 Pegar metadatos…\tCtrl+Shift+V", self.paste_meta,
                             "Pega en las canciones elegidas las etiquetas copiadas (eliges cuáles)"))
        QShortcut(QKeySequence("Ctrl+Shift+C"), self, activated=self.copy_meta)
        QShortcut(QKeySequence("Ctrl+M"), self, activated=lambda: self.enter_mini(False))
        QShortcut(QKeySequence("Ctrl+Shift+M"), self, activated=lambda: self.enter_mini(True))
        # Ctrl+Z / Ctrl+Y: deshacer y rehacer. Escribiendo en un recuadro de texto, Ctrl+Z deshace lo escrito (no esto).
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.undo_fs)
        QShortcut(QKeySequence("Ctrl+Alt+Z"), self, activated=self.undo_fs)   # el atajo de antes sigue valiendo
        QShortcut(QKeySequence("Ctrl+Y"), self, activated=self.redo_fs)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, activated=self.redo_fs)
        QShortcut(QKeySequence("Ctrl+Shift+V"), self, activated=self.paste_meta)
        e.addSeparator()
        e.addAction(self.act("✏️ Renombrar\tF2", self.rename_current))
        e.addAction(self.act("🗑 Eliminar\tSupr", self.delete_current))
        e.addSeparator()
        e.addAction(self.act("🔍 Buscar canción…\tCtrl+F", lambda: (self.search.setFocus(), self.search.selectAll())))
        self.act_sub = self.act("📂 Incluir subcarpetas", lambda on: self.chk_sub.setChecked(on), "", True)
        self.chk_sub.toggled.connect(self.act_sub.setChecked)
        e.addAction(self.act_sub)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: (self.search.setFocus(), self.search.selectAll()))

        v = mb.addMenu("&Ver")
        v.addAction(self.act_view)
        v.addAction(self.act_tree2)
        v.addAction(self.act_orient)
        v.addAction(self.act_lyr)
        self.act_cc = self.act("🎨 Colores según la portada", self.toggle_cover_colors,
                               "El reproductor de abajo toma el color de la portada de la canción que suena (el resto conserva tu color)", True)
        self.act_cc.setChecked(bool(int(self.cfg.value("cover_colors", 1) or 0)))
        v.addAction(self.act_cc)
        v.addSeparator()
        self.act_simple = self.act("🌱 Modo sencillo", self.set_simple_mode,
                                   "Deja solo lo básico (editar, portada, letra, guardar y escuchar) y oculta las herramientas avanzadas",
                                   True)
        self.act_simple.setChecked(self.simple_mode())
        v.addAction(self.act_simple)
        v.addSeparator()
        v.addAction(self.act("🔄 Recargar carpetas", self.reload_all))
        v.addAction(self.act("🧹 Volver a leer todas las canciones", self.rebuild_index,
                             "Vacía el índice de la biblioteca y las miniaturas guardadas, y las vuelve a leer de los archivos"))

        p = mb.addMenu("&Reproducción")
        p.addAction(self.act("▶ Reproducir / pausa\tEspacio", self.toggle_play))
        p.addAction(self.act("⏮ Anterior", lambda: self.step_play(-1)))
        p.addAction(self.act("⏭ Siguiente", lambda: self.step_play(1)))
        p.addAction(self.act("⏹ Detener", self.stop_play))
        p.addSeparator()
        p.addAction(self.act("☰ Lista de reproducción", self.show_playlist))
        p.addAction(self.act("🪟 Modo reproductor (solo el reproductor)\tCtrl+M", lambda: self.enter_mini(False)))
        p.addAction(self.act("🪟 Separar el reproductor (dos ventanas)\tCtrl+Shift+M", lambda: self.enter_mini(True),
                             "El reproductor pasa a su propia ventana y el editor sigue abierto"))
        p.addAction(self.act("➕ Añadir selección a la lista", lambda: self.pl_add(self.selected_paths())))
        if HAS_AUDIO:
            p.addSeparator()
            om = p.addMenu(T("🔈 Salida de audio"))
            om.aboutToShow.connect(lambda m=om: self.fill_out_menu(m))

        t = mb.addMenu("&Herramientas")
        self.menu_tools = t
        t.setToolTipsVisible(True)
        groups = [
            ("Audio y calidad", [
                ("📊 Espectrograma y calidad…", self.open_spectrum,
                 "Espectrograma y análisis de calidad de las canciones seleccionadas (varias = comparar)"),
                ("🎚 Ajustes de la canción…", self.open_fx,
                 "Graves, agudos, tempo, tono, velocidad, bucle, eco… y guardar como canción nueva o reemplazar"),
                ("🔊 Normalizar volumen…", self.open_normalize, "Deja todas las canciones seleccionadas con el mismo volumen"),
                ("🩹 Reparar recortes (clipping)…", self.open_repair,
                 "Reconstruye los golpes fuertes «aplastados» que suenan ásperos o distorsionados"),
                ("🔄 Convertir formato…", self.convert_selected, "Convierte las canciones seleccionadas a otro formato")]),
            ("Etiquetas y portadas", [
                ("🎧 Identificar por sonido (AcoustID)…", self.open_acoustid,
                 "Reconoce las canciones seleccionadas escuchando su audio, aunque no tengan nombre ni etiquetas"),
                ("💿 Emparejar álbum con MusicBrainz…", self.open_album_match,
                 "Coloca cada archivo en su pista del álbum y corrige título, pista, disco, año e intérprete del álbum"),
                ("🎼 Buscar etiquetas en MusicBrainz…", lambda: self.open_tag_source("musicbrainz"),
                 "Buscar las etiquetas de esta canción en MusicBrainz (gratis)"),
                ("💿 Buscar etiquetas en Discogs…", lambda: self.open_tag_source("discogs"),
                 "Buscar las etiquetas de esta canción en Discogs (necesita tu token)"),
                ("✨ Portadas automáticas (alta calidad)", self.auto_cover,
                 "Busca en iTunes/Deezer la portada de las canciones seleccionadas"),
                ("🏷 Géneros en lote…", self.open_batch_genres,
                 "Afina géneros generales («Electronic», «Rock»…) por álbum con MusicBrainz y la IA, o pon géneros a muchas a la vez"),
                ("🏷 Etiquetas desde el nombre del archivo…", self.open_tags_from_name,
                 "Saca artista, título, pista… del nombre de los archivos seleccionados")]),
            ("Organizar la biblioteca", [
                ("✂ Separar carpeta por artista…", self.open_split_artist,
                 "Crea dentro de la carpeta abierta una carpeta por artista y mete ahí sus canciones"),
                ("🔀 Unir carpeta de artistas con la biblioteca…", self.open_merge_folders,
                 "Junta cada carpeta de artista con la del mismo artista en tu biblioteca por géneros"),
                ("📋 Informe de la biblioteca…", self.open_report,
                 "Cuántas canciones no tienen portada, letra, género, año… y acceso directo a cada una"),
                ("🔁 Buscar canciones repetidas…", self.open_dupes,
                 "Encuentra canciones duplicadas y deja marcadas las copias de peor calidad"),
                ("🗂 Organizar en carpetas (Artista / Álbum)…", self.open_organize, "Mueve las canciones a carpetas según sus etiquetas"),
                ("📁 Crear carpetas por… (canciones elegidas)", self.open_folders_by,
                 "Reparte las canciones seleccionadas en carpetas por intérprete, álbum, género, año…")]),
            ("Internet y servidor", [
                ("⬇ Descargar de YouTube / SoundCloud a MP3…", self.open_ytdl,
                 "Descarga el audio de un enlace de YouTube o SoundCloud como MP3 para luego editarlo"),
                ("▶️ Buscar en YouTube (navegador)", self.youtube_current, "Abre la canción elegida en YouTube"),
                ("📡 Navidrome (servidor de música)…", self.open_navidrome,
                 "Conecta con tu Navidrome: actualizar la biblioteca, revisar qué se verá mal y ver tus más escuchadas")]),
        ]
        group_icons = {"Audio y calidad": "fx", "Etiquetas y portadas": "tag", "Organizar la biblioteca": "layers",
                       "Internet y servidor": "globe"}
        for head, items in groups:   # una categoría por línea; al pasar el ratón se despliegan sus herramientas
            sub = t.addMenu(icons.vicon(group_icons.get(head, "tools"), ctx="menu"), T(head))
            sub.setToolTipsVisible(True)
            for text, fn, tip in items:
                sub.addAction(self.act(text, fn, tip))

        fs = mb.addMenu("&Fuente de etiquetas")
        self.menu_src = fs
        fs.addAction(self.act("🎼 Buscar en MusicBrainz…", lambda: self.open_tag_source("musicbrainz")))
        fs.addAction(self.act("💿 Buscar en Discogs…", lambda: self.open_tag_source("discogs")))
        fs.addSeparator()
        fs.addAction(self.act("🔑 Token de Discogs…", lambda: self.open_settings(3)))

        # «Ajustes» abre la ventana de opciones directamente (todo está dentro: IA, apariencia, idioma…)
        self.act_settings = self.act("&Ajustes", lambda: self.open_settings("general"), "Opciones del programa")
        mb.addAction(self.act_settings)

        a = mb.addMenu("A&yuda")
        a.addAction(self.act("👋 Primeros pasos", self.show_welcome, "Un recorrido corto por lo principal del programa"))
        a.addAction(self.act("❓ Guía rápida", self.show_guide))
        a.addAction(self.act("⌨ Atajos de teclado", self.show_shortcuts, "Todas las teclas rápidas del programa"))
        a.addAction(self.act("🔄 Buscar actualizaciones…", self.check_updates))
        self.act_autoupd = self.act("Buscar actualizaciones automáticamente (al abrir y cada 6 horas)",
                                    self.toggle_auto_update, "", True)
        self.act_autoupd.setChecked(bool(int(self.cfg.value("auto_update", 1) or 0)))
        a.addAction(self.act_autoupd)
        a.addSeparator()
        a.addAction(self.act("🆕 Novedades de esta versión", lambda: self.show_whats_new(True)))
        a.addAction(self.act("ℹ️ Acerca de Music Manager", self.show_about))
        a.addAction(self.act("🐞 Reportar un problema…", self.report_problem,
                             "Prepara un informe con la versión y los últimos errores para enviarlo al autor"))
        a.addAction(self.act("📋 Registro de errores…", self.open_error_log,
                             "Abre el archivo donde el programa anota los fallos (útil para enviarlo si algo no funciona)"))
        mb.setCornerWidget(self._corner, Qt.Corner.TopRightCorner)
        ext = mb.findChild(QToolButton, "qt_menubar_ext_button")   # F1-10: «»» de menús ocultos bien visible
        if ext is not None:
            ext.setIcon(icons.vicon("more"))
            ext.setToolTip("Más menús")
        self.apply_field_visibility()   # aplica también el modo sencillo (necesita los menús ya creados)
        i18n.set_lang(str(self.cfg.value("lang", "es")))
        self.set_view_mode(str(self.cfg.value("view_mode", "icons") or "icons"), save=False)
        i18n.retranslate(self)
        self.update_lang_btn()
        self.start_update_timer()   # búsqueda cada 6 h con el programa abierto (si está activada en Ayuda)
        QTimer.singleShot(5000, self.auto_check_updates)


if __name__ == "__main__":
    if os.environ.get("MM_SELFTEST"):   # comprobación al compilar: que el EXE trae lo necesario (no abre ventanas)
        res = []
        for mod in ("winrt.windows.media.playback", "winrt.windows.media", "winrt.windows.storage.streams",
                    "smtc", "miniplayer", "changelog", "secret"):
            try:
                __import__(mod)
                res.append(f"OK {mod}")
            except Exception as e:
                res.append(f"FALLA {mod}: {type(e).__name__}: {e}")
        with open(os.environ["MM_SELFTEST"], "w", encoding="utf-8") as fh:
            fh.write("\n".join(res))
        sys.exit(0)
    install_error_guard()
    tidy_install_folder()
    _polish = DialogPolish()
    if sys.platform == "win32":
        try:  # para que Windows muestre el icono propio en la barra de tareas
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MusicManager.App")
        except Exception:
            note_quiet()
    if os.environ.get("MM_SCALE_SET") == "1":
        # QT_SCALE_FACTOR lo puso una ventana anterior de este programa (heredado al relanzarlo): se vuelve a calcular
        os.environ.pop("QT_SCALE_FACTOR", None)
        os.environ.pop("MM_SCALE_SET", None)
    if not os.environ.get("QT_SCALE_FACTOR"):   # pantallas grandes: todo un poco más grande (Ajustes → Apariencia)
        _f = ui_scale_factor()
        if abs(_f - 1.0) > 0.01:
            os.environ["QT_SCALE_FACTOR"] = f"{_f:.2f}"
            os.environ["MM_SCALE_SET"] = "1"   # marca: lo puso el programa (no la usuaria a mano)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Music Manager")
    i18n.install_hooks()
    _wheel = DragWheelFilter()
    app.installNativeEventFilter(_wheel)
    _deco = icons.IconDeco(app)
    app.installEventFilter(_deco)
    app.installEventFilter(_polish)
    # una sola ventana del programa: si ya estaba abierto, aquel se cierra y se abre este de nuevo
    _server = None
    try:
        from PyQt6.QtNetwork import QLocalServer, QLocalSocket
        _name = "MusicManager-unica-" + (os.environ.get("USERNAME") or os.environ.get("USER") or "yo")
        _old = QLocalSocket()
        _old.connectToServer(_name)
        if _old.waitForConnected(400):
            _old.write(b"cerrar")
            _old.flush()
            _old.waitForBytesWritten(1000)
            _old.disconnectFromServer()
            _t0 = time.time()
            while time.time() - _t0 < 20:   # espera a que el anterior termine de cerrarse (por si pregunta si guardar)
                _chk = QLocalSocket()
                _chk.connectToServer(_name)
                if not _chk.waitForConnected(200):
                    break
                _chk.disconnectFromServer()
                app.processEvents()
                time.sleep(0.3)
        QLocalServer.removeServer(_name)
        _server = QLocalServer()
        _server.listen(_name)
    except Exception:
        _server = None
    _fit = FitDialogs(app)
    app.installEventFilter(_fit)
    w = Main()
    _hang = HangWatch(app)

    def _other_instance():
        c = _server.nextPendingConnection()
        if c is None:
            return
        c.waitForReadyRead(500)
        if bytes(c.readAll()).startswith(b"cerrar"):
            QTimer.singleShot(0, w.close)

    if _server is not None:
        _server.newConnection.connect(_other_instance)
    try:   # botones anterior / play / siguiente en la miniatura de la barra de tareas
        import taskbar
        w.taskbar = taskbar.TaskbarButtons(w, icons.draw_glyph)
        app.installNativeEventFilter(w.taskbar)
    except Exception:
        w.taskbar = None
    w.show()
    sys.exit(app.exec())
