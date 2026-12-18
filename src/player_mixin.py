"""Reproductor: barra de abajo, cola y listas de reproducción, visualizador, modo celular / mini, volumen, salida de audio y teclas multimedia de Windows.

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


class PlayerMixin:

    def on_media_button(self, name):
        """Botones del panel multimedia de Windows o teclas multimedia del teclado."""
        if self.player is None:
            return
        # una tecla multimedia puede llegar a la vez por aquí y por los atajos de música del programa: si la misma
        # acción acaba de hacerse (menos de 0,3 s), no se repite (antes saltaba dos canciones)
        keys = getattr(self, "music_keys", None)
        act = {"next": "hk_next", "prev": "hk_prev", "play": "hk_pause", "pause": "hk_pause"}.get(name)
        if keys is not None and act is not None:
            now = time.monotonic()
            if now - keys.last_fire.get(act, 0) < 0.30:
                return
            keys.last_fire[act] = now
        st = self.player.playbackState()
        if name == "next":
            self.step_play(1)
        elif name == "prev":
            self.step_play(-1)
        elif name == "stop":
            self.stop_play()
        elif (name == "play") != (st == QMediaPlayer.PlaybackState.PlayingState):
            self.toggle_play()

    def media_state(self, st=None):
        if self.media is None or self.player is None:
            return
        st = self.player.playbackState()
        self.media.set_state("playing" if st == QMediaPlayer.PlaybackState.PlayingState else
                             "paused" if st == QMediaPlayer.PlaybackState.PausedState else "stopped")

    def media_track(self, path):
        if self.media is None or not path:
            return
        try:
            cover = self.cover_data_of(path)
        except Exception:
            cover = None
        self.media.set_track(self.val(path, "title") or os.path.splitext(os.path.basename(path))[0],
                             self.val(path, "artist"), self.val(path, "album"), bytes(cover) if cover else b"")

    # ------------------------------------------------------------ Reproductor
    def set_now(self, title, sub=""):
        fm = self.now_lbl.fontMetrics()
        self.now_lbl.setText(fm.elidedText(title, Qt.TextElideMode.ElideRight, 235))
        self.now_lbl.setToolTip(title)
        self.now_sub.setText(self.now_sub.fontMetrics().elidedText(sub, Qt.TextElideMode.ElideRight, 235))

    def build_player_bar(self):
        """Reproductor a lo ancho en la parte de abajo de la ventana (ahorra espacio)."""
        bar = QFrame()
        bar.setObjectName("playerbar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(0, 0, 4, 0)
        h.setSpacing(6)
        self.now_cover = QLabel()
        self.now_cover.setObjectName("nowcover")
        self.now_cover.setFixedSize(52, 52)
        self.now_cover.setScaledContents(True)
        self.now_cover.setPixmap(self.default_icon.pixmap(52, 52))
        self.now_lbl = QLabel(T("Doble clic en una canción para reproducirla"))
        self.now_lbl.setObjectName("nowtitle")
        self.now_sub = QLabel("")
        self.now_sub.setObjectName("hint")
        for w_ in (self.now_lbl, self.now_sub):   # títulos y artistas: la traducción automática no los toca
            w_.setProperty("no_i18n", True)
        info = QVBoxLayout()
        info.setSpacing(1)
        info.addWidget(self.now_lbl)
        info.addWidget(self.now_sub)
        infow = QWidget()
        infow.setLayout(info)
        infow.setFixedWidth(245)
        self.btn_prev, self.btn_play = GlyphButton("prev"), PlayButton()
        self.btn_stop, self.btn_next = GlyphButton("stop"), GlyphButton("next")
        for b, tip in ((self.btn_prev, "Anterior"), (self.btn_play, "Reproducir / pausa (Espacio)"),
                       (self.btn_stop, "Detener"), (self.btn_next, "Siguiente")):
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.seek = ClickSlider(Qt.Orientation.Horizontal)
        self.time_lbl = QLabel("0:00 / 0:00")
        self.time_lbl.setObjectName("hint")
        self.btn_mute = QPushButton()
        self.btn_mute.setIcon(icons.vicon("vol3"))
        self.btn_mute.setObjectName("tbtn")
        self.btn_mute.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mute.setToolTip("Silenciar")
        self.btn_mute.installEventFilter(self)
        self.vol = ClickSlider(Qt.Orientation.Vertical)
        self.vol.setRange(0, 100)
        self.vol.setValue(50)          # cada vez que se abre el programa empieza a la mitad
        self.vol.wheel_step = 5
        self.vol.tip_fn = lambda v: f"Volumen: {v}%"
        self.seek.tip_fn = lambda v: f"{fmt_ms(v)} / {fmt_ms(self.seek.maximum())}"
        for w in (self.now_cover, infow):
            w.setParent(bar)   # siguen existiendo para el resto del código, pero ocultos
            w.hide()
        self.btn_list = GlyphButton("list")
        self.btn_list.setToolTip("Lista de reproducción")
        self.btn_list.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_list.clicked.connect(self.toggle_library)
        self.btn_list.setToolTip("Todas las canciones, carpetas, artistas y géneros (para elegir qué reproducir)")
        self.btn_fx = GlyphButton("fx")
        self.btn_fx.setToolTip("Ajustes de la canción: graves, agudos, tempo, tono, velocidad, bucle, eco…")
        self.btn_fx.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_fx.clicked.connect(self.open_fx)
        self.btn_list.setParent(bar)   # ya no va en la barra (lo hace el botón redondo ☰); se conserva escondido
        self.btn_list.hide()
        h.addWidget(self.btn_prev)
        h.addWidget(self.btn_play)
        h.addWidget(self.btn_next)
        h.addWidget(self.btn_stop)
        self.viz = VizBar(lambda: self.player.position() if self.player is not None else 0)
        self.seek.setFixedWidth(self.viz.width())
        seekbox = QWidget()
        sg = QGridLayout(seekbox)
        sg.setContentsMargins(0, 0, 0, 0)
        sg.addWidget(self.viz, 0, 0)
        sg.addWidget(self.seek, 0, 0)
        h.addWidget(seekbox)
        h.addWidget(self.time_lbl)
        h.addWidget(self.btn_fx)
        self.btn_phone = GlyphButton("phone")
        self.btn_phone.setToolTip("Modo celular: abre o cierra el reproductor grande (a la derecha)")
        self.btn_phone.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_phone.clicked.connect(self.toggle_phone)
        h.addWidget(self.btn_phone)
        self.btn_mini = GlyphButton("mini")
        self.btn_mini.setToolTip("Modo ventana: una ventanita con solo la portada y los botones (se puede mover y agrandar)")
        self.btn_mini.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mini.clicked.connect(self.open_cover_window)
        h.addWidget(self.btn_mini)
        self.volbox = VolBox(self.btn_mute, self.vol)
        h.addWidget(self.volbox)
        self.disc = SpinDisc(40)
        h.addWidget(self.disc)
        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_stop.clicked.connect(self.stop_play)
        self.btn_prev.clicked.connect(lambda: self.step_play(-1))
        self.btn_next.clicked.connect(lambda: self.step_play(1))
        if HAS_AUDIO:
            self.player = QMediaPlayer()
            self.audio = QAudioOutput()
            self.player.setAudioOutput(self.audio)
            self.audio.setVolume(vol_curve(50))
            # Qt se queda con el altavoz que era el predeterminado al abrir el programa: si luego cambias a audífonos,
            # Bluetooth o la tele, seguía mandando el sonido al anterior (la canción avanzaba pero no se oía).
            self.out_choice = self.cfg.value("audio_out", "") or ""
            self.mdev = QMediaDevices(self)
            self.mdev.audioOutputsChanged.connect(self.follow_audio_output)
            self.out_t = QTimer(self)
            self.out_t.setInterval(3000)
            self.out_t.timeout.connect(self.follow_audio_output)
            self.out_t.start()
            self.follow_audio_output()
            self.player.positionChanged.connect(self.on_pos)
            self.player.durationChanged.connect(self.on_dur)
            self.player.playbackStateChanged.connect(self.on_state)
            self.player.mediaStatusChanged.connect(self.on_media_status)
            self.player.errorOccurred.connect(self.on_player_error)
            self.seek.sliderReleased.connect(lambda: self.player.setPosition(self.seek.value()))
            self.seek.seekTo.connect(self.player.setPosition)
            self.vol.valueChanged.connect(self.on_vol)
            self.btn_mute.clicked.connect(self.toggle_mute)
        else:
            self.set_now(T("Sin reproductor integrado"), T("El doble clic abrirá tu reproductor predeterminado"))
            for w in (self.btn_prev, self.btn_play, self.btn_stop, self.btn_next, self.btn_list, self.seek, self.vol, self.btn_fx):
                w.setEnabled(False)
        return bar

    def follow_audio_output(self):
        """Manda el sonido al altavoz elegido en Reproducción → Salida de audio o, si es «el de Windows», al que
        Windows tenga como predeterminado en este momento."""
        if self.player is None:
            return
        want = None
        if self.out_choice:
            want = next((d for d in QMediaDevices.audioOutputs() if bytes(d.id()).hex() == self.out_choice), None)
        if want is None:
            want = QMediaDevices.defaultAudioOutput()
        if want.isNull():
            return
        if bytes(self.audio.device().id()) != bytes(want.id()):
            self.audio.setDevice(want)

    def fill_out_menu(self, menu):
        menu.clear()
        if self.player is None:
            menu.addAction(T("(sin reproductor)")).setEnabled(False)
            return
        g = QActionGroup(menu)
        cur = self.out_choice
        a = menu.addAction(T("El predeterminado de Windows (sigue al que elijas en Windows)"))
        a.setCheckable(True)
        a.setChecked(not cur)
        a.triggered.connect(lambda: self.set_audio_out(""))
        g.addAction(a)
        menu.addSeparator()
        for d in QMediaDevices.audioOutputs():
            hid = bytes(d.id()).hex()
            a = menu.addAction(d.description())
            a.setCheckable(True)
            a.setChecked(hid == cur)
            a.triggered.connect(lambda _=False, h=hid: self.set_audio_out(h))
            g.addAction(a)

    def set_audio_out(self, hid):
        self.out_choice = hid
        self.cfg.setValue("audio_out", hid)
        self.follow_audio_output()
        self.statusBar().showMessage(T("Salida de audio: ") + (self.audio.device().description() if self.player else ""))

    def play_item(self, item, user=True):
        path = item.data(PATH_ROLE) if item is not None else None
        if not path:
            return
        self.pl_active = False   # reproducir desde la carpeta: sigue el orden de la carpeta
        # se guarda el orden de ESTA carpeta: si luego abres otra, «siguiente» y «anterior» siguen en esta
        self.mini_seq = self.list_seq()
        if user:
            self._err_run = 0
        self.play_file(path)
        if user:
            self.expand_player()

    def toggle_library(self):
        """Botón ☰ de la barra: abre a la derecha la lista para elegir qué reproducir (todas las canciones, carpetas,
        artistas y géneros); otro clic la cierra. La lista de reproducción propia sigue en el botón redondo ☰."""
        inner = getattr(self.mobile, "inner", None) if self.mobile is not None else None
        if inner is None:
            self.show_playlist()
            return
        if getattr(self, "mini", None) is not None and self.mini.in_use():
            self.exit_mini()
        if self.mobile.isVisible() and inner.lib.isVisible() and not getattr(self.mobile, "_closing", False):
            self.mobile.close_panel()
            return
        if not self.mobile.isVisible():
            self.mobile.open_panel()
        if not inner.lib.isVisible():
            inner.open_library()

    def toggle_phone(self):
        """Botón de celular de la barra: muestra u oculta el reproductor grande del borde derecho."""
        if self.mobile is None:
            return
        if getattr(self, "mini", None) is not None and self.mini.in_use():
            self.exit_mini()   # estaba en su ventana aparte: vuelve al editor
        inner = getattr(self.mobile, "inner", None)
        if self.mobile.isVisible() and not getattr(self.mobile, "_closing", False):
            if inner is not None and inner.lib.isVisible():
                inner.close_library()   # estaba mostrando la lista: pasa al reproductor
            else:
                self.mobile.close_panel()
        else:
            if inner is not None and inner.lib.isVisible():
                inner.close_library()
            self.mobile.open_panel()

    def open_cover_window(self):
        """Botón de ventanita de la barra: la ventanita «solo la portada», con el editor abierto."""
        if self.player is None:
            return
        if self.mini is not None and self.mini.in_use() and self.mini.compact.isVisible():
            self.exit_mini()   # ya estaba: se cierra (el botón la abre y la cierra)
            return
        self.enter_mini(True, compact=True)

    def expand_player(self):
        """Con el estilo celular, al reproducir (doble clic, «Reproducir»…) se despliega el reproductor grande."""
        if getattr(self, "mini", None) is not None and self.mini.in_use():
            return   # en modo reproductor el editor está escondido
        if (getattr(self, "player_style", "classic") == "mobile" and self.mobile is not None
                and not self.mobile.isVisible() and int(self.cfg.value("auto_expand", 1) or 0)):
            self.mobile.open_panel()

    def keep_list_scroll(self):
        """Al poner una canción la lista no debe moverse: se recuerda dónde estaba y se devuelve ahí después de marcar
        la canción que suena (en vista de iconos marcarla podía recolocar las tarjetas y saltar de sitio)."""
        vs, hs = self.list.verticalScrollBar(), self.list.horizontalScrollBar()
        pos = (vs.value(), hs.value())

        def back():
            if (vs.value(), hs.value()) != pos:
                vs.setValue(pos[0])
                hs.setValue(pos[1])
        QTimer.singleShot(0, back)
        QTimer.singleShot(120, back)

    def play_file(self, path):
        if self.player is None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            return
        self.keep_list_scroll()
        self._held_file = None
        self._pending_seek = None
        self._play_token = getattr(self, "_play_token", 0) + 1
        self.playing_path = path
        self.player.setSource(QUrl.fromLocalFile(path))
        self.player.play()
        self.refresh_now(path)
        self.start_viz(path)

    def refresh_now(self, path):
        """Pone en todos los reproductores (barra, panel grande, ventanita, Windows) el título y la portada de path."""
        if getattr(self, "mobile", None) is not None and self.mobile.isVisible():
            self.mobile.track_changed(path)
        if getattr(self, "mini", None) is not None and self.mini.in_use():
            self.mini.track_changed(path)
        self.media_track(path)
        artist, album = self.val(path, "artist"), self.val(path, "album")
        self.set_now(self.val(path, "title") or os.path.splitext(os.path.basename(path))[0],
                     " · ".join(x for x in (artist, album) if x))
        pm = QPixmap()
        data = self.cover_data_of(path)
        if data and pm.loadFromData(data) and not pm.isNull():
            self.now_cover.setPixmap(pm)
            self.disc.set_cover(pm)
        else:
            self.now_cover.setPixmap(self.default_icon.pixmap(52, 52))
            self.disc.set_cover(None)
        self.apply_cover_colors(data)
        self.pl_mark()
        self.mark_items()

    def toggle_play(self):
        if self.player is None:
            return
        held = getattr(self, "_held_file", None)
        if held:   # la canción está suelta un momento (guardando sus etiquetas): se recuerda para después
            held["playing"] = not held["playing"]
            held["loaded"] = True
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        elif self.player.source().isEmpty() and self.playing_path and os.path.isfile(self.playing_path):
            self.play_file(self.playing_path)   # se había soltado el archivo (ajustes, guardar): vuelve a la misma
        elif self.player.source().isEmpty():
            it = next((self.list.item(r) for r in range(self.list.count())
                       if self.list.item(r).data(KIND_ROLE) != "dir"), None)
            self.play_item(it)
        else:
            self.player.play()
            self.expand_player()

    def stop_play(self):
        held = getattr(self, "_held_file", None)
        if held:
            held["playing"] = held["loaded"] = False
        if self.player is not None:
            self.player.stop()
            self.apply_cover_colors(None)

    def apply_cover_colors(self, data):
        """Tiñe el reproductor (la barra de abajo) con el color de la portada que suena, si la opción está activa.
        Antes se teñía todo el programa (botones de los diálogos, carpeta elegida, pestañas…) y quedaba desordenado:
        ahora el resto conserva tu color de acento. Los reproductores grandes ya pintan su fondo con la portada."""
        if not int(self.cfg.value("cover_colors", 1) or 0):
            data = None
        col = dominant_color(data, self.theme == "dark") if data else None
        if col == getattr(self, "_cur_tint", "x"):
            return
        self._cur_tint = col
        self.tint_player(col)

    def tint_player(self, col):
        """col = color (#rrggbb) para el botón de reproducir, la barra de avance, la onda y el disco; None = el de siempre."""
        for w in (getattr(self, "player_bar", None), getattr(self, "wide_viz", None)):
            if w is None:
                continue
            if not col:
                w.setPalette(QPalette())
                w.setStyleSheet("")
                continue
            c = QColor(col)
            pal = w.palette()
            for grp in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
                pal.setColor(grp, QPalette.ColorRole.Highlight, c)
            w.setPalette(pal)
            hov = c.lighter(125).name()
            w.setStyleSheet(
                f"QPushButton#playbtn {{ background: {c.name()}; }} QPushButton#playbtn:hover {{ background: {hov}; }}"
                f"QSlider::sub-page:horizontal {{ background: {c.name()}; }}"
                f"QSlider::handle:horizontal {{ border-color: {c.name()}; }}")
            for ch in w.findChildren(QWidget):
                ch.update()

    def toggle_cover_colors(self, on):
        self.cfg.setValue("cover_colors", 1 if on else 0)
        self._cur_tint = "x"
        p = self.playing_path
        self.apply_cover_colors(self.cover_data_of(p) if p and on else None)

    # ------------------------------------------------- Visualizador
    def start_viz(self, path):
        """El análisis para animar los cuadritos lee la canción entera: se espera un momento antes de empezarlo, así
        al pasar canciones rápido (mantener AvPág, varios «siguiente») no se lanzan muchos a la vez."""
        self.viz.set_data(None, 25)
        if not hasattr(self, "_viz_workers"):
            self._viz_workers = set()
        for old in self._viz_workers:
            old.requestInterruption()
        t = getattr(self, "_viz_delay", None)
        if t is None:
            t = self._viz_delay = QTimer(self)
            t.setSingleShot(True)
            t.setInterval(400)
            t.timeout.connect(self._start_viz_now)
        self._viz_path = path
        t.start()

    def _start_viz_now(self):
        path = getattr(self, "_viz_path", None)
        if not path or path != self.playing_path:
            return
        w = VizWorker(path, VizBar.COLS)
        self._viz_workers.add(w)   # se conserva hasta que termine (evita destruir un hilo en marcha)
        w.ready.connect(self.viz_ready)
        w.finished.connect(lambda w=w: self._viz_workers.discard(w))
        w.start()

    def stop_viz_workers(self, ms=1500):
        """Al cerrar el programa: pide parar los análisis en marcha y espera un poco a que terminen."""
        t = getattr(self, "_viz_delay", None)
        if t is not None:
            t.stop()
        workers = list(getattr(self, "_viz_workers", ()))
        for w in workers:
            w.requestInterruption()
        end = time.monotonic() + ms / 1000.0
        for w in workers:
            w.wait(max(1, int((end - time.monotonic()) * 1000)))

    def viz_ready(self, path, arr, fps):
        if path == self.playing_path:
            self.viz.set_data(arr, fps)
            if getattr(self, "mini", None) is not None:
                self.mini.set_viz(path, arr)
            inner = getattr(getattr(self, "mobile", None), "inner", None)
            if inner is not None:
                inner.set_viz(path, arr)

    # ------------------------------------------------- Modo reproductor
    def enter_mini(self, detached=False, compact=False):
        """Modo reproductor: una ventana aparte con el reproductor. detached=True: el editor sigue abierto (dos
        ventanas, cada una en la barra de tareas); False: el editor se esconde y queda solo el reproductor."""
        if self.player is None:
            self.statusBar().showMessage(T("El reproductor integrado no está disponible."))
            return
        import miniplayer
        if self.mini is None:
            self.mini = miniplayer.MiniPlayer(self, inspect_file, tech_info, read_tags, AUDIO_EXT, find_folder_image)
        # compact=True: la ventanita «solo la portada»; False: el reproductor completo (estilo celular)
        self.cfg.setValue("mini_compact", 1 if compact else 0)
        if self.mini.in_use():
            self.set_mini_detached(detached)
            if compact and not self.mini.compact.isVisible():
                self.mini.enter_compact()
            elif not compact and self.mini.compact.isVisible():
                self.mini.leave_compact()
            return
        self._mini_was_max = self.isMaximized()
        self.mini_detached = bool(detached)
        self.mini.track_changed(self.playing_path)
        self.mini.place_initial(self.frameGeometry())
        self.mini.open_window()
        if detached:
            if getattr(self, "mobile", None) is not None and self.mobile.isVisible():
                self.mobile.close_panel()   # el reproductor ya está en su ventana: no hace falta el panel
        else:
            self.hide()

    def set_mini_detached(self, on):
        """Con el reproductor ya abierto: mostrar también el editor (dos ventanas) o esconderlo."""
        if self.mini is None or not self.mini.in_use():
            return
        self.mini_detached = bool(on)
        self.mini.sync_mode()
        if on:
            if getattr(self, "_mini_was_max", False):
                self.showMaximized()
            else:
                self.showNormal()
            if getattr(self, "mobile", None) is not None and self.mobile.isVisible():
                self.mobile.close_panel()
            for w_ in (self.mini, self.mini.compact):   # el reproductor queda delante
                if w_.isVisible():
                    w_.raise_()
        else:
            self._mini_was_max = self.isMaximized()
            self.hide()

    def app_closing(self):
        """True mientras se cierra el programa (no se debe volver a mostrar el editor ni nada)."""
        app = QApplication.instance()
        return bool(getattr(self, "_closing", False) or (app is not None and app.property("closing")))

    def exit_mini(self):
        if self.app_closing():   # se está cerrando el programa: solo esconder el reproductor, sin reabrir el editor
            if self.mini is not None:
                self.mini.leave()
            return
        was_detached = getattr(self, "mini_detached", False)
        self.mini_detached = False
        if self.mini is not None:
            self.mini.leave()
        if not was_detached or not self.isVisible():
            if getattr(self, "_mini_was_max", False):
                self.showMaximized()
            else:
                self.showNormal()
        self.raise_()
        self.activateWindow()
        if getattr(self, "mobile", None) is not None and self.mobile.isVisible():
            self.mobile.track_changed(self.playing_path)

    def quit_from_mini(self):
        self.exit_mini()
        QTimer.singleShot(0, self.close)

    # ------------------------------------------------- Lista de reproducción
    QUEUE = "Cola actual"

    def pl_load(self):
        try:
            lists = json.loads(str(self.cfg.value("playlists", "{}") or "{}"))
        except ValueError:
            lists = {}
        if not isinstance(lists, dict):
            lists = {}
        if self.QUEUE not in lists:
            try:
                old = json.loads(str(self.cfg.value("playlist", "[]") or "[]"))
            except ValueError:
                old = []
            lists[self.QUEUE] = old if isinstance(old, list) else []
        self.pl_lists = {k: [p for p in v if isinstance(p, str) and os.path.isfile(p)]
                         for k, v in lists.items() if isinstance(v, list)}
        name = str(self.cfg.value("pl_name", self.QUEUE))
        self.pl_name = name if name in self.pl_lists else self.QUEUE
        self.playlist = self.pl_lists[self.pl_name]

    def pl_save(self):
        self.cfg.setValue("playlists", json.dumps(self.pl_lists))
        self.cfg.setValue("pl_name", self.pl_name)

    def pl_switch(self, name):
        if name not in self.pl_lists:
            return
        self.pl_name = name
        self.playlist = self.pl_lists[name]
        self.pl_save()
        self.pl_refresh()

    def pl_new(self, copy=False):
        name, ok = QInputDialog.getText(self, "Nueva lista de reproducción",
                                        "Nombre de la lista:" if not copy else "Guardar esta lista como:")
        name = (name or "").strip()
        if not ok or not name:
            return
        if name in self.pl_lists:
            QMessageBox.information(self, "Lista de reproducción", "Ya existe una lista con ese nombre.")
            return
        self.pl_lists[name] = list(self.playlist) if copy else []
        self.pl_switch(name)

    def pl_delete(self):
        if self.pl_name == self.QUEUE:
            self.pl_clear()
            return
        q = QMessageBox.question(self, "Eliminar lista", f"¿Eliminar la lista «{self.pl_name}»? (Las canciones no se borran.)")
        if q == QMessageBox.StandardButton.Yes:
            del self.pl_lists[self.pl_name]
            self.pl_switch(self.QUEUE)

    def pl_expand(self, paths):
        out = []
        for p in paths:
            if os.path.isdir(p):
                for root, dirs, files in os.walk(p):
                    dirs.sort(key=str.lower)
                    for f in sorted(files, key=str.lower):
                        if os.path.splitext(f)[1].lower() in AUDIO_EXT:
                            out.append(os.path.join(root, f))
            elif os.path.isfile(p) and os.path.splitext(p)[1].lower() in AUDIO_EXT:
                out.append(p)
        return out

    def pl_add(self, paths):
        have = set(self.playlist)
        new = [p for p in self.pl_expand(paths) if p not in have]
        self.playlist.extend(new)
        self.pl_save()
        self.pl_refresh()
        self.statusBar().showMessage(f"{len(new)} canción(es) añadida(s) a «{self.pl_name}» ({len(self.playlist)} en total).")

    def play_folder(self, folder):
        files = self.pl_expand([folder])
        if not files:
            self.statusBar().showMessage("Esa carpeta no tiene canciones.")
            return
        self.pl_switch(self.QUEUE)
        self.playlist[:] = files
        self.pl_save()
        self.pl_active = True
        self.play_file(files[0])
        self.pl_refresh()
        nombre = os.path.basename(os.path.normpath(folder)) or folder
        self.statusBar().showMessage(f"Reproduciendo la carpeta «{nombre}» ({len(files)} canciones).")

    def pl_label(self, i, p):
        name = os.path.splitext(os.path.basename(p))[0]
        return ("▶  " if p == self.playing_path and self.pl_active else "") + f"{i + 1}. {name}"

    def pl_refresh(self):
        lw = getattr(self, "pl_list", None)
        if lw is None:
            return
        lw.blockSignals(True)
        lw.clear()
        for i, p in enumerate(self.playlist):
            it = QListWidgetItem(self.pl_label(i, p))
            it.setData(PATH_ROLE, p)
            it.setToolTip(p)
            it.setSizeHint(QSize(10, 38))
            lw.addItem(it)
            if p == self.playing_path and self.pl_active:
                lw.setCurrentItem(it)
        lw.blockSignals(False)
        self.pl_combo.blockSignals(True)
        self.pl_combo.clear()
        self.pl_combo.addItems(list(self.pl_lists))
        self.pl_combo.setCurrentText(self.pl_name)
        self.pl_combo.blockSignals(False)
        self.pl_count.setText(f"{len(self.playlist)} canciones")

    def pl_mark(self):
        """Al cambiar de canción solo se mueve la marca ▶ de la cola (antes se rehacía la lista entera en cada
        canción, aunque el panel estuviera cerrado). Si la cola cambió y el panel está cerrado, se rehace al abrirlo."""
        lw = getattr(self, "pl_list", None)
        if lw is None:
            return
        same = lw.count() == len(self.playlist) and all(
            lw.item(i).data(PATH_ROLE) == p for i, p in enumerate(self.playlist))
        if not same:
            panel = getattr(self, "pl_panel", None)
            if panel is not None and panel.isVisible():
                self.pl_refresh()
            return   # show_playlist la rehace al abrir el panel
        lw.blockSignals(True)
        for i, p in enumerate(self.playlist):
            it = lw.item(i)
            txt = self.pl_label(i, p)
            if it.text() != txt:
                it.setText(txt)
            if txt.startswith("▶"):
                lw.setCurrentItem(it)
        lw.blockSignals(False)

    def pl_update_np(self):
        if getattr(self, "np_title", None) is None:
            return
        st = self.player.playbackState() if self.player is not None else None
        if not self.playing_path or st == QMediaPlayer.PlaybackState.StoppedState:
            self.np_title.setText(T("Nada sonando"))
            self.np_sub.setText(T("Doble clic en una canción para reproducirla"))
            self.np_cover.setPixmap(self.default_icon.pixmap(64, 64))
            return
        self.np_title.setText(self.now_lbl.toolTip() or self.now_lbl.text())
        icon = T("▶ Reproduciendo") if st == QMediaPlayer.PlaybackState.PlayingState else T("⏸ En pausa")
        self.np_sub.setText(f"{icon} · {self.now_sub.toolTip() or self.now_sub.text()}".strip(" ·"))
        pm = self.now_cover.pixmap()
        if pm is not None and not pm.isNull():
            self.np_cover.setPixmap(rounded_pm(pm.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                                          Qt.TransformationMode.SmoothTransformation), 10))

    def pl_sync(self):
        self.playlist[:] = [self.pl_list.item(r).data(PATH_ROLE) for r in range(self.pl_list.count())]
        self.pl_save()
        self.pl_refresh()

    def pl_remove(self):
        rows = sorted((self.pl_list.row(it) for it in self.pl_list.selectedItems()), reverse=True)
        for r in rows:
            del self.playlist[r]
        self.pl_save()
        self.pl_refresh()

    def pl_clear(self):
        self.playlist.clear()
        self.pl_save()
        self.pl_refresh()

    def pl_play(self, li):
        p = li.data(PATH_ROLE)
        if p and os.path.isfile(p):
            self.pl_active = True
            self.play_file(p)

    def pl_export(self):
        if not self.playlist:
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Guardar lista de reproducción", f"{self.pl_name}.m3u8", "Lista M3U (*.m3u8 *.m3u)")
        if fn:
            try:
                with open(fn, "w", encoding="utf-8") as fh:
                    fh.write("#EXTM3U\n" + "\n".join(self.playlist) + "\n")
                self.statusBar().showMessage(f"Lista guardada en {fn}")
            except OSError as e:
                QMessageBox.warning(self, "Error", str(e))

    def pl_import(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Cargar lista de reproducción", "", "Lista M3U (*.m3u8 *.m3u)")
        if not fn:
            return
        try:
            base = os.path.dirname(fn)
            with open(fn, encoding="utf-8", errors="replace") as fh:
                items = [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]
        except OSError as e:
            QMessageBox.warning(self, "Error", str(e))
            return
        self.playlist[:] = [p for p in (x if os.path.isabs(x) else os.path.join(base, x) for x in items) if os.path.isfile(p)]
        self.pl_save()
        self.pl_refresh()

    def build_pl_panel(self, central):
        """Panel flotante con la lista de reproducción: se despliega sobre la columna derecha (portada, géneros, letra)."""
        panel = QFrame(central)
        panel.setObjectName("plpanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)
        t = QLabel("Reproduciendo ahora")
        f = t.font()
        f.setBold(True)
        t.setFont(f)
        v.addWidget(t)
        card = QFrame()
        card.setObjectName("npcard")
        ch = QHBoxLayout(card)
        ch.setContentsMargins(8, 8, 8, 8)
        self.np_cover = QLabel()
        self.np_cover.setFixedSize(64, 64)
        ch.addWidget(self.np_cover)
        col = QVBoxLayout()
        self.np_title = QLabel(T("Nada sonando"))
        self.np_title.setProperty("no_i18n", True)   # muestra títulos de canciones
        self.np_title.setWordWrap(True)
        ft = self.np_title.font()
        ft.setBold(True)
        self.np_title.setFont(ft)
        self.np_sub = QLabel("")
        self.np_sub.setObjectName("hint")
        self.np_sub.setWordWrap(True)
        self.np_sub.setProperty("no_i18n", True)
        col.addWidget(self.np_title)
        col.addWidget(self.np_sub)
        col.addStretch(1)
        ch.addLayout(col, 1)
        v.addWidget(card)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.pl_combo = QComboBox()
        self.pl_combo.activated.connect(lambda _=0: self.pl_switch(self.pl_combo.currentText()))
        row.addWidget(self.pl_combo, 1)
        for text, tip, fn in (("＋", "Crear una lista nueva", self.pl_new), ("🗑", "Eliminar la lista (o vaciar la cola)", self.pl_delete)):
            b = QPushButton(text)
            b.setObjectName("iconbtn")
            b.setFixedSize(34, 34)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, f=fn: f())
            row.addWidget(b)
        more = QPushButton("⋯")
        more.setObjectName("iconbtn")
        more.setFixedSize(34, 34)
        more.setToolTip("Más opciones")
        mm = TMenu(self)
        mm.addAction("💾 Guardar esta lista con otro nombre…", lambda: self.pl_new(copy=True))
        mm.addAction("➖ Quitar las seleccionadas (Supr)", self.pl_remove)
        mm.addAction("🧹 Vaciar la lista", self.pl_clear)
        mm.addSeparator()
        mm.addAction("📤 Exportar como archivo .m3u8…", self.pl_export)
        mm.addAction("📥 Importar archivo .m3u8…", self.pl_import)
        more.setMenu(mm)
        row.addWidget(more)
        v.addLayout(row)
        self.pl_list = PlaylistList()
        self.pl_list.dropped.connect(self.pl_add)
        self.pl_list.reordered.connect(self.pl_sync)
        self.pl_list.itemDoubleClicked.connect(self.pl_play)
        sc = QShortcut(QKeySequence("Delete"), self.pl_list)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(self.pl_remove)
        v.addWidget(self.pl_list, 1)
        hint = QLabel("Arrastra aquí canciones o carpetas. Arrastra para ordenar. Doble clic para reproducir.")
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        v.addWidget(hint)
        self.pl_count = QLabel("")
        self.pl_count.setObjectName("hint")
        v.addWidget(self.pl_count)
        v.addSpacing(46)   # deja libre el botón flotante
        panel.hide()
        self.pl_panel = panel
        fab = QPushButton(central)
        fab.setIcon(icons.vicon("menu", "white"))
        fab.setIconSize(QSize(20, 20))
        fab.setObjectName("fab")
        fab.setFixedSize(40, 40)
        fab.setCursor(Qt.CursorShape.PointingHandCursor)
        fab.setToolTip("Todas las canciones, carpetas, artistas y géneros (para elegir qué reproducir)")
        sh = QGraphicsDropShadowEffect(fab)
        sh.setBlurRadius(18)
        sh.setOffset(0, 3)
        sh.setColor(QColor(0, 0, 0, 150))
        fab.setGraphicsEffect(sh)
        fab.clicked.connect(self.toggle_library)
        self.pl_fab = fab
        central.installEventFilter(self)
        self.main_split.splitterMoved.connect(lambda *a: self.layout_overlay())
        self.mid_split.splitterMoved.connect(lambda *a: self.layout_overlay())
        self.pl_refresh()
        self.pl_update_np()
        i18n.retranslate(panel)
        QTimer.singleShot(0, self.layout_overlay)

    def show_playlist(self):
        """Muestra u oculta el panel flotante de la lista de reproducción."""
        if getattr(self, "player_style", "classic") == "mobile" and self.mobile is not None:
            if not self.mobile.isVisible():
                self.mobile.open_panel()
            self.mobile.show_page(2)   # en el estilo celular la lista va dentro del reproductor
            return
        if self.pl_panel.isVisible():
            self.pl_panel.hide()
            self.pl_fab.setIcon(icons.vicon("menu", "white"))
        else:
            self.layout_overlay()
            self.pl_refresh()
            self.pl_update_np()
            self.pl_panel.show()
            self.pl_panel.raise_()
            self.pl_fab.setIcon(icons.vicon("close", "white"))
            self.pl_fab.raise_()

    def list_seq(self):
        """Canciones de la carpeta que se está viendo, en su orden (sin las subcarpetas)."""
        return [self.list.item(r).data(PATH_ROLE) for r in range(self.list.count())
                if self.list.item(r).data(KIND_ROLE) != "dir"]

    def play_seq(self):
        """Canciones que se van a recorrer: la lista de reproducción activa, o la lista desde la que empezó a sonar
        (la carpeta donde hiciste doble clic o la biblioteca del reproductor), en su orden. Solo si no hay ninguna
        guardada se usa la carpeta que se está viendo."""
        if self.pl_active and self.playlist:
            return list(self.playlist), True
        ms = getattr(self, "mini_seq", None)
        if ms and self.playing_path in ms:
            return list(ms), True
        return self.list_seq(), False

    def set_player_style(self, style, first=False):
        """«classic» = solo la barra de abajo · «mobile» = solo el reproductor estilo celular del borde derecho."""
        if self.mobile is None:
            style = "classic"
        self.player_style = style if style in ("classic", "mobile") else "classic"
        self.cfg.setValue("player_style", self.player_style)
        if self.player_style == "mobile":
            self.player_bar.hide()
            self.pl_fab.hide()            # la lista va dentro del reproductor celular
            self.pl_panel.hide()
            self._central_lay.setContentsMargins(self._central_lay.contentsMargins().left(), 0, 20, 0)   # canal propio para la flechita
            self.statusBar().setMinimumHeight(44)
            self.wide_viz.setGeometry(self.statusBar().rect())
            self.wide_viz.show()
            self.wide_viz.lower()
            self.wide_viz.start()
            self.mobile.tab.show()
            self.mobile.place()
            if not first or int(self.cfg.value("mobile_open", 1) or 0):
                if not self.mobile.isVisible():
                    self.mobile.open_panel()
        else:
            self.player_bar.show()
            self.pl_fab.show()
            self._central_lay.setContentsMargins(self._central_lay.contentsMargins().left(), 0, 0, 0)
            self.statusBar().setMinimumHeight(0)
            self.wide_viz.hide()
            if self.mobile is not None:
                self.mobile.anim.stop()
                self.mobile.hide()
                self.mobile.tab.hide()
        self.layout_overlay()

    def set_shuffle(self, on):
        self.shuffle = bool(on)
        self._shuffle_hist, self._shuffle_fwd, self._shuffle_bag, self._shuffle_key = [], [], [], None
        self.cfg.setValue("shuffle", 1 if on else 0)

    def set_repeat(self, mode):
        self.repeat = mode if mode in ("off", "all", "one") else "off"
        self.cfg.setValue("repeat", self.repeat)

    def step_play(self, d, auto=False):
        if self.player is None:
            return
        if getattr(self, "_held_file", None):
            return   # se están guardando cambios en la canción que suena: no abrir otra mientras tanto
        # «Anterior» con la canción ya empezada (más de 3 s): vuelve a su principio, como en cualquier reproductor
        if d < 0 and not auto and self.playing_path and not self.player.source().isEmpty() \
                and self.player.playbackState() != QMediaPlayer.PlaybackState.StoppedState \
                and self.player.position() > 3000:
            self.player.setPosition(0)
            return
        seq, from_pl = self.play_seq()
        if not seq:
            return
        cur = self.playing_path
        self._last_dir = 1 if d > 0 else -1
        if self.shuffle and len(seq) > 1:
            nxt = self.shuffle_next(seq, cur, d)
        else:
            nxt = self.linear_next(seq, cur, d, allow_restart=from_pl and self.pl_active)
        if nxt is None:
            return
        if from_pl:
            self.play_file(nxt)
        else:
            r = self.row_index.get(nxt)
            if r is None:
                return
            it = self.list.item(r)
            self.play_item(it, user=False)   # sin desplazar la lista: te quedas donde estabas mirando

    def linear_next(self, seq, cur, d, allow_restart=False):
        """La siguiente (d=1) o anterior (d=-1) en orden, saltando archivos que ya no existen."""
        if cur in seq:
            idx = seq.index(cur)
        elif cur and not allow_restart:
            return None   # la canción que suena no está en esta lista: no saltar a la primera de otra carpeta
        else:
            idx = -1 if d > 0 else len(seq)
        n = idx + d
        for _ in range(len(seq)):
            if not 0 <= n < len(seq):
                if getattr(self, "repeat", "off") != "all":
                    return None
                n %= len(seq)   # «repetir todas»: al final vuelve al principio
            if os.path.isfile(seq[n]):
                return seq[n]
            n += d   # ese archivo ya no está (borrado o movido): se pasa al siguiente
        return None

    def shuffle_next(self, seq, cur, d):
        """Aleatorio sin repetir: se baraja la lista y se recorre entera antes de repetir ninguna. «Anterior» vuelve
        por las que ya sonaron, y «siguiente» después de «anterior» rehace el mismo camino."""
        import random
        key = (len(seq), hash(tuple(seq)))
        if getattr(self, "_shuffle_key", None) != key:   # otra lista: se empieza de cero
            self._shuffle_key = key
            self._shuffle_bag, self._shuffle_fwd, self._shuffle_hist = [], [], []
        inseq = set(seq)
        ok = lambda p: p in inseq and p != cur and os.path.isfile(p)
        hist, fwd = self._shuffle_hist, self._shuffle_fwd
        if d < 0:
            while hist:
                p = hist.pop()
                if ok(p):
                    if cur:
                        fwd.append(cur)
                    return p
            return None
        while fwd:
            p = fwd.pop()
            if ok(p):
                if cur:
                    hist.append(cur)
                    del hist[:-500]
                return p
        bag = [p for p in self._shuffle_bag if p != cur]
        for _ in range(2):
            while bag:
                p = bag.pop()
                if ok(p):
                    self._shuffle_bag = bag
                    if cur:
                        hist.append(cur)
                        del hist[:-500]
                    return p
            # ya sonaron todas: se vuelve a barajar (la que acaba de sonar no se repite enseguida)
            bag = [p for p in seq if p != cur]
            random.shuffle(bag)
        self._shuffle_bag = []
        return None

    def on_vol(self, x):
        if self.player is None:
            return
        if x > 0 and self.audio.isMuted():
            self.audio.setMuted(False)
        self.audio.setVolume(vol_curve(x))   # curva de oído: el cambio se siente parejo en todo el recorrido
        self.update_vol_icon()

    def toggle_mute(self):
        if self.player is None:
            return
        self.audio.setMuted(not self.audio.isMuted())
        self.update_vol_icon()

    def update_vol_icon(self):
        v = self.vol.value()
        muted = self.player is not None and self.audio.isMuted()
        self.btn_mute.setIcon(icons.vicon("vol0" if muted or v == 0 else ("vol1" if v < 34 else "vol2" if v < 67 else "vol3")))
        self.btn_mute.setToolTip(T("Quitar silencio") if muted else T("Silenciar"))

    def on_state(self, st):
        if getattr(self, "taskbar", None) is not None:
            self.taskbar.set_playing(st == QMediaPlayer.PlaybackState.PlayingState)
        self.btn_play.set_playing(st == QMediaPlayer.PlaybackState.PlayingState)
        self.disc.set_playing(st == QMediaPlayer.PlaybackState.PlayingState)
        if getattr(self, "wide_viz", None) is not None and self.wide_viz.isVisible():
            QTimer.singleShot(0, self.wide_viz.start)
        self.viz.set_state({QMediaPlayer.PlaybackState.PlayingState: "playing",
                            QMediaPlayer.PlaybackState.PausedState: "paused"}.get(st, "stopped"))
        self.pl_update_np()

    def on_media_status(self, st):
        S = QMediaPlayer.MediaStatus
        if st in (S.LoadedMedia, S.BufferedMedia):
            self._err_run = 0   # esta sí se pudo abrir
            ps = getattr(self, "_pending_seek", None)
            if ps is not None:   # volver al punto donde iba (tras guardar sus etiquetas)
                self._pending_seek = None
                self.player.setPosition(ps)
        elif st == S.InvalidMedia:
            self.skip_bad()
        elif st == S.EndOfMedia:
            if getattr(self, "repeat", "off") == "one":
                self.player.setPosition(0)
                self.player.play()
            elif int(self.cfg.value("autonext", 1) or 0):
                self.step_play(1, auto=True)  # pasa a la siguiente canción de la lista

    def on_pos(self, ms):
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
        self.time_lbl.setText(f"{fmt_ms(ms)} / {fmt_ms(self.player.duration())}")

    def on_dur(self, ms):
        self.seek.setRange(0, ms)
        self.time_lbl.setText(f"{fmt_ms(self.player.position())} / {fmt_ms(ms)}")

    def on_player_error(self, err, msg):
        self.statusBar().showMessage(T("No se pudo reproducir: ") + str(msg))
        self.skip_bad()

    def skip_bad(self):
        """La canción no se pudo abrir (borrada, movida, dañada): se pasa sola a la siguiente. Si fallan varias
        seguidas (5) se para, para no quedarse dando vueltas."""
        if self.player is None or not self.playing_path or getattr(self, "_held_file", None):
            return
        tok = getattr(self, "_play_token", 0)
        if getattr(self, "_bad_token", None) == tok:
            return   # el error y el «archivo no válido» llegan los dos: cuenta una vez
        self._bad_token = tok
        self._err_run = getattr(self, "_err_run", 0) + 1
        if self._err_run > 5:
            self._err_run = 0
            self.statusBar().showMessage(T("Se detuvo la reproducción: varias canciones seguidas no se pudieron abrir."))
            return
        d = getattr(self, "_last_dir", 1) or 1
        QTimer.singleShot(150, lambda: self.step_play(d, auto=True) if getattr(self, "_play_token", 0) == tok else None)

    # ------------------------------------------------- Soltar la canción mientras se modifica su archivo
    def pause_for_file(self, paths):
        """Windows no deja modificar el archivo que suena. Si la canción que suena está en paths (o dentro de una
        carpeta de paths), la suelta UN MOMENTO recordando dónde iba. Devuelve ese estado (o None si no hacía falta)
        para dárselo luego a resume_after_file. playing_path no se borra: la canción sigue «puesta»."""
        if self.player is None or not self.playing_path or getattr(self, "_held_file", None):
            return None   # (si ya estaba suelta, quien la soltó primero es quien la reanuda)
        pp = os.path.normcase(os.path.normpath(self.playing_path))
        hit = False
        for p in paths or ():
            q = os.path.normcase(os.path.normpath(p))
            if pp == q or pp.startswith(q.rstrip("\\/") + os.sep):
                hit = True
                break
        if not hit:
            return None
        st = self.player.playbackState()
        state = {"path": self.playing_path, "pos": int(self.player.position()),
                 "playing": st == QMediaPlayer.PlaybackState.PlayingState,
                 "loaded": st != QMediaPlayer.PlaybackState.StoppedState}
        self._held_file = state
        self._pending_seek = None
        self.player.stop()
        self.player.setSource(QUrl())
        return state

    def resume_after_file(self, state, mapping=None):
        """Vuelve a poner la canción que soltó pause_for_file: con su nombre nuevo si se renombró (mapping =
        {ruta vieja: ruta nueva}, también vale para carpetas), en el mismo punto, y sonando si estaba sonando.
        Actualiza el título, el artista y la portada en todos los reproductores (por si cambiaron las etiquetas)."""
        if not state or getattr(self, "_held_file", None) is not state:
            return
        self._held_file = None
        old = state["path"]
        path = self.renamed_path(old, mapping)
        if self.playing_path not in (old, path):
            return   # mientras tanto se eligió otra canción
        if mapping:
            ms = getattr(self, "mini_seq", None)
            if ms:
                self.mini_seq = [self.renamed_path(x, mapping) for x in ms]
            for attr in ("_shuffle_hist", "_shuffle_fwd", "_shuffle_bag"):
                lst = getattr(self, attr, None)
                if lst:
                    lst[:] = [self.renamed_path(x, mapping) for x in lst]
        if not os.path.isfile(path):
            path = old if os.path.isfile(old) else None
        if path is None:   # el archivo ya no está: se queda parada
            self.playing_path = None
            self.mark_items()
            return
        self.playing_path = path
        self._play_token = getattr(self, "_play_token", 0) + 1
        if state["loaded"] or state["playing"]:
            self.player.setSource(QUrl.fromLocalFile(path))
            if state["pos"] > 0:
                self._pending_seek = state["pos"]   # se aplica en cuanto el archivo está abierto
                self.player.setPosition(state["pos"])
            if state["playing"]:
                self.player.play()
            else:
                self.player.pause()
        self.refresh_now(path)

    @staticmethod
    def renamed_path(p, mapping):
        if not mapping or not p:
            return p
        if p in mapping:
            return mapping[p]
        np_ = os.path.normcase(os.path.normpath(p))
        for a, b in mapping.items():
            na = os.path.normcase(os.path.normpath(a))
            if np_ == na:
                return b
            if np_.startswith(na.rstrip("\\/") + os.sep):   # se renombró o movió la carpeta que la contiene
                return os.path.join(b, os.path.normpath(p)[len(os.path.normpath(a)):].lstrip("\\/"))
        return p

    def lib_forget_tags(self, paths):
        """Tras guardar etiquetas: las bibliotecas del reproductor (panel grande y ventana aparte) olvidan lo que
        tenían leído de esas canciones y lo vuelven a leer (si no, seguían con los títulos viejos)."""
        for lib in (getattr(getattr(self, "mini", None), "lib", None),
                    getattr(getattr(getattr(self, "mobile", None), "inner", None), "lib", None)):
            if lib is not None and hasattr(lib, "forget_tags"):
                try:
                    lib.forget_tags(paths)
                except Exception:
                    note_quiet()
