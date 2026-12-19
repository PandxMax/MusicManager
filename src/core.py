"""Funciones y datos base de Music Manager: etiquetas (leer/escribir), datos técnicos, temas, portadas y utilidades."""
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
import libindex
import i18n_more
from i18n import tr as T
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.flac import FLAC, Picture
from mutagen.id3 import USLT, APIC, SYLT, COMM
from mutagen.easyid3 import EasyID3


def _comm_main(id3):
    """Los COMM «normales» (sin descripción). Los que tienen descripción (iTunNORM, iTunSMPB, ID3v1 Comment…)
    son datos de otros programas (volumen, huecos entre pistas): no se mezclan ni se borran."""
    return [fr for fr in id3.getall("COMM") if not (fr.desc or "").strip("\x00")]


def _comm_get(id3, key):
    vals = [t for fr in _comm_main(id3) for t in fr.text]
    if not vals:
        raise KeyError(key)   # «no hay comentario» (así «"comment" in tags» es correcto)
    return vals


def _comm_set(id3, key, value):
    old = _comm_main(id3)
    lang = old[0].lang if old and old[0].lang else "eng"
    for fr in old:
        id3.pop(fr.HashKey, None)
    id3.add(COMM(encoding=1, lang=lang, desc="", text=list(value)))


def _comm_del(id3, key):
    for fr in _comm_main(id3):
        id3.pop(fr.HashKey, None)


EasyID3.RegisterKey("comment", _comm_get, _comm_set, _comm_del)   # el comentario de los MP3 (COMM)

try:
    from send2trash import send2trash
except ImportError:
    send2trash = None

try:
    from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput, QMediaDevices
    HAS_AUDIO = True
except ImportError:
    HAS_AUDIO = False

AUDIO_EXT = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".mp4"}
FIELDS = [("title", "Título"), ("artist", "Intérprete"), ("album", "Álbum"),
          ("albumartist", "Intérprete del álbum"), ("composer", "Compositor"),
          ("genre", "Género"), ("date", "Año"), ("tracknumber", "Pista"),
          ("discnumber", "Número de disco"), ("comment", "Comentario")]
EASY_KEYS = {k for k, _ in FIELDS}
MB_KEYS = {"musicbrainz_trackid", "musicbrainz_releasetrackid", "musicbrainz_albumid", "musicbrainz_releasegroupid",
           "musicbrainz_artistid", "musicbrainz_albumartistid", "acoustid_id"}   # IDs de MusicBrainz / AcoustID
PATH_ROLE = Qt.ItemDataRole.UserRole
KIND_ROLE = Qt.ItemDataRole.UserRole.value + 1
MARK_ROLE = Qt.ItemDataRole.UserRole.value + 7   # estado ya pintado (pendiente, sonando): solo se toca si cambia
THUMB, COVER = 96, 200
THUMB_GEN = 160   # las miniaturas se generan a este tamaño para que se vean nítidas al agrandarlas
from version import APP_VERSION  # noqa: F401  (la versión está en version.py)


# ------------------------------------------------------------ Carpetas / disco
def main_folders():
    """Solo la carpeta de Música (más las que tú fijes con «Agregar carpeta»)."""
    p = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation)
    if p and os.path.isdir(p):
        return [("🎵 Música", os.path.normpath(p))]
    h = os.path.expanduser("~")
    return [("🏠 Inicio", h)] if os.path.isdir(h) else []


def _hidden(e):
    if e.name.startswith("."):
        return True
    try:
        return bool(e.stat(follow_symlinks=False).st_file_attributes & 0x6)  # oculto/sistema (Windows)
    except AttributeError:
        return False
    except OSError:
        return True


def subdirs(path):
    try:
        with os.scandir(path) as it:
            res = [(e.name, os.path.join(path, e.name)) for e in it
                   if e.is_dir(follow_symlinks=False) and not _hidden(e)]
    except OSError:
        return []
    return sorted(res, key=lambda x: x[0].lower())


def has_subdirs(path):
    try:
        with os.scandir(path) as it:
            return any(e.is_dir(follow_symlinks=False) and not _hidden(e) for e in it)
    except OSError:
        return False


@lru_cache(maxsize=256)
def _folder_image(d, _mtime):
    try:
        names = {n.lower(): n for n in os.listdir(d)}
    except OSError:
        return None
    for base in ("cover", "folder", "front", "album", "albumart"):
        for ext in (".jpg", ".jpeg", ".png"):
            if base + ext in names:
                return os.path.join(d, names[base + ext])
    return None


def find_folder_image(d):
    """cover.jpg / folder.jpg… de la carpeta. Se recuerda, pero la fecha de la carpeta va en la clave: si se añade,
    borra o renombra una imagen (la fecha de la carpeta cambia), se vuelve a mirar sola."""
    try:
        mt = os.stat(d).st_mtime_ns
    except OSError:
        mt = 0
    return _folder_image(d, mt)


find_folder_image.cache_clear = _folder_image.cache_clear   # se sigue pudiendo vaciar a mano (F5, etc.)


# ------------------------------------------------------------------ Metadatos
class TagsReadFailed(dict):
    """Etiquetas vacías porque el archivo no se pudo leer (ocupado, dañado…). Se comporta como un dict normal,
    pero quien lo necesite puede saber que no son las etiquetas reales (p. ej. para no guardarlas en una caché)."""
    read_failed = True


def read_tags_ok(path):
    """(etiquetas, True) si se pudieron leer; (etiquetas vacías, False) si el archivo no se pudo leer."""
    try:
        return dict(libindex.get_tags(path, read_tags_file)), True
    except Exception:   # no se pudo leer (archivo ocupado, dañado…): vacío y sin guardarlo en el índice
        note_quiet()
        return TagsReadFailed({k: "" for k in EASY_KEYS}), False


def read_tags(path):
    """Etiquetas básicas. Se toman del índice de la biblioteca si la canción no cambió (mucho más rápido).
    Si el archivo no se pudo leer devuelve un TagsReadFailed (dict vacío con .read_failed = True)."""
    return read_tags_ok(path)[0]


def read_tags_file(path):
    tags = {k: "" for k in EASY_KEYS}
    f = mutagen.File(path, easy=True)
    if f is not None and f.tags:
        for k in tags:
            try:
                v = f.tags.get(k)
            except Exception:
                v = None
            if v:
                tags[k] = str(v[0])
    return tags


