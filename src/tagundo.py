"""Deshacer cambios de etiquetas ya guardados (título, artista, género, letra, portada…).

Antes de guardar, se copia cómo estaban las etiquetas de cada canción (en una carpeta temporal, no en memoria:
con 500 portadas serían cientos de MB). Ctrl+Z las deja como estaban. Se guardan los últimos 10 guardados;
al cerrar el programa se borra todo.

Solo se copian las etiquetas; el audio no se toca nunca. Formatos: MP3, FLAC, OGG/Opus, M4A/MP4, WAV y AIFF."""
import os, time, pickle, shutil, tempfile, threading, itertools
import mutagen
from mutagen.id3 import ID3
from mutagen.mp4 import MP4Tags, MP4Cover, MP4FreeForm
from mutagen.flac import FLAC, Picture
from mutagen._vorbis import VComment

MAX_GROUPS = 10
_lock = threading.Lock()
_groups = []             # [Group]
_seq = itertools.count(1)
_base = [None]


def base_dir():
    if _base[0] is None:
        d = os.path.join(tempfile.gettempdir(), f"MusicManager-deshacer-{os.getpid()}")
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d, exist_ok=True)
        _base[0] = d
    return _base[0]


def cleanup_all():
    """Al cerrar: borra las copias (también las de sesiones anteriores que se cerraron de golpe)."""
    tmp = tempfile.gettempdir()
    try:
        names = os.listdir(tmp)
    except OSError:
        return
    for n in names:
        if n.startswith("MusicManager-deshacer-"):
            shutil.rmtree(os.path.join(tmp, n), ignore_errors=True)
    _base[0] = None
    with _lock:
        _groups.clear()


# ------------------------------------------------------------------ copiar / restaurar etiquetas
def _id3_bytes(tags):
    n = ID3()
    for fr in tags.values():
        n.add(fr)
    fd, tmp = tempfile.mkstemp(suffix=".id3")
    try:
        os.write(fd, b"\0" * 128)   # un archivo vacío confunde la búsqueda de ID3v1 (al final del archivo)
        os.close(fd)
        n.save(tmp, v1=0, v2_version=4)
        with open(tmp, "rb") as fh:
            return fh.read()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _id3_from(data):
    fd, tmp = tempfile.mkstemp(suffix=".id3")
    try:
        os.write(fd, data)
        os.close(fd)
        return ID3(tmp)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _mp4_plain(v):
    if not isinstance(v, list):
        return ("raw", v)
    out = []
    for x in v:
        if isinstance(x, MP4Cover):
            out.append(("cover", bytes(x), int(x.imageformat)))
        elif isinstance(x, MP4FreeForm):
            out.append(("ff", bytes(x), int(x.dataformat), int(getattr(x, "version", 0) or 0)))
        else:
            out.append(("v", x))
    return ("list", out)


def _mp4_value(p):
    if p[0] == "raw":
        return p[1]
    out = []
    for x in p[1]:
        if x[0] == "cover":
            out.append(MP4Cover(x[1], imageformat=x[2]))
        elif x[0] == "ff":
            out.append(MP4FreeForm(x[1], dataformat=x[2], version=x[3]))
        else:
            out.append(x[1])
    return out


def snapshot(path):
    """Cómo están ahora las etiquetas de la canción, como bytes (o None si el formato no se puede copiar)."""
    f = mutagen.File(path)
    if f is None:
        return None
    t = f.tags
    if isinstance(f, FLAC):
        pairs = [(str(k), str(v)) for k, v in (t or [])]
        return pickle.dumps(("flac", pairs, [p.write() for p in f.pictures]))
    if t is None:
        return pickle.dumps(("none",))
    if isinstance(t, ID3):
        return pickle.dumps(("id3", _id3_bytes(t)))
    if isinstance(t, MP4Tags):
        return pickle.dumps(("mp4", [(str(k), _mp4_plain(v)) for k, v in t.items()]))
    if isinstance(t, VComment):
        return pickle.dumps(("vc", [(str(k), str(v)) for k, v in t]))
    return None


