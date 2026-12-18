"""Índice de la biblioteca: lo que ya se leyó de cada canción (etiquetas y datos técnicos) se guarda en disco.

- Volver a abrir una carpeta, la biblioteca del reproductor, «Unir carpetas» o «Incluir subcarpetas» ya no relee
  cada archivo: basta mirar su fecha y su tamaño. Solo se leen las canciones nuevas o que cambiaron.
- Si una canción se mueve o se renombra (misma fecha y tamaño), se reconoce sin volver a leerla.
- Al guardar etiquetas, la canción se borra del índice y se vuelve a leer la próxima vez.
- Es un solo archivo SQLite en la carpeta de datos del programa; si se daña o falta, se crea de nuevo y todo
  sigue funcionando como antes (leyendo los archivos)."""
import os, json, time, sqlite3, threading, atexit

_lock = threading.RLock()
_db = None
_failed = False
_retry_at = [0.0]        # índice ocupado (otra copia del programa…): no se reintenta antes de este momento
_recreated = [0]         # veces que se rehízo por estar dañado en esta sesión (para no entrar en un bucle)
_pending = {}            # clave -> fila por escribir (se escriben por tandas)
_last_flush = [time.monotonic()]
FLUSH_N, FLUSH_S = 150, 3.0
MIN_MOVE_SIZE = 64 * 1024   # para reconocer un archivo movido por fecha+tamaño (los muy pequeños pueden coincidir)


def db_path():
    base = os.environ.get("MM_INDEX_DIR")
    if not base:
        try:
            from PyQt6.QtCore import QStandardPaths
            base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
        except Exception:
            base = ""
        base = base or os.path.join(os.path.expanduser("~"), ".musicmanager")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "biblioteca.db")


def _is_corrupt(e):
    """¿El error dice que el archivo del índice está dañado (y no solo ocupado o sin permiso)?"""
    msg = str(e).lower()
    if "malformed" in msg or "not a database" in msg or "encrypted" in msg or "corrupt" in msg:
        return True
    return isinstance(e, sqlite3.DatabaseError) and not isinstance(e, sqlite3.OperationalError)


def _set_aside(p):
    """Aparta el índice dañado (y sus archivos -wal/-shm) como «.danado» para empezar uno nuevo."""
    for ext in ("", "-wal", "-shm"):
        try:
            if os.path.exists(p + ext):
                os.replace(p + ext, p + ".danado" + ext)
        except OSError:
            try:
                os.remove(p + ext)
            except OSError:
                pass


def _close(c):
    try:
        c.close()
    except Exception:
        pass


def _open():
    global _db, _failed
    if _db is not None or _failed:
        return _db
    if time.monotonic() < _retry_at[0]:
        return None
    p = db_path()
    for attempt in (0, 1):
        c = None
        try:
            c = sqlite3.connect(p, check_same_thread=False, timeout=5)
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("CREATE TABLE IF NOT EXISTS songs (k TEXT PRIMARY KEY, mt INTEGER, sz INTEGER, "
                      "tags TEXT, tech TEXT, used REAL)")
            c.execute("CREATE INDEX IF NOT EXISTS songs_mtsz ON songs(mt, sz)")
            c.commit()
            _db = c
            return c
        except sqlite3.Error as e:
            if c is not None:   # en Windows un archivo abierto no se puede renombrar: primero se cierra
                _close(c)
            if attempt == 0 and _is_corrupt(e):
                _set_aside(p)   # archivo dañado: se aparta y se empieza de nuevo
                continue
            if not _is_corrupt(e):   # ocupado / sin permiso: se vuelve a probar en un minuto
                _retry_at[0] = time.monotonic() + 60
                return None
            break
    _failed = True
    return None


def _broken(e):
    """Un error en una consulta. Si el índice está dañado («malformed»…), se cierra y se crea uno nuevo
    la próxima vez (como mucho 3 veces por sesión; luego se sigue sin índice, leyendo los archivos)."""
    global _db, _failed
    if not _is_corrupt(e):
        return
    with _lock:
        if _db is not None:
            _close(_db)
        _db = None
        _pending.clear()
        _recreated[0] += 1
        if _recreated[0] > 3:
            _failed = True
            return
        _set_aside(db_path())


def key(path):
    return os.path.normcase(os.path.abspath(path))


def _stat(path):
    try:
        st = os.stat(path)
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def _row(k):
    r = _pending.get(k)
    if r is not None:
        return r
    c = _open()
    if c is None:
        return None
    got = c.execute("SELECT k, mt, sz, tags, tech, used FROM songs WHERE k=?", (k,)).fetchone()
    return list(got) if got else None