# Marcos de ID3v2.4 que update_to_v23() borraría, pero que se conservan dentro de la etiqueta v2.3 (fuera de la
# norma, como hacen iTunes, Mp3tag o foobar2000, y casi todos los reproductores los leen): orden de artista /
# álbum / título, estado de ánimo, fechas extra, volumen (RVA2)… Así guardar no borra datos de la usuaria.
# El año NO está aquí: TDRC se convierte a TYER (+ TDAT), que es lo que entienden v2.3 y el Explorador.
# TMCL (músicos: «guitarra: Pepe») también se aparta: si no, update_to_v23 lo mezclaría con TIPL en IPLS y se
# perdería qué instrumento tocaba cada uno.
ID3_KEEP_V24 = ("TSOP", "TSOA", "TSOT", "TSST", "TMOO", "TDRL", "TDEN", "TDTG", "TPRO", "RVA2", "EQU2", "TMCL")


def _tdrc_fits_v23(fr):
    """¿La fecha de TDRC cabe entera en TYER/TDAT/TIME? (no cabe: año-mes sin día, segundos, varias fechas…)"""
    if len(fr.text) != 1:
        return False
    d = fr.text[0]
    if d.month and not d.day:
        return False
    if d.hour or d.minute or d.second:
        return bool(d.month and d.day and d.hour and d.minute and not d.second)
    return True


def _id3_of(f):
    """El objeto ID3 de verdad (en un EasyMP3, f.tags es un EasyID3 que lo envuelve)."""
    t = getattr(f, "tags", None)
    if isinstance(t, EasyID3):
        return t._EasyID3__id3
    return t


def _save_id3_v23(f, id3):
    """Guarda como ID3v2.3 correcto: el año pasa de TDRC a TYER/TDAT, la gente de TIPL a IPLS… y los marcos de
    ID3_KEEP_V24 se apartan antes y se vuelven a poner. En memoria todo queda como estaba (v2.4)."""
    backup = id3._copy()
    try:
        keep = []
        for k in ID3_KEEP_V24:
            keep += id3.getall(k)
            id3.delall(k)   # se quitan ANTES: así update_to_v23 no los mezcla con otros (TMCL -> IPLS)
        tdor = id3.getall("TDOR")   # fecha original completa (v2.3 solo guarda el año, en TORY)
        # año-mes sin día, segundos…: TYER/TDAT no lo guardan; se deja también el TDRC para no perder nada
        tdrc = [fr for fr in id3.getall("TDRC") if fr.text and not _tdrc_fits_v23(fr)]
        id3.update_to_v23()
        for fr in keep + tdrc:
            id3.add(fr)
        for fr in tdor:
            if fr.text and getattr(fr.text[0], "month", None):
                id3.add(fr)
        id3.save(f.filename, v1=1, v2_version=3)
    finally:
        id3._restore(backup)


def _save(f):
    """Guarda. Los MP3 van en ID3v2.3 + UTF-16: es lo que el Explorador de Windows entiende para mostrar la portada.
    Todos los caminos (etiquetas, letra/portada, deshacer) pasan por aquí."""
    libindex.forget(getattr(f, "filename", None))
    if isinstance(f, MP3):   # también EasyMP3 (es una subclase de MP3)
        id3 = _id3_of(f)
        if id3 is not None:
            _save_id3_v23(f, id3)
        return
    f.save()


def write_tags(path, changes):
    f = mutagen.File(path, easy=True)
    if f is None:
        raise RuntimeError("formato no soportado")
    if f.tags is None:
        f.add_tags()
    skipped = []
    for k, v in changes.items():
        try:
            if v == "":
                if k in f.tags:
                    del f.tags[k]
            else:
                f[k] = [v]
        except Exception:
            skipped.append(k)
    _save(f)
    return skipped


LRC_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")


def parse_lrc(text):
    """Letra sincronizada [mm:ss.xx] -> [(texto, milisegundos)] ordenado por tiempo."""
    out = []
    for line in (text or "").splitlines():
        stamps = LRC_RE.findall(line)
        if not stamps:
            continue
        txt = LRC_RE.sub("", line).strip()
        for m, sec, fr in stamps:
            out.append((txt, int(m) * 60000 + int(sec) * 1000 + (int((fr + "00")[:3]) if fr else 0)))
    out.sort(key=lambda x: x[1])
    return out


def is_lrc(text):
    return len(parse_lrc(text)) >= 2


def mime_of(data):
    """Tipo de imagen según sus primeros bytes. Lo que no se reconoce se trata como JPEG (como antes)."""
    data = data or b""
    if data[:4] == b"\x89PNG":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:2] == b"BM":
        return "image/bmp"
    return "image/jpeg"


def _embeddable(cover):
    """Las portadas incrustadas solo pueden ser JPEG o PNG (WebP, BMP, GIF… no los muestra casi nadie):
    lo demás se convierte. Devuelve los bytes listos (o los mismos si ya valían)."""
    if not cover or mime_of(cover) in ("image/png", "image/jpeg"):
        return cover
    return prepare_cover(cover, None) or cover


def _pop(tags, key):
    try:
        del tags[key]
    except KeyError:
        pass


@lru_cache(maxsize=4096)
def _tech(path, mtime):
    out = {"codec": "—", "enc": "—", "enc_full": "", "tag": "—", "bitrate": "—", "freq": "—", "dur": "—", "mode": "—", "size": "—",
           "ch": "—"}
    try:
        out["size"] = f"{os.path.getsize(path) / 1048576:.2f} MB"
        f = mutagen.File(path)
        i = f.info
        kind = type(f).__name__
        t = getattr(f, "tags", None)
        if kind == "MP3":
            ver = getattr(t, "version", None)
            out["tag"] = ("ID3v%d.%d" % (ver[0], ver[1])) if ver else "Sin etiquetas"
            lay = {1: "I", 2: "II", 3: "III"}.get(getattr(i, "layer", 3), "III")
            mv = {1: "MPEG-1", 2: "MPEG-2", 2.5: "MPEG-2.5"}.get(getattr(i, "version", 1), "MPEG")
            enc = str(getattr(i, "encoder_info", "") or "").strip()
            out["enc"] = f"{mv} L{ {'I': 1, 'II': 2, 'III': 3}[lay] }"
            out["enc_full"] = f"{mv} Layer {lay}" + (f" · {enc}" if enc else "")
        elif kind == "MP4":
            c = str(getattr(i, "codec", "") or "")
            out["tag"] = "MP4 (iTunes)"
            out["enc"] = ("ALAC" if "alac" in c.lower() else
                          {"mp4a.40.2": "AAC-LC", "mp4a.40.5": "HE-AAC", "mp4a.40.29": "HE-AAC v2"}.get(c, c.upper() or "AAC"))
        elif kind == "FLAC":
            out["tag"] = "Vorbis Comment"
            out["enc"] = f"FLAC {getattr(i, 'bits_per_sample', 16)} bits"
        elif kind in ("OggVorbis", "OggOpus"):
            out["tag"] = "Vorbis Comment"
            out["enc"] = "Vorbis" if kind == "OggVorbis" else "Opus"
        if kind == "MP4":
            out["codec"] = "ALAC" if "alac" in str(getattr(i, "codec", "")).lower() else "AAC"
        else:
            out["codec"] = {"MP3": "MP3", "FLAC": "FLAC", "OggVorbis": "Vorbis", "OggOpus": "Opus"}.get(kind, kind)
        br = int(getattr(i, "bitrate", 0) or 0)
        if br:
            out["bitrate"] = f"{br // 1000} kbps"
        sr = int(getattr(i, "sample_rate", 0) or 0)
        if sr:
            out["freq"] = f"{sr / 1000:g} kHz"
        secs = int(getattr(i, "length", 0) or 0)
        out["dur"] = f"{secs // 60}:{secs % 60:02d}"
        chn = int(getattr(i, "channels", 0) or 0)
        if chn:
            out["ch"] = {1: "Mono", 2: "Estéreo"}.get(chn, f"{chn} canales")
        bm = getattr(i, "bitrate_mode", None)
        if bm is not None and str(bm).split(".")[-1] not in ("UNKNOWN", "0"):
            out["mode"] = str(bm).split(".")[-1]
        elif out["codec"] in ("FLAC", "ALAC"):
            out["mode"] = "Sin pérdida"
    except Exception:
        note_quiet()
    return out


