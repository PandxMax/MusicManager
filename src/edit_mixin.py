"""Editor de etiquetas: leer/mostrar los datos de la selección, cambios pendientes, guardar, portadas y datos técnicos.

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


class EditMixin:

    def copy_meta(self):
        """Copia las etiquetas (y la portada) de UNA canción para pegarlas luego en otras."""
        paths = self.selected_paths()
        if len(paths) != 1:
            self.statusBar().showMessage(T("Elige una sola canción para copiar sus metadatos."))
            return
        self.apply_form()
        p = paths[0]
        data = {k: self.val(p, k) for k, _ in FIELDS}
        pend = self.pending.get(p, {})
        cover = pend["_cover"] if "_cover" in pend else None
        if cover is None:
            try:
                cover = inspect_file(p).get("cover")
            except Exception:
                cover = None
        self.meta_clip = {"src": p, "tags": data, "cover": cover or None}
        self.statusBar().showMessage(T(f"Metadatos copiados de «{os.path.basename(p)}». Elige otras canciones y pulsa "
                                       f"Ctrl+Shift+V (o clic derecho → Pegar metadatos)."))

    def paste_meta(self):
        clip = getattr(self, "meta_clip", None)
        if not clip:
            self.statusBar().showMessage(T("Primero copia los metadatos de una canción (clic derecho → Copiar metadatos)."))
            return
        paths = [p for p in self.selected_paths() if p != clip["src"]] or self.selected_paths()
        if not paths:
            self.statusBar().showMessage(T("Selecciona las canciones donde quieres pegar los metadatos."))
            return
        self.apply_form()
        dlg = QDialog(self)
        dlg.setWindowTitle(T("Pegar metadatos"))
        dlg.resize(520, 520)
        v = QVBoxLayout(dlg)
        sub = QLabel(T(f"De «{os.path.basename(clip['src'])}» a {len(paths)} canción(es). Marca lo que quieres pegar:"))
        sub.setObjectName("dlgsub")
        sub.setWordWrap(True)
        v.addWidget(sub)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        checks = {}
        for i, (k, label) in enumerate(FIELDS):
            val = clip["tags"].get(k, "")
            c = QCheckBox(T(label))
            c.setChecked(bool(val) and k not in ("title", "tracknumber"))   # título y pista suelen ser distintos
            c.setEnabled(True)
            lv = QLabel(val or "—")
            lv.setObjectName("hint")
            lv.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(c, i, 0)
            grid.addWidget(lv, i, 1)
            checks[k] = c
        r = len(FIELDS)
        c_cov = QCheckBox(T("Portada"))
        c_cov.setChecked(bool(clip.get("cover")))
        c_cov.setEnabled(bool(clip.get("cover")))
        grid.addWidget(c_cov, r, 0)
        grid.addWidget(QLabel(T("sí") if clip.get("cover") else T("(la canción no tiene portada)")), r, 1)
        grid.setColumnStretch(1, 1)
        v.addLayout(grid)
        note = QLabel(T("Un campo vacío marcado también se pega (sirve para borrar ese dato en las otras)."))
        note.setObjectName("dlgsub")
        note.setWordWrap(True)
        v.addWidget(note)
        v.addStretch(1)
        row = QHBoxLayout()
        b_all = QPushButton(T("Marcar todo"))
        b_all.clicked.connect(lambda: [c.setChecked(True) for c in checks.values()])
        row.addWidget(b_all)
        row.addStretch(1)
        ok = QPushButton(T("📥 Pegar"))
        ok.setObjectName("accent")
        ok.clicked.connect(dlg.accept)
        cancel = QPushButton(T("Cancelar"))
        cancel.clicked.connect(dlg.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        v.addLayout(row)
        i18n.retranslate(dlg)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        keys = [k for k, c in checks.items() if c.isChecked()]
        for p in paths:
            ch = self.pending.setdefault(p, {})
            for k in keys:
                ch[k] = clip["tags"].get(k, "")
        if c_cov.isChecked() and clip.get("cover"):
            for p in paths:
                self.pending.setdefault(p, {})["_cover"] = clip["cover"]
        self.mark_items()
        self.on_select()
        self.statusBar().showMessage(T(f"Metadatos pegados en {len(paths)} canción(es) (en naranja). Pulsa Ctrl+S para guardar."))

    # ---------------------------------------------------- Metadatos y panel
    def tags_of(self, p):
        if p not in self.tags_cache:
            self.tags_cache[p] = read_tags(p)
        return self.tags_cache[p]

    def val(self, p, k):
        ch = self.pending.get(p)
        if ch and k in ch:   # lo pendiente manda (y no hace falta leer el archivo)
            return ch[k]
        return self.tags_of(p).get(k, "")

    def on_lyrics_edit(self):
        if not self._loading:
            self.lyrics_edited = True
            self.update_dirty()

    def update_dirty(self):
        """Muestra el botón «Guardar» sobre la portada solo si la selección actual tiene cambios."""
        try:
            d = bool(self.edited or self.lyrics_edited or any(self.pending.get(p) for p in self.cur_paths))
            self.save_btn.setEnabled(d)
        except AttributeError:
            pass

    def yes_no_save(self, n=0):
        """«¿Desea guardar los cambios?» con solo Sí / No. Devuelve True si responde Sí.
        n: cuántas canciones tienen cambios (se muestra, porque «No» los descarta todos)."""
        mb = QMessageBox(self)
        mb.setIcon(QMessageBox.Icon.Question)
        mb.setWindowTitle("Cambios sin guardar")
        mb.setText("¿Desea guardar los cambios?")
        if n:
            mb.setInformativeText(T(f"{n} canción(es) con cambios sin guardar (en naranja). Si responde «No», se descartan."))
        yes = mb.addButton("Sí", QMessageBox.ButtonRole.YesRole)
        mb.addButton("No", QMessageBox.ButtonRole.NoRole)
        mb.setDefaultButton(yes)
        mb.exec()
        return mb.clickedButton() is yes

    def ask_unsaved(self, paths=None):
        """Pregunta qué hacer con los cambios sin guardar. Devuelve False si el usuario quiere quedarse."""
        self.apply_form()
        ps = [p for p in (paths if paths is not None else self.pending) if self.pending.get(p)]
        if not ps:
            return True
        if self.yes_no_save(len(ps)):
            self.save_all()
        else:
            for p in ps:
                self.pending.pop(p, None)
                self.chosen.discard(p)
                self.meta.pop(p, None)
            self.mark_items()
        return True

    def on_select(self):
        self.sel_timer.stop()
        new_paths = self.selected_paths()
        # Los cambios pendientes (en naranja) se conservan al cambiar de selección: ya no se pregunta «¿Desea
        # guardar?» cada vez (y responder «No» ya no tira lo hecho en otras canciones). Se guardan con «Guardar» /
        # Ctrl+S; al cambiar de carpeta o al cerrar el programa sí se pregunta.
        same = bool(self.cur_paths) and set(new_paths) == set(self.cur_paths)
        keep, keep_lyrics = set(), False
        if same:
            # la misma selección (la lista se recargó sola mientras escribías): lo que estás escribiendo no se toca
            keep, keep_lyrics = set(self.edited), self.lyrics_edited
        else:
            if (self.edited or self.lyrics_edited) and self.cur_paths:
                self.apply_form()  # no pierdas lo que escribiste al cambiar de canción
            self.edited.clear()
            self.lyrics_edited = False
        paths = new_paths
        self.cur_paths = paths
        # sin leer todavía (lo pendiente solo cuenta si ya trae todos los campos)
        uncached = sum(1 for p in paths if p not in self.tags_cache
                       and not all(k in self.pending.get(p, {}) for k in self.inputs))
        big = len(paths) > 1 and uncached > 12   # muchas sin leer todavía: no se traba leyendo todas
        key = tuple(paths)
        if key != getattr(self, "_sel_key", None):
            self._sel_key, self._sel_tries = key, 0
        if big and self._sel_tries < 6:
            self._sel_tries += 1
            self._sel_retry.start()   # se vuelve a intentar cuando las miniaturas hayan leído las etiquetas
        old_multi = getattr(self, "_multi_keys", set())
        multi_keys = set()   # campos con «‹varios valores›»: vacíos a propósito, al guardar no se escriben
        for k, le in self.inputs.items():
            if k in keep:
                if k in old_multi:
                    multi_keys.add(k)
                continue
            if big:
                if le.text():
                    le.setText("")
                le.setPlaceholderText("‹varios valores›")
                le.setEnabled(True)
                multi_keys.add(k)
                continue
            vs = {self.val(p, k) for p in paths}
            multi = len(vs) > 1
            if multi:
                multi_keys.add(k)
            txt = "" if multi or not vs else next(iter(vs))
            if le.text() != txt or not same:
                le.setText(txt)
                le.setCursorPosition(0)   # que se vea el principio del texto, no el final
            le.setPlaceholderText("‹varios valores›" if multi else ("" if paths else "—"))
            le.setEnabled(bool(paths))
        self._multi_keys = multi_keys
        self.update_clear_actions()
        self.fill_tech(paths)
        dirs = {os.path.dirname(p) for p in paths}
        self.dir_le.setText(next(iter(dirs)) if len(dirs) == 1 else ("‹varios›" if dirs else ""))
        self.dir_le.setCursorPosition(0)
        typed = self.lyrics.toPlainText() if keep_lyrics else None
        if keep_lyrics:
            cur_pos = self.lyrics.textCursor().position()
        self.show_current(self.current_path(), len(paths))
        if keep_lyrics and len(paths) == 1:   # la letra que estabas escribiendo sigue igual
            if self.lyrics.toPlainText() != typed:
                self._loading = True
                self.lyrics.setPlainText(typed)
                c = self.lyrics.textCursor()
                c.setPosition(min(cur_pos, len(typed)))
                self.lyrics.setTextCursor(c)
                self._loading = False
            self.lyrics_edited = True
        self.update_suggestions()
        self.update_dirty()

    def update_clear_actions(self):
        """Botón ✕ dentro de los campos con «‹varios valores›»: la única forma de vaciar ese dato en todas a la vez
        (dejar el campo en blanco no borra nada: así escribir y borrar una letra no deja 1500 canciones sin título)."""
        acts = getattr(self, "_clear_acts", None)
        if acts is None:
            acts = self._clear_acts = {}
            for k, le in self.inputs.items():
                a = QAction(icons.vicon("close"), "", le)
                a.triggered.connect(lambda _=False, key=k: self.clear_field_all(key))
                le.addAction(a, QLineEdit.ActionPosition.TrailingPosition)
                a.setVisible(False)
                acts[k] = a
        n = len(self.cur_paths)
        multi = getattr(self, "_multi_keys", set())
        for k, a in acts.items():
            on = n > 1 and k in multi
            a.setVisible(on)
            if on:
                a.setToolTip(T(f"Vaciar este campo en las {n} canciones seleccionadas"))

    def clear_field_all(self, key):
        """Vacía a propósito un campo en todas las canciones seleccionadas (pendiente de guardar)."""
        paths = list(self.cur_paths)
        if not paths:
            return
        name = dict(FIELDS).get(key, key)
        q = QMessageBox.question(self, T("Vaciar campo"), T(
            f"¿Borrar «{name}» en las {len(paths)} canciones seleccionadas?\n\n"
            f"Queda pendiente (en naranja) hasta que pulses «Guardar»."))
        if q != QMessageBox.StandardButton.Yes:
            return
        self.edited.discard(key)
        self.apply_form()
        for p in paths:
            self.pending.setdefault(p, {})[key] = ""
        le = self.inputs.get(key)
        if le is not None:
            le.setText("")
        self.mark_items()
        self.on_select()
        self.statusBar().showMessage(T(f"«{name}» vaciado en {len(paths)} canción(es) (pendiente de guardar, en naranja)."))

    def fill_tech(self, paths):
        icons_ = {"codec": "🎵", "enc": "🧩", "tag": "🏷", "bitrate": "⚡", "freq": "🔊", "dur": "⏱", "mode": "⚙",
                  "size": "💾", "ch": "🎧", "key": "🎹"}
        names = {"codec": "Formato", "enc": "Códec", "tag": "Etiqueta", "bitrate": "Bitrate", "freq": "Frecuencia",
                 "dur": "Duración", "mode": "Modo", "size": "Tamaño", "ch": "Canales", "key": "Tonalidad"}
        if not paths:
            for k, chip in self.tech.items():
                self._chip_multi(chip, False)
                chip.set_full(f"{icons_[k]} —", T(names[k]))
            return
        if len(paths) == 1:
            infos = [tech_info(paths[0])]
        else:   # varias: usa lo que ya está en memoria y lee como mucho unas pocas más (no traba la ventana)
            infos, budget = [], 12
            for p in paths[:400]:
                i = tech_cached(p)
                if i is None and budget > 0:
                    budget -= 1
                    i = tech_info(p)
                if i is not None:
                    infos.append(i)
            infos = infos or [tech_info(paths[0])]
        for k, chip in self.tech.items():
            if k == "key":
                continue
            vs = {i.get(k, "—") or "—" for i in infos}
            v = T(next(iter(vs))) if len(vs) == 1 else self._varios()
            self._chip_multi(chip, len(vs) > 1)
            tip = infos[0].get("enc_full", "") if (k == "enc" and len(infos) == 1) else ""
            chip.set_full(f"{icons_[k]} {v}", f"{T(names[k])}: {tip or v}")
        self.fill_key(paths)

    def set_lyr_status(self, text):
        """F1-11: estado de la letra con un icono dibujado gris de 14 px delante (✔ / ✘ / ✎ ya no son letras)."""
        self._lyr_raw = text   # en español: set_language lo vuelve a poner al cambiar de idioma (la etiqueta lleva no_i18n)
        kind = {"✔": "check", "✘": "close", "✎": "edit"}.get(text[:1]) if text else None
        # se traduce la frase entera (con su símbolo, como hasta ahora) y luego se quita el símbolo del principio
        shown = T(text) if text else ""
        if kind and shown[:1] == text[:1]:
            shown = shown[1:].lstrip()
        lbl = self.lyr_status
        lbl.setProperty("no_i18n", True)   # ya va traducida (y sin el símbolo no casaría con su fila)
        lbl.setText(shown)
        ic = getattr(self, "lyr_status_ic", None)
        if ic is not None:
            if kind:
                col = QApplication.palette().color(QPalette.ColorRole.PlaceholderText)
                ic.setPixmap(icons.vicon(kind, col.name()).pixmap(14, 14))
            ic.setVisible(bool(kind))

    @staticmethod
    def _varios():
        """F1-12: «varios» de los chips, ya en el idioma actual. Sin fila en i18n_more a propósito: una fila suelta
        «varios» la aplicaría el gancho global a cualquier etiqueta que dijera exactamente eso."""
        return {"en": "multiple", "ru": "разные"}.get(i18n.CUR, "varios")

    @staticmethod
    def _chip_multi(chip, on):
        """F1-12: «varios» (selección con valores distintos) en cursiva gris, igual que en los campos."""
        if bool(chip.property("multi")) != on:
            chip.setProperty("multi", on)
            chip.style().unpolish(chip)
            chip.style().polish(chip)

    def fill_key(self, paths):
        """Tonalidad: de la etiqueta si la tiene; si no, se estima analizando el audio (solo con una canción)."""
        import keydetect
        chip = self.tech["key"]
        self._chip_multi(chip, len(paths) > 1)
        if len(paths) != 1:
            chip.set_full("🎹 " + self._varios() if len(paths) > 1 else "🎹 —", T("Tonalidad"))
            return
        p = paths[0]
        tag = keydetect.read_tag(p)
        if tag:
            parsed = keydetect.parse_tag(tag)
            if parsed:
                short, long_ = keydetect.describe(*parsed)
                chip.set_full(f"🎹 {short}", f"{T('Tonalidad')}: {T(long_)} ({T('de la etiqueta')})")
            else:
                chip.set_full(f"🎹 {tag}", f"{T('Tonalidad')}: {tag} ({T('de la etiqueta')})")
            return
        try:
            key = (p, os.path.getmtime(p))
        except OSError:
            key = (p, 0)
        if key in self.key_cache:
            self.show_key(p, *self.key_cache[key])
            return
        chip.set_full("🎹 …", T("Calculando la tonalidad…"))
        w = KeyWorker(p)
        w.done.connect(lambda path, pc, mi, conf, key=key: self.on_key(key, path, pc, mi, conf))
        w.finished.connect(lambda w=w: self._key_workers.discard(w))
        if not hasattr(self, "_key_workers"):
            self._key_workers = set()
        self._key_workers.add(w)
        w.start()

    def on_key(self, key, path, pc, minor, conf):
        self.key_cache[key] = (pc, minor, conf)
        if self.cur_paths == [path]:
            self.show_key(path, pc, minor, conf)

    def show_key(self, path, pc, minor, conf):
        import keydetect
        chip = self.tech["key"]
        if pc < 0:
            chip.set_full("🎹 —", T("No se pudo calcular la tonalidad"))
            return
        short, long_ = keydetect.describe(pc, minor)
        sure = "" if conf >= 0.5 else " ?"
        chip.set_full(f"🎹 {short}{sure}", f"{T('Tonalidad')}: {T(long_)} · {T('estimada analizando el audio (puede fallar)')}")

    def show_current(self, path, n):
        self._loading = True
        if not path:
            self._cover_src = None
            self.cover_lbl.clear()
            self.cover_lbl.setText("Selecciona una canción")
            self.info_lbl.setText("")
            self.info_lbl.hide()   # vacía se veía como un cuadradito gris suelto bajo la portada
            self.status_lbl.setText("")
            self.lyrics.setPlainText("")
            self.lyrics.setEnabled(False)
            self.lyrics.setPlaceholderText("")
            self.set_lyr_status("")
            self._loading = False
            return
        d = inspect_file(path)
        pend = self.pending.get(path, {})
        data, has_cover, note = d["cover"], d["cover"] is not None, ""
        if "_cover" in pend:
            data, has_cover, note = (pend["_cover"] or None), bool(pend["_cover"]), "Portada nueva (pendiente de guardar)"
        elif data is None:
            fi = find_folder_image(os.path.dirname(path))
            if fi:
                try:
                    with open(fi, "rb") as fh:
                        data = fh.read()
                    note = "Mostrando la imagen de la carpeta"
                except OSError:
                    data = None
        pm = QPixmap()
        if data and pm.loadFromData(data):
            self._cover_src = pm
            self.show_cover_pm()
        else:
            self._cover_src = None
            self.cover_lbl.clear()
            self.cover_lbl.setText("Sin portada")
        lyr = pend["lyrics"] if "lyrics" in pend else d["lyrics"]
        has_l = bool(lyr.strip())
        if n == 1:
            self.lyrics.setEnabled(True)
            self.lyrics.setPlaceholderText("Escribe o pega la letra aquí…")
            self.lyrics.setPlainText(lyr)
            if "lyrics" in pend:
                self.set_lyr_status("✎ Letra nueva (pendiente de guardar): revísala antes de guardar")
            else:
                self.set_lyr_status(("✔ Esta canción ya tiene letra" + (" ⏱ sincronizada (con minutos)" if is_lrc(lyr) else ""))
                                    if has_l else "✘ Esta canción no tiene letra")
        else:
            self.lyrics.setEnabled(False)
            self.lyrics.setPlainText("")
            self.lyrics.setPlaceholderText("Selecciona UNA sola canción para ver o editar su letra.")
            self.set_lyr_status("")
        dims = f"Portada: {pm.width()}×{pm.height()} px · {len(data) // 1024} KB" if data and not pm.isNull() else ""
        if data and not pm.isNull():
            kind = "PNG" if data[:4] == b"\x89PNG" else ("JPEG" if data[:2] == b"\xff\xd8" else "IMG")
            self.info_lbl.setText(f"{kind} · {pm.width()}×{pm.height()} px · {len(data) // 1024} KB")
        else:
            self.info_lbl.setText("")
        self.info_lbl.setVisible(bool(self.info_lbl.text()))
        self.info_lbl.setToolTip(note)
        self.info_lbl.setStyleSheet("color:#E67E00" if "pendiente" in note else "")
        yes = '<span style="color:#2ecc71">✔ sí</span>'
        no = '<span style="color:#e74c3c">✘ no</span>'
        g = html.escape(self.val(path, "genre")) or "—"
        extra = f"<br><i>(+{n - 1} seleccionadas más)</i>" if n > 1 else ""
        self.status_lbl.setText(f"🖼 Portada: {yes if has_cover else no} &nbsp; 📝 Letra: {yes if has_l else no}"
                                f"<br>🎼 Género: <b>{g}</b>{extra}")
        self._loading = False

    def apply_form(self):
        paths = self.cur_paths
        if not paths:
            return
        multi = getattr(self, "_multi_keys", set())
        for k in list(self.edited):
            v = self.inputs[k].text().strip()
            if not v and k in multi:
                # campo «‹varios valores›» que quedó en blanco (p. ej. escribir y borrar una letra): no se toca nada.
                # Para vaciarlo en todas a propósito está el botón ✕ del campo.
                # Si antes ya se puso un valor común (pendiente en todas), el campo lo vuelve a mostrar: así lo que
                # se ve es lo que se va a guardar.
                vs = {self.pending[p][k] for p in paths if k in self.pending.get(p, {})}
                if len(vs) == 1 and all(k in self.pending.get(p, {}) for p in paths):
                    self.inputs[k].setText(next(iter(vs)))
                    self.inputs[k].setCursorPosition(0)
                continue
            for p in paths:
                self.pending.setdefault(p, {})[k] = v
        if self.lyrics_edited and len(paths) == 1:
            self.pending.setdefault(paths[0], {})["lyrics"] = self.lyrics.toPlainText()
        if self.edited or self.lyrics_edited:
            self.statusBar().showMessage("Cambios aplicados (pendientes de guardar, en naranja).")
        self.edited.clear()
        self.lyrics_edited = False
        self.mark_items()

    def set_cover(self):
        if not self.cur_paths:
            return
        f, _ = QFileDialog.getOpenFileName(self, "Elegir imagen de portada", "",
                                           "Imágenes (*.jpg *.jpeg *.png *.webp *.bmp)")
        if not f:
            return
        try:
            with open(f, "rb") as fh:
                data = prepare_cover(fh.read(), self.cover_side())
        except OSError as e:
            QMessageBox.warning(self, "Error", str(e))
            return
        if data is None:
            QMessageBox.warning(self, "Imagen no válida", "No se pudo leer esa imagen.")
            return
        self.apply_form()
        for p in self.cur_paths:
            self.pending.setdefault(p, {})["_cover"] = data
        self.mark_items()
        self.show_current(self.current_path(), len(self.cur_paths))

    def cover_search_busy(self):
        """True si todavía hay una búsqueda de portadas en marcha (o eligiendo entre sus opciones)."""
        w = getattr(self, "cov_worker", None)
        return bool((w is not None and w.isRunning()) or getattr(self, "cov_busy", False)
                    or (getattr(self, "cov_queue", None) and not getattr(self, "cov_reported", True)))

    def auto_cover(self):
        paths = list(self.cur_paths)
        if not paths:
            QMessageBox.information(self, "Portada automática", "Selecciona una o varias canciones primero.")
            return
        if self.cover_search_busy():
            # una segunda búsqueda a la vez mezclaba portadas de un álbum en otro (o cerraba el programa)
            self.statusBar().showMessage(T("Ya se están buscando portadas: espera a que termine esa búsqueda."))
            return
        self.apply_form()
        if len(paths) >= 12:   # leer la portada de cientos de archivos: en segundo plano
            has = {p: bool(r) for p, r, e in self.run_batch(T("Revisando portadas…"), paths,
                                                            lambda p: bool(self.cover_data_of(p)))}
            todo = [p for p in paths if not has.get(p)]
        else:
            todo = [p for p in paths if not self.cover_data_of(p)]
        if not todo and len(paths) == 1:
            q = QMessageBox.question(self, "Ya tiene portada", "Esta canción ya tiene portada. ¿Buscar otras opciones de mejor calidad en internet?")
            if q == QMessageBox.StandardButton.Yes:
                todo = paths
        if not todo:
            self.statusBar().showMessage("Todas las canciones seleccionadas ya tienen portada.")
            return
        groups, order = {}, []
        for p in todo:  # canciones del mismo álbum comparten la elección
            artist, album = self.val(p, "artist"), self.val(p, "album")
            title = self.val(p, "title") or os.path.splitext(os.path.basename(p))[0]
            key = (CoverWorker.norm(artist), CoverWorker.norm(album) or p)
            if key not in groups:
                groups[key] = {"paths": [], "q": (artist, title, album)}
                order.append(key)
            groups[key]["paths"].append(p)
        self.cov_groups = [groups[k] for k in order]
        self.cov_ok, self.cov_total, self.cov_fail = 0, len(todo), []
        self.cov_queue, self.cov_busy, self.cov_wdone, self.cov_first, self.cov_reported = [], False, False, False, False
        self.statusBar().showMessage(f"Buscando opciones de portada para {len(self.cov_groups)} álbum(es) en iTunes, Deezer y SoundCloud…")
        self._cov_gen = getattr(self, "_cov_gen", 0) + 1
        gen = self._cov_gen
        self.cov_worker = CoverWorker([g["q"] for g in self.cov_groups], 1200)
        # cada búsqueda lleva su número: lo que llegue de una búsqueda vieja se descarta
        self.cov_worker.group_done.connect(lambda i, cands, g=gen: self.cov_group_done(i, cands, g))
        self.cov_worker.finished_all.connect(lambda g=gen: self.cov_finished(g))
        self.cov_worker.start()

    def cov_group_done(self, i, cands, gen=None):
        if gen is not None and gen != getattr(self, "_cov_gen", 0):
            return
        if not (0 <= i < len(self.cov_groups)):
            return
        self.cov_queue.append((i, cands))
        self.cov_pump()

    def cov_finished(self, gen=None):
        if gen is not None and gen != getattr(self, "_cov_gen", 0):
            return
        self.cov_wdone = True
        self.cov_pump()

    def cov_pump(self):
        if self.cov_busy:
            return
        self.cov_busy = True
        try:
            while self.cov_queue:
                i, cands = self.cov_queue.pop(0)
                g = self.cov_groups[i]
                if not cands:
                    self.cov_fail.append(g["paths"][0])
                    continue
                data = None
                if self.cov_first:
                    data = cands[0]["data"]
                else:
                    art, title, album = g["q"]
                    name = f"{art} - {album or title}" if art else (album or title)
                    dlg = CoverChooser(self, name, cands, len(self.cov_groups) - i - 1)
                    i18n.retranslate(dlg)
                    if dlg.exec():
                        data = dlg.choice
                        self.cov_first = dlg.take_first
                if data:
                    d = prepare_cover(data, self.cover_side())
                    if d:
                        for p in g["paths"]:
                            self.pending.setdefault(p, {})["_cover"] = d
                        self.cov_ok += len(g["paths"])
                        self.mark_items()
                        cp = self.current_path()
                        if cp and cp in g["paths"]:
                            self.show_current(cp, len(self.cur_paths))
            done = self.cov_wdone and not self.cov_queue and not self.cov_reported
        finally:
            self.cov_busy = False
        if done:
            self.cov_reported = True
            self.auto_cover_done()

    def auto_cover_done(self):
        self.statusBar().showMessage(
            f"Portada puesta en {self.cov_ok} de {self.cov_total} canciones (en naranja). Revísalas y pulsa «Guardar».")
        if self.cov_fail:  # solo si no apareció ni una opción se ofrece Google Imágenes
            n = len(self.cov_fail)
            p = self.cov_fail[0]
            name = (self.val(p, "artist") + " - " if self.val(p, "artist") else "") + (
                self.val(p, "title") or os.path.splitext(os.path.basename(p))[0])
            extra = "" if n == 1 else f"\n\n(Faltan {n} álbumes; te abro el primero. Para los demás, usa clic derecho en la portada → «Buscar en Google Imágenes».)"
            q = QMessageBox.question(self, "Portada no encontrada",
                                     f"No encontré ninguna opción de portada para «{name}».\n\n¿Buscarla en Google Imágenes? "
                                     f"Copia la imagen que te guste (clic derecho → Copiar imagen) y el programa te ofrecerá ponerla.{extra}")
            if q == QMessageBox.StandardButton.Yes:
                self.google_cover(p)

    def google_cover(self, path=None):
        path = path or self.current_path()
        if not path:
            return
        artist = self.val(path, "artist")
        title = self.val(path, "title") or os.path.splitext(os.path.basename(path))[0]
        q = quote_plus(f"{artist} {title} portada".strip())
        QDesktopServices.openUrl(QUrl(f"https://www.google.com/search?tbm=isch&q={q}"))
        self._await_cover = path
        cb = QApplication.clipboard()
        try:
            cb.dataChanged.disconnect(self.on_clip_for_cover)
        except TypeError:
            pass
        cb.dataChanged.connect(self.on_clip_for_cover)
        self.statusBar().showMessage("En el navegador: abre la imagen, clic derecho → «Copiar imagen». Aquí te ofreceré ponerla.")

    def on_clip_for_cover(self):
        path = getattr(self, "_await_cover", None)
        cb = QApplication.clipboard()
        img = cb.image()
        if not path or img.isNull() or min(img.width(), img.height()) < 100:
            return
        self._await_cover = None
        try:
            cb.dataChanged.disconnect(self.on_clip_for_cover)
        except TypeError:
            pass
        q = QMessageBox.question(self, "Poner portada", f"Copiaste una imagen de {img.width()}×{img.height()} px.\n\n"
                                 f"¿Ponerla como portada de «{os.path.basename(path)}»?")
        if q != QMessageBox.StandardButton.Yes:
            return
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG" if img.hasAlphaChannel() else "JPG", 92)
        data = prepare_cover(bytes(ba), self.cover_side())
        if data is None:
            return
        self.apply_form()
        self.pending.setdefault(path, {})["_cover"] = data
        self.mark_items()
        if self.current_path() == path:
            self.show_current(path, len(self.cur_paths))
        self.statusBar().showMessage("Portada puesta (pendiente de guardar, en naranja).")

    def apply_cover_bytes(self, paths, data):
        """Pone esta portada (ya preparada) en las canciones indicadas, pendiente de guardar."""
        self.apply_form()
        for p in paths:
            self.pending.setdefault(p, {})["_cover"] = data
        self.mark_items()
        cur = self.current_path()
        if cur in paths:
            self.show_current(cur, len(self.cur_paths))
        self.statusBar().showMessage("Portada puesta (pendiente de guardar, en naranja).")

    def open_upscale(self):
        import upscale
        p = self.current_path()
        data = self.cover_data_of(p) if p else None
        if not data:
            QMessageBox.information(self, "Mejorar calidad con IA", "Esta canción no tiene portada.")
            return
        # la primera es SIEMPRE la canción de la que sale la portada: con la casilla «usar en las N» desmarcada,
        # la portada mejorada va solo a esa (antes podía ir a otra de la selección)
        paths = [p] + [x for x in self.cur_paths if x != p]
        dlg = upscale.UpscaleDialog(self, paths, data)
        i18n.retranslate(dlg)
        dlg.show()
        self._upscale = dlg

    def remove_cover(self):
        if not self.cur_paths:
            return
        self.apply_form()
        for p in self.cur_paths:
            self.pending.setdefault(p, {})["_cover"] = b""
        self.mark_items()
        self.show_current(self.current_path(), len(self.cur_paths))

    def save_all(self):
        # Mientras se guardan muchos archivos en segundo plano la ventana sigue procesando eventos: un segundo
        # «Guardar» (atajo, botón o el aviso de cambios pendientes) guardaba lo mismo otra vez y el primero
        # luego daba un error por cada archivo. Ahora se ignora mientras hay un guardado en curso.
        if getattr(self, "_saving", False):
            return
        self._saving = True
        try:
            self._save_all()
        finally:
            self._saving = False

    def _save_all(self):
        self.apply_form()
        if not self.pending:
            self.statusBar().showMessage("No hay cambios pendientes.")
            return
        held = self.release_if(list(self.pending), keep=True)   # la que suena se suelta un momento y luego sigue
        errors, ok, skipped = [], 0, set()
        saved_paths = []
        save_lrc = bool(int(self.cfg.value("save_lrc_v2", 0) or 0))

        import tagundo
        undo = tagundo.begin(f"Guardar etiquetas de {len(self.pending)} canción(es)")
        self.clear_redo()

        def write_one(item):
            path, ch = item
            undo.add(path)   # cómo estaban, para poder deshacerlo con Ctrl+Z
            sk = set()
            easy = {k: v for k, v in ch.items() if k in EASY_KEYS or k in MB_KEYS}
            if easy:
                sk |= set(write_tags(path, easy))
            if "lyrics" in ch or "_cover" in ch:
                write_extra(path, ch.get("lyrics"), ch.get("_cover"))
            if ch.get("lyrics") and is_lrc(ch["lyrics"]) and save_lrc:
                try:  # archivo .lrc junto a la canción: lo leen casi todos los reproductores
                    with open(os.path.splitext(path)[0] + ".lrc", "w", encoding="utf-8") as fh:
                        fh.write(ch["lyrics"])
                except OSError:
                    pass
            return sk

        # copias: el hilo trabaja con lo que había al pulsar «Guardar»; si algo cambia mientras tanto, no se pierde
        todo = [(p, dict(ch)) for p, ch in list(self.pending.items())]
        if len(todo) >= 6:   # muchos archivos: en segundo plano, con barra de progreso (la ventana no se congela)
            try:
                self.thumbs.request(self.gen, [])
            except Exception:
                note_quiet()
            results = self.run_batch(f"Guardando {len(todo)} archivos…", todo, write_one)
        else:
            results = []
            for item in todo:
                try:
                    results.append((item, write_one(item), None))
                except Exception as e:
                    results.append((item, None, e))
        for (path, ch), sk, err in results:
            try:
                if err is not None:
                    raise err
                skipped |= sk or set()
                ok += 1
                saved_paths.append(path)
                cur = self.pending.get(path)
                if cur is not None:   # se quita solo lo guardado (lo que cambió mientras tanto sigue pendiente)
                    for k_, v_ in ch.items():
                        if k_ in cur and cur[k_] == v_:
                            del cur[k_]
                    if not cur:
                        self.pending.pop(path, None)
                self.meta.pop(path, None)
                self.tags_cache.pop(path, None)
                TECH_MEM.pop(path, None)
                self.suggestions.pop(path, None)
                self.chosen.discard(path)
            except Exception as e:
                errors.append(f"{os.path.basename(path)}: {e}")
        tagundo.discard_if_empty(undo)
        if undo.failed_names():   # no se pudo guardar la copia para deshacer de alguna canción
            errors.append(T("No se pudo guardar la copia para deshacer (Ctrl+Z) de: ") + ", ".join(undo.failed_names()[:5]))
        self.resume_after_file(held)   # la canción que sonaba vuelve en el mismo punto (con su título nuevo)
        try:
            self.lib_forget_tags(saved_paths)   # la biblioteca del reproductor olvida las etiquetas viejas
        except Exception:
            note_quiet()
        saved_with_cover = [p for p in saved_paths if os.path.exists(p)]
        self.offer_m4a_rename(saved_with_cover)
        self.refresh_shell([p for p in saved_paths])
        self.load_folder(self.current_dir)
        msg = f"{ok} archivo(s) guardado(s)."
        if skipped:
            msg += f" Campos no soportados por algún formato: {', '.join(sorted(skipped))}."
        self.statusBar().showMessage(msg)
        if ok:
            try:
                import navidrome
                navidrome.scan_in_background(self)   # si está activado: Navidrome relee la biblioteca
            except Exception:
                note_quiet()
        if errors:
            QMessageBox.warning(self, "Errores al guardar", "\n".join(errors))

    def refresh_shell(self, paths):
        """Avisa al Explorador de Windows de que los archivos cambiaron (así refresca icono y portada)."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            sh = ctypes.windll.shell32
            # SHCNF_PATHW (0x0005) | SHCNF_FLUSHNOWAIT (0x3000): antes se usaba SHCNF_FLUSH, que espera a que el
            # Explorador procese cada aviso; con 1500 archivos la ventana se quedaba congelada un buen rato
            flags = 0x0005 | 0x3000
            paths = list(paths)
            if len(paths) <= 50:
                for p in paths:
                    sh.SHChangeNotify(0x00002000, flags, ctypes.c_wchar_p(os.path.normpath(p)), None)   # UPDATEITEM
            dirs = []   # muchas: un solo aviso por carpeta distinta
            for p in paths:
                d = os.path.normpath(os.path.dirname(p))
                if d not in dirs:
                    dirs.append(d)
            for d in dirs:
                sh.SHChangeNotify(0x00001000, flags, ctypes.c_wchar_p(d), None)                           # UPDATEDIR
        except Exception:
            note_quiet()

    def offer_m4a_rename(self, paths):
        """Windows no saca la portada de los .mp4: renombrarlos a .m4a (mismo archivo) hace que sí la muestre."""
        mp4 = [p for p in paths if p.lower().endswith(".mp4") and inspect_file(p).get("cover")]
        if not mp4:
            return
        ans = QMessageBox.question(
            self, "Portada en el Explorador",
            f"{len(mp4)} archivo(s) son .mp4 y Windows no muestra la portada de esos.\n\n"
            "¿Renombrarlos a .m4a? Es el mismo archivo (mismo audio); solo cambia la extensión y así el "
            "Explorador sí enseña la imagen.")
        if ans != QMessageBox.StandardButton.Yes:
            return
        mapping, held = {}, None
        for p in mp4:
            new = os.path.splitext(p)[0] + ".m4a"
            if os.path.exists(new):
                continue
            try:
                h = self.release_if([p], keep=True)
                held = held or h
                os.rename(p, new)
                mapping[p] = new
            except OSError:
                pass
        self.resume_after_file(held, mapping)
        if not mapping:
            return
        for lst in list(self.pl_lists.values()) + [self.playlist]:   # en el sitio, para no romper la lista activa
            lst[:] = [mapping.get(x, x) for x in lst]
        if self.playing_path in mapping:
            self.playing_path = mapping[self.playing_path]
        for old, new in mapping.items():
            self.retarget(old, new)   # lo pendiente, las sugerencias y lo elegido siguen con el archivo
            self.meta.pop(new, None)
            self.tags_cache.pop(new, None)
            TECH_MEM.pop(old, None)
        self.retarget_tag_undo(mapping)
        self.refresh_shell(list(mapping.values()))

    def retarget_tag_undo(self, mapping):
        """Las copias para deshacer (Ctrl+Z) de las etiquetas están apuntadas con la ruta vieja: tras renombrar
        .mp4 → .m4a se pasan a la nueva, así Ctrl+Z sigue deshaciendo ese «Guardar» (antes fallaba con
        «ya no está en su sitio»)."""
        try:
            import tagundo
            with tagundo._lock:
                for g in tagundo._groups:
                    with g._lk:
                        for old, new in mapping.items():
                            if old in g.items and new not in g.items:
                                g.items[new] = g.items.pop(old)
        except Exception:
            note_quiet()

    def resize_covers(self, side):
        """Cuadradas (1000×1000, 600×600…): se reducen solas. Las que no son cuadradas (700×1200…): se abre una
        ventanita para elegir qué parte recortar en cuadrado."""
        if not self.cur_paths:
            QMessageBox.information(self, "Redimensionar", "Selecciona una o varias canciones.")
            return
        import covercrop
        self.apply_form()
        paths = list(self.cur_paths)
        pre = {p: self.pending[p]["_cover"] for p in paths if "_cover" in self.pending.get(p, {})}

        def one(p):
            """En segundo plano: leer la portada, ver si es cuadrada y reducirla (QImage sirve fuera del hilo principal)."""
            data = pre[p] if p in pre else inspect_file(p)["cover"]
            if not data:
                return ("skip",)
            w, h = cover_dims(data)
            if w <= 0 or h <= 0:   # la imagen no se puede leer (dañada o formato raro): se deja como está
                return ("skip",)
            if not covercrop.is_square(w, h):
                return ("odd", data)   # no es cuadrada: se recorta después, eligiendo la parte
            new = prepare_cover(data, side)
            if new is None or new == data:   # sin portada válida o ya es más pequeña
                return ("skip",)
            a = cover_dims(new)
            return ("ok", new, f"{w}×{h} → {a[0]}×{a[1]} px")

        if len(paths) > 8:   # muchas (cientos o miles): con barra de progreso, sin que salga «No responde»
            res = self.run_batch(f"Redimensionando {len(paths)} portadas…", paths, one)
            results = [(it, r if err is None else ("skip",)) for it, r, err in res]
        else:
            results = []
            for p in paths:
                try:
                    results.append((p, one(p)))
                except Exception:
                    note_quiet()
                    results.append((p, ("skip",)))
        done, skipped, last, odd = 0, 0, "", []
        for p, r in results:
            if r[0] == "ok":
                self.pending.setdefault(p, {})["_cover"] = r[1]
                last = r[2]
                done += 1
            elif r[0] == "odd":
                odd.append((p, r[1]))
            else:
                skipped += 1
        cropped, auto_side = 0, None
        for i, (p, data) in enumerate(odd):
            if auto_side:   # «recortar centradas las demás»: el resto de golpe, en segundo plano
                rest = odd[i:]

                def crop_one(item, side_=auto_side):
                    img = QImage.fromData(item[1])
                    x, y, s_ = covercrop.centered_square(img.width(), img.height())
                    return covercrop.crop_square(img, x, y, s_, side_)
                res = (self.run_batch(f"Recortando {len(rest)} portadas…", rest, crop_one) if len(rest) > 8 else
                       [(it, crop_one(it), None) for it in rest])
                for it, r, err in res:
                    if err is None and r:
                        self.pending.setdefault(it[0], {})["_cover"] = r
                        cropped += 1
                    else:
                        skipped += 1
                break
            dlg = covercrop.CropDialog(self, data, side, os.path.basename(p), len(odd) - i - 1)
            i18n.retranslate(dlg)
            dlg.exec()
            if dlg.cancel_all:
                break
            if dlg.result_bytes:
                self.pending.setdefault(p, {})["_cover"] = dlg.result_bytes
                cropped += 1
                if dlg.apply_all:
                    auto_side = dlg.side()
            else:
                skipped += 1
        self.mark_items()
        self.show_current(self.current_path(), len(self.cur_paths))
        msg = f"{done} portada(s) redimensionada(s) a máx. {side} px"
        if done == 1:
            msg += f" ({last})"
        if cropped:
            msg += f" · {cropped} recortada(s) en cuadrado"
        msg += " (pendiente de guardar)"
        if skipped:
            msg += f". {skipped} sin cambios (sin portada, ya eran más pequeñas o las saltaste)"
        self.statusBar().showMessage(msg + ".")

    def show_cover_pm(self):
        pm = getattr(self, "_cover_src", None)
        if pm is not None and not pm.isNull():
            s = self.cover_px
            self.cover_lbl.setPixmap(rounded_pm(pm.scaled(s, s, Qt.AspectRatioMode.KeepAspectRatio,
                                                          Qt.TransformationMode.SmoothTransformation)))

    # ------------------------------------------------ Portada: menú de clic derecho
    def cover_side(self):
        return self.cover_max

    def set_cover_max(self, v):
        self.cover_max = v
        self.cfg.setValue("cover_size", "Original" if v is None else str(v))
        self.statusBar().showMessage(
            "Las portadas nuevas se dejarán en su tamaño original." if v is None
            else f"Las portadas nuevas se reducirán a un máximo de {v} px.")

    def cover_data_of(self, path):
        """Portada que ve el usuario: la pendiente, la incrustada o la imagen de la carpeta."""
        pend = self.pending.get(path, {})
        if "_cover" in pend:
            return pend["_cover"] or None
        d = inspect_file(path)
        if d["cover"]:
            return d["cover"]
        fi = find_folder_image(os.path.dirname(path))
        if fi:
            try:
                with open(fi, "rb") as fh:
                    return fh.read()
            except OSError:
                return None
        return None

    def view_cover(self):
        p = self.current_path()
        data = self.cover_data_of(p) if p else None
        pm = QPixmap()
        if not data or not pm.loadFromData(data):
            self.statusBar().showMessage("Esta canción no tiene portada.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(os.path.basename(p))
        v = QVBoxLayout(dlg)
        scr = QApplication.primaryScreen().availableGeometry()
        side = int(min(scr.width(), scr.height()) * 0.8)
        lab = QLabel()
        lab.setPixmap(pm if max(pm.width(), pm.height()) <= side else
                      pm.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        v.addWidget(lab)
        dlg.exec()

    def cover_menu(self, pos):
        if not self.cur_paths:
            return
        n = len(self.cur_paths)
        m = TMenu(self)
        m.addAction("🖼 Cambiar portada…", self.set_cover)
        m.addAction("✨ Buscar portada automáticamente", self.auto_cover)
        m.addAction("🌐 Buscar en Google Imágenes…", lambda: self.google_cover())
        m.addAction("🪄 Mejorar calidad con IA (agrandar)…", self.open_upscale)
        m.addAction("🗑 Quitar portada", self.remove_cover)
        m.addSeparator()
        m.addAction("📋 Copiar portada", self.copy_cover)
        paste = m.addAction("📥 Pegar portada (reemplaza la actual)", self.paste_cover)
        paste.setEnabled(self.cover_clip is not None or not QApplication.clipboard().image().isNull())
        m.addSeparator()
        m.addAction("💾 Guardar portada como imagen…" if n == 1 else f"💾 Guardar las {n} portadas en una carpeta…",
                    self.save_cover_as)
        m.addSeparator()
        sub = m.addMenu("↔ Redimensionar portada" + ("s" if n > 1 else "") + " a…")
        for s in (300, 500, 600, 800, 1000, 1200):
            sub.addAction(f"{s} px", lambda _=False, s=s: self.resize_covers(s))
        sub.addAction("Otro tamaño…", self.resize_custom)
        sub2 = m.addMenu("⚙ Tamaño máximo al poner portadas nuevas")
        for label, v in [("Original (sin reducir)", None)] + [(f"{s} px", s) for s in (300, 500, 600, 800, 1000, 1200)]:
            a = sub2.addAction(label)
            a.setCheckable(True)
            a.setChecked(self.cover_max == v)
            a.triggered.connect(lambda _=False, v=v: self.set_cover_max(v))
        m.exec(self.cover_lbl.mapToGlobal(pos))

    def resize_custom(self):
        v, ok = QInputDialog.getInt(self, "Redimensionar portadas", "Lado mayor máximo (px):", 600, 50, 4000)
        if ok:
            self.resize_covers(v)

    def copy_cover(self):
        p = self.current_path()
        data = self.cover_data_of(p) if p else None
        if not data:
            self.statusBar().showMessage("Esta canción no tiene portada que copiar.")
            return
        self.cover_clip = data
        self.cover_clip_img = QImage.fromData(data)
        if not self.cover_clip_img.isNull():
            QApplication.clipboard().setImage(self.cover_clip_img)  # también sirve para pegarla en otros programas
        self.statusBar().showMessage("Portada copiada. Ve a otra canción → clic derecho en la portada → Pegar portada.")

    def paste_cover(self):
        if not self.cur_paths:
            return
        data = None
        clip = QApplication.clipboard()
        cb = clip.image()
        ours = False
        if self.cover_clip is not None and not cb.isNull() and self.cover_clip_img is not None \
                and cb.size() == self.cover_clip_img.size():
            # ¿la imagen del portapapeles es la que copiamos aquí? Antes bastaba con que midiera lo mismo, y una
            # imagen copiada luego desde el navegador (también de 600×600, por ejemplo) pegaba la portada vieja.
            # Ahora se comparan los píxeles (si no coinciden, se pega la del portapapeles).
            try:
                f_ = QImage.Format.Format_RGB32
                ours = cb.convertToFormat(f_) == self.cover_clip_img.convertToFormat(f_)
            except Exception:
                ours = False
        if self.cover_clip is not None and (cb.isNull() or ours):
            data = self.cover_clip  # la que copiamos aquí (conserva su calidad original)
        elif not cb.isNull():  # una imagen copiada desde otro programa
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            cb.save(buf, "PNG" if cb.hasAlphaChannel() else "JPG", 92)
            data = bytes(ba)
        if not data:
            self.statusBar().showMessage("No hay ninguna portada copiada.")
            return
        data = prepare_cover(data, self.cover_side())
        if data is None:
            QMessageBox.warning(self, "Imagen no válida", "No se pudo usar esa imagen.")
            return
        self.apply_form()
        for p in self.cur_paths:
            self.pending.setdefault(p, {})["_cover"] = data
        self.mark_items()
        self.show_current(self.current_path(), len(self.cur_paths))
        self.statusBar().showMessage(f"Portada pegada en {len(self.cur_paths)} canción(es) (pendiente de guardar).")

    def save_cover_as(self):
        paths = list(self.cur_paths)
        if not paths:
            return
        try:
            if len(paths) == 1:
                p = paths[0]
                data = self.cover_data_of(p)
                if not data:
                    self.statusBar().showMessage("Esta canción no tiene portada.")
                    return
                ext = ".png" if mime_of(data) == "image/png" else ".jpg"
                base = safe_filename(f"{self.val(p, 'artist')} - {self.val(p, 'title')}".strip(" -")) \
                    or os.path.splitext(os.path.basename(p))[0]
                f, _ = QFileDialog.getSaveFileName(self, "Guardar portada como", os.path.join(os.path.dirname(p), base + ext),
                                                   "Imagen (*.jpg *.jpeg *.png)")
                if not f:
                    return
                if not os.path.splitext(f)[1]:
                    f += ext
                with open(f, "wb") as fh:
                    fh.write(data)
                self.statusBar().showMessage(f"Portada guardada en {f}")
            else:
                folder = QFileDialog.getExistingDirectory(self, "Carpeta donde guardar las portadas")
                if not folder:
                    return
                lock = threading.Lock()

                def save_one(p):   # en segundo plano: con cientos de canciones no se traba la ventana
                    data = self.cover_data_of(p)
                    if not data:
                        return False
                    ext = ".png" if mime_of(data) == "image/png" else ".jpg"
                    base = os.path.splitext(os.path.basename(p))[0]
                    with lock:
                        dst, n = os.path.join(folder, base + ext), 2
                        while os.path.exists(dst):
                            dst = os.path.join(folder, f"{base} ({n}){ext}")
                            n += 1
                        with open(dst, "wb") as fh:
                            fh.write(data)
                    return True
                res = self.run_batch(f"Guardando {len(paths)} portadas…", paths, save_one)
                saved = sum(1 for _p, r, err in res if err is None and r)
                self.statusBar().showMessage(f"{saved} portada(s) guardada(s) en {folder}")
        except OSError as e:
            QMessageBox.warning(self, "Error", str(e))

    SIMPLE_HIDDEN = {"discnumber", "comment", "dir"}   # campos que el modo sencillo no enseña

    def simple_mode(self):
        return bool(int(self.cfg.value("simple_mode", 0) or 0))

    def set_simple_mode(self, on):
        self.cfg.setValue("simple_mode", 1 if on else 0)
        if getattr(self, "act_simple", None) is not None and self.act_simple.isChecked() != bool(on):
            self.act_simple.blockSignals(True)
            self.act_simple.setChecked(bool(on))
            self.act_simple.blockSignals(False)
        self.apply_field_visibility()
        self.statusBar().showMessage(T("Modo sencillo activado: solo lo básico. Se quita en Ver → Modo sencillo.") if on
                                     else T("Modo sencillo desactivado: se ven todas las herramientas."))

    def apply_field_visibility(self):
        hidden = {x for x in str(self.cfg.value("hidden_fields", "") or "").split(",") if x}
        simple = self.simple_mode()
        if simple:
            hidden |= self.SIMPLE_HIDDEN
        for k, (lb, le) in self.field_widgets.items():
            lb.setVisible(k not in hidden)
            le.setVisible(k not in hidden)
        self.tech_bar.setVisible("tech" not in hidden)
        # modo sencillo: fuera lo avanzado (la fila de datos técnicos, la IA, el espectro y los menús de herramientas)
        for w_ in (getattr(self, "tech_chips", None), getattr(self, "btn_ai_meta", None), getattr(self, "btn_spec", None),
                   getattr(self, "btn_ai", None), getattr(self, "sug_label", None), getattr(self, "sug_list", None),
                   getattr(self, "btn_chat", None)):
            if w_ is not None:
                w_.setVisible(not simple)
        if getattr(self, "ai_hint", None) is not None:   # F1-11: el título va dentro del marco
            self.ai_hint.setText("Poner género" if simple else "Reconocer géneros con IA")
        for m_ in (getattr(self, "menu_tools", None), getattr(self, "menu_src", None)):
            if m_ is not None:
                m_.menuAction().setVisible(not simple)