def _moved_row(mt, sz, k=None):
    """Una canción movida o renombrada conserva su fecha y su tamaño: se reaprovecha lo leído. Solo si la ruta
    de esa fila ya no existe (si sigue existiendo es OTRA canción que casualmente coincide: copias, etc.)."""
    if sz < MIN_MOVE_SIZE or not mt:
        return None
    for r in list(_pending.values()):
        if r[1] == mt and r[2] == sz and r[0] != k and not os.path.exists(r[0]):
            return r
    c = _open()
    if c is None:
        return None
    for got in c.execute("SELECT k, mt, sz, tags, tech, used FROM songs WHERE mt=? AND sz=? LIMIT 20",
                         (mt, sz)).fetchall():
        if got[0] != k and not os.path.exists(got[0]):
            return list(got)
    return None


def _put(k, mt, sz, tags=None, tech=None):
    r = _row(k)
    if r is None or r[1] != mt or r[2] != sz:
        r = [k, mt, sz, None, None, 0.0]
    if tags is not None:
        r[3] = json.dumps(tags, ensure_ascii=False)
    if tech is not None:
        r[4] = json.dumps(tech, ensure_ascii=False)
    r[5] = time.time()
    _pending[k] = r
    if len(_pending) >= FLUSH_N or time.monotonic() - _last_flush[0] > FLUSH_S:
        flush()


def _lookup(path, field):
    """Devuelve (dato o None, fecha, tamaño). El dato solo vale si la canción no cambió."""
    st = _stat(path)
    if st is None:
        return None, None, None
    mt, sz = st
    k = key(path)
    with _lock:
        try:
            r = _row(k)
            if r is None or r[1] != mt or r[2] != sz:
                m = _moved_row(mt, sz, k)
                if m is not None and m[field]:
                    _pending[k] = [k, mt, sz, m[3], m[4], time.time()]
                    r = _pending[k]
            if r is not None and r[1] == mt and r[2] == sz and r[field]:
                if r[5] < time.time() - 30 * 86400:   # se sigue usando: que la limpieza no la quite
                    r = list(r)
                    r[5] = time.time()
                    _pending[k] = r
                return json.loads(r[field]), mt, sz
        except sqlite3.Error as e:
            _broken(e)
        except (ValueError, TypeError):
            pass
    return None, mt, sz


def get_tags(path, read):
    """Etiquetas de la canción: del índice si no cambió; si no, read(path) y se guardan."""
    v, mt, sz = _lookup(path, 3)
    if v is not None:
        return v
    v = read(path)
    if mt is not None and isinstance(v, dict):
        with _lock:
            try:
                _put(key(path), mt, sz, tags=v)
            except sqlite3.Error as e:
                _broken(e)
    return v


def get_tech(path, compute):
    """Datos técnicos (formato, bitrate…), igual que get_tags."""
    v, mt, sz = _lookup(path, 4)
    if v is not None:
        return v
    v = compute(path)
    if mt is not None and isinstance(v, dict) and v.get("codec", "—") != "—":
        with _lock:
            try:
                _put(key(path), mt, sz, tech=v)
            except sqlite3.Error as e:
                _broken(e)
    return v


def forget(path):
    """La canción cambió (se guardaron etiquetas o portada): se vuelve a leer la próxima vez."""
    if not path:
        return
    k = key(path)
    with _lock:
        _pending.pop(k, None)
        c = _open()
        if c is not None:
            try:
                c.execute("DELETE FROM songs WHERE k=?", (k,))
                c.commit()
            except sqlite3.Error as e:
                _broken(e)


def flush():
    with _lock:
        _last_flush[0] = time.monotonic()
        if not _pending:
            return
        c = _open()
        if c is None:
            _pending.clear()
            return
        rows = list(_pending.values())
        _pending.clear()
        try:
            c.executemany("INSERT OR REPLACE INTO songs (k, mt, sz, tags, tech, used) VALUES (?,?,?,?,?,?)", rows)
            c.commit()
        except sqlite3.Error as e:
            _broken(e)


def count():
    flush()
    with _lock:
        c = _open()
        if c is None:
            return 0
        try:
            return c.execute("SELECT COUNT(*) FROM songs").fetchone()[0]
        except sqlite3.Error as e:
            _broken(e)
            return 0


def prune(max_age_days=365):
    """Quita las canciones que no se usan hace mucho (borradas o de discos que ya no están)."""
    flush()
    with _lock:
        c = _open()
        if c is None:
            return 0
        try:
            n = c.execute("DELETE FROM songs WHERE used < ?", (time.time() - max_age_days * 86400,)).rowcount
            c.commit()
            return n
        except sqlite3.Error as e:
            _broken(e)
            return 0


def clear():
    global _db, _failed
    with _lock:
        _pending.clear()
        if _db is not None:
            try:
                _db.close()
            except sqlite3.Error:
                pass
        _db, _failed = None, False
        _retry_at[0], _recreated[0] = 0.0, 0
        p = db_path()
        for ext in ("", "-wal", "-shm"):
            try:
                os.remove(p + ext)
            except OSError:
                pass


atexit.register(flush)
