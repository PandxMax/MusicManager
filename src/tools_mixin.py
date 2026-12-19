"""Menú Herramientas: espectrograma, convertir, repetidas, géneros en lote, informes, carpetas por artista, unir, AcoustID, Navidrome, YouTube, efectos…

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


class ToolsMixin:

    def open_spectrum(self):
        paths = self.selected_paths()
        if not paths:
            cp = self.current_path()
            paths = [cp] if cp and os.path.isfile(cp) else []
        if not paths:
            QMessageBox.information(self, "Espectrograma", "Selecciona una o varias canciones (Ctrl+clic para varias).")
            return
        try:
            import spectro
        except ImportError as e:
            QMessageBox.warning(self, "Espectrograma", f"Falta un componente: {e}\n\nInstala:  pip install numpy imageio-ffmpeg")
            return
        self.close_spectrum(restore=False)
        pane = QWidget()
        pv = QVBoxLayout(pane)
        pv.setContentsMargins(0, 0, 56, 0)   # 56 px a la derecha: el botón redondo ☰ ya no tapa la barra de color
        top = QHBoxLayout()
        back = QPushButton("⬅ Volver a metadatos y letra")
        back.setObjectName("tabbtn")
        back.setCursor(Qt.CursorShape.PointingHandCursor)
        back.clicked.connect(lambda: self.close_spectrum())
        top.addWidget(back)
        top.addStretch(1)
        pv.addLayout(top)
        sw = spectro.SpectrumDialog(paths[:12], pane)
        sw.setWindowFlags(Qt.WindowType.Widget)
        pv.addWidget(sw, 1)
        pane.setMinimumHeight(260)
        self.spec_pane, self.spec_widget = pane, sw
        self._spec_sizes = self.mid_split.sizes()
        if not self.meta_open:
            self.set_meta_open(True, animate=False)
        self.bottom_stack.addWidget(pane)
        self.bottom_stack.setCurrentWidget(pane)   # reemplaza metadatos + géneros/letra; la portada se queda arriba
        self.set_rows_locked(False)                # con el espectrograma sí se puede estirar
        total = max(sum(self._spec_sizes), 600)
        self.mid_split.setSizes([int(total * 0.36), int(total * 0.64)])
        i18n.retranslate(pane)
        self.statusBar().showMessage("Espectrograma en el panel de abajo. «Volver» recupera los metadatos y la letra.")

    def close_spectrum(self, restore=True):
        pane = getattr(self, "spec_pane", None)
        if pane is None:
            return
        try:
            self.spec_widget.shutdown()
        except Exception:
            note_quiet()
        self.bottom_stack.setCurrentIndex(0)
        self.bottom_stack.removeWidget(pane)
        self.set_rows_locked(True)
        restore = False   # el tamaño de la fila de abajo ya queda fijo; no se restauran proporciones
        pane.hide()
        pane.setParent(None)
        pane.deleteLater()
        self.spec_pane = self.spec_widget = None
        if restore:
            sz = getattr(self, "_spec_sizes", None)
            if sz and len(sz) >= 2:
                self.mid_split.setSizes(sz[:2])

    def open_youtube(self, path, external=True):
        artist, title = self.val(path, "artist"), self.val(path, "title")
        q = f"{artist} {title}".strip() if title else os.path.splitext(os.path.basename(path))[0]
        QDesktopServices.openUrl(QUrl("https://www.youtube.com/results?search_query=" + quote_plus(q)))
        self.statusBar().showMessage(f"Buscando «{q}» en YouTube…")

    def open_repair(self):
        import repair
        paths = [p for p in self.selected_paths() if p and os.path.isfile(p)]
        if not paths:
            cp = self.current_path()
            paths = [cp] if cp and os.path.isfile(cp) else []
        if not paths:
            QMessageBox.information(self, T("Reparar recortes (clipping)"), T("Selecciona una o varias canciones."))
            return
        dlg = repair.RepairDialog(self, paths)
        i18n.retranslate(dlg)
        dlg.show()
        self._repair = dlg

    def convert_paths(self, paths, fmt="MP3", kbps=320):
        """Abre «Convertir formato» con el formato y la calidad ya elegidos (lo usa la recomendación del espectrograma)."""
        import convert
        dlg = convert.ConvertDialog(list(paths), self, on_done=lambda: self.load_folder(self.current_dir))
        if fmt in convert.FORMATS:
            dlg.fmt.setCurrentText(fmt)
            i = dlg.q.findData(kbps)
            if i >= 0:
                dlg.q.setCurrentIndex(i)
        i18n.retranslate(dlg)
        dlg.show()
        self._conv = dlg

    def convert_selected(self):
        paths = self.selected_paths()
        if not paths:
            cp = self.current_path()
            paths = [cp] if cp and os.path.isfile(cp) else []
        if not paths:
            QMessageBox.information(self, "Convertir", T("Selecciona una o varias canciones."))
            return
        try:
            import convert
        except ImportError as e:
            QMessageBox.warning(self, "Convertir", f"Falta un componente: {e}")
            return
        dlg = convert.ConvertDialog(paths, self, on_done=lambda: self.load_folder(self.current_dir))
        i18n.retranslate(dlg)
        dlg.show()
        self._conv = dlg

    def open_dupes(self):
        import dupes
        folder = self.current_dir if self.current_dir and os.path.isdir(self.current_dir) else None
        if not folder:
            self.statusBar().showMessage("Abre primero una carpeta de música.")
            return
        dlg = dupes.DupesDialog(folder, AUDIO_EXT, self, on_changed=self.refresh_dir, on_open=self.reveal_file,
                                send2trash=send2trash)
        i18n.retranslate(dlg)
        dlg.show()
        self._dupes = dlg

    def _lib_folder(self):
        f = self.current_dir if self.current_dir and os.path.isdir(self.current_dir) else None
        if not f:
            self.statusBar().showMessage("Abre primero una carpeta de música.")
        return f

    def _lib_paths(self):
        paths = self.selected_paths() or [self.list.item(r).data(PATH_ROLE) for r in range(self.list.count())
                                          if self.list.item(r).data(KIND_ROLE) != "dir"]
        paths = [p for p in paths if p and os.path.isfile(p)]
        if not paths:
            self.statusBar().showMessage("Selecciona una o varias canciones.")
        return paths

    def _show_tool(self, dlg):
        i18n.retranslate(dlg)
        dlg.show()
        self._tool = dlg

    def open_batch_genres(self, folder=None):
        import genres
        sel = [] if folder else [p for p in self.selected_paths() if p and os.path.isfile(p)]
        folder = folder or (self.current_dir if self.current_dir and os.path.isdir(self.current_dir) else None)
        if not sel and not folder:
            self.statusBar().showMessage("Abre primero una carpeta de música.")
            return
        dlg = genres.BatchGenresDialog(self, folder=folder, paths=sel if len(sel) > 1 else None, audio_ext=AUDIO_EXT,
                                       read_tags=read_tags, ai_base=AIBase)
        self._show_tool(dlg)

    def open_report(self):
        import libtools
        f = self._lib_folder()
        if f:
            self._show_tool(libtools.ReportDialog(self, f, AUDIO_EXT, inspect_file, read_tags))

    def open_organize(self):
        import libtools
        f = self._lib_folder()
        if f:
            self._show_tool(libtools.OrganizeDialog(self, f, AUDIO_EXT))

    def open_acoustid(self):
        import picard_tools
        paths = [p for p in self.selected_paths() if p and os.path.isfile(p)]
        if not paths:
            self.statusBar().showMessage(T("Selecciona una o varias canciones."))
            return
        self._show_tool(picard_tools.AcoustIdDialog(self, paths[:200]))

    def open_album_match(self):
        import picard_tools
        paths = [p for p in self.selected_paths() if p and os.path.isfile(p)]
        if len(paths) < 2:   # sin selección (o una sola): todas las canciones de la carpeta abierta
            paths = [self.list.item(r).data(PATH_ROLE) for r in range(self.list.count())
                     if self.list.item(r).data(KIND_ROLE) != "dir"]
        paths = [p for p in paths if p and os.path.isfile(p)]
        if not paths:
            self.statusBar().showMessage(T("Abre una carpeta con un álbum o selecciona sus canciones."))
            return
        self._show_tool(picard_tools.AlbumMatchDialog(self, paths[:150], tech_info))

    def open_navidrome(self):
        import navidrome
        folder = self.current_dir if self.current_dir and os.path.isdir(self.current_dir) else ""
        self._show_tool(navidrome.NavidromeDialog(self, folder, AUDIO_EXT, read_tags, inspect_file, find_folder_image))

    def open_folders_by(self):
        import folders_by
        paths = self._lib_paths()
        if paths:
            self._show_tool(folders_by.FoldersByDialog(self, paths, tech_info))

    def open_split_artist(self, folder=None):
        """«Separar carpeta por artista»: crea dentro de la carpeta una carpeta por artista y reparte sus canciones."""
        import folders_by
        folder = folder or (self.current_dir if self.current_dir and os.path.isdir(self.current_dir) else None)
        if not folder:
            self.statusBar().showMessage(T("Abre primero la carpeta que quieres separar."))
            return
        folder = os.path.normpath(folder)
        self._show_tool(folders_by.FoldersByDialog(self, folders_by.audio_in(folder), tech_info, folder=folder))

    def open_merge_folders(self, src=None):
        """Une una carpeta de artistas con la biblioteca ordenada por géneros (ver merge_folders.py)."""
        import merge_folders
        src = src or (self.current_dir if self.current_dir and os.path.isdir(self.current_dir) else None)
        dst = self.cfg.value("merge_dst", "") or ""
        if not (dst and os.path.isdir(dst)):
            dst = ""
        dlg = merge_folders.MergeFoldersDialog(self, src, dst)
        dlg.dst_le.textChanged.connect(lambda t: self.cfg.setValue("merge_dst", t))
        self._show_tool(dlg)

    def open_tags_from_name(self):
        import libtools
        paths = self._lib_paths()
        if paths:
            self._show_tool(libtools.TagsFromNameDialog(self, paths))

    def open_normalize(self):
        import libtools
        paths = self._lib_paths()
        if paths:
            self._show_tool(libtools.NormalizeDialog(self, paths))

    def fx_release(self, path):
        """path=None: pausa el reproductor (para oír la muestra). path=archivo: suelta ese archivo si suena."""
        if self.player is None:
            return
        if path is None:
            if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self.player.pause()
        elif self.playing_path and os.path.normpath(self.playing_path) == os.path.normpath(path):
            self.player.stop()
            self.player.setSource(QUrl())

    def open_fx(self):
        import fx
        path = self.playing_path if self.playing_path and os.path.isfile(self.playing_path) else None
        if path is None:
            sel = [p for p in self.selected_paths() if os.path.isfile(p)]
            path = sel[0] if sel else None
        if path is None:
            self.statusBar().showMessage("Reproduce o selecciona una canción para ajustarla.")
            return
        off = 0.0
        if self.player is not None and self.playing_path and os.path.normpath(self.playing_path) == os.path.normpath(path):
            off = self.player.position() / 1000.0
        old = getattr(self, "_fx", None)
        try:   # una sola ventana de efectos a la vez (la anterior se cierra y limpia su muestra)
            if old is not None and old.isVisible():
                old.close()
        except RuntimeError:
            pass
        dlg = fx.FxDialog(path, self, offset=off, release=self.fx_release, on_saved=self.fx_done)
        i18n.retranslate(dlg)
        dlg.show()
        self._fx = dlg

    def fx_done(self, path, replaced):
        find_folder_image.cache_clear()
        folder = os.path.dirname(path)
        if os.path.normpath(folder) != os.path.normpath(self.current_dir or ""):
            self.open_dir(folder)
        self.load_folder(folder, select=[path])
        self.statusBar().showMessage(("Canción reemplazada con los ajustes: " if replaced else "Canción nueva guardada: ")
                                     + os.path.basename(path))

    def open_ytdl(self):
        import ytdl
        dest = self.current_dir if self.current_dir and os.path.isdir(self.current_dir) else (
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation) or os.path.expanduser("~"))
        dlg = ytdl.YoutubeDialog(dest, self, on_done=self.ytdl_done)
        i18n.retranslate(dlg)
        dlg.show()
        self._ytdl = dlg

    def ytdl_done(self, folder, files):
        if os.path.normpath(folder) != os.path.normpath(self.current_dir or ""):
            self.open_dir(folder)
        find_folder_image.cache_clear()
        self.load_folder(folder, select=files or None)
        if files:
            self.statusBar().showMessage("Descargado. Edita los metadatos, ponle portada y guarda.")

    def web_artist(self, kind, name):
        name = (name or "").strip()
        if not name:
            return
        if kind == "wiki":
            lang = i18n.CUR if i18n.CUR in ("es", "en", "ru") else "es"
            url = f"https://{lang}.wikipedia.org/wiki/Special:Search?go=Go&search=" + quote(name)
        elif kind == "youtube":
            url = "https://www.youtube.com/results?search_query=" + quote_plus(name)
        elif kind == "tidal":
            url = "https://tidal.com/search?q=" + quote(name)
        elif kind == "qobuz":
            url = "https://www.qobuz.com/search?q=" + quote_plus(name)
        else:
            url = "https://open.spotify.com/search/" + quote(name)
        app = {"spotify": ("spotify", "spotify:search:" + quote(name)),
               "tidal": ("tidal", "tidal://search/" + quote(name))}.get(kind)
        if app and app_installed(app[0]):   # programa instalado: se abre directamente en él
            if QDesktopServices.openUrl(QUrl(app[1])):
                self.statusBar().showMessage(f"Abriendo «{name}» en {kind.capitalize()}…")
                return
        QDesktopServices.openUrl(QUrl(url))
        self.statusBar().showMessage(f"Abriendo «{name}» en el navegador…")

    def web_song(self, kind):
        p = self.current_path()
        if not p:
            self.statusBar().showMessage("Selecciona una canción primero.")
            return
        artist, title = self.val(p, "artist"), self.val(p, "title")
        title = title or os.path.splitext(os.path.basename(p))[0]
        if kind == "wiki":
            self.web_artist("wiki", artist or title)
        else:
            self.web_artist(kind, f"{artist} {title}".strip())

    def add_person_actions(self, m, name):
        name = (name or "").strip()
        if not name:
            return
        m.addSeparator()
        hd = m.addAction(f"👤 {name}")
        hd.setEnabled(False)
        m.addAction(T("📖 Historia del artista (Wikipedia)"), lambda: self.web_artist("wiki", name))
        m.addAction(T("▶️ Buscar artista en YouTube"), lambda: self.web_artist("youtube", name))
        m.addAction(T("🟢 Buscar artista en Spotify"), lambda: self.web_artist("spotify", name))
        m.addAction(T("🌊 Buscar artista en Tidal"), lambda: self.web_artist("tidal", name))
        m.addAction(T("🎧 Buscar artista en Qobuz"), lambda: self.web_artist("qobuz", name))

    def person_menu(self, le, pos):
        m = le.createStandardContextMenu()
        self.add_person_actions(m, le.text())
        m.exec(le.mapToGlobal(pos))

    def open_tag_source(self, source):
        paths = self.selected_paths()
        if not paths:
            cp = self.current_path()
            paths = [cp] if cp and os.path.isfile(cp) else []
        if not paths:
            QMessageBox.information(self, "Etiquetas", T("Selecciona una canción."))
            return
        token = secret.get(self.cfg, "discogs_token")
        if source == "discogs" and not token:
            QMessageBox.information(self, "Discogs", "Discogs necesita un token personal gratuito.\nPégalo en Ajustes → Fuentes de etiquetas.")
            self.open_settings(3)
            return
        self.apply_form()
        p = paths[0]
        import tagsource
        dlg = tagsource.TagSourceDialog(source, token, self.val(p, "artist"),
                                        self.val(p, "title") or os.path.splitext(os.path.basename(p))[0],
                                        self.val(p, "album"), self)
        dlg.applied.connect(lambda fields, cover, p=p: self.apply_external(p, fields, cover))
        i18n.retranslate(dlg)
        dlg.show()
        self._tagdlg = dlg

    def apply_external(self, path, fields, cover):
        d = self.pending.setdefault(path, {})
        d.update(fields)
        if cover:
            data = prepare_cover(cover, self.cover_side())
            if data:
                d["_cover"] = data
        self.mark_items()
        self.on_select()
        self.statusBar().showMessage("Etiquetas aplicadas a «%s» (pendientes de guardar, en naranja)." % os.path.basename(path))

    def youtube_current(self, external=True):
        p = self.current_path()
        if not p or not os.path.isfile(p):
            QMessageBox.information(self, "YouTube", T("Selecciona una canción."))
            return
        self.open_youtube(p, external)
