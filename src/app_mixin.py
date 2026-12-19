"""La aplicación: actualizaciones, idioma, ajustes, ayuda, bienvenida, reportar un problema, Ko-fi y «Acerca de».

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


UPD_EVERY_MS = 6 * 3600 * 1000      # con el programa abierto, se vuelve a mirar si hay versión nueva cada 6 horas
UPD_RETRY_MS = 25 * 60 * 1000       # si falló (sin internet, GitHub ocupado…), otro intento a los 25 minutos
UPD_RETRY_MAX = 3                   # como mucho 3 reintentos seguidos; luego espera a la búsqueda de cada 6 horas
INNO_APP_ID = "{6E0B7C1A-3F5D-4C8B-9B2E-7A1D4E5F9C21}"   # AppId de installer/MusicManager.iss


def clean_env_for_child():
    """Entorno para el instalador o el programa relanzado, sin el tamaño de interfaz que puso este programa
    (QT_SCALE_FACTOR con la marca MM_SCALE_SET): la versión nueva lo vuelve a calcular con sus ajustes."""
    env = dict(os.environ)
    if env.get("MM_SCALE_SET") == "1":
        env.pop("QT_SCALE_FACTOR", None)
    env.pop("MM_SCALE_SET", None)
    return env


def anonymize(text):
    """Quita del texto la carpeta personal y el nombre de usuario de Windows (para el informe de problemas).
    Da igual mayúsculas o minúsculas y si las rutas van con \\ o con /."""
    if not text:
        return text
    homes = {os.path.expanduser("~"), os.environ.get("USERPROFILE", ""), os.environ.get("HOME", "")}
    for home in sorted((h for h in homes if h and len(h) > 3), key=len, reverse=True):
        parts = [re.escape(x) for x in re.split(r"[\\/]+", home.rstrip("\\/")) if x != ""]
        rx = (r"[\\/]+" if home[:1] in "\\/" else "") + r"[\\/]+".join(parts) + r"(?![0-9A-Za-zÀ-ÿ._-])"
        text = re.sub(rx, "~", text, flags=re.I)
    users = {os.environ.get("USERNAME", ""), os.environ.get("USER", ""), os.path.basename(os.path.expanduser("~"))}
    for u in sorted((u for u in users if u and len(u) >= 3), key=len, reverse=True):
        text = re.sub(r"(?<![0-9A-Za-zÀ-ÿ])" + re.escape(u) + r"(?![0-9A-Za-zÀ-ÿ])", "<usuario>", text, flags=re.I)
    return text


class AppMixin:

    def auto_check_updates(self):
        self.report_update_result()
        self.report_setup_result()
        self.show_whats_new()
        self.start_update_timer()
        if int(self.cfg.value("auto_update", 1) or 0):
            self._upd_startup = True   # la primera búsqueda al abrir sí puede mostrar el cuadro de «versión nueva»
            self.check_updates(manual=False)

    def start_update_timer(self):
        """Búsqueda periódica de actualizaciones mientras el programa está abierto (respeta la opción de Ayuda)."""
        if getattr(self, "upd_timer", None) is not None:
            return
        self.upd_timer = QTimer(self)
        self.upd_timer.setInterval(UPD_EVERY_MS)
        self.upd_timer.timeout.connect(self.periodic_update_check)
        self.upd_timer.start()
        self.upd_retry = QTimer(self)
        self.upd_retry.setSingleShot(True)
        self.upd_retry.setInterval(UPD_RETRY_MS)
        self.upd_retry.timeout.connect(self.periodic_update_check)
        self._upd_fails = 0

    def periodic_update_check(self):
        if not int(self.cfg.value("auto_update", 1) or 0) or getattr(self, "_upd_installing", False):
            return
        self.check_updates(manual=False)

    def make_update_button(self):
        """Aviso discreto (arriba, junto a «Apoyar»): «⬆ Actualización 2.xx disponible». Oculto hasta que haya una."""
        b = QPushButton("")
        b.setObjectName("accent")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip("Hay una versión nueva de Music Manager. Pulsa para ver qué trae y actualizar.")   # se traduce solo
        b.clicked.connect(self.on_update_button)
        b.hide()
        return b

    def show_update_notice(self, tag):
        b = getattr(self, "upd_btn", None)
        if b is None:
            return
        b.setText(f"⬆ Actualizar a {tag}")   # corto para que quepa entero arriba (se traduce solo)
        b.setMinimumWidth(b.sizeHint().width())   # que la barra de arriba no lo recorte en ventanas estrechas
        b.show()
        if hasattr(self, "fit_corner"):   # F1-10: la esquina crece; que los menús sigan cabiendo
            self._corner_state = None
            self.fit_corner()

    def on_update_button(self):
        setup = getattr(self, "_upd_setup_ready", "")
        if setup and os.path.isfile(setup):   # ya estaba descargado y se pospuso (cambios sin guardar, tareas…)
            self.run_setup(setup)
            return
        info = getattr(self, "_upd_info", None)
        if info:
            self.show_update_dialog(info)
        else:
            self.check_updates(manual=True)

    def update_lang_btn(self):
        code = i18n.CUR
        self.lang_btn.setIcon(icons.flag_icon(code))
        self.lang_btn.setText(code.upper())

    def set_language(self, code):
        """Cambia el idioma al momento, sin reiniciar."""
        i18n.set_lang(code)
        self.cfg.setValue("lang", code)
        i18n.retranslate(self)
        self.update_lang_btn()
        if hasattr(self, "fit_corner"):   # F1-10: los textos cambian de ancho; recolocar la esquina de los menús
            self._corner_state = None
            self.fit_corner()
        for fn in (self.update_vol_icon, self.update_xfer, self.update_tree_titles):
            try:
                fn()
            except Exception:
                note_quiet()
        try:   # F1 G5: contador con plural y estado de la letra (no_i18n) en el idioma nuevo
            self.update_sel_count()
            self.set_lyr_status(getattr(self, "_lyr_raw", ""))
        except Exception:
            note_quiet()
        self.statusBar().showMessage({"es": "Idioma: Español", "en": "Language: English",
                                      "ru": "Язык: Русский"}.get(code, ""), 3000)

    def open_settings(self, tab="ia"):
        tab = {0: "ia", 1: "apariencia", 2: "idioma", 3: "fuentes"}.get(tab, tab)
        snap = (self.theme, self.accent, i18n.CUR)
        dlg = QDialog(self)
        dlg.setWindowTitle("Ajustes")
        dlg.resize(780, 540)
        outer = QVBoxLayout(dlg)
        body = QHBoxLayout()
        outer.addLayout(body, 1)
        nav = QTreeWidget()
        nav.setObjectName("settingsnav")
        # sin flechitas ni zona de rama: la opción elegida es solo una píldora redondeada (antes salía un bloque
        # cuadrado pegado a la izquierda). Los subapartados quedan siempre a la vista.
        nav.setRootIsDecorated(False)
        nav.setItemsExpandable(False)
        nav.setStyleSheet("QTreeView { show-decoration-selected: 0; } "
                          "QTreeView::branch, QTreeView::branch:selected, QTreeView::branch:hover { background: transparent; }")
        nav.setHeaderHidden(True)
        nav.setFixedWidth(210)
        nav.setIndentation(14)
        body.addWidget(nav)
        right = QVBoxLayout()
        body.addLayout(right, 1)
        head = QLabel("")
        head.setObjectName("title")
        right.addWidget(head)
        stack = QStackedWidget()
        right.addWidget(stack, 1)
        pages, titles, apply_fns = {}, [], []

        def add_page(key, title, widget, parent=None):
            it = QTreeWidgetItem([T(title)])
            it.setData(0, Qt.ItemDataRole.UserRole, key)
            (parent.addChild(it) if parent is not None else nav.addTopLevelItem(it))
            if widget is not None:
                pages[key] = stack.addWidget(widget)
            titles.append((it, title))
            return it

        def page(*items):
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(4, 8, 4, 4)
            for x in items:
                lay.addWidget(x) if isinstance(x, QWidget) else lay.addLayout(x)
            lay.addStretch(1)
            return w

        def card(title, *items, note=""):
            """Grupo de opciones en una tarjeta (fondo un poco más claro, título en negrita y una nota gris)."""
            fr = QFrame()
            fr.setObjectName("card")
            lay = QVBoxLayout(fr)
            lay.setContentsMargins(16, 12, 16, 14)
            lay.setSpacing(8)
            if title:
                tl = QLabel(f"<b>{T(title)}</b>")
                lay.addWidget(tl)
            if note:
                nl = QLabel(T(note))
                nl.setObjectName("hint")
                nl.setWordWrap(True)
                lay.addWidget(nl)
            for x in items:
                lay.addWidget(x) if isinstance(x, QWidget) else lay.addLayout(x)
            return fr

        def chk(text, key, default):
            c = QCheckBox(text)
            c.setChecked(bool(int(self.cfg.value(key, default) or 0)))
            apply_fns.append(lambda c=c, key=key: self.cfg.setValue(key, 1 if c.isChecked() else 0))
            return c

        # General
        snap_trees = getattr(self, "trees_mode", "normal")
        r_tn = QRadioButton("Siempre visibles a la izquierda (normal)")
        r_td = QRadioButton("Escondidas: se abren con la flechita del borde izquierdo")
        grp_tm = QButtonGroup(dlg)
        grp_tm.addButton(r_tn)
        grp_tm.addButton(r_td)
        (r_td if snap_trees == "drawer" else r_tn).setChecked(True)
        r_tn.toggled.connect(lambda on: on and self.set_trees_mode("normal"))
        r_td.toggled.connect(lambda on: on and self.set_trees_mode("drawer"))
        fold_chk = QCheckBox("Barrita para ocultar y mostrar los metadatos")
        fold_chk.setChecked(self.meta_fold)
        apply_fns.append(lambda: self.set_meta_fold(fold_chk.isChecked()))
        simple_chk = QCheckBox("Modo sencillo: solo lo básico (oculta herramientas avanzadas, IA y datos técnicos)")
        simple_chk.setChecked(self.simple_mode())
        apply_fns.append(lambda: simple_chk.isChecked() != self.simple_mode() and self.set_simple_mode(simple_chk.isChecked()))
        add_page("general", "General", page(
            card("Al abrir y al trabajar",
                 chk("Abrir la última carpeta al iniciar", "open_last", 1),
                 chk("Confirmar antes de eliminar (con papelera)", "confirm_delete", 1),
                 chk("Mostrar la guía rápida cada vez que se inicia", "guide_every", 0)),
            card("Panel de etiquetas", fold_chk, simple_chk,
                 note="El modo sencillo también se pone y se quita en Ver → Modo sencillo."),
            card("Árboles de carpetas", r_tn, r_td)))
        # Reproductor (siempre la barra clásica; el modo celular y el modo ventana se abren con sus botones de la barra)
        snap_style = getattr(self, "player_style", "classic")
        hint_ps = QLabel("En la barra de reproducción, el botón de celular abre el reproductor grande y el de ventanita deja "
                         "solo la portada en una ventana pequeña.")
        hint_ps.setWordWrap(True)
        hint_ps.setObjectName("hint")
        add_page("reproductor", "Reproductor", page(QLabel("<b>Reproductor</b>"),
                                                    chk("Pasar a la siguiente canción al terminar", "autonext", 1), hint_ps))
        # Atajos de música
        hk_rows = []
        for hk_key, hk_def, hk_lab in HOTKEYS:
            ed = QKeySequenceEdit(QKeySequence(str(self.cfg.value(hk_key, hk_def) or "")))
            try:
                ed.setMaximumSequenceLength(1)
                ed.setClearButtonEnabled(True)
            except Exception:
                note_quiet()
            ed.setFixedWidth(200)
            rowk = QHBoxLayout()
            lbk = QLabel(hk_lab)
            lbk.setFixedWidth(170)
            rowk.addWidget(lbk)
            rowk.addWidget(ed)
            dfb = QPushButton("Por defecto")
            dfb.clicked.connect(lambda _c=False, ed=ed, d=hk_def: ed.setKeySequence(QKeySequence(d)))
            rowk.addWidget(dfb)
            rowk.addStretch(1)
            hk_rows.append(rowk)
            apply_fns.append(lambda ed=ed, k=hk_key: self.cfg.setValue(
                k, ed.keySequence().toString(QKeySequence.SequenceFormat.PortableText)))
        apply_fns.append(lambda: self.music_keys.load())
        hk_hint = QLabel("Haz clic en un recuadro y pulsa la tecla (o combinación) que quieras. Funcionan en el editor, en el "
                         "modo reproductor y en la ventanita de la portada, mientras no estés escribiendo en un cuadro de "
                         "texto. Deja un recuadro vacío para quitar ese atajo.")
        hk_hint.setWordWrap(True)
        hk_hint.setObjectName("hint")
        hk_glob = chk("Funcionan también dentro de los juegos a pantalla completa (como League of Legends)", "hk_global", 1)
        hk_warn = QLabel("Fuera del programa, AvPág, RePág, Pausa y las demás teclas sin Ctrl/Alt/Mayús solo controlan la "
                         "música cuando delante hay un juego a pantalla completa o League of Legends: en el navegador, Excel o "
                         "Discord siguen funcionando como siempre. Las combinaciones (como Ctrl+Alt+Derecha) y las teclas "
                         "multimedia funcionan en todo Windows.")
        hk_warn.setWordWrap(True)
        hk_warn.setObjectName("hint")
        apply_fns.append(lambda: self.music_keys.load())
        add_page("atajos", "Atajos de música", page(QLabel("<b>Teclas para controlar la música</b>"), *hk_rows, hk_hint,
                                                    QLabel(" "), hk_glob, hk_warn))
        # Apariencia
        theme_cb = QComboBox()
        theme_cb.addItem(T("Oscuro"), "dark")
        theme_cb.addItem(T("Claro"), "light")
        theme_cb.setCurrentIndex(0 if self.theme == "dark" else 1)
        theme_cb.currentIndexChanged.connect(lambda: self.set_theme(theme_cb.currentData()))
        f2 = QFormLayout()
        f2.addRow("Tema", theme_cb)
        scale_cb = QComboBox()
        for val, label in UI_SCALES:
            scale_cb.addItem(T(label), val)
        cur_sc = str(self.cfg.value("ui_scale", "auto") or "auto")
        scale_cb.setCurrentIndex(max(0, scale_cb.findData(cur_sc)))
        scale_note = QLabel(T(f"Ahora: {round(ui_scale_factor(cur_sc) * 100)} %. Se aplica al volver a abrir el programa."))
        scale_note.setObjectName("hint")

        def save_scale():
            v_ = scale_cb.currentData()
            if v_ != str(self.cfg.value("ui_scale", "auto") or "auto"):
                self.cfg.setValue("ui_scale", v_)
                self.statusBar().showMessage(T("Tamaño de la interfaz cambiado: se verá al volver a abrir el programa."))
        apply_fns.append(save_scale)
        scale_cb.currentIndexChanged.connect(lambda: scale_note.setText(
            T(f"Con esto: {round(ui_scale_factor(scale_cb.currentData()) * 100)} %. Se aplica al volver a abrir el programa.")))
        f2.addRow("Tamaño de letra y botones", scale_cb)
        f2.addRow("", scale_note)
        row = QHBoxLayout()
        for col, name in ACCENTS:
            b = QPushButton()
            b.setFixedSize(30, 30)
            b.setToolTip(name)
            b.setStyleSheet(f"QPushButton {{ background:{col}; border:2px solid transparent; border-radius:15px; }}"
                            f"QPushButton:hover {{ border-color:white; }}")
            b.clicked.connect(lambda _=False, c=col: self.set_accent(c))
            row.addWidget(b)
        row.addStretch(1)
        row2 = QHBoxLayout()
        bo = QPushButton("🎨 Otro color…")
        bo.clicked.connect(lambda: (lambda c: c.isValid() and self.set_accent(c.name()))(
            QColorDialog.getColor(QColor(self.accent or THEMES[self.theme]["accent"]), dlg)))
        br = QPushButton("↺ Restablecer")
        br.clicked.connect(lambda: self.set_accent(""))
        row2.addWidget(bo)
        row2.addWidget(br)
        row2.addStretch(1)
        cc_chk = QCheckBox("La barra del reproductor toma el color de la portada que suena")
        cc_chk.setChecked(bool(int(self.cfg.value("cover_colors", 1) or 0)))
        apply_fns.append(lambda: cc_chk.isChecked() != self.act_cc.isChecked() and self.act_cc.setChecked(cc_chk.isChecked()))
        add_page("apariencia", "Apariencia", page(
            card("Tema y tamaño", f2),
            card("Color de acento", row, row2, cc_chk,
                 note="Botones, pestañas y elementos elegidos usan este color.")))
        # Idioma
        lang_cb = QComboBox()
        lang_cb.setIconSize(QSize(22, 15))
        for code, name in i18n.LANGS:
            lang_cb.addItem(icons.flag_icon(code), name, code)
        lang_cb.setCurrentIndex(max(0, [c for c, _ in i18n.LANGS].index(i18n.CUR)))
        add_page("idioma", "Idioma", page(QLabel("Idioma de la interfaz"), lang_cb,
                                          QLabel("También puedes cambiarlo con la banderita de arriba a la derecha.")))
        # Etiquetas (grupo)
        grp = add_page("etiquetas", "Etiquetas", None)
        hidden = {x for x in str(self.cfg.value("hidden_fields", "") or "").split(",") if x}
        gl = QGridLayout()
        boxes = {}
        names = [(k, n) for k, n in FIELDS] + [("tech", "Información técnica (códec, tasa de bits, frecuencia…)")]
        for i, (k, n) in enumerate(names):
            c = QCheckBox(T(n))
            c.setChecked(k not in hidden)
            boxes[k] = c
            gl.addWidget(c, i // 2, i % 2)
        gw = QWidget()
        gw.setLayout(gl)

        def save_fields():
            self.cfg.setValue("hidden_fields", ",".join(k for k, c in boxes.items() if not c.isChecked()))
            self.apply_field_visibility()
        apply_fns.append(save_fields)
        add_page("panel", "Panel de etiquetas", page(QLabel("Campos que se muestran en el panel de metadatos:"), gw), grp)
        size_cb = QComboBox()
        for v in ("Original", "300", "500", "600", "800", "1000", "1200", "1600"):
            size_cb.addItem(v if v == "Original" else v + " px", v)
        size_cb.setCurrentIndex(max(0, size_cb.findData("Original" if self.cover_max is None else str(self.cover_max))))
        apply_fns.append(lambda: self.set_cover_max(parse_side(size_cb.currentData())))
        add_page("letras", "Letras", page(
            chk("Preferir la letra sincronizada (con minutos) al buscar en LRCLIB", "prefer_synced", 1),
            chk("Guardar también un archivo .lrc junto a la canción", "save_lrc_v2", 0)), grp)
        add_page("portadas", "Portadas", page(QLabel("Tamaño máximo de las portadas nuevas (nunca se agranda):"), size_cb), grp)
        # Fuentes de etiquetas
        tok = QLineEdit(secret.get(self.cfg, "discogs_token"))
        tok.setEchoMode(QLineEdit.EchoMode.Password)
        tok.setPlaceholderText("Token de Discogs")
        apply_fns.append(lambda: secret.put(self.cfg, "discogs_token", tok.text()))
        lnk = QLabel('<a href="https://www.discogs.com/settings/developers">Conseguir mi token (discogs.com/settings/developers)</a>')
        lnk.setOpenExternalLinks(True)
        add_page("fuentes", "Fuentes de etiquetas", page(
            QLabel("MusicBrainz no necesita clave. Discogs necesita un token personal gratuito:"), tok, lnk))
        # Inteligencia artificial (los campos que usa el resto del programa)
        self.ai_cfg.show()
        add_page("ia", "Inteligencia artificial", page(QLabel("Elige el proveedor, el modelo y pega tu clave."), self.ai_cfg))

        nav.expandAll()

        def on_nav(cur, _prev):
            if cur is None:
                return
            key = cur.data(0, Qt.ItemDataRole.UserRole)
            if key not in pages:
                if cur.childCount():
                    nav.setCurrentItem(cur.child(0))
                return
            stack.setCurrentIndex(pages[key])
            head.setText(T(next(t for it, t in titles if it is cur)))
        nav.currentItemChanged.connect(on_nav)

        def change_lang():
            self.set_language(lang_cb.currentData())
            i18n.retranslate(dlg)
            for it, t in titles:
                it.setText(0, T(t))
            cur = nav.currentItem()
            if cur is not None:
                head.setText(T(next(t for it, t in titles if it is cur)))
        lang_cb.currentIndexChanged.connect(change_lang)

        btns = QHBoxLayout()
        btns.addStretch(1)
        okb, cb = QPushButton("Aceptar"), QPushButton("Cancelar")
        okb.setObjectName("accent")
        okb.clicked.connect(dlg.accept)
        cb.clicked.connect(dlg.reject)
        btns.addWidget(okb)
        btns.addWidget(cb)
        outer.addLayout(btns)
        i18n.retranslate(dlg)
        first = next((it for it, _ in titles if it.data(0, Qt.ItemDataRole.UserRole) == tab), titles[0][0])
        nav.setCurrentItem(first)
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        if accepted:
            for fn in apply_fns:
                fn()
            prov = self.provider.currentText()
            self.cfg.setValue("provider", prov)
            secret.put(self.cfg, f"key_{prov}", self.key_le.text())
            self.cfg.setValue(f"model_{prov}", self.model_cb.currentText().strip())
        else:
            if snap[0] != self.theme:
                self.set_theme(snap[0])
            if snap[1] != self.accent:
                self.set_accent(snap[1])
            if snap[2] != i18n.CUR:
                self.set_language(snap[2])
            if snap_style != getattr(self, "player_style", "classic"):
                self.set_player_style(snap_style)
            if snap_trees != getattr(self, "trees_mode", "normal"):
                self.set_trees_mode(snap_trees)
            self.provider.setCurrentText(str(self.cfg.value("provider", "Claude")))
            self.on_provider(self.provider.currentText())
        self.ai_cfg.hide()
        self.ai_cfg.setParent(self)
        self.ai_cfg.hide()

    def show_guide(self):
        box = QMessageBox(self)
        box.setWindowTitle("Guía rápida")
        box.setIconPixmap(self.logo_pm.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(T(i18n_more.GUIDE_ES))
        box.exec()

    # ------------------------------------------------------- Actualizaciones
    def check_updates(self, manual=True):
        if manual:
            self.statusBar().showMessage("Buscando actualizaciones…", 60000)
        if getattr(self, "upd_worker", None) is not None and self.upd_worker.isRunning():
            if manual:   # ya se estaba buscando sola: su resultado se mostrará como búsqueda pedida por la usuaria
                self._upd_manual = True
            return
        self._upd_manual = manual
        self.upd_worker = UpdateCheckWorker()
        self.upd_worker.result.connect(self.on_update_info)
        self.upd_worker.start()

    def _clear_checking_msg(self):
        """Quita «Buscando actualizaciones…» de la barra de estado (sin borrar otros avisos)."""
        try:
            sb = self.statusBar()
            if getattr(self, "_sb_msg", None) == T("Buscando actualizaciones…") or \
                    sb.currentMessage().endswith(T("Buscando actualizaciones…")):
                sb.clearMessage()
        except Exception:
            note_quiet()

    def _save_check_result(self, result):
        """Guarda cuándo se buscó por última vez y qué salió (sirve para «Reportar un problema»)."""
        self.cfg.setValue("upd_last_check", time.strftime("%Y-%m-%d %H:%M"))
        self.cfg.setValue("upd_last_result", result)

    def _user_busy(self):
        """True si la usuaria está en medio de algo: otro cuadro abierto o cambios sin guardar."""
        try:
            if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
                return True
            return bool(any(self.pending.values()) or self.edited or self.lyrics_edited)
        except Exception:
            return True

    def on_update_info(self, info):
        manual = getattr(self, "_upd_manual", True)
        startup = getattr(self, "_upd_startup", False)
        autostart = getattr(self, "_upd_autostart", False)
        self._upd_manual = self._upd_startup = self._upd_autostart = False
        self._clear_checking_msg()
        if not info.get("ok"):
            err = str(info.get("error", ""))
            self._save_check_result("error: " + err[:200])
            if manual:
                QMessageBox.warning(self, "Actualizaciones", f"No se pudo consultar GitHub.\n{err}")
            else:   # búsqueda automática: sin molestar, se reintenta un poco más tarde
                self._upd_fails = getattr(self, "_upd_fails", 0) + 1
                if self._upd_fails <= UPD_RETRY_MAX and getattr(self, "upd_retry", None) is not None:
                    self.upd_retry.start()
            return
        self._upd_fails = 0
        if info.get("none") or ver_tuple(info.get("tag")) <= ver_tuple(APP_VERSION):
            self._save_check_result(f"al día ({APP_VERSION})")
            if manual:
                QMessageBox.information(self, "Actualizaciones", f"Ya tienes la última versión ({APP_VERSION}).")
            return
        tag = info["tag"].lstrip("vV")
        self._save_check_result(f"nueva: {tag}")
        if tag != getattr(self, "_upd_target", tag):   # salió otra más nueva que la ya descargada: se baja la nueva
            self._upd_setup_ready = ""
        self._upd_info = info
        self.show_update_notice(tag)
        if autostart and self.can_auto_update(info):   # «Reintentar» tras una actualización que no terminó
            self.download_update(info)
            return
        if not manual:
            # automática: el aviso discreto de arriba basta. Solo al abrir el programa (y si no está ocupada ni
            # dijo «Más tarde» a esta versión) se abre además el cuadro.
            if not startup or tag in getattr(self, "_upd_later", set()) or self._user_busy():
                return
        self.show_update_dialog(info)

    def can_auto_update(self, info):
        """Se puede actualizar sola: programa compilado en Windows y hay instalador (copia instalada) o zip."""
        if not (getattr(sys, "frozen", False) and sys.platform == "win32"):
            return False
        return bool((self.installed_copy() and info.get("setup_url")) or info.get("url"))

    def show_update_dialog(self, info):
        tag = str(info.get("tag", "")).lstrip("vV")
        notes = (info.get("notes") or "").strip()
        box = QMessageBox(self)
        box.setWindowTitle("Hay una versión nueva")
        box.setText(f"Versión {tag} disponible (tienes la {APP_VERSION}).")
        if len(notes) > 700:   # las novedades largas se cortan en un final de línea, no a media palabra
            notes = notes[:700].rsplit("\n", 1)[0].rstrip() + "\n…"
        if notes:
            box.setInformativeText(notes)
        can_auto = self.can_auto_update(info)
        b_up = box.addButton("⬇ Actualizar ahora" if can_auto else "Abrir la página de descarga", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Más tarde", QMessageBox.ButtonRole.RejectRole)
        i18n.retranslate(box)
        box.exec()
        if box.clickedButton() is not b_up:
            # «Más tarde»: en esta sesión no se vuelve a abrir el cuadro para esta versión (el aviso de arriba queda)
            if not hasattr(self, "_upd_later"):
                self._upd_later = set()
            self._upd_later.add(tag)
            return
        if can_auto:
            self.download_update(info)
        else:
            QDesktopServices.openUrl(QUrl(info.get("page") or f"https://github.com/{REPO}/releases/latest"))

    @staticmethod
    def installed_copy():
        """True si el programa se instaló con el instalador (hay desinstalador junto al .exe)."""
        return getattr(sys, "frozen", False) and os.path.exists(os.path.join(os.path.dirname(sys.executable), "unins000.exe"))

    @staticmethod
    def install_scope():
        """Cómo se instaló esta copia: "/ALLUSERS" (para todos, en Archivos de programa) o "/CURRENTUSER" (solo
        para esta usuaria). El instalador nuevo debe usar el mismo modo; si no, crea una segunda copia aparte."""
        here = os.path.normcase(os.path.abspath(os.path.dirname(sys.executable))).rstrip("\\/")
        try:   # lo que anotó el instalador en el registro (lo más fiable)
            import winreg
            sub = r"Software\Microsoft\Windows\CurrentVersion\Uninstall" + "\\" + INNO_APP_ID + "_is1"
            for hive, flags, scope in ((winreg.HKEY_CURRENT_USER, 0, "/CURRENTUSER"),
                                       (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY, "/ALLUSERS"),
                                       (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY, "/ALLUSERS")):
                try:
                    with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | flags) as k:
                        loc = str(winreg.QueryValueEx(k, "InstallLocation")[0] or "")
                except OSError:
                    continue
                if loc and os.path.normcase(os.path.abspath(loc)).rstrip("\\/") == here:
                    return scope
        except Exception:
            note_quiet()
        for var in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):   # si no: por la carpeta
            base = os.environ.get(var)
            if base and (here + os.sep).startswith(os.path.normcase(os.path.abspath(base)).rstrip("\\/") + os.sep):
                return "/ALLUSERS"
        return "/CURRENTUSER"

    def download_update(self, info):
        import tempfile
        dl = getattr(self, "upd_dl", None)
        try:
            if dl is not None and dl.isRunning():   # ya se está descargando: no empezar otra encima del mismo archivo
                return
        except RuntimeError:
            pass
        self._upd_target = str(info.get("tag", "")).lstrip("vV")
        if self.installed_copy() and info.get("setup_url"):
            # instalado con el instalador: se actualiza con el instalador nuevo, así Windows ve la versión correcta
            info = dict(info, url=info["setup_url"], digest=info.get("setup_digest", ""))
            dest = os.path.join(tempfile.gettempdir(), "MusicManager-Setup.exe")
        else:
            dest = os.path.join(tempfile.gettempdir(), "MusicManager-update.zip")
        dlg = QProgressDialog("Descargando la actualización…", "Cancelar", 0, 100, self)
        dlg.setWindowTitle("Actualizando Music Manager")
        dlg.setMinimumWidth(380)   # F1-04: que no cambie de ancho mientras avanzan los MB
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        w = UpdateDownloadWorker(info["url"], dest, info.get("digest", ""))
        self.upd_dl = w

        def prog(got, total):
            if total:
                dlg.setValue(int(got * 100 / total))
            dlg.setLabelText(f"Descargando la actualización… {got / 1048576:.1f}" + (f" / {total / 1048576:.1f} MB" if total else " MB"))
        w.progress.connect(prog)
        w.failed.connect(lambda m: (dlg.close(), QMessageBox.warning(self, "Actualizaciones", f"No se pudo descargar: {m}")))
        # cancelar no es un error: se cierra la barra y se avisa abajo (el archivo a medias ya se borró)
        w.canceled.connect(lambda: (dlg.close(), self.statusBar().showMessage("Descarga de la actualización cancelada.", 8000)))
        w.done.connect(lambda p: (dlg.close(), self.run_setup(p) if p.lower().endswith(".exe") else self.apply_update(p)))
        dlg.canceled.connect(w.requestInterruption)
        w.start()
        dlg.show()

    def _busy_jobs(self):
        """Nombres de las tareas en segundo plano que siguen trabajando (guardar, mover, convertir…). Las que solo
        leen (miniaturas, tonalidad, la propia actualización) no cuentan."""
        # (nombres reales de los atributos: _key_workers y _viz_workers son conjuntos de hilos que solo leen audio)
        harmless = {"thumbs", "upd_worker", "upd_dl", "_key_workers", "_viz_workers", "lyr_worker", "cov_worker"}
        out = []
        for name, v in list(vars(self).items()):
            if name in harmless:
                continue
            for x in (v if isinstance(v, (list, tuple, set)) else (v,)):
                try:
                    if isinstance(x, QThread) and x.isRunning():
                        out.append(name)
                        break
                except RuntimeError:   # objeto de Qt ya borrado
                    pass
        return out

    def ready_for_update(self):
        """Antes de cerrar para actualizar: guarda o descarta (preguntando) los cambios sin guardar y comprueba que
        no haya tareas a medias. Devuelve False si hay que dejar la actualización para luego."""
        try:
            self.apply_form()
        except Exception:
            note_quiet()
        if any(self.pending.values()):
            mb = QMessageBox(self)
            mb.setIcon(QMessageBox.Icon.Question)
            mb.setWindowTitle("Cambios sin guardar")
            mb.setText("Hay cambios sin guardar. Para actualizar hay que cerrar el programa: ¿qué hago con ellos?")
            b_save = mb.addButton("Guardar y actualizar", QMessageBox.ButtonRole.AcceptRole)
            b_drop = mb.addButton("Descartarlos y actualizar", QMessageBox.ButtonRole.DestructiveRole)
            mb.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
            mb.setDefaultButton(b_save)
            i18n.retranslate(mb)
            mb.exec()
            if mb.clickedButton() is b_save:
                self.save_all()
                if any(self.pending.values()):
                    QMessageBox.warning(self, "Actualizaciones", "Algunos cambios no se pudieron guardar. La actualización "
                                        "se dejó para después, para que no se pierdan.")
                    return False
            elif mb.clickedButton() is b_drop:
                self.pending.clear()
                self.edited.clear()
                self.lyrics_edited = False
            else:
                return False
        busy = self._busy_jobs()
        if busy:
            QMessageBox.information(self, "Actualizaciones", "Hay una tarea trabajando todavía (guardar, mover, convertir…). "
                                    "Cuando termine, pulsa el aviso «⬆ Actualización disponible» de arriba para instalarla.")
            return False
        return True

    def quit_for_update(self):
        """Cierra del todo para que el instalador pueda reemplazar los archivos: el cierre normal (guarda tamaño de
        ventana, para la música, el índice…) y enseguida termina el proceso, sin esperar a nada más."""
        self._upd_installing = True
        try:
            self.cfg.sync()
            self.close()
        except Exception:
            note_quiet()
        try:
            self.cfg.sync()
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        os._exit(0)

    @staticmethod
    def setup_log_path():
        import tempfile
        return os.path.join(tempfile.gettempdir(), "mm_setup.log")

    def run_setup(self, setup_path):
        """Abre el instalador nuevo en modo silencioso (solo muestra una barra de progreso), que actualiza el programa
        y lo vuelve a abrir. Antes: guardar o descartar cambios (preguntando). Deja un registro en %TEMP%\\mm_setup.log
        y al abrir de nuevo se comprueba si la versión cambió de verdad (report_setup_result)."""
        import subprocess
        self._upd_setup_ready = setup_path
        if not self.ready_for_update():
            self.show_update_notice(getattr(self, "_upd_target", "") or "")
            self.statusBar().showMessage("Actualización descargada: se instalará cuando pulses el aviso de arriba.", 15000)
            return
        log = self.setup_log_path()
        try:
            os.remove(log)
        except OSError:
            pass
        args = [setup_path, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", self.install_scope(),
                "/LANG=" + {"en": "en", "ru": "ru"}.get(i18n.CUR, "es")]
        cmd = subprocess.list2cmdline(args) + f' /LOG="{log}"'
        # se anota qué versión se esperaba: si al volver a abrir sigue la vieja, se avisa (no falla en silencio)
        self.cfg.setValue("upd_expected", getattr(self, "_upd_target", "") or "?")
        self.cfg.setValue("upd_expected_from", APP_VERSION)
        self.cfg.setValue("upd_expected_time", int(time.time()))
        self.cfg.sync()
        try:
            subprocess.Popen(cmd, creationflags=0x00000208, close_fds=True, env=clean_env_for_child())
        except Exception as e:
            self.cfg.remove("upd_expected")
            QMessageBox.warning(self, "Actualizaciones", f"No se pudo abrir el instalador:\n{e}")
            return
        self.quit_for_update()

    @staticmethod
    def _log_tail(path, lines=40):
        try:
            with open(path, encoding="utf-8-sig", errors="replace") as fh:
                return "\n".join(fh.read().splitlines()[-lines:])
        except OSError:
            return ""

    def report_setup_result(self):
        """Al abrir: si se lanzó el instalador para pasar a otra versión y seguimos en la vieja, lo dice (con la opción
        de reintentar o de bajar el instalador a mano) y guarda el final del registro para «Reportar un problema»."""
        exp = str(self.cfg.value("upd_expected", "") or "")
        if not exp:
            return
        if exp == "?" or ver_tuple(APP_VERSION) >= ver_tuple(exp):
            for k in ("upd_expected", "upd_expected_from", "upd_expected_time"):
                self.cfg.remove(k)
            self.cfg.remove("upd_fail_log")
            self.statusBar().showMessage(f"✔ Music Manager se actualizó correctamente (versión {APP_VERSION}).", 15000)
            return
        try:
            started = int(self.cfg.value("upd_expected_time", 0) or 0)
        except (TypeError, ValueError):
            started = 0
        if 0 < time.time() - started < 120:   # el instalador puede seguir trabajando: se comprueba la próxima vez
            return
        for k in ("upd_expected", "upd_expected_from", "upd_expected_time"):
            self.cfg.remove(k)
        tail = self._log_tail(self.setup_log_path())
        self.cfg.setValue("upd_fail_log", anonymize(tail)[-3000:])
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Actualización")
        box.setText(T(f"La actualización a la versión {exp} no se completó (sigues con la {APP_VERSION})."))
        box.setInformativeText("Puede que Windows o el antivirus bloquearan algún archivo. Puedes reintentarlo ahora o "
                               "bajar el instalador de la página de descargas y abrirlo tú.")
        if tail:
            box.setDetailedText(anonymize("\n".join(tail.splitlines()[-15:])))
        b_retry = box.addButton("Reintentar", QMessageBox.ButtonRole.AcceptRole)
        b_page = box.addButton("Abrir la página de descargas", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Cerrar", QMessageBox.ButtonRole.RejectRole)
        i18n.retranslate(box)
        box.exec()
        if box.clickedButton() is b_retry:
            self._upd_autostart = True
            self.check_updates(manual=True)
        elif box.clickedButton() is b_page:
            QDesktopServices.openUrl(QUrl(f"https://github.com/{REPO}/releases/latest"))

    def apply_update(self, zip_path):
        """Descomprime la versión nueva (con el programa aún abierto), lo cierra del todo, copia los archivos
        encima y lo vuelve a abrir. Deja un registro en %TEMP%\\mm_update.log para saber qué pasó."""
        import tempfile, subprocess, zipfile
        if not self.ready_for_update():
            self.statusBar().showMessage("Actualización pospuesta: vuelve a pulsar «Actualizar ahora» cuando quieras.", 15000)
            return
        exe = sys.executable
        app_dir = os.path.dirname(exe)
        tmp = tempfile.gettempdir()
        stage = os.path.join(tmp, "mm_update_new")
        bat = os.path.join(tmp, "mm_update.bat")
        log = os.path.join(tmp, "mm_update.log")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            shutil.rmtree(stage, ignore_errors=True)
            with zipfile.ZipFile(zip_path) as z:
                z.extractall(stage)
            root = stage
            name = os.path.basename(exe)
            if not os.path.exists(os.path.join(root, name)):   # por si el zip trae una carpeta raíz
                for d in os.listdir(stage):
                    sub = os.path.join(stage, d)
                    if os.path.isdir(sub) and os.path.exists(os.path.join(sub, name)):
                        root = sub
                        break
                else:
                    raise RuntimeError(f"El archivo descargado no contiene {name}.")
            pid = os.getpid()
            sysd = "%SystemRoot%\\System32\\"
            script = "\r\n".join([
                "@echo off",
                f'set "LOG={log}"',
                'echo Inicio de la actualizacion > "%LOG%"',
                "set /a N=0",
                ":wait",
                f'{sysd}tasklist.exe /FI "PID eq {pid}" /NH 2>nul | {sysd}find.exe "{pid}" >nul',
                "if errorlevel 1 goto go",
                "set /a N+=1",
                f"if %N% GEQ 15 {sysd}taskkill.exe /F /PID {pid} >nul 2>&1",
                f"{sysd}ping.exe -n 2 127.0.0.1 >nul",
                "if %N% GEQ 40 goto fail",
                "goto wait",
                ":go",
                f"{sysd}ping.exe -n 3 127.0.0.1 >nul",
                "set /a T=0",
                ":copy",
                f'{sysd}xcopy.exe "{root}\\*" "{app_dir}" /E /Y /Q /I >> "%LOG%" 2>&1',
                "if not errorlevel 1 goto ok",
                "set /a T+=1",
                "echo intento %T% fallido >> \"%LOG%\"",
                "if %T% GEQ 8 goto fail",
                f"{sysd}ping.exe -n 3 127.0.0.1 >nul",
                "goto copy",
                ":ok",
                'echo OK >> "%LOG%"',
                f'rmdir /s /q "{stage}" 2>nul',
                f'del "{zip_path}" 2>nul',
                f'start "" "{exe}"',
                "exit /b 0",
                ":fail",
                'echo FALLO >> "%LOG%"',
                f'start "" "{exe}"',
                "exit /b 1",
                "",
            ])
            with open(bat, "w", encoding="mbcs", errors="replace") as fh:
                fh.write(script)
            subprocess.Popen(["cmd.exe", "/c", bat], creationflags=0x08000200, close_fds=True, env=clean_env_for_child(),
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Actualizaciones", f"No se pudo preparar la actualización:\n{e}")
            return
        QApplication.restoreOverrideCursor()
        QMessageBox.information(self, "Actualizando", "Music Manager se cerrará, se actualizará solo y volverá a abrirse en unos segundos.\n"
                                "Si no se abre, ábrelo tú: se habrá actualizado igual.")
        self.quit_for_update()   # termina del todo enseguida, así se liberan los archivos

    def report_update_result(self):
        """Al abrir: si hubo una actualización pendiente de informar, dice cómo terminó."""
        import tempfile
        log = os.path.join(tempfile.gettempdir(), "mm_update.log")
        if not os.path.exists(log):
            return
        try:
            with open(log, encoding="mbcs", errors="replace") as fh:
                txt = fh.read()
            os.remove(log)
        except OSError:
            return
        if "FALLO" in txt:
            QMessageBox.warning(self, "Actualización", "La última actualización no se pudo instalar.\n\n"
                                "Descarga el .zip nuevo desde la página de GitHub (Releases) y reemplaza la carpeta.\n\n"
                                f"Detalle técnico:\n{txt[-500:]}")
        elif "OK" in txt:
            self.statusBar().showMessage(f"✔ Music Manager se actualizó correctamente (versión {APP_VERSION}).", 15000)

    def toggle_auto_update(self, on):
        self.cfg.setValue("auto_update", 1 if on else 0)
        if on and getattr(self, "upd_timer", None) is not None:
            self.check_updates(manual=False)

    def show_whats_new(self, force=False):
        """Pantallita con lo que cambió, la primera vez que se abre una versión nueva."""
        last = str(self.cfg.value("last_version", "") or "")
        self.cfg.setValue("last_version", APP_VERSION)
        if not force and not last and not int(self.cfg.value("welcome_done", 0) or 0):
            self.show_welcome()   # instalación nueva: en vez de la lista de novedades, un recorrido corto
            return
        if not force:
            if last == APP_VERSION or (last and ver_tuple(last) > ver_tuple(APP_VERSION)):
                return
        if force or not last:
            entries = [e for e in CHANGELOG if e[0] == APP_VERSION]
        else:
            entries = [e for e in CHANGELOG if ver_tuple(e[0]) > ver_tuple(last)]
        if not entries:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("🎉 Novedades")
        dlg.resize(520, 440)
        v = QVBoxLayout(dlg)
        head = QLabel(f"<h2 style='margin:0'>🎉 Music Manager {APP_VERSION}</h2>"
                      + (f"<p style='margin:2px 0'>Se actualizó desde la versión {last}. Esto es lo nuevo:</p>" if last and not force
                         else "<p style='margin:2px 0'>Esto es lo nuevo en esta versión:</p>"))
        head.setTextFormat(Qt.TextFormat.RichText)
        head.setWordWrap(True)
        v.addWidget(head)
        tb = QTextBrowser()
        tb.setHtml(changelog_html(entries))
        v.addWidget(tb, 1)
        ok = QPushButton("¡Entendido!")
        ok.setObjectName("accent")
        ok.clicked.connect(dlg.accept)
        v.addWidget(ok, 0, Qt.AlignmentFlag.AlignRight)
        i18n.retranslate(dlg)
        dlg.exec()

    def show_shortcuts(self):
        rows = [("Archivos", [("F2", "Renombrar (canción o carpeta)"), ("Supr", "Eliminar (a la papelera)"),
                              ("Ctrl + C / Ctrl + X / Ctrl + V", "Copiar / cortar / pegar"),
                              ("F5", "Actualizar la carpeta"), ("Alt + ← / Alt + →", "Atrás / adelante"),
                              ("Alt + ↑", "Subir a la carpeta de arriba")]),
                ("Etiquetas", [("Ctrl + S", "Guardar los cambios"), ("Ctrl + F", "Buscar canción"),
                               ("Ctrl + Shift + C", "Copiar metadatos"), ("Ctrl + Shift + V", "Pegar metadatos")]),
                ("Reproducir", [("Enter / doble clic", "Reproducir la canción"), ("Espacio", "Pausa / seguir")]),
                ("Dos árboles", [("F6", "Enviar (mover) de «De» a «A»"), ("F7", "Copiar de «De» a «A»")]),
                ("Vista", [("Ctrl + rueda del ratón", "Agrandar o achicar las portadas"),
                           ("Arrastrar arriba/abajo", "Sombrear varias canciones o carpetas")])]
        dlg = QDialog(self)
        dlg.setWindowTitle(T("Atajos de teclado"))
        dlg.resize(560, 520)
        v = QVBoxLayout(dlg)
        tb = QTableWidget(0, 2)
        tb.horizontalHeader().setVisible(False)
        tb.verticalHeader().setVisible(False)
        tb.setShowGrid(False)
        tb.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tb.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        tb.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        tb.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for group, items in rows:
            r = tb.rowCount()
            tb.insertRow(r)
            gi = QTableWidgetItem(T(group).upper())
            f = gi.font()
            f.setBold(True)
            f.setPointSizeF(max(7.5, f.pointSizeF() - 1))
            gi.setFont(f)
            gi.setForeground(QBrush(self.palette().color(QPalette.ColorRole.PlaceholderText)))
            tb.setItem(r, 0, gi)
            for key, what in items:
                r = tb.rowCount()
                tb.insertRow(r)
                ki = QTableWidgetItem(key)
                kf = ki.font()
                kf.setBold(True)
                ki.setFont(kf)
                tb.setItem(r, 0, ki)
                tb.setItem(r, 1, QTableWidgetItem(T(what)))
        tb.verticalHeader().setDefaultSectionSize(30)
        v.addWidget(tb, 1)
        close = QPushButton(T("Cerrar"))
        close.clicked.connect(dlg.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        v.addLayout(row)
        dlg.exec()

    def show_welcome(self):
        """Recorrido corto para quien abre el programa por primera vez (también en Ayuda → Primeros pasos)."""
        pages = [
            ("folder", "Bienvenido a Music Manager",
             "Ordena, etiqueta y escucha tu música en un solo lugar.<br><br>A la <b>izquierda</b> están tus carpetas. "
             "«Música» ya aparece; con <b>Archivo → Agregar carpeta</b> sumas las tuyas (un disco externo, descargas…)."),
            ("edit", "Editar es seleccionar y escribir",
             "Haz clic en una canción (o en varias con Ctrl o Mayús) y cambia título, artista, álbum, portada o letra "
             "abajo y a la derecha.<br><br>Nada se toca en tus archivos hasta que pulses <b>Guardar (Ctrl+S)</b>. "
             "Mover nunca sobrescribe y borrar va a la papelera."),
            ("sparkle", "Herramientas que hacen el trabajo",
             "En <b>Herramientas</b>: rellenar etiquetas automáticamente, buscar portadas y letras, renombrar en lote, "
             "encontrar duplicados, convertir formatos y revisar la calidad real (espectrograma).<br><br>"
             "Si te equivocas al mover o renombrar: <b>Edición → Deshacer</b>."),
            ("note", "Y a escuchar",
             "Doble clic en una canción para reproducirla. El botón de ventanita separa el reproductor en su propia "
             "ventana; AvPág y RePág cambian de canción aunque estés en otro programa.<br><br>"
             "¿Algo falla? <b>Ayuda → Reportar un problema</b>. ¡Disfrútalo!"),
        ]
        d = QDialog(self)
        d.setWindowTitle(T("Primeros pasos"))
        d.setFixedSize(560, 380)
        v = QVBoxLayout(d)
        stack = QStackedWidget()
        for glyph, title, body in pages:
            w_ = QWidget()
            pv = QVBoxLayout(w_)
            pv.setContentsMargins(24, 14, 24, 6)
            ic = QLabel()
            ic.setPixmap(icons.vicon(glyph, self.palette().color(QPalette.ColorRole.Highlight)).pixmap(54, 54))
            ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tl = QLabel("<h2>" + T(title) + "</h2>")
            tl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bl = QLabel(T(body))
            bl.setWordWrap(True)
            bl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
            bl.setTextFormat(Qt.TextFormat.RichText)
            pv.addWidget(ic)
            pv.addWidget(tl)
            pv.addWidget(bl, 1)
            stack.addWidget(w_)
        v.addWidget(stack, 1)
        row = QHBoxLayout()
        dots = QLabel("")
        dots.setProperty("no_i18n", True)
        dots.setTextFormat(Qt.TextFormat.RichText)
        dots.setObjectName("welcomedots")
        _on = self.palette().color(QPalette.ColorRole.Highlight).name()
        _off = self.palette().color(QPalette.ColorRole.PlaceholderText).name()
        back = QPushButton(T("Atrás"))
        nxt = QPushButton("")
        nxt.setObjectName("accent")
        nxt.setDefault(True)
        skip = QPushButton(T("Saltar"))

        def upd():
            i = stack.currentIndex()
            # el mismo «●» para todos (con «○» el activo se veía más pequeño): el activo en el acento, el resto gris
            dots.setText('<span style="font-size:14px;">' + "&nbsp;&nbsp;".join(
                f'<span style="color:{_on if k == i else _off};">●</span>' for k in range(stack.count())) + "</span>")
            back.setEnabled(i > 0)
            nxt.setText(T("Empezar") if i == stack.count() - 1 else T("Siguiente"))

        def go(step):
            i = stack.currentIndex() + step
            if i >= stack.count():
                d.accept()
            else:
                stack.setCurrentIndex(max(0, i))
                upd()
        back.clicked.connect(lambda: go(-1))
        nxt.clicked.connect(lambda: go(1))
        skip.clicked.connect(d.reject)
        row.addWidget(skip)
        row.addStretch(1)
        row.addWidget(dots)
        row.addStretch(1)
        row.addWidget(back)
        row.addWidget(nxt)
        v.addLayout(row)
        upd()
        self.cfg.setValue("welcome_done", 1)
        d.exec()

    def report_problem(self):
        """Arma un informe (versión, Windows y los últimos errores anotados) que el usuario puede revisar, copiar y
        enviar por GitHub. No se envía nada solo: se muestra primero y lo manda la persona."""
        import platform
        tail = ""
        for pth in (error_log_path(), os.path.join(os.path.dirname(error_log_path()), "errores_menores.txt"),
                    os.path.join(os.path.dirname(error_log_path()), "bloqueos.txt")):
            try:
                with open(pth, encoding="utf-8", errors="replace") as fh:
                    txt = fh.read()[-1800:]
                if txt.strip():
                    tail += f"\n--- {os.path.basename(pth)} ---\n{txt}"
            except OSError:
                pass
        upd = ""
        last_chk = str(self.cfg.value("upd_last_check", "") or "")
        if last_chk:
            upd += f"\n{T('Última búsqueda de actualizaciones')}: {last_chk} → {self.cfg.value('upd_last_result', '')}"
            upd += " (" + (T("búsqueda automática activada") if int(self.cfg.value("auto_update", 1) or 0)
                           else T("búsqueda automática desactivada")) + ")"
        fail_log = str(self.cfg.value("upd_fail_log", "") or "")
        if fail_log:
            upd += f"\n--- {T('registro de la última actualización que no terminó')} (mm_setup.log) ---\n{fail_log[-1500:]}"
        # sin la carpeta personal ni el nombre de usuario de Windows
        tail = anonymize(tail) or "\n(" + T("sin errores anotados") + ")"
        body = (T("¿Qué estabas haciendo y qué pasó? (escríbelo aquí)") + "\n\n\n"
                f"Music Manager {APP_VERSION} · {platform.system()} {platform.release()} ({platform.version()})\n"
                + tail + anonymize(upd))
        d = QDialog(self)
        d.setWindowTitle(T("Reportar un problema"))
        d.resize(640, 520)
        v = QVBoxLayout(d)
        info = QLabel(T("Esto es lo que se enviará. Puedes editarlo o borrar lo que no quieras compartir (por ejemplo, "
                        "nombres de carpetas). Nada se envía solo: al pulsar «Abrir en GitHub» se abre la página con el "
                        "texto listo y tú lo publicas (hace falta una cuenta gratuita de GitHub). Si no tienes, usa "
                        "«Copiar» y mándalo por donde prefieras."))
        info.setWordWrap(True)
        info.setObjectName("dlgsub")
        v.addWidget(info)
        ed = QPlainTextEdit(body)
        v.addWidget(ed, 1)
        row = QHBoxLayout()
        cp = QPushButton(T("Copiar"))
        gh = QPushButton(T("Abrir en GitHub"))
        gh.setObjectName("accent")
        cl = QPushButton(T("Cerrar"))

        def copy():
            QApplication.clipboard().setText(ed.toPlainText())
            self.statusBar().showMessage(T("Informe copiado."))

        def open_gh():
            QApplication.clipboard().setText(ed.toPlainText())   # por si el texto es largo y la página lo corta
            q = urllib.parse.urlencode({"title": f"[{APP_VERSION}] ", "body": ed.toPlainText()[:5500]})
            QDesktopServices.openUrl(QUrl("https://github.com/PandxMax/MusicManager/issues/new?" + q))
        cp.clicked.connect(copy)
        gh.clicked.connect(open_gh)
        cl.clicked.connect(d.reject)
        row.addWidget(cp)
        row.addStretch(1)
        row.addWidget(gh)   # pie común: [auxiliares] … [principal][Cerrar]
        row.addWidget(cl)
        v.addLayout(row)
        d.exec()

    def open_error_log(self):
        p = error_log_path()
        if not os.path.exists(p) or os.path.getsize(p) == 0:
            QMessageBox.information(self, T("Registro de errores"), T("No se ha anotado ningún error. ¡Todo bien!"))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    def make_kofi_button(self, text):
        b = QToolButton()
        b.setObjectName("kofibtn")
        b.setText(T(text))
        b.setIcon(icons.vicon("kofi"))   # dibujado: sigue el tema y el color de acento como los demás iconos
        b.setIconSize(QSize(20, 20))
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(T("¿Te gusta Music Manager? Invítame un café en Ko-fi ☕ (ko-fi.com/pandxmax)"))
        b.clicked.connect(self.open_kofi)
        return b

    def open_kofi(self):
        try:
            import kofi_data
            url = kofi_data.KOFI_URL
        except Exception:
            url = "https://ko-fi.com/pandxmax"
        QDesktopServices.openUrl(QUrl(url))

    def show_about(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Acerca de Music Manager")
        dlg.resize(560, 560)
        v = QVBoxLayout(dlg)
        top = QHBoxLayout()
        pm = QLabel()
        pm.setPixmap(self.logo_pm.scaled(88, 88, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        top.addWidget(pm)
        t = QLabel(f"<h2 style='margin:0'>Music Manager</h2><p style='margin:2px 0'>{T('Versión')} <b>{APP_VERSION}</b></p>"
                   + T(i18n_more.ABOUT_ES) +
                   f"<p>{T('Creado por')} <b>PandxMax</b> · <a href='https://github.com/PandxMax/MusicManager'>github.com/PandxMax/MusicManager</a></p>")
        t.setTextFormat(Qt.TextFormat.RichText)
        t.setWordWrap(True)
        t.setOpenExternalLinks(True)
        top.addWidget(t, 1)
        v.addLayout(top)
        sup = QFrame()
        sup.setObjectName("card")
        sl = QHBoxLayout(sup)
        sl.setContentsMargins(14, 10, 10, 10)
        sup_t = QLabel(T("<b>¿Te gusta Music Manager?</b><br>Es gratis y lo hago en mi tiempo libre. Si te sirve, "
                         "puedes apoyarlo invitándome un café en Ko-fi."))
        sup_t.setWordWrap(True)
        sup_t.setTextFormat(Qt.TextFormat.RichText)
        sl.addWidget(sup_t, 1)
        sl.addWidget(self.make_kofi_button("Apoyar en Ko-fi"), 0, Qt.AlignmentFlag.AlignVCenter)
        v.addWidget(sup)
        log = QTextBrowser()
        log.setOpenExternalLinks(True)
        log.setHtml("<h3>📜 Historial de versiones</h3>" + changelog_html(CHANGELOG, APP_VERSION))
        v.addWidget(log, 1)
        ok = QPushButton("Cerrar")
        ok.clicked.connect(dlg.accept)
        v.addWidget(ok, 0, Qt.AlignmentFlag.AlignRight)
        dlg.exec()
