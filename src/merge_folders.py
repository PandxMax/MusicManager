"""«Unir carpeta de artistas con la biblioteca por géneros».

Origen: una carpeta con una subcarpeta por artista (Artistas/Bunbury, Artistas/Tungas…).
Destino: la biblioteca ordenada por género, con los artistas dentro, a cualquier profundidad
(MUSICAS/ROCK/Español/Rock Alternativo/Bunbury…).

Cada carpeta de artista del origen se «sobrepone» a la del mismo artista en el destino: su contenido pasa allí
(las subcarpetas de álbum también se juntan) y la carpeta del origen desaparece si queda vacía. Los artistas que
no existen en el destino se pueden mandar a un género a mano o dejar donde están. Antes se ve todo en una tabla;
luego se puede deshacer con Ctrl+Z."""
import os, re, unicodedata
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QLineEdit,
                             QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog, QMessageBox, QApplication,
                             QAbstractItemView)
from i18n import tr as T
from i18n import pick, plural   # F1-07
from folders_by import safe_move, path_key

AUDIO = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".mp4", ".wav", ".wma", ".aac", ".aiff", ".aif", ".ape", ".wv"}
KEEP = "__keep__"


def _fold(name):
    """Minúsculas y sin tildes de las letras latinas («Café» → «cafe»), pero conservando cualquier otra letra
    («Кино», «宇多田ヒカル», «방탄소년단» quedan como están; antes se borraban y todos esos artistas se juntaban)."""
    out = []
    for c in unicodedata.normalize("NFKD", name or ""):
        if unicodedata.combining(c) and out and "a" <= out[-1].lower() <= "z":
            continue   # tilde/diéresis sobre una letra latina: fuera
        out.append(c)
    return unicodedata.normalize("NFC", "".join(out)).casefold()


def norm(name):
    """«Café Tacvba» = «cafe tacvba» = «Cafe-Tacvba»; «The Beatles» = «Beatles»; «Simon & Garfunkel» = «Simon y Garfunkel».
    Funciona con cualquier alfabeto («Кино», «宇多田ヒカル»…) y no estropea nombres como «Y&T» o «AC/DC»."""
    s = _fold(name).strip()
    s = re.sub(r"^(the|los|las|la|el)\s+", "", s)
    s = re.sub(r"\s*&\s*|\s+(?:y|and)\s+", " ", s)   # «&», « y », « and » entre palabras (no la «Y» de «Y&T»)
    s = re.sub(r"[\W_]+", "", s)   # solo letras y números, de cualquier idioma
    return s or (name or "").casefold().strip()   # «!!!»: si no queda nada, el nombre tal cual


def count_audio(folder):
    n = 0
    for _d, dirs, files in os.walk(folder):
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        n += sum(1 for f in files if os.path.splitext(f)[1].lower() in AUDIO)
    return n


def index_library(root, max_depth=7):
    """Todas las carpetas de la biblioteca: nombre normalizado → [rutas]. Y la lista de carpetas «de género» (las que
    tienen subcarpetas), para elegir a mano dónde va un artista nuevo."""
    by_name, genres = {}, []
    root = os.path.normpath(root)
    base = root.count(os.sep)
    for d, dirs, _files in os.walk(root):
        dirs[:] = sorted((x for x in dirs if not x.startswith(".")), key=str.lower)
        depth = d.count(os.sep) - base
        if depth >= max_depth:
            dirs[:] = []
        if d != root:
            by_name.setdefault(norm(os.path.basename(d)), []).append(d)
        if dirs:
            genres.append(d)
    return by_name, genres


def _claim(dst, taken):
    """Reserva un destino libre: ni en el disco ni ya elegido por otro archivo del mismo plan («Canción (2).mp3»…)."""
    root, ext = os.path.splitext(dst)
    cand, n = dst, 2
    while os.path.lexists(cand) or path_key(cand) in taken:
        cand = f"{root} ({n}){ext}"
        n += 1
    taken.add(path_key(cand))
    return cand


def _plan_one(src, dst, keep_both, taken, moves, dup):
    """Si ya hay un archivo con ese nombre EN EL DISCO es la misma canción que ya está en la biblioteca: se deja
    (o se guardan las dos con «(2)» si se eligió). Si solo choca con otro archivo de este mismo plan (por ejemplo
    «Beatles/01.mp3» y «The Beatles/01.mp3»), no es un duplicado: siempre se le da otro nombre."""
    if os.path.lexists(dst) and not keep_both:
        dup.append(src)
        return None
    final = _claim(dst, taken)
    moves.append((src, final))
    return final