TECH_MEM = {}   # ruta -> (fecha del archivo, datos, última comprobación): evita releer el archivo en cada repintado


def tech_info(path):
    """Datos técnicos de la canción. Se guardan en memoria y la fecha del archivo se comprueba como mucho cada 5 s."""
    now = time.monotonic()
    e = TECH_MEM.get(path)
    if e is not None and now - e[2] < 5:
        return e[1]
    try:
        m = os.path.getmtime(path)
    except OSError:
        m = 0
    if e is not None and e[0] == m:
        TECH_MEM[path] = (m, e[1], now)
        return e[1]
    info = libindex.get_tech(path, lambda p_: _tech(p_, m))
    TECH_MEM[path] = (m, info, now)
    return info


def tech_cached(path):
    """Solo lo que ya está en memoria (no lee el archivo)."""
    e = TECH_MEM.get(path)
    return e[1] if e is not None else None


def tech_compute(path):
    """Para el hilo de miniaturas: calcula los datos técnicos (sin tocar TECH_MEM). Devuelve [fecha, datos]."""
    try:
        m = os.path.getmtime(path)
    except OSError:
        m = 0
    return [m, libindex.get_tech(path, lambda p_: _tech(p_, m))]


def inspect_file(path):
    """Lee portada incrustada, letra e información técnica del archivo."""
    d = {"cover": None, "lyrics": "", "info": ""}
    try:
        f = mutagen.File(path)
        if f is None:
            return d
        t = f.tags
        if isinstance(f, MP3):
            if t:
                a = _front_of(t.getall("APIC"))
                if a is not None:
                    d["cover"] = a.data
                u = t.getall("USLT")
                if u:
                    d["lyrics"] = u[0].text
        elif isinstance(f, MP4):
            if t:
                c = t.get("covr")
                if c:
                    d["cover"] = bytes(c[0])
                lyr = t.get("\xa9lyr")
                if lyr:
                    d["lyrics"] = lyr[0]
        else:  # FLAC, Ogg Vorbis, Opus
            if t:
                for k in ("lyrics", "unsyncedlyrics"):
                    v = t.get(k)
                    if v:
                        d["lyrics"] = v[0]
                        break
            if isinstance(f, FLAC):
                pic = _front_of(f.pictures)
                if pic is not None:
                    d["cover"] = pic.data
            elif t and t.get("metadata_block_picture"):
                pics = []
                for b in t["metadata_block_picture"]:
                    try:
                        pics.append(Picture(base64.b64decode(b)))
                    except Exception:
                        pass
                pic = _front_of(pics)
                if pic is not None:
                    d["cover"] = pic.data
        i = f.info
        secs = int(getattr(i, "length", 0) or 0)
        br = int(getattr(i, "bitrate", 0) or 0) // 1000
        kind = {"MP3": "MP3", "FLAC": "FLAC", "MP4": "M4A", "OggVorbis": "OGG",
                "OggOpus": "OPUS"}.get(type(f).__name__, type(f).__name__)
        parts = [kind, f"{secs // 60}:{secs % 60:02d}"]
        if br:
            parts.append(f"{br} kbps")
        parts.append(f"{os.path.getsize(path) / 1048576:.1f} MB")
        d["info"] = " · ".join(parts)
    except Exception:
        note_quiet()
        d["failed"] = True   # no se pudo leer (ocupado, dañado…): que nadie lo guarde en una caché
    return d


# Tipos de imagen que NUNCA son la portada: contraportada (4), librito (5) y el propio disco (6)
_NOT_FRONT = (4, 5, 6)


def _front_index(pics):
    """Posición de la portada delantera entre las imágenes (APIC / Picture): la de tipo 3; si no hay, la primera
    que no sea contraportada, librito ni disco (muchos programas ponen la portada como tipo 0, «otra»).
    None si solo hay contraportada/librito/disco: esas no se tocan ni se muestran como portada.
    Lo que se muestra (_front_of) y lo que se cambia o quita (write_extra) es siempre la misma imagen."""
    for i, p in enumerate(pics):
        if getattr(p, "type", None) == 3:
            return i
    for i, p in enumerate(pics):
        if getattr(p, "type", 0) not in _NOT_FRONT:
            return i
    return None


def _front_of(pics):
    """La imagen que se muestra como portada (la delantera) o None."""
    pics = list(pics or [])
    i = _front_index(pics)
    return None if i is None else pics[i]


