"""Deshacer «Eliminar»: saca de la Papelera de Windows lo que el programa mandó allí y lo deja en su sitio.

Cómo funciona la Papelera de Windows (Vista y posteriores): en cada disco hay una carpeta X:\\$Recycle.Bin\\<usuario>.
Por cada cosa borrada hay dos archivos con el mismo final:
  $Ixxxxxx.mp3  → datos: de dónde se borró (ruta completa) y cuándo
  $Rxxxxxx.mp3  → el archivo (o la carpeta) en sí
Restaurar = mover $R… a la ruta original y quitar $I… . Es lo mismo que hace «Restaurar» en la Papelera.
No se toca nada más de la Papelera. Fuera de Windows no hay nada que restaurar."""
import os, sys, struct, shutil


def _read_info(path):
    """Lee un archivo $I…: devuelve (ruta original, momento del borrado) o None."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(4096)
    except OSError:
        return None
    if len(data) < 24:
        return None
    ver = struct.unpack_from("<q", data, 0)[0]
    when = struct.unpack_from("<q", data, 16)[0]
    try:
        if ver == 2:                       # Windows 10 / 11: largo + ruta
            n = struct.unpack_from("<i", data, 24)[0]
            raw = data[28:28 + n * 2]
        elif ver == 1:                     # Vista / 7 / 8: 260 caracteres fijos
            raw = data[24:24 + 520]
        else:
            return None
        orig = raw.decode("utf-16-le", errors="ignore").split("\x00", 1)[0]
    except (struct.error, UnicodeDecodeError):
        return None
    return (orig, when) if orig else None


def _bins_for(path, cache=None):
    """Carpetas de la Papelera (del usuario actual) del disco donde estaba la ruta.
    cache: dict {disco: carpetas} para mirar cada disco una sola vez aunque haya cientos de rutas."""
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    if not drive:
        return []
    dk = os.path.normcase(drive)
    if cache is not None and dk in cache:
        return cache[dk]
    out = _list_bins(drive)
    if cache is not None:
        cache[dk] = out
    return out


def _list_bins(drive):
    root = drive + "\\$Recycle.Bin"
    try:
        subs = os.listdir(root)
    except OSError:
        return []
    out = []
    for s in subs:
        d = os.path.join(root, s)
        try:
            os.listdir(d)   # solo las que podemos leer (las de otros usuarios dan «acceso denegado»)
            out.append(d)
        except OSError:
            pass
    return out


def canon(p):
    """Misma ruta escrita igual: «C:\\Users\\RUNNER~1\\…» y «C:\\Users\\runneradmin\\…» son la misma carpeta.
    Se resuelve la carpeta (que sigue existiendo) y se le pega el nombre."""
    p = os.path.normpath(os.path.abspath(p))
    d, n = os.path.split(p)
    try:
        if os.path.isdir(d):
            d = os.path.realpath(d)
    except OSError:
        pass
    return os.path.normcase(os.path.join(d, n))


EPOCH_DIFF = 11644473600   # segundos entre 1601 (fechas de Windows) y 1970 (time.time())


def to_filetime(t):
    """time.time() -> fecha de Windows (centenas de nanosegundos desde 1601), como la guarda el archivo $I."""
    return int((t + EPOCH_DIFF) * 10_000_000)


def find(paths, deleted_at=None):
    """{ruta original: (archivo $R, archivo $I)} de lo que está en la Papelera. Si hay varios borrados de la misma
    ruta: el más cercano a deleted_at (time.time() del borrado) si se da, si no el más reciente."""
    want = {canon(p): p for p in paths}
    target = to_filetime(deleted_at) if deleted_at else None
    best = {}
    seen_bins = set()
    drive_cache = {}
    for p in paths:
        for b in _bins_for(p, drive_cache):
            if b in seen_bins:
                continue
            seen_bins.add(b)
            try:
                names = os.listdir(b)
            except OSError:
                continue
            for n in names:
                if not n.startswith("$I"):
                    continue
                info = _read_info(os.path.join(b, n))
                if not info:
                    continue
                key = canon(info[0])
                if key not in want:
                    continue
                rfile = os.path.join(b, "$R" + n[2:])
                if not os.path.exists(rfile):
                    continue
                if key in best:
                    old = best[key][2]
                    better = (abs(info[1] - target) < abs(old - target)) if target is not None else info[1] > old
                    if not better:
                        continue
                best[key] = (rfile, os.path.join(b, n), info[1])
    return {want[k]: (v[0], v[1]) for k, v in best.items()}


def restore(paths, deleted_at=None):
    """Devuelve a su sitio lo que se pueda. Devuelve (restaurados, [errores]).
    deleted_at: time.time() de cuando se borró (para elegir bien si la misma ruta está varias veces en la Papelera)."""
    if sys.platform != "win32":
        return 0, ["Solo funciona en Windows."]
    found = find(paths, deleted_at)
    ok, errors = 0, []
    for p in paths:
        hit = found.get(p)
        if hit is None:
            errors.append(f"«{os.path.basename(p)}»: ya no está en la Papelera (¿se vació?).")
            continue
        rfile, ifile = hit
        if os.path.exists(p):
            errors.append(f"«{os.path.basename(p)}»: ya hay otro con ese nombre en su sitio.")
            continue
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            shutil.move(rfile, p)
            try:
                os.remove(ifile)
            except OSError:
                pass
            ok += 1
        except OSError as e:
            errors.append(f"{os.path.basename(p)}: {e}")
    return ok, errors