def plan_merge(src_dir, dst_dir, keep_both=False, taken=None):
    """Lista de (origen, destino) archivo por archivo, y los que ya existen en el destino.
    taken: destinos ya reservados por otras filas (todas las filas comparten el mismo conjunto, así dos carpetas
    que van al mismo sitio nunca eligen el mismo nombre y no se pisan)."""
    taken = set() if taken is None else taken
    moves, dup = [], []
    for d, dirs, files in os.walk(src_dir):
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        rel = os.path.relpath(d, src_dir)
        tgt_dir = dst_dir if rel == "." else os.path.join(dst_dir, rel)
        finals = {}   # canción → dónde irá (su .lrc la sigue con el mismo nombre, también si queda «(2)»)
        lrcs = []
        for f in sorted(files, key=str.lower):
            if f.lower().endswith(".lrc"):
                lrcs.append(f)
                continue
            finals[os.path.splitext(f)[0].casefold()] = \
                _plan_one(os.path.join(d, f), os.path.join(tgt_dir, f), keep_both, taken, moves, dup)
        for f in lrcs:
            stem = os.path.splitext(f)[0].casefold()
            if stem in finals:
                if finals[stem]:   # su canción se mueve: va al lado con el mismo nombre
                    _plan_one(os.path.join(d, f), os.path.splitext(finals[stem])[0] + ".lrc", True, taken, moves, [])
                continue           # su canción se queda (ya estaba en la biblioteca): la letra también
            _plan_one(os.path.join(d, f), os.path.join(tgt_dir, f), keep_both, taken, moves, dup)
    return moves, dup


def plan_files(files, dst_dir, keep_both=False, taken=None):
    """Como plan_merge, para canciones sueltas que van directo a la carpeta del artista. Su letra .lrc (si la hay)
    va con ellas, con el mismo nombre."""
    taken = set() if taken is None else taken
    moves, dup = [], []
    for src in files:
        final = _plan_one(src, os.path.join(dst_dir, os.path.basename(src)), keep_both, taken, moves, dup)
        lrc = os.path.splitext(src)[0] + ".lrc"
        if final and os.path.isfile(lrc) and os.path.normcase(lrc) != os.path.normcase(src):
            _plan_one(lrc, os.path.splitext(final)[0] + ".lrc", True, taken, moves, [])
    return moves, dup


def remove_empty(folder):
    for d, dirs, files in os.walk(folder, topdown=False):
        try:
            if not os.listdir(d):
                os.rmdir(d)
        except OSError:
            pass