def write_extra(path, lyrics=None, cover=None):
    """Escribe letra y/o portada. cover=b'' significa quitar la portada (solo la delantera: la contraportada y
    las demás imágenes se conservan). Una portada WebP/BMP/GIF se convierte antes a JPEG/PNG."""
    if cover:
        cover = _embeddable(cover)
    f = mutagen.File(path)
    if f is None:
        raise RuntimeError("formato no soportado")
    if f.tags is None:
        f.add_tags()
    t = f.tags
    if isinstance(f, MP3):
        if lyrics is not None:
            t.delall("USLT")
            t.delall("SYLT")
            if lyrics.strip():
                t.add(USLT(encoding=1, lang="eng", desc="", text=lyrics))
                sy = parse_lrc(lyrics)
                if len(sy) >= 2:  # letra con tiempos: también como SYLT (letra sincronizada de ID3)
                    t.add(SYLT(encoding=1, lang="eng", format=2, type=1, desc="", text=sy))
        if cover is not None:   # solo se cambia/quita la portada delantera; contraportada, librito… se quedan
            pics = t.getall("APIC")
            i = _front_index(pics)
            if i is not None:
                t.pop(pics[i].HashKey, None)
            if cover:
                used = {fr.desc for fr in t.getall("APIC")}
                desc, n = "Cover", 2
                while desc in used:   # la descripción es la clave del marco: que no pise otra imagen
                    desc, n = f"Cover {n}", n + 1
                t.add(APIC(encoding=1, mime=mime_of(cover), type=3, desc=desc, data=cover))
    elif isinstance(f, MP4):
        if lyrics is not None:
            _pop(t, "\xa9lyr")
            if lyrics.strip():
                t["\xa9lyr"] = [lyrics]
        if cover is not None:   # en MP4 las imágenes no tienen tipo: la primera es la portada, las demás se quedan
            rest = list(t.get("covr") or [])[1:]
            _pop(t, "covr")
            if cover:
                fmt = MP4Cover.FORMAT_PNG if mime_of(cover) == "image/png" else MP4Cover.FORMAT_JPEG
                rest.insert(0, MP4Cover(cover, imageformat=fmt))
            if rest:
                t["covr"] = rest
    else:
        if lyrics is not None:
            _pop(t, "lyrics")
            _pop(t, "unsyncedlyrics")
            if lyrics.strip():
                t["lyrics"] = [lyrics]
        if cover is not None:
            pic = Picture()
            pic.type, pic.desc = 3, "Cover"
            if cover:
                try:
                    im = QImage.fromData(cover)
                    pic.width, pic.height, pic.depth = im.width(), im.height(), 24
                except Exception:
                    note_quiet()
            if cover:
                pic.mime, pic.data = mime_of(cover), cover
            if isinstance(f, FLAC):
                pics = list(f.pictures)
                i = _front_index(pics)
                if i is not None:
                    pics.pop(i)
                if cover:
                    pics.insert(0, pic)
                f.clear_pictures()
                for p_ in pics:
                    f.add_picture(p_)
            else:
                raw = list(t.get("metadata_block_picture") or [])
                pics = []
                for b in raw:
                    try:
                        pics.append(Picture(base64.b64decode(b)))
                    except Exception:
                        pics.append(None)   # una imagen que no se entiende: se deja tal cual
                i = _front_index([p_ for p_ in pics if p_ is not None])
                if i is not None:   # índice entre las que se entienden -> índice en la lista original
                    i = [j for j, p_ in enumerate(pics) if p_ is not None][i]
                    raw.pop(i)
                if cover:
                    raw.insert(0, base64.b64encode(pic.write()).decode("ascii"))
                _pop(t, "metadata_block_picture")
                if raw:
                    t["metadata_block_picture"] = raw
    _save(f)


# ---------------------------------------------------------------------- Tema
THEMES = {
    "dark": dict(window="#1b1c23", base="#14151a", surface="#262833", surface2="#303243", text="#e9e9f1",
                 muted="#8c8fa3", border="#393b4d", accent="#7c5cff", accent_hover="#9179ff",
                 accent_soft="rgba(124, 92, 255, 70)"),
    "light": dict(window="#f3f4f8", base="#ffffff", surface="#ffffff", surface2="#eceef6", text="#1d1e26",
                  muted="#7a7d90", border="#d3d6e2", accent="#6c4cf5", accent_hover="#8267ff",
                  accent_soft="rgba(108, 76, 245, 45)"),
}

