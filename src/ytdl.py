"""Descargar el audio de YouTube o SoundCloud como MP3 (con yt-dlp + ffmpeg)."""
import os, sys, shutil, tempfile
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QLineEdit, QPushButton,
                             QComboBox, QProgressBar, QPlainTextEdit, QFileDialog)
from i18n import tr as T
from spectro import ffmpeg_exe


class DlWorker(QThread):
    progress = pyqtSignal(int, str)
    log = pyqtSignal(str)
    done = pyqtSignal(list)
    fail = pyqtSignal(str)

    def __init__(self, url, outdir, kbps):
        super().__init__()
        self.url, self.outdir, self.kbps = url, outdir, kbps
        self.renamed = []   # [(nombre original, nombre usado)] cuando ya existía una canción con ese nombre

    def run(self):
        try:
            import yt_dlp
        except ImportError:
            self.fail.emit("Falta el componente yt-dlp (reinstala el programa o actualízalo).")
            return
        worker = self

        class Lg:
            def debug(self, m):
                pass

            def info(self, m):
                pass

            def warning(self, m):
                pass

            def error(self, m):
                worker.log.emit(str(m))

        def hook(d):
            if d.get("status") == "downloading":
                tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                pct = int(d.get("downloaded_bytes", 0) * 100 / tot) if tot else 0
                self.progress.emit(min(pct, 99), f"Descargando… {pct}%")
            elif d.get("status") == "finished":
                self.progress.emit(99, "Convirtiendo a MP3…")

        # Se descarga en una carpeta temporal dentro del destino (misma unidad) y luego se mueve el MP3 con un
        # nombre libre: así nunca se reemplaza una canción que ya tengas con el mismo título.
        clean_old_tmp(self.outdir)
        try:
            tmp = tempfile.mkdtemp(prefix=TMP_PREFIX, dir=self.outdir)
        except OSError as e:
            self.fail.emit(T("No se puede escribir en la carpeta de destino: ") + str(e))
            return
        _mark_tmp(tmp)
        _hide(tmp)
        opts = {
            "format": "bestaudio/best",
            "outtmpl": os.path.join(tmp, "%(title)s.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "logger": Lg(),
            "progress_hooks": [hook],
            "windowsfilenames": True,
            "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": str(self.kbps)},
                {"key": "FFmpegMetadata", "add_metadata": True},
            ],
        }
        ff = ffmpeg_exe()
        if ff:
            opts["ffmpeg_location"] = ff
        try:
            try:
                with yt_dlp.YoutubeDL(opts) as y:
                    y.download([self.url])
            except Exception as e:
                self.fail.emit(str(e))
                return
            new, renamed = [], []
            for f in sorted(os.listdir(tmp)):
                low = f.lower()
                if not low.endswith(".mp3") or low.endswith(".temp.mp3"):
                    continue
                dst = free_name(os.path.join(self.outdir, f))
                try:
                    dst = move_new(os.path.join(tmp, f), dst)   # puede cambiar el nombre si justo apareció otro
                except OSError as e:
                    self.log.emit(f"{f}: {e}")
                    continue
                new.append(dst)
                if os.path.basename(dst) != f:
                    renamed.append((f, os.path.basename(dst)))
            self.renamed = renamed
            self.done.emit(new)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)   # restos: audio original, .part, .ytdl, miniaturas…


TMP_PREFIX = ".mm_descarga_"
TMP_MARK = "creada_por_music_manager.txt"   # señal de que la carpeta temporal la hizo el programa


def _mark_tmp(path):
    """Deja una señal dentro de la carpeta temporal: solo se borran solas las carpetas que la tengan."""
    try:
        with open(os.path.join(path, TMP_MARK), "w", encoding="utf-8") as fh:
            fh.write("Carpeta temporal de una descarga de Music Manager. Se borra sola.\n")
    except OSError:
        pass


def _hide(path):
    """En Windows, oculta la carpeta temporal para que no se vea mientras se descarga."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x02)
        except Exception:
            pass


def clean_old_tmp(folder, hours=6):
    """Borra carpetas temporales de descargas que se cortaron (si el programa se cerró a la mitad)."""
    import time
    try:
        for f in os.listdir(folder):
            p = os.path.join(folder, f)
            # solo carpetas con nuestro prefijo exacto, que no sean accesos directos/enlaces, que tengan la señal
            # que deja el programa y que lleven horas sin cambiar (otra descarga podría estar usándolas)
            if not f.startswith(TMP_PREFIX) or os.path.islink(p) or not os.path.isdir(p):
                continue
            if getattr(os.path, "isjunction", lambda _p: False)(p):
                continue
            if not os.path.isfile(os.path.join(p, TMP_MARK)):
                continue
            if time.time() - os.path.getmtime(p) > hours * 3600:
                shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


def free_name(path):
    """Si ya existe «Canción.mp3», devuelve «Canción (2).mp3» (o el primer número libre)."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{base} ({n}){ext}"):
        n += 1
    return f"{base} ({n}){ext}"