def restore(path, blob, save):
    """Deja las etiquetas como en la copia. save(f) guarda el archivo (la misma función que al guardar normal)."""
    snap = pickle.loads(blob)
    kind = snap[0]
    f = mutagen.File(path)
    if f is None:
        raise RuntimeError("formato no soportado")
    if kind == "flac":
        if f.tags is None:
            f.add_tags()
        list.clear(f.tags)
        for k, v in snap[1]:
            f.tags.append((k, v))
        f.clear_pictures()
        for b in snap[2]:
            f.add_picture(Picture(b))
        save(f)
        return
    if kind == "none":
        if f.tags is not None:
            f.delete()
        return
    if f.tags is None:
        f.add_tags()
    if kind == "id3":
        old = _id3_from(snap[1])
        f.tags.clear()
        for fr in old.values():
            f.tags.add(fr)
    elif kind == "mp4":
        f.tags.clear()
        for k, p in snap[1]:
            f.tags[k] = _mp4_value(p)
    elif kind == "vc":
        list.clear(f.tags)
        for k, v in snap[1]:
            f.tags.append((k, v))
    else:
        raise RuntimeError("copia desconocida")
    save(f)


def _tr(text):
    try:
        from i18n import tr
        return tr(text)
    except Exception:
        return text


# ------------------------------------------------------------------ grupos (un «Guardar» = un grupo)
class Group:
    def __init__(self, label):
        self.label, self.time = label, time.time()
        self.id = next(_seq)
        self.dir = os.path.join(base_dir(), str(self.id))
        os.makedirs(self.dir, exist_ok=True)
        self.items = {}      # ruta -> archivo con la copia
        self.failed = 0      # canciones cuya copia no se pudo hacer (formato raro, archivo ocupado…)
        self.failed_paths = []   # cuáles (para poder avisar: esas NO se podrán deshacer)
        self._n = itertools.count()
        self._lk = threading.Lock()

    def add(self, path):
        """Copia las etiquetas de esta canción antes de guardarla (una sola vez por grupo).
        Devuelve True si hay copia (se podrá deshacer) y False si no se pudo hacer."""
        with self._lk:
            if path in self.items:
                return True
        try:
            blob = snapshot(path)
        except Exception:
            blob = None
        fn = None
        if blob is not None:
            fn = os.path.join(self.dir, f"{next(self._n)}.bin")
            try:
                with open(fn, "wb") as fh:
                    fh.write(blob)
            except OSError:
                fn = None
        with self._lk:
            if fn is None:
                if path not in self.failed_paths:
                    self.failed += 1
                    self.failed_paths.append(path)
                return False
            self.items[path] = fn
            return True

    def failed_names(self, limit=20):
        """Nombres de las canciones sin copia (no se podrán deshacer), para mostrarlos en un aviso."""
        with self._lk:
            return [os.path.basename(p) for p in self.failed_paths[:limit]]

    def drop(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def begin(label):
    g = Group(label)
    with _lock:
        _groups.append(g)
        while len(_groups) > MAX_GROUPS:
            _groups.pop(0).drop()
    return g


def discard_if_empty(g):
    """Quita el grupo si no tiene nada que deshacer. Si alguna copia falló se deja (aunque esté vacío): así Ctrl+Z
    avisa de que ese guardado no se puede deshacer, en vez de deshacer sin decir nada el guardado ANTERIOR."""
    with _lock:
        if not g.items and not g.failed and g in _groups:
            _groups.remove(g)
            g.drop()


def latest_time():
    with _lock:
        return _groups[-1].time if _groups else None


def pop():
    with _lock:
        return _groups.pop() if _groups else None


def undo_one(item, save):
    """item = (ruta, archivo con la copia). Lanza un error si no se puede."""
    path, fn = item
    if not os.path.exists(path):
        raise RuntimeError("ya no está en su sitio (¿se movió o se borró?)")
    with open(fn, "rb") as fh:
        restore(path, fh.read(), save)


def undo_group(g, save):
    """Restaura todas las canciones del grupo. Devuelve (restauradas, [errores])."""
    ok, errors = 0, []
    for p in list(g.failed_paths):
        errors.append(f"{os.path.basename(p)}: " + _tr("no se pudo copiar cómo estaba antes de guardar; "
                                                       "no se puede deshacer"))
    for item in list(g.items.items()):
        try:
            undo_one(item, save)
            ok += 1
        except Exception as e:
            errors.append(f"{os.path.basename(item[0])}: {e}")
    g.drop()
    return ok, errors