QSS = """
* { outline: 0; }
QToolBar { background: @surface; border: none; border-bottom: 1px solid @border; padding: 5px; spacing: 4px; }
QToolBar QToolButton { background: transparent; border: none; border-radius: 8px; padding: 6px 10px; }
QToolBar QToolButton:hover { background: @accent_soft; }
QToolBar QToolButton:checked { background: @accent; color: white; }
QToolButton#kofibtn { background: transparent; border: 1px solid @border; border-radius: 8px; padding: 3px 9px 3px 5px; font-weight: 600; }
QToolButton#kofibtn:hover { border-color: @accent; background: @accent_soft; }
QToolButton#langbtn { background: transparent; border: 1px solid @border; border-radius: 8px; padding: 3px 8px; font-weight: 600; }
QToolButton#langbtn:hover { border-color: @accent; background: @accent_soft; }
QToolButton#langbtn::menu-indicator { image: none; width: 0px; }
QToolButton#webbtn { background: @accent_soft; border: 1px solid @accent; border-radius: 12px; padding: 4px 14px; }
QToolButton#webbtn:hover { background: @accent; color: white; }
QToolButton#webbtn::menu-indicator { image: none; width: 0px; }
QToolButton#viewbtn { background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 3px; }
QToolButton#viewbtn:hover { background: @accent_soft; }
QToolButton#viewbtn:checked { background: @accent; border-color: @accent; }
QHeaderView::section { background: @surface2; color: @text; border: none; border-right: 1px solid @border;
                       border-bottom: 1px solid @border; padding: 4px 8px; font-weight: 600; }
QHeaderView::section:hover { background: @accent_soft; }
QHeaderView::section:checked { background: @surface2; }
QFrame#xfer { background: @surface2; border: 1px solid @border; border-radius: 10px; }
QToolBar QLineEdit { min-width: 200px; }
QLabel#title { font-size: 15px; font-weight: 700; }
QLabel#hint { color: @muted; font-size: 11px; }
QPlainTextEdit#renamebox { background: @accent_dark; color: white; border: 5px solid @accent; border-top-width: 3px;
                           border-top-left-radius: 0px; border-top-right-radius: 0px; border-bottom-left-radius: 10px;
                           border-bottom-right-radius: 10px; padding: 0px;
                           selection-background-color: white; selection-color: @accent_dark; }
QLineEdit#treeedit { background: @surface; border: 2px solid @accent; border-radius: 6px; padding: 0px 6px; margin: 0px; }
QLineEdit#renameedit { background: @surface; border: 1px solid @accent; border-radius: 6px; padding: 1px 6px; }
QToolButton#foldmini { background: transparent; border: 1px solid @border; border-radius: 8px; padding: 0px; }
QToolButton#foldmini:hover { background: @accent_soft; border-color: @accent; }
QToolButton#foldbar { background: transparent; border: none; border-top: 1px solid @border; color: @muted; padding: 2px 8px; font-size: 12px; }
QToolButton#foldbar:hover { background: @accent_soft; color: @text; }
QLabel#techchip { background: @surface2; border: 1px solid @border; border-radius: 10px; padding: 2px 8px; font-size: 12px; }
QLabel#techchip[multi="true"] { color: @muted; font-style: italic; }
QLabel#chip { background: @surface2; border: 1px solid @border; border-radius: 10px; padding: 2px 7px; font-size: 11px; }
QPushButton#tabbtn { border-radius: 10px; padding: 7px 10px; }
QFrame#plpanel { background: @window; border: 1px solid @border; border-radius: 14px; }
QFrame#npcard { background: @surface2; border: 1px solid @border; border-radius: 12px; }
QPushButton#fab { background: @accent; color: white; border: none; border-radius: 20px; font-size: 18px; padding: 0; }
QPushButton#fab:hover { background: @accent_hover; }
QFrame#volpop { background: @surface2; border: 1px solid @border; border-radius: 10px; }
QSlider::groove:vertical { width: 6px; background: @border; border-radius: 3px; }
QSlider::add-page:vertical { background: @accent; border-radius: 3px; }
QSlider::handle:vertical { background: white; border: 2px solid @accent; height: 12px; width: 12px; margin: 0 -4px; border-radius: 8px; }
QListWidget#pl { background: transparent; border: none; outline: none; }
QListWidget#pl::item { background: @surface; border: 1px solid @border; border-radius: 8px; padding: 4px 8px; margin: 1px 2px; }
QListWidget#pl::item:selected { background: @accent_soft; border-color: @accent; color: @text; }
QPushButton#tabbtn:checked { background: @accent; color: white; border-color: @accent; font-weight: 600; }
QPushButton#chipbtn { background: @accent_soft; border: 1px solid @accent; border-radius: 10px; padding: 2px 8px; font-size: 11px; }
QPushButton#chipbtn:hover { background: @accent; color: white; }
QPushButton#iconbtn { background: @surface2; border: 1px solid @border; border-radius: 10px; font-size: 16px; padding: 0; }
QPushButton#iconbtn:hover { border-color: @accent; background: @accent_soft; }
QFrame#playerbar { background: transparent; border: none; }
QLabel#nowtitle { font-weight: 600; }
QLabel#nowcover { background: @base; border-radius: 8px; }
QPushButton#tbtn { background: transparent; border: none; font-size: 17px; padding: 4px 8px; border-radius: 8px; }
QPushButton#tbtn:hover { background: @accent_soft; }
QMenuBar { background: @surface; border-bottom: 1px solid @border; padding: 2px 4px; }
QMenuBar::item { padding: 6px 9px; border-radius: 6px; background: transparent; }
QMenuBar::item:selected { background: @accent_soft; }
QToolButton#qt_menubar_ext_button { background: transparent; border: none; padding: 0px; border-radius: 6px; }
QToolButton#qt_menubar_ext_button:hover { background: @accent_soft; }
QToolButton#qt_menubar_ext_button::menu-indicator { image: none; width: 0px; }
QLabel#cover { background: @base; border: 1px solid @border; border-radius: 14px; }
QGroupBox { border: 1px solid @border; border-radius: 12px; margin-top: 16px; padding: 12px 8px 8px 8px; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 14px; padding: 0 6px;
                   color: @muted; font-weight: 600; }
QPushButton { background: @surface; border: 1px solid @border; border-radius: 8px; padding: 6px 12px; }
QPushButton:hover { border-color: @accent; background: @surface2; }
QPushButton:pressed { background: @accent; color: white; border-color: @accent; }
QPushButton:checked { border-color: @accent; background: @accent_soft; }
QPushButton:disabled { color: @muted; }
QPushButton#accent { background: @accent; color: white; border-color: @accent; font-weight: 600; }
QPushButton#accent:hover { background: @accent_hover; }
QPushButton#accent:disabled { background: @surface2; color: @muted; border-color: @border; }
QPushButton#danger { background: transparent; color: @danger; border-color: @danger; }
QPushButton#danger:hover { background: rgba(239, 68, 68, 40); }
QPushButton#danger:disabled { color: @muted; border-color: @border; }
QLineEdit, QPlainTextEdit, QTextBrowser { background: @base; border: 1px solid @border; border-radius: 8px;
                                         padding: 5px 8px; selection-background-color: @accent; selection-color: white; }
QLineEdit:focus, QPlainTextEdit:focus { border-color: @accent; }
QLineEdit:disabled, QPlainTextEdit:disabled { color: @muted; }
QListWidget, QTreeWidget { background: @base; border: 1px solid @border; border-radius: 12px; padding: 4px; }
QListWidget::item { border-radius: 8px; padding: 4px; }
QTreeWidget::item { padding: 4px 2px; border-radius: 6px; }
QListWidget::item:hover:!selected, QTreeWidget::item:hover:!selected { background: @accent_soft; }
QListWidget::item:selected, QTreeWidget::item:selected { background: @accent; color: white; }
QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar::handle:vertical { background: @border; border-radius: 4px; min-height: 36px; }
QScrollBar::handle:vertical:hover { background: @muted; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 2px; }
QScrollBar::handle:horizontal { background: @border; border-radius: 4px; min-width: 36px; }
QScrollBar::handle:horizontal:hover { background: @muted; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSlider::groove:horizontal { height: 6px; background: @border; border-radius: 3px; }
QSlider::sub-page:horizontal { background: @accent; border-radius: 3px; }
QSlider::handle:horizontal { background: white; border: 2px solid @accent; width: 12px; height: 12px;
                             margin: -6px 0; border-radius: 8px; }
QSplitter::handle { background: transparent; border-radius: 3px; margin: 2px; }
QSplitter::handle:hover { background: @accent_soft; }
QSplitter::handle:disabled { background: transparent; }
QStatusBar { background: @surface; border-top: 1px solid @border; color: @muted; }
QMenu { background: @surface; border: 1px solid @border; border-radius: 12px; padding: 6px; }
QMenu::item { padding: 7px 28px 7px 12px; border-radius: 8px; margin: 1px 2px; min-width: 190px; }
QMenu::icon { padding-left: 10px; }
QMenu::right-arrow { width: 10px; height: 10px; margin-right: 8px; }
QMenu::item:selected { background: @accent; color: white; }
QMenu::item:disabled { color: @muted; }
QMenu::separator { height: 1px; background: @border; margin: 4px 8px; }
QToolTip { background: @surface2; color: @text; border: 1px solid @border; border-radius: 6px; padding: 5px 8px; }
QDialog { background: @window; }
/* ---- pulido general (1.92) ---- */
QComboBox { background: @base; border: 1px solid @border; border-radius: 8px; padding: 5px 30px 5px 9px; min-height: 18px; }
QComboBox:hover { border-color: @accent; }
QComboBox:focus { border-color: @accent; }
QComboBox:disabled { color: @muted; background: @surface; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 26px; border: none; }
QComboBox::down-arrow { image: url(@img_chev); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: @surface; border: 1px solid @border; border-radius: 8px; padding: 4px;
                              selection-background-color: @accent; selection-color: white; outline: 0; }
QCheckBox, QRadioButton { spacing: 8px; }
QCheckBox::indicator, QRadioButton::indicator { width: 16px; height: 16px; border: 1.5px solid @muted; background: @base; }
QCheckBox::indicator { border-radius: 5px; }
QRadioButton::indicator { border-radius: 9px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color: @accent; }
QCheckBox::indicator:checked { background: @accent; border-color: @accent; image: url(@img_check); }
QRadioButton::indicator:checked { border-color: @accent; background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
                                  stop:0 @accent, stop:0.45 @accent, stop:0.55 @base, stop:1 @base); }
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled { border-color: @border; background: @surface; }
QTreeView::indicator, QTableView::indicator, QListView::indicator { width: 16px; height: 16px; border: 1.5px solid @muted;
                                                                   border-radius: 5px; background: @base; }
QTreeView::indicator:hover, QTableView::indicator:hover, QListView::indicator:hover { border-color: @accent; }
QTreeView::indicator:checked, QTableView::indicator:checked, QListView::indicator:checked { background: @accent;
                                                                   border-color: @accent; image: url(@img_check); }
QTreeView::indicator:checked:selected, QTableView::indicator:checked:selected,
QListView::indicator:checked:selected { border-color: white; }
QTabWidget::pane { background: @surface; border: 1px solid @border; border-radius: 12px; top: -1px; padding: 6px; }
QTabBar::tab { background: transparent; color: @muted; border: none; border-radius: 8px; padding: 8px 16px; margin: 0 4px 6px 0; }
QTabBar::tab:hover { background: @accent_soft; color: @text; }
QTabBar::tab:selected { background: @accent; color: white; font-weight: 600; }
QTableView, QTableWidget { background: @base; alternate-background-color: @surface; border: 1px solid @border;
                           border-radius: 12px; gridline-color: transparent; selection-background-color: @accent_soft;
                           selection-color: @text; padding: 2px; }
QTableView::item { padding: 4px 8px; border: none; }
QTableView QTableCornerButton::section { background: @surface2; border: none; }
QHeaderView { background: transparent; border: none; }
QProgressBar { background: @surface2; border: none; border-radius: 5px; min-height: 10px; max-height: 10px;
               text-align: center; color: transparent; }
QProgressBar::chunk { background: @accent; border-radius: 5px; }
QSpinBox, QDoubleSpinBox { background: @base; border: 1px solid @border; border-radius: 8px; padding: 4px 8px; }
QSpinBox:focus, QDoubleSpinBox:focus { border-color: @accent; }
QTreeView { show-decoration-selected: 1; }
QTreeView::branch:selected { background: @accent; border-top-left-radius: 6px; border-bottom-left-radius: 6px; }
QTreeView::item:selected { border-top-left-radius: 0px; border-bottom-left-radius: 0px; }
QTreeWidget#settingsnav { padding: 6px; show-decoration-selected: 0; }
QTreeWidget#settingsnav::item { padding: 7px 8px; border-radius: 8px; }
QTreeWidget#settingsnav::item:selected { border-radius: 8px; }
QTreeWidget#settingsnav::branch, QTreeWidget#settingsnav::branch:selected { background: transparent; }
QLabel#menuhead { color: @muted; font-size: 10px; font-weight: 700; padding: 6px 12px 3px 12px; }
QRubberBand { background: @accent_soft; border: 1px solid @accent; border-radius: 6px; }
QLabel#dlgtitle { font-size: 17px; font-weight: 700; }
QLabel#dlgsub { color: @muted; }
QFrame#card { background: @surface; border: 1px solid @border; border-radius: 12px; }
QFrame#keyok { background: @accent_soft; border: 1px solid @accent; border-radius: 10px; }
QPushButton#link { background: transparent; border: none; color: @accent_hover; padding: 2px 4px; font-weight: 600; }
QPushButton#link:hover { text-decoration: underline; background: transparent; }
QScrollBar:vertical { width: 10px; }
QScrollBar:horizontal { height: 10px; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal { border-radius: 3px; }
"""


