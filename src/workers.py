"""Tareas que corren en segundo plano (hilos): IA, actualizaciones, portadas, letras, tonalidad, lotes…"""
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
from core import _clean_title, _main_artist, _norm  # noqa: F401

# cómo se presenta el programa a los servicios de internet (MusicBrainz, LRCLIB, iTunes…): con la versión real
APP_UA = f"MusicManager/{APP_VERSION} (https://github.com/PandxMax/MusicManager)"


class AIBase(QThread):
    """Cliente común para Claude, ChatGPT y Gemini."""
    failed = pyqtSignal(str)

    def __init__(self, provider, model, key):
        super().__init__()
        self.provider, self.model, self.key = provider, model, key

    def post_with_retry(self, url, body, headers):
        """Reintenta cuando el servidor está saturado (429/5xx) y, pocas veces, cuando falla la conexión
        (internet que se corta un momento, tiempo de espera agotado)."""
        net_fails = 0
        for attempt in range(5):
            req = urllib.request.Request(url, json.dumps(body).encode(), headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=90) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 504) and attempt < 4:
                    time.sleep(3 * (attempt + 1))
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                net_fails += 1
                if net_fails <= 2 and attempt < 4:
                    time.sleep(3 * net_fails)
                    continue
                raise ConnectionError(T("No se pudo conectar con la IA (%s). Revisa la conexión a internet y "
                                        "vuelve a intentarlo.").replace("%s", str(getattr(e, "reason", e)))) from e

    @staticmethod
    def gemini_text(data):
        """Texto de la respuesta de Gemini. Si Gemini la bloqueó (filtros de seguridad, etc.) no trae «candidates»
        o trae un finishReason como SAFETY: se avisa con un mensaje claro en vez de un error raro («'candidates'»)."""
        cands = data.get("candidates") or []
        reason = ((data.get("promptFeedback") or {}).get("blockReason") or "")
        if cands:
            c0 = cands[0] or {}
            parts = (c0.get("content") or {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
            if text.strip():
                return text
            reason = c0.get("finishReason") or reason
        reason = str(reason or "sin respuesta")
        raise RuntimeError(T("Gemini no dio una respuesta (motivo: %s). A veces la bloquea por sus filtros de "
                             "seguridad: prueba otra vez, cambia un poco el texto o usa otro modelo.").replace("%s", reason))

    def ask(self, prompt):
        return self.chat([{"role": "user", "content": prompt}])

    def chat(self, messages, system=""):
        """messages = [{"role": "user"|"assistant", "content": "..."}, ...]"""
        if self.provider == "Claude":
            url = "https://api.anthropic.com/v1/messages"
            headers = {"x-api-key": self.key, "anthropic-version": "2023-06-01",
                       "content-type": "application/json"}
            body = {"model": self.model, "max_tokens": 4000, "messages": messages}
            if system:
                body["system"] = system
        elif self.provider == "Gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
            headers = {"x-goog-api-key": self.key, "content-type": "application/json"}
            body = {"contents": [{"role": "model" if m["role"] == "assistant" else "user",
                                  "parts": [{"text": m["content"]}]} for m in messages]}
            if system:
                body["systemInstruction"] = {"parts": [{"text": system}]}
        else:
            url = "https://api.openai.com/v1/chat/completions"
            headers = {"Authorization": f"Bearer {self.key}", "content-type": "application/json"}
            msgs = ([{"role": "system", "content": system}] if system else []) + messages
            body = {"model": self.model, "messages": msgs}
        data = self.post_with_retry(url, body, headers)
        if self.provider == "Claude":
            return "".join(b.get("text", "") for b in data["content"])
        if self.provider == "Gemini":
            return self.gemini_text(data)
        return data["choices"][0]["message"]["content"]

    def error_text(self, e):
        hint = ""
        if e.code in (429, 503):
            hint = ("\n\nEl servicio está saturado o llegaste al límite. Ya se reintentó varias "
                    "veces: espera un minuto o prueba otro modelo.")
        elif e.code in (401, 403):
            hint = "\n\nRevisa que la API key sea correcta."
        return f"Error HTTP {e.code}: {e.read().decode(errors='ignore')[:300]}{hint}"


class AIWorker(AIBase):
    """Pide género y subgéneros posibles para cada canción."""
    done = pyqtSignal(dict)

    def __init__(self, provider, model, key, items):
        super().__init__(provider, model, key)
        self.items = items

    def run(self):
        result = {}
        try:
            for i in range(0, len(self.items), 20):
                batch = self.items[i:i + 20]
                prompt = (
                    "Eres un experto en música. Para cada canción indica su género principal y entre "
                    "3 y 6 subgéneros posibles, del más al menos probable. Usa nombres estándar y "
                    "consistentes (Rock, Pop, Hip-Hop, Electrónica, Jazz, Clásica, Reggaetón, Salsa, "
                    "Cumbia, Folk, Metal, R&B, Latino, etc.). Responde SOLO con un objeto JSON de la "
                    'forma {"id": {"genero": "Electrónica", "subgeneros": ["Synthwave", "Darksynth"]}}, '
                    "sin texto adicional ni markdown. Si no puedes determinarlo usa \"\".\n"
                    + json.dumps(batch, ensure_ascii=False))
                text = self.ask(prompt)
                m = re.search(r"\{.*\}", text, re.S)
                result.update(json.loads(m.group(0)) if m else {})
            self.done.emit(result)
        except urllib.error.HTTPError as e:
            self.failed.emit(self.error_text(e))
        except Exception as e:
            self.failed.emit(str(e))


class UpdateCheckWorker(QThread):
    """Consulta en GitHub si hay una versión más nueva (https://github.com/PandxMax/MusicManager/releases)."""
    result = pyqtSignal(dict)

    def run(self):
        info = {"ok": False}
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                         headers={"User-Agent": f"MusicManager/{APP_VERSION}", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=12) as r:
                d = json.loads(r.read().decode("utf-8"))
            asset = next((a for a in d.get("assets", []) if a.get("name", "").lower().endswith(".zip")), None)
            setup = next((a for a in d.get("assets", []) if a.get("name", "").lower().endswith("-setup.exe")), None)
            info = {"ok": True, "tag": d.get("tag_name", ""), "page": d.get("html_url", ""), "notes": d.get("body") or "",
                    "url": asset["browser_download_url"] if asset else "", "size": asset.get("size", 0) if asset else 0,
                    "digest": (asset.get("digest") or "") if asset else "",
                    "setup_url": setup["browser_download_url"] if setup else "",
                    "setup_digest": (setup.get("digest") or "") if setup else ""}
        except urllib.error.HTTPError as e:
            info = {"ok": e.code == 404, "none": e.code == 404, "error": f"GitHub respondió {e.code}"}
            if e.code in (403, 429):
                # 403/429 = límite de consultas de la API de GitHub (60 por hora por conexión, compartido con otros
                # programas o con toda la red de la casa/universidad). La página web normal no tiene ese límite.
                info = self.from_web() or {"ok": False, "error": T("GitHub limitó las consultas por un rato (error "
                                                                  f"{e.code}). Prueba de nuevo en una hora.")}
        except Exception as e:
            info = {"ok": False, "error": str(getattr(e, "reason", e))}
        self.result.emit(info)

    @staticmethod
    def from_web():
        """Sin la API: github.com/…/releases/latest redirige a …/releases/tag/vX.YY, y el zip está siempre en
        …/releases/latest/download/MusicManager-Windows.zip."""
        try:
            req = urllib.request.Request(f"https://github.com/{REPO}/releases/latest", method="HEAD",
                                         headers={"User-Agent": f"MusicManager/{APP_VERSION}"})
            with urllib.request.urlopen(req, timeout=12) as r:
                final = r.geturl()
            m = re.search(r"/releases/tag/([^/?#]+)", final)
            if not m:
                return None
            tag = urllib.parse.unquote(m.group(1))
            return {"ok": True, "tag": tag, "page": final, "notes": "",
                    "url": f"https://github.com/{REPO}/releases/download/{urllib.parse.quote(tag)}/MusicManager-Windows.zip",
                    "size": 0, "digest": "",
                    "setup_url": f"https://github.com/{REPO}/releases/download/{urllib.parse.quote(tag)}/MusicManager-Setup.exe",
                    "setup_digest": ""}
        except Exception:
            return None


class UpdateDownloadWorker(QThread):
    progress = pyqtSignal(int, int)
    done = pyqtSignal(str)
    failed = pyqtSignal(str)
    canceled = pyqtSignal()   # la usuaria pulsó «Cancelar»: no es un error (y se borra lo que se bajó a medias)

    def __init__(self, url, dest, digest=""):
        super().__init__()
        self.url, self.dest, self.digest = url, dest, digest or ""

    def _drop_partial(self):
        try:
            os.remove(self.dest)
        except OSError:
            pass

    def run(self):
        try:
            self._run()
        except Exception as e:
            self._drop_partial()   # nada de archivos a medias en TEMP
            if self.isInterruptionRequested():
                self.canceled.emit()
            else:
                self.failed.emit(str(getattr(e, "reason", e)))

    def _run(self):
        req = urllib.request.Request(self.url, headers={"User-Agent": f"MusicManager/{APP_VERSION}"})
        cancel = False
        with urllib.request.urlopen(req, timeout=30) as r, open(self.dest, "wb") as fh:
            total, got = int(r.headers.get("Content-Length") or 0), 0
            while True:
                if self.isInterruptionRequested():
                    cancel = True
                    break
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                fh.write(chunk)
                got += len(chunk)
                self.progress.emit(got, total)
        if cancel:
            self._drop_partial()
            self.canceled.emit()
            return
        # antes de instalar: que la descarga esté completa y sea exactamente la que publicó GitHub
        import hashlib, zipfile
        if total and got != total:
            raise OSError("la descarga quedó incompleta")
        if self.digest.startswith("sha256:"):
            h = hashlib.sha256()
            with open(self.dest, "rb") as fh:
                for blk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(blk)
            if h.hexdigest().lower() != self.digest[7:].lower():
                raise OSError("el archivo descargado no coincide con el publicado (huella sha256 distinta)")
        if not self.dest.lower().endswith(".zip"):
            with open(self.dest, "rb") as fh:   # el instalador: un .exe de Windows empieza por «MZ»
                if fh.read(2) != b"MZ":
                    raise OSError("el instalador descargado no es válido")
            self.done.emit(self.dest)
            return
        with zipfile.ZipFile(self.dest) as z:
            bad = z.testzip()
            if bad:
                raise OSError(f"el zip está dañado ({bad})")
        self.done.emit(self.dest)


class KeyWorker(QThread):
    """Estima la tonalidad en segundo plano (analizando el audio)."""
    done = pyqtSignal(str, int, bool, float)

    def __init__(self, path):
        super().__init__()
        self.path = path

    def run(self):
        try:
            import keydetect
            pc, minor, conf = keydetect.detect_file(self.path)
            self.done.emit(self.path, pc, minor, conf)
        except Exception:
            self.done.emit(self.path, -1, False, 0.0)


class CoverWorker(QThread):
    """Busca varias portadas candidatas en iTunes, Deezer y SoundCloud (gratis, sin clave) para cada álbum."""
    group_done = pyqtSignal(int, object)  # índice del grupo, lista de candidatos [{src,label,data,w,h}]
    finished_all = pyqtSignal()
    UA = APP_UA

    def __init__(self, groups, side):
        super().__init__()
        self.groups, self.side = groups, side  # groups: [(artista, título, álbum)]

    def get(self, url, raw=False):
        req = urllib.request.Request(url, headers={"User-Agent": self.UA})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    b = r.read()
                    return b if raw else json.loads(b.decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 502, 503, 504):
                    return None
            except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                pass
            time.sleep(1 + attempt)
        return None

    @staticmethod
    def norm(t):
        return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()

    def score(self, artist, album, ra, ral):
        a, al, ra, ral = self.norm(artist), self.norm(album), self.norm(ra), self.norm(ral)
        return (2 if a and ra and (a in ra or ra in a) else 0) + (2 if al and ral and (al in ral or ral in al) else 0)

    def itunes(self, artist, title, album):
        out, seen = [], set()
        qs = ([(f"{artist} {album}".strip(), "album")] if album else []) + [(f"{artist} {title}".strip(), "song")]
        for q, ent in qs:
            d = self.get(f"https://itunes.apple.com/search?term={quote_plus(q)}&entity={ent}&limit=10")
            for r in (d or {}).get("results", []):
                u = r.get("artworkUrl100")
                key = r.get("collectionId") or u
                if not u or key in seen:
                    continue
                seen.add(key)
                big = re.sub(r"/\d+x\d+[a-z]*\.", f"/{self.side}x{self.side}bb.", u)
                out.append((self.score(artist, album, r.get("artistName"), r.get("collectionName")), "iTunes",
                            f"{r.get('collectionName', '')} — {r.get('artistName', '')}", [big, u.replace("100x100", "600x600")]))
        return out

    def deezer(self, artist, title, album):
        out, seen = [], set()
        q = quote_plus(f'artist:"{artist}" track:"{title}"') if artist else quote_plus(title)
        d = self.get(f"https://api.deezer.com/search?q={q}&limit=10")
        for r in (d or {}).get("data", []):
            alb = r.get("album") or {}
            key = alb.get("id")
            urls = [alb.get(k) for k in ("cover_xl", "cover_big") if alb.get(k)]
            if not urls or key in seen:
                continue
            seen.add(key)
            ar = (r.get("artist") or {}).get("name", "")
            out.append((self.score(artist, album, ar, alb.get("title")), "Deezer", f"{alb.get('title', '')} — {ar}", urls))
        return out

    def soundcloud(self, artist, title, album):
        """Portadas de SoundCloud usando yt-dlp (búsqueda sin clave de API)."""
        try:
            import yt_dlp
        except ImportError:
            return []
        q = f"{artist} {title}".strip()
        if not q:
            return []
        opts = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": False,
                "socket_timeout": 15, "logger": type("L", (), {"debug": lambda *a: 0, "info": lambda *a: 0,
                                                              "warning": lambda *a: 0, "error": lambda *a: 0})()}
        out = []
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(f"scsearch5:{q}", download=False) or {}
        for e in info.get("entries") or []:
            th = e.get("thumbnail") or next((t.get("url") for t in reversed(e.get("thumbnails") or []) if t.get("url")), None)
            if not th:
                continue
            urls = [re.sub(r"-(large|t\d+x\d+|original|crop|badge|small|tiny|mini)\.", "-t500x500.", th), th]
            ar = e.get("uploader") or e.get("artist") or ""
            out.append((self.score(artist, title, ar, e.get("title")), "SoundCloud",
                        f"{e.get('title', '')} — {ar}", urls))
        return out

    def download(self, cand):
        score, src, label, urls = cand
        for u in urls:
            b = self.get(u, raw=True)
            if b:
                img = QImage.fromData(b)
                if not img.isNull():
                    return {"src": src, "label": label, "data": b, "w": img.width(), "h": img.height(), "score": score}
        return None

    def run(self):
        from concurrent.futures import ThreadPoolExecutor
        for i, (artist, title, album) in enumerate(self.groups):
            if self.isInterruptionRequested():
                break
            cands = []
            for finder in (self.itunes, self.deezer, self.soundcloud):
                try:
                    cands += finder(artist, title, album)
                except Exception:
                    note_quiet()
            cands.sort(key=lambda c: -c[0])
            good = [c for c in cands if c[0] >= 1][:8]
            pick = good or cands[:4]
            with ThreadPoolExecutor(4) as ex:
                got = [g for g in ex.map(self.download, pick) if g]
            if not good:
                for g in got:
                    g["label"] += "  (coincidencia dudosa)"
            self.group_done.emit(i, got)
        self.finished_all.emit()


class VizWorker(QThread):
    """Calcula (una vez por canción) la energía por bandas de frecuencia para animar los cuadritos al ritmo real."""
    ready = pyqtSignal(str, object, int)

    def __init__(self, path, bands=32):
        super().__init__()
        self.path, self.bands = path, bands

    def run(self):
        try:
            import numpy as np
            import spectro
            rate, n, fps = 11025, 1024, 25
            hop = rate // fps
            x = spectro.decode_mono(self.path, rate)
            frames = max(1, (len(x) - n) // hop)
            win = np.hanning(n).astype(np.float32)
            freqs = np.fft.rfftfreq(n, 1.0 / rate)
            edges = np.geomspace(40, 5000, self.bands + 1)
            idx = []
            for b in range(self.bands):
                lo = int(np.searchsorted(freqs, edges[b]))
                hi = max(int(np.searchsorted(freqs, edges[b + 1])), lo + 1)
                idx.append((lo, hi))
            view = np.lib.stride_tricks.sliding_window_view(x, n)
            out = np.zeros((frames, self.bands), np.float32)
            step = 400
            for a in range(0, frames, step):
                if self.isInterruptionRequested():
                    return
                b = min(frames, a + step)
                chunk = view[a * hop: (b - 1) * hop + 1: hop][: b - a] * win
                mag = np.abs(np.fft.rfft(chunk, axis=1))
                for k, (lo, hi) in enumerate(idx):
                    out[a:b, k] = mag[:, lo:hi].mean(axis=1)
            db = 20 * np.log10(out + 1e-5)
            lo = np.percentile(db, 8, axis=0)
            hi = np.percentile(db, 99, axis=0)
            norm = np.clip((db - lo) / np.maximum(hi - lo, 1e-3), 0, 1).astype(np.float32)
            self.ready.emit(self.path, norm, fps)
        except Exception:
            self.ready.emit(self.path, None, 25)


class LrclibWorker(QThread):
    """Busca letras: primero en LRCLIB (https://lrclib.net); si no está o el servicio falla, en NetEase (también
    sincronizada) y en lyrics.ovh (normal). Reintenta solo cuando hay errores de conexión."""
    got = pyqtSignal(str, str)  # ruta, letra ("" si no hubo)
    finished_all = pyqtSignal()
    failed = pyqtSignal(str)
    UA = APP_UA

    def __init__(self, jobs, prefer_synced=True):
        super().__init__()
        self.jobs, self.prefer_synced = jobs, prefer_synced  # jobs: [(ruta, artista, título, álbum, segundos)]
        self.sources = {}      # de dónde salió cada letra (para el mensaje final)
        self.errored = []      # rutas que fallaron por conexión incluso tras reintentar
        self.not_found = []    # rutas que ningún servicio tiene

    def fetch(self, url, name="LRCLIB", headers=None, tries=3):
        """Pide una dirección con reintentos (los servicios a veces responden 503 / 429 por saturación)."""
        h = {"User-Agent": self.UA}
        h.update(headers or {})
        req = urllib.request.Request(url, headers=h)
        last = ""
        for attempt in range(tries):
            try:
                with urllib.request.urlopen(req, timeout=12) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                last = f"{name} respondió «{e.reason}» ({e.code})"
                if e.code not in (429, 500, 502, 503, 504):
                    break
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                last = f"No hay conexión con {name} ({getattr(e, 'reason', e)})"
            time.sleep(1.2 * (attempt + 1))
        raise RuntimeError(last)

    def pick(self, d):
        if not d or d.get("instrumental"):
            return ""
        synced, plain = d.get("syncedLyrics") or "", d.get("plainLyrics") or ""
        return (synced or plain) if self.prefer_synced else (plain or synced)

    def lrclib(self, artist, title, album, dur):
        q = {"track_name": title}
        if artist:
            q["artist_name"] = artist
        if album:
            q["album_name"] = album
        if dur:
            q["duration"] = str(int(dur))
        text = self.pick(self.fetch("https://lrclib.net/api/get?" + urllib.parse.urlencode(q)))
        if text:
            return text
        sq = {"track_name": title}
        if artist:
            sq["artist_name"] = artist
        res = self.fetch("https://lrclib.net/api/search?" + urllib.parse.urlencode(sq)) or []
        res = [r for r in res if not r.get("instrumental")]
        if dur:   # la versión con la duración más parecida primero
            res.sort(key=lambda r: abs((r.get("duration") or 0) - dur))
        if self.prefer_synced:
            res.sort(key=lambda r: not r.get("syncedLyrics"))
        for r in res:
            text = self.pick(r)
            if text:
                return text
        return ""

    def netease(self, artist, title, dur):
        h = {"Referer": "https://music.163.com/", "User-Agent": "Mozilla/5.0"}
        q = urllib.parse.urlencode({"s": f"{title} {artist}".strip(), "type": 1, "limit": 8})
        d = self.fetch("https://music.163.com/api/search/get/web?" + q, "NetEase", h, tries=2) or {}
        songs = ((d.get("result") or {}).get("songs")) or []
        nt, na = _norm(title), _norm(artist)
        best = None
        for sg in songs:
            arts = " ".join(a.get("name", "") for a in sg.get("artists") or [])
            if nt and nt not in _norm(sg.get("name")) and _norm(sg.get("name")) not in nt:
                continue
            if na and na not in _norm(arts) and _norm(arts) not in na:
                continue   # sin coincidir el artista podría ser otra canción: mejor nada que una letra equivocada
            if dur and sg.get("duration") and abs(sg["duration"] / 1000 - dur) > 8:
                continue
            best = sg
            break
        if not best:
            return ""
        d = self.fetch(f"https://music.163.com/api/song/lyric?id={best['id']}&lv=1&kv=1&tv=-1", "NetEase", h, tries=2) or {}
        text = ((d.get("lrc") or {}).get("lyric") or "").strip()
        # quita las líneas de créditos de NetEase («作词 : …», «作曲 : …»)
        text = "\n".join(l for l in text.splitlines() if not re.search(r"\]\s*(作词|作曲|编曲|制作人|混音|母带)", l))
        if not self.prefer_synced and is_lrc(text):
            text = "\n".join(t for t, _ in parse_lrc(text))
        return text if len(text.strip()) > 20 else ""

    def lyrics_ovh(self, artist, title):
        if not artist:
            return ""
        d = self.fetch(f"https://api.lyrics.ovh/v1/{urllib.parse.quote(artist)}/{urllib.parse.quote(title)}",
                       "lyrics.ovh", tries=2) or {}
        text = (d.get("lyrics") or "").strip()
        return text if len(text) > 20 else ""

    def find(self, artist, title, album, dur):
        """Devuelve (letra, fuente). Lanza error solo si NINGÚN servicio respondió."""
        ca, ct = _main_artist(artist), _clean_title(title)
        tries = [("LRCLIB", lambda: self.lrclib(artist, title, album, dur))]
        if (ca, ct) != (artist, title):
            tries.append(("LRCLIB", lambda: self.lrclib(ca, ct, "", dur)))
        tries += [("NetEase", lambda: self.netease(ca, ct, dur)), ("lyrics.ovh", lambda: self.lyrics_ovh(ca, ct))]
        answered, last, plain = False, None, None
        for name, fn in tries:
            try:
                text = fn()
                answered = True
            except Exception as e:
                last = e
                continue
            if text and self.prefer_synced and not is_lrc(text):
                plain = plain or (text, name)   # hay letra normal: se sigue buscando una sincronizada
                continue
            if text:
                return text, name
        if plain:
            return plain
        if not answered and last is not None:
            raise last
        return "", ""

    def run(self):
        pending, last = list(self.jobs), ""
        for round_ in range(2):   # si hubo errores de conexión, se reintentan solos una vez más tras una pausa
            if round_:
                time.sleep(4)
            failed = []
            for job in pending:
                path, artist, title, album, dur = job
                try:
                    text, src = self.find(artist, title, album, dur)
                except Exception as e:
                    failed.append(job)
                    last = str(e)
                    continue
                if text:
                    self.sources[src] = self.sources.get(src, 0) + 1
                else:
                    self.not_found.append(path)
                self.got.emit(path, text)
            pending = failed
            if not pending:
                break
        self.errored = [j[0] for j in pending]
        if pending and len(pending) == len(self.jobs):
            self.failed.emit(last + ". Se reintentó automáticamente sin éxito.")
        else:
            self.finished_all.emit()


class ChatWorker(AIBase):
    """Una vuelta de conversación con la IA (con todo el historial)."""
    reply = pyqtSignal(str)

    def __init__(self, provider, model, key, messages, system):
        super().__init__(provider, model, key)
        self.messages, self.system = messages, system

    def run(self):
        try:
            self.reply.emit(self.chat(self.messages, self.system).strip())
        except urllib.error.HTTPError as e:
            self.failed.emit(self.error_text(e))
        except Exception as e:
            self.failed.emit(str(e))


class MetaAIWorker(AIBase):
    """Pide a la IA los metadatos de una canción a partir del título y el artista."""
    result = pyqtSignal(dict)

    def __init__(self, provider, model, key, title, artist, discogs_token=""):
        super().__init__(provider, model, key)
        self.title, self.artist = title, artist
        self.discogs_token = discogs_token or ""
        self.sources = []

    @staticmethod
    def _norm(t):
        t = re.sub(r"\(.*?\)|\[.*?\]|feat\..*|ft\..*", " ", (t or "").lower())
        return re.sub(r"[^0-9a-záéíóúñü]+", " ", t).strip()

    def _get(self, url):
        req = urllib.request.Request(url, headers={"User-Agent": APP_UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))

    def catalog(self):
        """Datos reales del catálogo de iTunes (y Deezer de respaldo): álbum, año, pista, disco, género."""
        t, a = self._norm(self.title), self._norm(self.artist)
        out = {}
        try:
            d = self._get("https://itunes.apple.com/search?entity=song&limit=25&term="
                          + quote_plus(f"{self.artist} {self.title}".strip()))
            best, best_sc, years = None, 0, []
            for r in d.get("results", []):
                rt, ra = self._norm(r.get("trackName")), self._norm(r.get("artistName"))
                sc = (3 if rt == t else 2 if t and (t in rt or rt in t) else 0)
                sc += (3 if a and (a in ra or ra in a) else 0 if a else 1)
                coll = r.get("collectionName") or ""
                if sc >= 3 and not coll.endswith((" - Single", " - EP")):
                    sc += 1   # mejor el álbum original que el sencillo
                if sc >= 4 and (r.get("releaseDate") or "")[:4].isdigit():
                    years.append(r["releaseDate"][:4])   # año del primer lanzamiento (sencillo o álbum)
                if sc > best_sc:
                    best, best_sc = r, sc
            if best and best_sc >= 4:
                coll = re.sub(r" - (Single|EP)$", "", best.get("collectionName") or "")
                out = {"title": best.get("trackName", ""), "artist": best.get("artistName", ""),
                       "album": coll, "albumartist": best.get("collectionArtistName") or best.get("artistName", ""),
                       "genre": best.get("primaryGenreName", ""), "date": min(years) if years else (best.get("releaseDate") or "")[:4],
                       "tracknumber": str(best.get("trackNumber") or ""), "discnumber": str(best.get("discNumber") or "")}
                self.sources.append(("iTunes", dict(out)))
        except Exception:
            note_quiet()
        if True:   # Deezer siempre: aporta otra opción para elegir
            try:
                q = quote_plus(f'artist:"{self.artist}" track:"{self.title}"' if self.artist else self.title)
                d = self._get(f"https://api.deezer.com/search?q={q}&limit=5")
                hit = None
                for h in d.get("data") or []:   # solo si de verdad es la misma canción
                    ht, ha = self._norm(h.get("title")), self._norm((h.get("artist") or {}).get("name"))
                    if (ht == t or (t and (t in ht or ht in t))) and (not a or a in ha or ha in a):
                        hit = h
                        break
                if hit:
                    tr = self._get(f"https://api.deezer.com/track/{hit['id']}")
                    dz = {"title": tr.get("title", ""), "artist": (tr.get("artist") or {}).get("name", ""),
                          "album": (tr.get("album") or {}).get("title", ""),
                          "albumartist": (tr.get("artist") or {}).get("name", ""),
                          "date": (tr.get("release_date") or "")[:4],
                          "tracknumber": str(tr.get("track_position") or ""),
                          "discnumber": str(tr.get("disk_number") or "")}
                    dz = {k: v for k, v in dz.items() if v}
                    self.sources.append(("Deezer", dz))
                    out.update({k: v for k, v in dz.items() if not out.get(k)})
            except Exception:
                note_quiet()
        return {k: v for k, v in out.items() if v}

    def more_sources(self, found):
        """MusicBrainz (gratis) y Discogs (si tienes token): más opciones para elegir campo por campo."""
        try:
            import tagsource
        except Exception:
            return
        t, a = self._norm(self.title), self._norm(self.artist)
        try:
            hits = 0
            for r in tagsource.musicbrainz(self.artist, self.title, ""):   # varios lanzamientos = varias opciones
                if self._norm(r.get("title")) == t and (not a or a in self._norm(r.get("artist")) or self._norm(r.get("artist")) in a):
                    self.sources.append(("MusicBrainz", {k: v for k, v in r.items() if k in EASY_KEYS and v}))
                    hits += 1
                    if hits >= 4:
                        break
        except Exception:
            note_quiet()
        if self.discogs_token:
            try:
                hits = 0
                for r in tagsource.discogs(self.artist, self.title, found.get("album", ""), self.discogs_token):
                    if not a or a in self._norm(r.get("artist")) or self._norm(r.get("artist")) in a:
                        d = {k: v for k, v in r.items() if k in EASY_KEYS and v}
                        d.pop("title", None)
                        self.sources.append(("Discogs", d))
                        hits += 1
                        if hits >= 3:
                            break
            except Exception:
                note_quiet()

    def run(self):
        self.sources = []
        found = self.catalog()
        self.more_sources(found)
        for _src, d in self.sources:   # lo que falte en iTunes/Deezer se completa con MusicBrainz o Discogs
            for k, v in d.items():
                if v and not found.get(k):
                    found[k] = v
        system = ("Eres un asistente experto en metadatos musicales. Respondes SOLO con un objeto JSON válido, sin texto "
                  "extra ni bloques de código. Tu trabajo es RELLENAR TODOS LOS CAMPOS con los datos oficiales de la "
                  "canción. Solo deja un campo vacío si ese dato de verdad no existe o no lo conoces en absoluto.")
        known = json.dumps(found, ensure_ascii=False) if found else "ninguno"
        prompt = (f"Canción: «{self.title}». Artista: «{self.artist}».\n"
                  f"Datos ya comprobados en el catálogo de iTunes/Deezer (respétalos): {known}\n\n"
                  "Devuelve el JSON con TODAS estas claves (todos los valores como texto):\n"
                  "- title: título oficial\n- artist: intérprete principal (con «feat.» si corresponde)\n"
                  "- album: álbum original donde salió (si solo fue sencillo, el nombre del sencillo)\n"
                  "- albumartist: intérprete del álbum (normalmente el mismo artista; «Varios artistas» si es recopilatorio)\n"
                  "- composer: compositores/autores de la canción, separados por «; »\n"
                  "- genre: género principal y, si aplica, subgénero (ej. «Reguetón», «Rock alternativo», «Pop latino»)\n"
                  "- date: año de lanzamiento (4 dígitos)\n- tracknumber: número de pista en ese álbum (1 si es sencillo)\n"
                  "- discnumber: número de disco (1 si el álbum tiene un solo disco)\n"
                  "- comment: una nota breve y útil, por ejemplo «Sello: Sony Music · Productor: Tainy» (sin opiniones)")
        ai, err = {}, None
        try:
            txt = self.chat([{"role": "user", "content": prompt}], system)
            m = re.search(r"\{.*\}", txt, re.S)
            raw = json.loads(m.group(0)) if m else {}
            alias = {"track": "tracknumber", "disc": "discnumber", "year": "date", "album_artist": "albumartist",
                     "comments": "comment"}
            for k, v in raw.items():
                k = alias.get(k, k)
                if k in EASY_KEYS and v not in (None, "") and str(v).strip().lower() not in ("desconocido", "unknown", "n/a"):
                    ai[k] = str(v).strip()
        except urllib.error.HTTPError as e:
            err = self.error_text(e)
        except (RuntimeError, ConnectionError) as e:   # Gemini bloqueó la respuesta / sin conexión: ya es un mensaje claro
            err = str(e)
        except Exception as e:
            err = f"No pude leer la respuesta de la IA: {e}"
        # lo comprobado en el catálogo manda en los datos objetivos; la IA completa el resto
        data = dict(ai)
        for k in ("title", "artist", "album", "albumartist", "date", "tracknumber", "discnumber"):
            if found.get(k):
                data[k] = found[k]
        if not data.get("genre") and found.get("genre"):
            data["genre"] = found["genre"]
        if data.get("artist") and not data.get("albumartist"):
            data["albumartist"] = data["artist"]
        if data.get("album") and not data.get("discnumber"):
            data["discnumber"] = "1"
        m = re.match(r"\d{4}", data.get("date", ""))
        if data.get("date") and m:
            data["date"] = m.group(0)
        for k in ("tracknumber", "discnumber"):
            m = re.match(r"\d+", data.get(k, ""))
            if data.get(k):
                data[k] = m.group(0) if m else ""
        data = {k: v for k, v in data.items() if v}
        if ai:
            self.sources.append(("IA", ai))
        opts = {}
        for src, d in self.sources:   # todas las respuestas, campo por campo; si coinciden, se juntan sus fuentes
            for k, v in d.items():
                v = str(v).strip()
                if k not in EASY_KEYS or not v:
                    continue
                lst = opts.setdefault(k, [])
                for entry in lst:
                    if entry[0].lower() == v.lower():
                        if src not in entry[1]:
                            entry[1].append(src)
                        break
                else:
                    lst.append([v, [src]])
        if not data and err:
            self.failed.emit(err)
        else:
            data["_options"] = opts
            self.result.emit(data)


class BatchWorker(QThread):
    """Hace un trabajo por cada elemento (guardar, mover…) fuera del hilo de la ventana, para que no se congele."""
    step = pyqtSignal(int)

    def __init__(self, items, fn):
        super().__init__()
        self.items, self.fn, self.results = list(items), fn, []

    def run(self):
        for i, it in enumerate(self.items):
            try:
                self.results.append((it, self.fn(it), None))
            except Exception as e:
                self.results.append((it, None, e))
            self.step.emit(i + 1)


class DeleteWorker(QThread):
    """Elimina (a la papelera) en segundo plano: varias carpetas grandes ya no congelan el programa.
    Se manda todo junto a la papelera en una sola operación, que es mucho más rápido que una por una."""
    done = pyqtSignal(int, list)

    def __init__(self, paths, trash):
        super().__init__()
        self.paths, self.trash = paths, trash

    def run(self):
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.ole32.CoInitialize(None)
            except Exception:
                note_quiet()
        ok, errors = 0, []
        todo = [p for p in self.paths if os.path.exists(p)]
        if self.trash and todo:
            try:
                self.trash(todo)   # todo de una vez
                todo = [p for p in todo if os.path.exists(p)]
            except Exception:
                note_quiet()
        for p in todo:   # lo que quede (o sin papelera): uno por uno
            try:
                if self.trash:
                    self.trash(p)
                elif os.path.isdir(p):
                    shutil.rmtree(p)
                else:
                    os.remove(p)
            except Exception as e:
                errors.append(f"{os.path.basename(p)}: {e}")
        ok = sum(1 for p in self.paths if not os.path.exists(p))
        self.done.emit(ok, errors)