def move_new(src, dst):
    """Mueve sin reemplazar nunca un archivo existente (si aparece justo entonces, busca otro nombre)."""
    for _ in range(50):
        try:
            os.link(src, dst)        # falla si dst ya existe; mismo disco: instantáneo
            os.remove(src)
            return dst
        except FileExistsError:
            dst = free_name(dst)
        except OSError:
            break                    # el disco no admite enlaces (FAT32, exFAT…): se mueve con otro método
    if os.path.exists(dst):
        dst = free_name(dst)
    shutil.move(src, dst)
    return dst


class YoutubeDialog(QDialog):
    def __init__(self, outdir, parent=None, on_done=None):
        super().__init__(parent)
        self.setWindowTitle("⬇ Descargar de YouTube / SoundCloud a MP3")
        self.resize(560, 420)
        self.on_done, self.worker = on_done, None
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Pega el enlace de YouTube o SoundCloud. Descarga solo música o contenido que tengas derecho a guardar "
                           "(tuyo, con licencia libre o con permiso). Eres responsable del uso que le des."))
        v.itemAt(0).widget().setWordWrap(True)
        f = QFormLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://www.youtube.com/watch?v=…  o  https://soundcloud.com/artista/cancion")
        self.dir = QLineEdit(outdir)
        pick = QPushButton("📂")
        pick.setFixedWidth(40)
        pick.clicked.connect(self.pick_dir)
        row = QHBoxLayout()
        row.addWidget(self.dir, 1)
        row.addWidget(pick)
        self.q = QComboBox()
        for k in ("320", "256", "192", "128"):
            self.q.addItem(f"{k} kbps", int(k))
        f.addRow("Enlace", self.url)
        f.addRow("Guardar en", row)
        f.addRow("Calidad MP3", self.q)
        v.addLayout(f)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.status = QLabel("")
        self.logbox = QPlainTextEdit()
        self.logbox.setReadOnly(True)
        self.bar.hide()       # barra y registro aparecen al empezar (antes la ventana salía medio vacía)
        self.logbox.hide()
        v.addWidget(self.bar)
        v.addWidget(self.status)
        v.addWidget(self.logbox, 1)
        br = QHBoxLayout()
        self.go = QPushButton("⬇ Descargar MP3")
        self.go.setObjectName("accent")
        self.go.clicked.connect(self.start)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.close)
        br.addStretch(1)
        br.addWidget(self.go)
        br.addWidget(close)
        v.addLayout(br)
        self.adjustSize()
        self.resize(max(560, self.width()), self.height())

    def reveal(self, bar=True):
        """Muestra el registro (y la barra) la primera vez que hace falta y agranda la ventana."""
        if bar:
            self.bar.show()
        self.logbox.show()
        if self.height() < 420:
            self.resize(self.width(), 420)

    def pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta de destino", self.dir.text())
        if d:
            self.dir.setText(d)

    def start(self):
        url, out = self.url.text().strip(), self.dir.text().strip()
        if not url.lower().startswith("http"):
            self.status.setText(T("Pega un enlace válido (empieza con https://)."))
            return
        if "deezer." in url.lower():
            self.status.setText(T("Deezer no permite descargar canciones completas (están protegidas)."))
            self.reveal(bar=False)
            self.logbox.setPlainText("Las canciones de Deezer están cifradas (DRM) y solo hay 30 s de muestra pública, "
                                     "así que no se pueden bajar. Busca la misma canción en YouTube o SoundCloud y pega ese enlace.")
            return
        if not out or not os.path.isdir(out):
            self.status.setText(T("Elige una carpeta de destino que exista."))
            return
        self.go.setEnabled(False)
        self.reveal()
        self.bar.setValue(0)
        self.logbox.clear()
        self.status.setText(T("Empezando…"))
        self.worker = DlWorker(url, out, self.q.currentData())
        self.worker.progress.connect(lambda p, t: (self.bar.setValue(p), self.status.setText(T(t))))
        self.worker.log.connect(self.logbox.appendPlainText)
        self.worker.fail.connect(self.on_fail)
        self.worker.done.connect(self.on_ok)
        self.worker.start()

    def on_fail(self, msg):
        self.go.setEnabled(True)
        self.status.setText(T("No se pudo descargar."))
        self.logbox.appendPlainText(msg)

    def on_ok(self, files):
        self.go.setEnabled(True)
        self.bar.setValue(100)
        if not files:
            self.status.setText(T("Terminó, pero no se creó ningún MP3. Mira los mensajes de abajo."))
        else:
            self.status.setText(T(f"✔ Listo: {os.path.basename(files[0])}. Se seleccionó en la lista para que le pongas metadatos y portada."))
            ren = getattr(self.worker, "renamed", None) or []
            for old, used in ren:
                self.logbox.appendPlainText(T(f"Ya tenías una canción llamada «{old}»: no se tocó, la nueva se guardó como «{used}»."))
        if self.on_done:
            self.on_done(self.dir.text().strip(), files)

    def closeEvent(self, e):
        if self.worker is not None and self.worker.isRunning():
            self.worker.wait(2000)
        super().closeEvent(e)