def ui_images(t):
    """Iconos pequeños para la hoja de estilos (flecha de los desplegables y la marca de las casillas), en SVG."""
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation) or \
        os.path.join(os.path.expanduser("~"), ".musicmanager")
    d = os.path.join(base, "ui")
    os.makedirs(d, exist_ok=True)
    out = {}
    for name, svg in (("chev", '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
                               '<path d="M2.5 4.5 L6 8 L9.5 4.5" fill="none" stroke="%s" stroke-width="1.8" '
                               'stroke-linecap="round" stroke-linejoin="round"/></svg>' % t["muted"]),
                      ("check", '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
                                '<path d="M3.5 8.5 L6.7 11.5 L12.5 4.8" fill="none" stroke="#ffffff" stroke-width="2.2" '
                                'stroke-linecap="round" stroke-linejoin="round"/></svg>')):
        p = os.path.join(d, f"{name}_{t['muted'].strip('#')}.svg")
        try:
            if not os.path.exists(p):
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(svg)
        except OSError:
            pass
        out["img_" + name] = p.replace("\\", "/")
    return out


ACCENTS = [("#7c5cff", "Violeta"), ("#3b82f6", "Azul"), ("#06b6d4", "Cian"), ("#22c55e", "Verde"),
           ("#f97316", "Naranja"), ("#ec4899", "Rosa"), ("#ef4444", "Rojo")]


def apply_theme(app, name, accent=None):
    t = dict(THEMES.get(name, THEMES["dark"]))
    t.setdefault("danger", "#dc2626" if name == "light" else "#ef4444")
    if accent and QColor(accent).isValid():
        ac = QColor(accent)
        t["accent"] = ac.name()
        t["accent_hover"] = ac.lighter(125).name()
        t["accent_soft"] = f"rgba({ac.red()}, {ac.green()}, {ac.blue()}, {70 if name == 'dark' else 45})"
    app.setStyle("Fusion")
    c, R, G = QColor, QPalette.ColorRole, QPalette.ColorGroup
    pal = QPalette()
    for role, key in ((R.Window, "window"), (R.WindowText, "text"), (R.Base, "base"),
                      (R.AlternateBase, "surface"), (R.Text, "text"), (R.Button, "surface"),
                      (R.ButtonText, "text"), (R.ToolTipBase, "surface2"), (R.ToolTipText, "text"),
                      (R.Highlight, "accent"), (R.PlaceholderText, "muted"), (R.Link, "accent_hover")):
        pal.setColor(role, c(t[key]))
    pal.setColor(R.HighlightedText, c("white"))
    for role in (R.Text, R.ButtonText, R.WindowText):
        pal.setColor(G.Disabled, role, c(t["muted"]))
    app.setPalette(pal)
    t["accent_dark"] = QColor(t["accent"]).darker(155).name()
    t.update(ui_images(t))
    qss = QSS
    for k in sorted(t, key=len, reverse=True):  # primero los nombres largos (accent_hover antes que accent)
        qss = qss.replace("@" + k, t[k])
    app.setStyleSheet(qss)


