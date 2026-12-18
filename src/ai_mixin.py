"""Inteligencia artificial y letras: rellenar con IA, chat de géneros, sugerencias de género y búsqueda de letras.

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


class AIMixin:

    # -------------------------------------------------------------- IA
    def on_provider(self, name):
        models = {"Claude": ["claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5-5"],
                  "ChatGPT": ["gpt-4o-mini", "gpt-4o"],
                  "Gemini": ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.5-flash-lite"]}[name]
        self.model_cb.clear()
        self.model_cb.addItems(models)
        saved = self.cfg.value(f"model_{name}", models[0])
        if saved in ("gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"):
            saved = models[0]  # modelos antiguos que Google ya no da a usuarios nuevos
        self.model_cb.setCurrentText(saved)
        self.key_le.setText(secret.get(self.cfg, f"key_{name}"))

    def run_ai(self):
        prov = self.provider.currentText()
        key, model = self.key_le.text().strip(), self.model_cb.currentText().strip()
        if not key:
            self.no_key_help(prov)
            return
        self.cfg.setValue("provider", prov)
        secret.put(self.cfg, f"key_{prov}", key)
        self.cfg.setValue(f"model_{prov}", model)
        paths = self.selected_paths() or [self.list.item(r).data(PATH_ROLE) for r in range(self.list.count())
                                          if self.list.item(r).data(KIND_ROLE) != "dir"]
        if not paths:
            return
        self.ai_rows = paths
        items = []
        for i, p in enumerate(paths):
            t = self.tags_of(p)
            items.append({"id": str(i), "artista": t["artist"], "titulo": t["title"],
                          "album": t["album"], "archivo": os.path.basename(p)})
        self.btn_ai.setEnabled(False)
        self.statusBar().showMessage(f"Consultando a {prov}…")
        self.worker = AIWorker(prov, model, key, items)
        self.worker.done.connect(self.ai_done)
        self.worker.failed.connect(self.ai_failed)
        self.worker.start()

    def ai_done(self, result):
        n = 0
        for i, val in result.items():
            try:
                path = self.ai_rows[int(i)]
            except (ValueError, IndexError):
                continue
            opts = make_options(val)
            if opts:
                self.suggestions[path] = opts
                self.chosen.discard(path)
                n += 1
        self.btn_ai.setEnabled(True)
        cur = self.current_path()
        if n and cur not in self.suggestions and len(self.cur_paths) <= 1:  # salta a la primera canción con opciones
            for r in range(self.list.count()):
                if self.list.item(r).data(PATH_ROLE) in self.suggestions:
                    self.go_to_row(r)
                    break
        self.update_suggestions()
        if len(self.cur_paths) > 1:
            self.statusBar().showMessage(T(f"La IA dio opciones para {n} canciones. Pulsa un género para ponerlo a todas las seleccionadas."))
        else:
            self.statusBar().showMessage(f"La IA dio opciones para {n} canciones. Elige el subgénero en el cuadro de la derecha.")

    def ai_failed(self, msg):
        self.btn_ai.setEnabled(True)
        self.statusBar().showMessage("Falló la consulta a la IA.")
        QMessageBox.warning(self, "Error de IA", msg)

    def no_key_help(self, prov=""):
        """Explica cómo conseguir gratis una clave de Gemini y abre los ajustes para pegarla."""
        box = QMessageBox(self)
        box.setWindowTitle("Falta la clave de la IA")
        box.setIconPixmap(self.logo_pm.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(i18n_more.NOKEY_ES)
        get = box.addButton("🔑 Conseguir clave gratis de Gemini", QMessageBox.ButtonRole.ActionRole)
        paste = box.addButton("⚙ Pegar la clave (Gemini)", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Close)
        while True:
            box.exec()
            b = box.clickedButton()
            if b is get:
                QDesktopServices.openUrl(QUrl("https://aistudio.google.com/apikey"))
                continue   # deja la ventana abierta para seguir los pasos
            break
        if b is paste:
            self.provider.setCurrentText("Gemini")
            self.on_provider("Gemini")
            self.open_settings(0)

    def ai_settings(self):
        prov = self.provider.currentText()
        key, model = self.key_le.text().strip(), self.model_cb.currentText().strip()
        if not key:
            self.no_key_help(prov)
            return None
        self.cfg.setValue("provider", prov)
        secret.put(self.cfg, f"key_{prov}", key)
        self.cfg.setValue(f"model_{prov}", model)
        return prov, model, key

    def run_lyrics(self, paths=None):
        paths = list(paths or self.cur_paths)
        if not paths:
            QMessageBox.information(self, "LRCLIB", "Selecciona una o varias canciones primero.")
            return
        self.apply_form()
        todo, skipped = [], 0
        pre = {p: self.pending[p]["lyrics"] for p in paths if "lyrics" in self.pending.get(p, {})}

        def has_lyrics(p):
            return bool((pre[p] if p in pre else inspect_file(p)["lyrics"]).strip())
        if len(paths) >= 12:   # cientos de canciones: se revisan en segundo plano (no sale «No responde»)
            has = {p: bool(r) for p, r, e in self.run_batch("Revisando letras…", paths, has_lyrics)}
        else:
            has = {p: has_lyrics(p) for p in paths}
        for p in paths:
            if has.get(p):
                skipped += 1
            else:
                todo.append(p)
        if not todo and len(paths) == 1:
            q = QMessageBox.question(self, "Ya tiene letra", "Esta canción ya tiene letra. ¿Reemplazarla con la de LRCLIB?")
            if q == QMessageBox.StandardButton.Yes:
                todo = paths
        if not todo:
            self.statusBar().showMessage("Todas las canciones seleccionadas ya tienen letra.")
            return

        def secs(p):
            try:
                m, s_ = tech_info(p)["dur"].split(":")
                return int(m) * 60 + int(s_)
            except Exception:
                return 0
        jobs = [(p, self.val(p, "artist"), self.val(p, "title") or os.path.splitext(os.path.basename(p))[0],
                 self.val(p, "album"), secs(p)) for p in todo]
        self.lyr_ok, self.lyr_total = 0, len(jobs)
        self.btn_lyr.setEnabled(False)
        extra = f" ({skipped} ya tenían letra y se omiten)" if skipped else ""
        self.statusBar().showMessage(f"Buscando {len(jobs)} letra(s) en LRCLIB…{extra}")
        self.lyr_worker = LrclibWorker(jobs, bool(int(self.cfg.value("prefer_synced", 1) or 0)))
        self.lyr_worker.got.connect(self.lyrics_got)
        self.lyr_worker.finished_all.connect(self.lyrics_done)
        self.lyr_worker.failed.connect(self.lyrics_failed)
        self.lyr_worker.start()

    def lyrics_got(self, path, text):
        if not text:
            return
        self.pending.setdefault(path, {})["lyrics"] = text
        self.lyr_ok += 1
        self.mark_items()
        if len(self.cur_paths) == 1 and self.current_path() == path:
            self.show_current(path, 1)

    def lyrics_done(self):
        self.btn_lyr.setEnabled(True)
        w = self.lyr_worker
        src = ", ".join(f"{k}: {v}" for k, v in w.sources.items())
        msg = T(f"Letra puesta en {self.lyr_ok} de {self.lyr_total} canciones (en naranja). Revísalas y pulsa «Guardar».")
        if src:
            msg += f"  ({src})"
        if w.errored:
            msg += " " + T(f"{len(w.errored)} no se pudieron consultar (sin conexión).")
        self.statusBar().showMessage(msg)
        if self.lyr_total == 1 and self.lyr_ok == 0:   # una sola canción y no apareció: ofrece otras opciones
            self.lyrics_options(w.jobs[0][0], T("Ningún servicio (LRCLIB, NetEase, lyrics.ovh) tiene la letra de esta canción."))
        elif w.errored:
            self.lyrics_options(None, T(f"{len(w.errored)} canción(es) no se pudieron consultar por problemas de conexión."),
                                retry=w.errored)

    def lyrics_failed(self, msg):
        self.btn_lyr.setEnabled(True)
        self.statusBar().showMessage(T("Falló la consulta de letras."))
        w = self.lyr_worker
        self.lyrics_options(w.jobs[0][0] if len(w.jobs) == 1 else None,
                            T("No se pudo conectar con los servicios de letras.") + "\n\n" + msg,
                            retry=[j[0] for j in w.jobs])

    def lyrics_options(self, path, msg, retry=None):
        """Si la letra no aparece (o falla la conexión): reintentar, buscarla en Google, cargar un .lrc o escribirla."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(T("Letra"))
        box.setText(msg)
        box.setInformativeText(T("¿Qué quieres hacer?"))
        b_retry = box.addButton(T("Reintentar"), QMessageBox.ButtonRole.AcceptRole) if retry else None
        b_web = b_lrc = b_hand = b_musica = None
        if path:
            b_musica = box.addButton(T("Buscar en musica.com"), QMessageBox.ButtonRole.ActionRole)
            b_web = box.addButton(T("Buscar en Google"), QMessageBox.ButtonRole.ActionRole)
            b_lrc = box.addButton(T("Cargar archivo .lrc…"), QMessageBox.ButtonRole.ActionRole)
            b_hand = box.addButton(T("Escribirla / pegarla"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(T("Cerrar"), QMessageBox.ButtonRole.RejectRole)
        i18n.retranslate(box)
        box.exec()
        c = box.clickedButton()
        if c is None:
            return
        if c is b_retry:
            self.run_lyrics([p for p in retry if p])
        elif c is b_musica:
            self.lyrics_web("musica", path)
        elif c is b_web:
            q = f"{self.val(path, 'artist')} {self.val(path, 'title') or os.path.splitext(os.path.basename(path))[0]} lrc letra"
            QDesktopServices.openUrl(QUrl("https://www.google.com/search?q=" + urllib.parse.quote(q.strip())))
        elif c is b_lrc:
            self.load_lrc_file(path)
        elif c is b_hand:
            self.show_right_tab(1)
            self.lyrics.setFocus()

    def lyrics_web(self, site, path=None):
        """Busca la letra de la canción en una web de letras (se abre en el navegador)."""
        path = path or self.current_path()
        if not path:
            self.statusBar().showMessage(T("Selecciona una canción primero."))
            return
        artist = _main_artist(self.val(path, "artist"))
        title = _clean_title(self.val(path, "title") or os.path.splitext(os.path.basename(path))[0])
        q = f"site:musica.com {artist} {title} letra" if site == "musica" else f"{artist} {title} lrc letra"
        QDesktopServices.openUrl(QUrl("https://www.google.com/search?q=" + urllib.parse.quote(q.strip())))
        self.statusBar().showMessage(T("Copia la letra en el navegador y pulsa «📋 Pegar letra»."))

    def paste_lyrics(self):
        path = self.current_path()
        if not path or len(self.cur_paths) != 1:
            self.statusBar().showMessage(T("Selecciona una sola canción para pegarle la letra."))
            return
        text = QApplication.clipboard().text() or ""
        lines = [l.rstrip() for l in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
        out, blank = [], False
        for l in lines:   # quita líneas vacías repetidas (deja una entre estrofas)
            if not l.strip():
                if out and not blank:
                    out.append("")
                blank = True
                continue
            blank = False
            out.append(l.strip())
        text = "\n".join(out).strip()
        if len(text) < 10:
            QMessageBox.information(self, T("Letra"), T("No hay ninguna letra copiada. Selecciona la letra en el navegador, cópiala (Ctrl+C) y vuelve a pulsar «Pegar letra»."))
            return
        self.pending.setdefault(path, {})["lyrics"] = text
        self.mark_items()
        self.show_current(path, 1)
        self.show_right_tab(1)
        self.update_dirty()
        self.statusBar().showMessage(T("Letra pegada (pendiente de guardar)."))

    def load_lrc_file(self, path):
        fn, _ = QFileDialog.getOpenFileName(self, T("Cargar letra"), os.path.dirname(path),
                                            T("Letras") + " (*.lrc *.txt);;" + T("Todos") + " (*.*)")
        if not fn:
            return
        text = ""
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                with open(fn, "r", encoding=enc) as fh:
                    text = fh.read()
                break
            except (UnicodeDecodeError, OSError):
                continue
        if not text.strip():
            QMessageBox.warning(self, T("Letra"), T("El archivo está vacío o no se pudo leer."))
            return
        self.pending.setdefault(path, {})["lyrics"] = text.strip()
        self.mark_items()
        if self.current_path() == path:
            self.show_current(path, len(self.cur_paths))
        self.show_right_tab(1)
        self.statusBar().showMessage(T("Letra cargada (pendiente de guardar)."))

    def open_meta_ai(self):
        path = self.current_path()
        if not path:
            QMessageBox.information(self, "Rellenar con IA", "Selecciona una canción primero.")
            return
        settings = self.ai_settings()
        if not settings:
            return
        self.meta_ai_dlg = MetaAIDialog(self, path, settings)
        self.meta_ai_dlg.show()

    def apply_ai_meta(self, path, vals):
        self.apply_form()
        for k, v in vals.items():
            if k in EASY_KEYS:
                self.pending.setdefault(path, {})[k] = v
        self.mark_items()
        if path in self.cur_paths:
            self.on_select()
        self.statusBar().showMessage(f"{len(vals)} dato(s) rellenados con IA (pendientes de guardar).")

    def open_chat(self):
        path = self.current_path()
        if not path:
            QMessageBox.information(self, "Hablar con la IA", "Selecciona una canción primero.")
            return
        settings = self.ai_settings()
        if not settings:
            return
        try:   # el chat anterior pudo cerrarse ya (se borra al cerrar): no tocar un objeto borrado
            if getattr(self, "chat_dlg", None) is not None:
                self.chat_dlg.isVisible()
        except RuntimeError:
            self.chat_dlg = None
        self.chat_dlg = GenreChat(self, path, settings)
        self.chat_dlg.show()

    def apply_genre(self, path, text):
        if not text:
            return
        self.apply_form()
        self.pending.setdefault(path, {})["genre"] = text
        self.chosen.add(path)
        self.mark_items()
        if path in self.cur_paths:
            self.on_select()
        self.statusBar().showMessage(f"Género «{text}» puesto (pendiente de guardar).")

    def unresolved_rows(self):
        return [r for r in range(self.list.count())
                if self.list.item(r).data(PATH_ROLE) in self.suggestions
                and self.list.item(r).data(PATH_ROLE) not in self.chosen]

    def update_suggestions(self):
        self.sug_list.clear()
        sel = [p for p in self.cur_paths if p] if len(self.cur_paths) > 1 else []
        if sel:   # varias canciones elegidas: opciones juntas, y el clic pone el género a TODAS
            counts, labels = {}, {}
            for p in sel:
                for label, value in self.suggestions.get(p, []):
                    counts[value] = counts.get(value, 0) + 1
                    labels.setdefault(value, label)
            if counts:
                self.sug_label.setText(T(f"Elige un género para las {len(sel)} canciones seleccionadas (se pone a todas):"))
                for value in sorted(counts, key=lambda v: -counts[v]):
                    extra = f"   ·  {counts[value]}/{len(sel)}" if counts[value] < len(sel) else ""
                    it = QListWidgetItem(labels[value] + extra)
                    it.setData(PATH_ROLE, value)
                    self.sug_list.addItem(it)
            else:
                self.sug_label.setText(T(f"{len(sel)} canciones seleccionadas: pulsa «Sugerir género» o escribe uno abajo "
                                         f"y pulsa «Poner» para ponérselo a todas."))
            return
        cur = self.current_path()
        if cur and cur in self.suggestions:
            left = len(self.unresolved_rows())
            more = f"  (quedan {left} por elegir)" if left else "  ✔ ya elegido"
            self.sug_label.setText(f"Elige el género/subgénero para «{os.path.basename(cur)}»:{more}")
            for label, value in self.suggestions[cur]:
                it = QListWidgetItem(label)
                it.setData(PATH_ROLE, value)
                self.sug_list.addItem(it)
                if self.pending.get(cur, {}).get("genre") == value:
                    it.setSelected(True)
        else:
            self.sug_label.setText("Pulsa «Sugerir género» para ver opciones de esta canción.")

    def put_genre_many(self, paths, genre):
        genre = (genre or "").strip()
        if not genre or not paths:
            return
        self.apply_form()
        for p in paths:
            self.pending.setdefault(p, {})["genre"] = genre
            self.chosen.add(p)
        self.mark_items()
        self.on_select()
        self.statusBar().showMessage(T(f"Género «{genre}» puesto en {len(paths)} canción(es) (pendiente de guardar)."))

    def put_manual_genre(self):
        paths = [p for p in self.cur_paths if p] or ([self.current_path()] if self.current_path() else [])
        if not paths:
            self.statusBar().showMessage("Selecciona una o varias canciones.")
            return
        self.put_genre_many(paths, self.genre_pick.currentText())

    def pick_suggestion(self, item):
        if len(self.cur_paths) > 1:   # varias elegidas: el género va a todas
            self.put_genre_many([p for p in self.cur_paths if p], item.data(PATH_ROLE))
            return
        cur = self.current_path()
        if not cur:
            return
        self.apply_form()  # conserva lo que hayas escrito
        self.pending.setdefault(cur, {})["genre"] = item.data(PATH_ROLE)
        self.chosen.add(cur)
        self.mark_items()
        self.statusBar().showMessage(f"Género «{item.data(PATH_ROLE)}» puesto (pendiente de guardar).")

        def advance():
            rows = self.unresolved_rows()
            cur_row = self.row_index.get(cur, 0)
            nxt = next((r for r in rows if r > cur_row), rows[0] if rows else None)
            if nxt is not None:
                self.go_to_row(nxt)  # pasa a la siguiente canción por elegir
            else:
                self.on_select()

        QTimer.singleShot(0, advance)