class MergeFoldersDialog(QDialog):
    def __init__(self, main, src=None, dst=None):
        super().__init__(main)
        self.main = main
        self.rows = []   # [(carpeta del artista en el origen, nº canciones, combo de destino)]
        self.setWindowTitle(T("Unir carpeta de artistas con la biblioteca por géneros"))
        scr = (main.screen() or QApplication.primaryScreen()).availableGeometry()
        self.resize(min(980, scr.width() - 60), min(680, scr.height() - 80))
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(10)
        info = QLabel(T("Cada carpeta de artista se junta con la del mismo artista en tu biblioteca por géneros: sus "
                        "canciones y álbumes pasan allí y la carpeta vacía desaparece. Las canciones sueltas (sin "
                        "carpeta) van a la carpeta de su artista según sus etiquetas o su nombre. Los artistas que no "
                        "están en la biblioteca puedes mandarlos a un género o dejarlos donde están. No se mueve nada "
                        "hasta que pulses «Unir», y luego se puede deshacer con Ctrl+Z."))
        info.setWordWrap(True)
        v.addWidget(info)
        self.src_le = self._path_row(v, T("Carpeta de artistas (lo que se mueve):"), src or "")
        self.dst_le = self._path_row(v, T("Biblioteca por géneros (a dónde va):"), dst or "")
        opt = QHBoxLayout()
        opt.addWidget(QLabel(T("Si una canción ya está en la biblioteca:")))
        self.dup = QComboBox()
        self.dup.addItem(T("Dejarla en la carpeta de artistas (no duplicar)"), False)
        self.dup.addItem(T("Guardar las dos (la nueva con «(2)»)"), True)
        self.dup.currentIndexChanged.connect(self.refresh_status)
        opt.addWidget(self.dup)
        opt.addStretch(1)
        v.addLayout(opt)
        self.tb = QTableWidget(0, 4)
        self.tb.setHorizontalHeaderLabels([T("Artista"), T("Canciones"), T("Destino"), T("Qué pasará")])
        hh = self.tb.horizontalHeader()
        hh.setHighlightSections(False)   # F1-06: títulos a la izquierda y sin resaltar; «Canciones» centrada
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.tb.horizontalHeaderItem(1).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tb.verticalHeader().setVisible(False)
        self.tb.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        from emptyhint import empty_hint
        empty_hint(self.tb, "Elige arriba la carpeta de artistas y tu biblioteca por géneros: aquí verás qué pasará con cada artista.")
        v.addWidget(self.tb, 1)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        bb = QHBoxLayout()
        bb.addStretch(1)
        self.go = QPushButton(T("🔀 Unir"))
        self.go.setObjectName("accent")
        self.go.clicked.connect(self.run)
        cancel = QPushButton(T("Cerrar"))
        cancel.clicked.connect(self.close)
        bb.addWidget(self.go)
        bb.addWidget(cancel)
        v.addLayout(bb)
        self.analyze()

    def _path_row(self, v, label, value):
        h = QHBoxLayout()
        lab = QLabel(label)
        lab.setMinimumWidth(260)
        h.addWidget(lab)
        le = QLineEdit(value)
        le.setReadOnly(True)
        le.setFocusPolicy(Qt.FocusPolicy.ClickFocus)   # solo lectura: no recibe el foco al abrir (sin borde morado); se puede pulsar para copiar
        h.addWidget(le, 1)
        b = QPushButton(T("Elegir…"))

        def pick():
            d = QFileDialog.getExistingDirectory(self, label, le.text() or "")
            if d:
                le.setText(os.path.normpath(d))
                self.analyze()
        b.clicked.connect(pick)
        h.addWidget(b)
        v.addLayout(h)
        return le

    # ------------------------------------------------------------ análisis
    def analyze(self):
        self.tb.setRowCount(0)
        self.rows = []
        src, dst = self.src_le.text(), self.dst_le.text()
        if not (src and dst and os.path.isdir(src) and os.path.isdir(dst)):
            self.status.setText(T("Elige las dos carpetas."))
            self.go.setEnabled(False)
            return
        if os.path.normcase(src) == os.path.normcase(dst) or \
                os.path.normcase(dst).startswith(os.path.normcase(src) + os.sep) or \
                os.path.normcase(src).startswith(os.path.normcase(dst) + os.sep):
            self.status.setText(T("Las dos carpetas no pueden ser la misma ni estar una dentro de la otra."))
            self.go.setEnabled(False)
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            by_name, genres = index_library(dst)
            artists = sorted((e.path for e in os.scandir(src) if e.is_dir() and not e.name.startswith(".")),
                             key=lambda p: os.path.basename(p).lower())
            gen_rel = [os.path.relpath(g, dst) for g in genres if g != os.path.normpath(dst)]
            # canciones sueltas en la carpeta (sin subcarpeta por artista): se agrupan por el artista de sus etiquetas
            # o, si falta, del nombre del archivo («03. Artista - Canción»)
            import folders_by
            loose = {}
            for f in folders_by.audio_in(src):
                art = folders_by.main_artist(self.main.val(f, "albumartist") or self.main.val(f, "artist")
                                             or folders_by.artist_from_name(f))
                art = folders_by.safe(art) if art else ""
                if art:
                    key = norm(art)
                    loose.setdefault(key, [art, []])[1].append(f)
            counts = {}   # cada carpeta se cuenta una sola vez (antes se recorría de nuevo en cada fila)

            def count(folder):
                k = path_key(folder)
                if k not in counts:
                    counts[k] = count_audio(folder)
                return counts[k]
            entries = [(a, os.path.basename(a), count(a)) for a in artists]
            entries += [(("files", name, fl), name, len(fl)) for name, fl in loose.values()]
            entries.sort(key=lambda e: e[1].lower())
            for a, name, n in entries:
                if not n:
                    continue
                cands, sub = by_name.get(norm(name), []), ""
                if not cands and isinstance(a, str) and " - " in name:
                    # carpeta de álbum «Amon Amarth - Jomsviking (2016)»: entra como subcarpeta de «Amon Amarth»
                    cands, sub = by_name.get(norm(name.split(" - ")[0]), []), name
                # si el artista está en varios géneros, primero el que tiene más canciones
                cands = sorted(cands, key=lambda c: -count(c))
                r = self.tb.rowCount()
                self.tb.insertRow(r)
                self.tb.setItem(r, 0, QTableWidgetItem(name if isinstance(a, str) else "🎵 " + name))
                if not isinstance(a, str):
                    self.tb.item(r, 0).setToolTip(T("Canciones sueltas de este artista"))
                it = QTableWidgetItem(str(n))
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tb.setItem(r, 1, it)
                cb = QComboBox()
                for c in cands:
                    tgt = os.path.join(c, sub) if sub else c
                    cb.addItem("🔗 " + os.path.relpath(tgt, dst), "join|" + tgt)
                cb.addItem(T("(dejar donde está)"), KEEP)
                for g in gen_rel:
                    cb.addItem("📁 " + os.path.join(g, name), "new|" + os.path.join(dst, g, name))
                cb.setCurrentIndex(0 if cands else len(cands))
                cb.currentIndexChanged.connect(self.refresh_status)
                self.tb.setCellWidget(r, 2, cb)
                self.tb.setItem(r, 3, QTableWidgetItem(""))
                self.rows.append((a, n, cb))
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh_status()

    @staticmethod
    def choice(cb):
        d = cb.currentData() or KEEP
        return (KEEP, None) if d == KEEP else tuple(d.split("|", 1))

    def refresh_status(self):
        joins = news = keep = 0
        for r, (a, n, cb) in enumerate(self.rows):
            kind, target = self.choice(cb)
            if kind == "join":
                txt, joins = T(f"Se une con la carpeta que ya existe ({n} {pick(n, 'canción', 'canciones')})"), joins + 1
            elif kind == "new":
                txt, news = T("Se crea en ese género"), news + 1
            else:
                txt, keep = T("Se queda donde está (no está en la biblioteca)"), keep + 1
            self.tb.item(r, 3).setText(txt)
        self.status.setText(T(f"{len(self.rows)} artistas · {joins} se unen con su carpeta · {news} van a un género nuevo · "
                              f"{keep} se quedan donde están.") if self.rows else
                            T("No se encontraron canciones: ni subcarpetas por artista ni canciones sueltas con artista."))
        self.go.setEnabled(joins + news > 0)

    # ------------------------------------------------------------ unir
    def run(self):
        keep_both = bool(self.dup.currentData())
        jobs, dups, used = [], [], []
        taken = set()   # destinos ya elegidos por cualquier fila: dos filas al mismo sitio no se pisan
        for a, _n, cb in self.rows:
            kind, target = self.choice(cb)
            if kind == KEEP:
                continue
            mv, dp = plan_merge(a, target, keep_both, taken) if isinstance(a, str) else \
                plan_files(a[2], target, keep_both, taken)
            jobs += mv
            dups += dp
            used.append(a)
        if not jobs:
            QMessageBox.information(self, self.windowTitle(), T("No hay nada que mover: esas canciones ya están en la biblioteca."))
            return
        if QMessageBox.question(self, self.windowTitle(),
                                T(f"¿Mover {plural(len(jobs), 'archivo')} de {plural(len(used), 'artista')} a la biblioteca?")
                                + ("\n\n" + T(f"{len(dups)} ya están allí y se quedarán en la carpeta de artistas.") if dups else "")
                                ) != QMessageBox.StandardButton.Yes:
            return
        m = self.main
        try:
            m.release_if([a for a in used if isinstance(a, str)] + [f for a in used if not isinstance(a, str) for f in a[2]])
        except Exception:
            pass

        def one(job):
            # safe_move nunca sobrescribe: si justo ahora hay otro archivo con ese nombre usa «Nombre (2).mp3»
            # y devuelve la ruta donde quedó de verdad
            src, dst = job
            return safe_move(src, dst)
        out = m.run_batch(T(f"Uniendo {len(jobs)} archivos…"), jobs, one)
        moved = [(r or dst, src) for (src, dst), r, err in out if err is None]
        errors = [f"{os.path.basename(src)}: {err}" for (src, _d), _r, err in out if err is not None]
        for now, src in moved:
            try:
                m.retarget(src, now)
            except Exception:
                pass
        for a in used:
            if isinstance(a, str):
                remove_empty(a)
        try:
            m.push_undo(T("unir carpetas"), moved, ask_dirs=False)
            m.after_fs_change()
        except Exception:
            pass
        msg = T(f"Listo: {len(moved)} {pick(len(moved), 'archivo unido', 'archivos unidos')} a la biblioteca.")
        if dups:
            msg += "\n" + T(f"{len(dups)} ya estaban y se quedaron en la carpeta de artistas.")
        if errors:
            msg += "\n\n" + "\n".join(errors[:15])
        QMessageBox.information(self, self.windowTitle(), msg)
        self.analyze()