def load_logo():
    """Logo de la app (dos notas entrelazadas), incrustado en logo_data.py."""
    try:
        from logo_data import LOGO_PNG_B64
        pm = QPixmap()
        if pm.loadFromData(base64.b64decode("".join(LOGO_PNG_B64))) and not pm.isNull():
            return pm
    except Exception:
        note_quiet()
    return note_icon(256).pixmap(256, 256)


def norm(p):
    return os.path.normcase(os.path.normpath(p))


# --------------------------------------------------------------------- Imágenes
def rounded_pm(pm, r=14):
    """Portada con las esquinas redondeadas."""
    out = QPixmap(pm.size())
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(out.rect()), r, r)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pm)
    p.end()
    return out


def note_icon(size=THUMB_GEN):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor("#8e5bff"))
    g.setColorAt(1, QColor("#3a8dff"))
    p.setBrush(QBrush(g))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(4, 4, size - 8, size - 8, size * 0.2, size * 0.2)
    p.setPen(QColor(255, 255, 255, 235))
    f = QFont()
    f.setPixelSize(int(size * 0.5))
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "♫")
    p.end()
    return QIcon(pm)


def parse_side(text):
    """'600' o '600 px' -> 600. 'Original' (o algo inválido) -> None = no redimensionar."""
    t = (text or "").strip().lower().replace("px", "").strip()
    return int(t) if t.isdigit() and int(t) >= 50 else None


def dominant_color(data, dark=True):
    """Color vistoso predominante de una portada (para teñir el programa). None si no hay."""
    img = QImage.fromData(data)
    if img.isNull():
        return None
    img = img.scaled(40, 40, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    buckets = {}
    for y in range(img.height()):
        for x in range(img.width()):
            c = QColor(img.pixel(x, y))
            h, sat, v, _ = c.getHsvF()
            if v < 0.18 or sat < 0.12:
                continue
            w = sat * (0.4 + v)
            k = int(max(h, 0) * 12) % 12
            b = buckets.setdefault(k, [0.0, 0.0, 0.0, 0.0])
            b[0] += w; b[1] += w * max(h, 0); b[2] += w * sat; b[3] += w * v
    if not buckets:
        return None
    b = max(buckets.values(), key=lambda t: t[0])
    h, sat, v = b[1] / b[0], b[2] / b[0], b[3] / b[0]
    sat = min(1.0, max(sat, 0.45))
    v = min(1.0, max(v, 0.62)) if dark else min(0.78, max(v, 0.45))
    return QColor.fromHsvF(h % 1.0, sat, v).name()


def cover_dims(data):
    img = QImage.fromData(data)
    return (img.width(), img.height()) if not img.isNull() else (0, 0)


def prepare_cover(data, max_side=1200):
    """Valida la imagen y, si su lado mayor supera max_side, la reduce conservando la
    proporción. Nunca la agranda. max_side=None deja la imagen como está."""
    img = QImage.fromData(data)
    if img.isNull():
        return None
    kind = mime_of(data)
    ok_fmt = kind in ("image/png", "image/jpeg")
    if ok_fmt and (not max_side or max(img.width(), img.height()) <= max_side):
        return data
    if max_side and max(img.width(), img.height()) > max_side:
        img = img.scaled(max_side, max_side, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    # WebP, BMP, GIF…: se pasan a JPEG (o a PNG si tienen transparencia), que es lo que se puede incrustar
    as_png = kind == "image/png" or (not ok_fmt and img.hasAlphaChannel())
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG" if as_png else "JPG", 90)
    return bytes(ba)


# ----------------------------------------------------------------------- IA
PATTERNS = ["Artista - Título", "Pista - Título", "Álbum - Título", "Título"]


_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {f"{p}{n}" for p in ("COM", "LPT")
                                                                     for n in list("123456789") + ["¹", "²", "³"]}


def safe_filename(name):
    """Quita los caracteres que Windows no permite en nombres de archivo y evita los nombres reservados
    (CON, PRN, AUX, NUL, COM1…, LPT1…, también con extensión: «con.mp3» → «con_.mp3»)."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name or "")
    name = re.sub(r"\s+", " ", name).strip().rstrip(". ")
    name = name[:180].rstrip(". ")
    stem, dot, rest = name.partition(".")
    if stem.rstrip(" ").upper() in _WIN_RESERVED:
        name = stem.rstrip(" ") + "_" + dot + rest
    return name


def app_installed(scheme):
    """¿Hay un programa de Windows registrado para abrir enlaces «scheme:» (spotify:, tidal:)?"""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_CLASSES_ROOT):
            sub = f"Software\\Classes\\{scheme}" if root == winreg.HKEY_CURRENT_USER else scheme
            try:
                with winreg.OpenKey(root, sub) as k:
                    winreg.QueryValueEx(k, "URL Protocol")
                    return True
            except OSError:
                continue
    except Exception:
        note_quiet()
    return False


DRAG_ACTIVE = [False]   # True mientras se arrastran archivos (para que la rueda mueva lo que está debajo)


ROW_STEP = 26   # desplazamiento de la rueda en la vista detalles (una fila)


def vol_curve(x):
    """0–100 de la barra → volumen real. El oído no es lineal: con esta curva cada paso se nota igual de suave."""
    x = max(0.0, min(1.0, x / 100.0))
    return x ** 2.2 if x > 0 else 0.0


def fmt_ms(ms):
    s = int(ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


def make_options(val):
    """Convierte la respuesta de la IA en opciones (etiqueta, valor a guardar)."""
    g, subs = "", []
    if isinstance(val, str):
        g = val
    elif isinstance(val, list):
        subs = val
    elif isinstance(val, dict):
        g = str(val.get("genero") or val.get("genre") or "")
        subs = val.get("subgeneros") or val.get("subgenres") or []
    opts, seen = [], set()
    if g.strip():
        opts.append((f"{g.strip()}  (género general)", g.strip()))
        seen.add(g.strip().lower())
    for s in subs:
        s = str(s).strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            opts.append((f"{g.strip()} › {s}" if g.strip() else s, s))
    return opts


from changelog import CHANGELOG


def changelog_html(entries, current=None):
    out = []
    for v, items in entries:
        tag = " <small>(actual)</small>" if v == current else ""
        out.append(f"<h4>Versión {v}{tag}</h4><ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>")
    return "".join(out)


REPO = "PandxMax/MusicManager"


def ver_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")) or (0,)


def _clean_title(t):
    """Quita adornos que hacen fallar la búsqueda: (feat. …), [Official Video], - Remastered 2011, (Letra)…"""
    t = re.sub(r"\s*[\(\[][^\)\]]*(feat|ft\.|official|video|audio|lyric|letra|remaster|live|en vivo|version|versión|hd|hq)[^\)\]]*[\)\]]",
               "", t or "", flags=re.I)
    t = re.sub(r"\s+-\s+(remaster(ed)?|live|en vivo|radio edit|single version)\b.*$", "", t, flags=re.I)
    t = re.sub(r"\s+(feat\.?|ft\.?)\s+.*$", "", t, flags=re.I)
    return t.strip(" -_")


def _main_artist(a):
    return re.split(r"\s*(?:,|&|;|/| feat\.? | ft\.? | x | y )\s*", a or "", maxsplit=1, flags=re.I)[0].strip()


def _norm(t):
    import unicodedata
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return re.sub(r"[^a-z0-9]+", "", "".join(c for c in t if not unicodedata.combining(c)))


# Un clic normal casi nunca deja el ratón quieto del todo. Windows considera «arrastre» desde 4 px,
# así que un temblor de la mano sombreaba varias canciones/carpetas o empezaba a mover archivos.
CLICK_SLOP = 14      # px que el ratón puede moverse durante un clic sin que cuente como arrastre
CHATTER_MS = 30      # dos pulsaciones más rápidas que esto son un rebote del botón del ratón, no un doble clic


def click_slop():
    return max(QApplication.startDragDistance(), CLICK_SLOP)


# ------------------------------------------------------------- Ventana principal
_QUIET_SEEN = set()


def note_quiet():
    """Fallos que el programa tolera y sigue (antes no dejaban rastro): se anotan una vez por sitio en
    «errores_menores.txt», junto a errores.txt, para poder revisarlos si algo raro pasa."""
    try:
        import traceback
        tb = sys.exc_info()[2]
        while tb is not None and tb.tb_next is not None:
            tb = tb.tb_next
        site = (tb.tb_frame.f_code.co_filename, tb.tb_lineno) if tb is not None else None
        if site in _QUIET_SEEN or len(_QUIET_SEEN) > 150:
            return
        _QUIET_SEEN.add(site)
        path = os.path.join(os.path.dirname(error_log_path()), "errores_menores.txt")
        if os.path.exists(path) and os.path.getsize(path) > 300000:
            os.remove(path)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S") + f"  v{APP_VERSION}\n" + traceback.format_exc() + "\n")
    except Exception:
        pass


def short_name(name, limit=46):
    """Nombre recortado por el medio («Bryan_Adams_Have_You…_Don_Jua.mp3») y con puntos de corte invisibles tras «_» y
    «-», para que un texto largo sin espacios pueda partirse en varias líneas."""
    if len(name) > limit:
        name = name[:limit - 14] + "…" + name[-13:]
    return re.sub(r"([_\-.])", "\\1\u200b", name)


def screen_logical_height():
    """Alto de la pantalla principal en píxeles «de Windows» (ya con el escalado 125 %, 150 %… aplicado).
    Se mira antes de abrir la ventana, por eso se pregunta a Windows directamente. None si no se sabe."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        import winreg
        u, g = ctypes.windll.user32, ctypes.windll.gdi32
        dc = u.GetDC(0)
        phys = g.GetDeviceCaps(dc, 117)   # DESKTOPVERTRES: alto real de la pantalla
        u.ReleaseDC(0, dc)
        dpi = 96
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop\WindowMetrics") as k:
                dpi = int(winreg.QueryValueEx(k, "AppliedDPI")[0]) or 96
        except OSError:
            pass
        return phys * 96 / dpi if phys > 0 else None
    except Exception:
        return None


UI_SCALES = [("auto", "Automático (según la pantalla)"), ("1", "100 %"), ("1.15", "115 %"), ("1.3", "130 %"),
             ("1.5", "150 %")]


def ui_scale_factor(choice=None):
    """Cuánto agrandar letras, iconos y botones. «auto»: igual hasta 1080 px de alto; en pantallas más grandes
    (1440 px, 4K…) crece poco a poco hasta 135 %, para que nada se vea diminuto."""
    if choice is None:
        choice = str(QSettings("MusicManager", "MusicManager").value("ui_scale", "auto") or "auto")
    if choice != "auto":
        try:
            return max(0.8, min(2.0, float(choice)))
        except ValueError:
            pass
    h = screen_logical_height()
    if not h or h <= 1100:
        return 1.0
    return round(min(1.35, 1 + (h - 1080) * 0.15 / 360), 2)


def error_log_path():
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation) or \
        os.path.join(os.path.expanduser("~"), ".musicmanager")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "errores.txt")


_last_err = [0.0]


def install_error_guard():
    """Si algo falla dentro del programa, se anota en «errores.txt» y se avisa en la barra de abajo, en vez de
    cerrarse de golpe (PyQt6 cierra el programa ante cualquier error no controlado)."""
    import traceback

    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        try:
            p = error_log_path()
            if os.path.exists(p) and os.path.getsize(p) > 512 * 1024:   # que no crezca sin fin
                os.replace(p, p + ".old")
            with open(p, "a", encoding="utf-8") as fh:
                fh.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} · versión {APP_VERSION} =====\n{text}")
        except OSError:
            pass
        sys.__stderr__ and sys.__stderr__.write(text)
        try:
            app = QApplication.instance()
            win = next((w for w in app.topLevelWidgets() if isinstance(w, QMainWindow) and w.isVisible()), None)
            if win is not None and time.time() - _last_err[0] > 3:
                _last_err[0] = time.time()
                win.statusBar().showMessage(T("Algo falló, pero el programa sigue funcionando. Detalles en Ayuda → "
                                              "Registro de errores."), 8000)
        except Exception:
            note_quiet()
    sys.excepthook = hook


def tidy_install_folder():
    """fpcalc.exe ahora va escondido dentro de «_internal»: si quedó la copia vieja junto al programa, se borra."""
    if not getattr(sys, "frozen", False):
        return
    here = os.path.dirname(sys.executable)
    old = os.path.join(here, "fpcalc.exe")
    if os.path.isfile(old) and os.path.isfile(os.path.join(getattr(sys, "_MEIPASS", os.path.join(here, "_internal")), "fpcalc.exe")):
        try:
            os.remove(old)
        except OSError:
            pass
