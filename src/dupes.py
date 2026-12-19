"""Buscar canciones repetidas: agrupa por artista + título (o solo título, o archivo idéntico) y deja
marcadas las copias de peor calidad para enviarlas a la papelera."""
import os, re, hashlib, unicodedata
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QProgressBar,
                             QTreeWidget, QTreeWidgetItem, QHeaderView, QMessageBox, QCheckBox)
from i18n import tr as T
from i18n import pick   # F1-07

LOSSLESS = {".flac", ".wav", ".aiff", ".aif", ".ape", ".wv", ".alac"}


# Palabras que NO cambian la canción (se quitan al comparar títulos). Todo lo demás que va entre paréntesis
# o tras « - » se conserva, porque puede ser otra versión: «Part 2», «Remix de X», «Live in Tokyo», «Club Mix»…
_JUNK = [
    r"(?:\d{4}\s+)?(?:digital(?:ly)?\s+)?remaster(?:ed|izad[oa])?(?:\s+version)?(?:\s+\d{4})?",
    r"(?:feat|ft|featuring)\b\.?.*",      # «feat. X» hasta el final del paréntesis
    r"^with\s.*",                          # «(with X)» (solo si el paréntesis empieza así)
    r"official\s+(?:music\s+|lyrics?\s+|hd\s+)?(?:video|audio|visuali[sz]er)(?:\s+clip)?",
    r"(?:video|audio|videoclip|video\s+clip)\s+oficial",
    r"lyrics?\s+video", r"video\s+lyrics?", r"con\s+letra", r"letra", r"lyrics?",
    r"official", r"oficial", r"explicit(?:\s+version)?", r"bonus\s+track", r"album\s+version",
    r"^from\s.*",                         # «(From "Frozen")», «(From the Motion Picture …)»: es la misma canción
    r"visuali[sz]er", r"videoclip", r"video\s+clip", r"video", r"audio",
    r"hd", r"hq", r"4k", r"1080p", r"720p", r"m\s*/\s*v", r"mv",
]
_JUNK_RE = [re.compile(r"(?<![^\W_])" + j + r"(?![^\W_])") for j in _JUNK]
# formas distintas de decir lo mismo
_SAME = [(r"\bpt\b", "part"), (r"\bparte\b", "part"), (r"\bvolumen\b|\bvolume\b", "vol"), (r"\brmx\b", "remix"),
         (r"\bacustic[oa]\b", "acoustic"), (r"\ben vivo\b", "live")]
_DERIVED_DIR = "volumen normalizado"
_CONVERTED = re.compile(r"\(convertido\)(\s*\(\d+\))?$", re.I)


def _fold(t):
    """Minúsculas, sin acentos latinos, conservando letras de cualquier idioma (japonés, cirílico…)."""
    t = unicodedata.normalize("NFKC", t or "").casefold()
    out, prev = [], ""
    for c in unicodedata.normalize("NFD", t):
        # quita tildes solo de letras latinas (á→a, ñ→n); en kana o cirílico la marca cambia la letra
        if unicodedata.combining(c) and prev and ord(prev) < 0x250:
            continue
        out.append(c)
        prev = c if not unicodedata.combining(c) else prev
    return unicodedata.normalize("NFC", "".join(out))


def _words(t):
    t = re.sub(r"['’‘`´]", "", t)          # «Don't» = «Dont» (el apóstrofo se quita, no se cambia por espacio)
    t = "".join(c if c.isalnum() else " " for c in t)
    t = " ".join(t.split())
    for pat, rep in _SAME:
        t = re.sub(pat, rep, t)
    return t


def _strip_junk(t):
    t = " ".join(t.replace("_", " ").split())
    for rx in _JUNK_RE:
        t = rx.sub(" ", t)
    return t


def _norm(t):
    """Clave para comparar títulos. Conserva lo que distingue versiones (Part 2, remix de X, en vivo en Y…)."""
    t = _fold(t)
    groups = re.findall(r"\(([^()]*)\)|\[([^\[\]]*)\]|\{([^{}]*)\}", t)
    main = re.sub(r"\([^()]*\)|\[[^\[\]]*\]|\{[^{}]*\}", " | ", t)
    parts = [g for trio in groups for g in trio if g]
    segs = re.split(r"\s[-–—]\s|\|", main)        # « - Remastered 2011», « - Live»
    head = re.sub(r"(?<![^\W_])(feat|ft|featuring)\b\.?.*", " ", segs[0])
    extra = [_strip_junk(s) for s in segs[1:] + parts]
    # en el título principal no se quitan palabras («Video Games», «Audio» son títulos reales)
    words = [_words(head)] + [_words(e) for e in extra]
    return " ".join(w for w in words if w).strip()


def _norm_artist(t):
    t = _fold(t)
    t = re.sub(r"(?<![^\W_])(feat|ft|featuring)\b\.?.*", " ", t)
    return _words(t)


def usable_title(key):
    """Un título sirve para agrupar si queda algo más que números («01», «2»)."""
    return bool(key) and not key.replace(" ", "").isdigit()


def is_derived(path, root=None):
    """Copias hechas por el programa: subcarpeta «Volumen normalizado» o archivos «… (convertido)»."""
    stem = os.path.splitext(os.path.basename(path))[0]
    if _CONVERTED.search(stem):
        return True
    parent = os.path.dirname(os.path.abspath(path))
    if root and os.path.normcase(parent) == os.path.normcase(os.path.abspath(root)):
        return False
    return os.path.basename(parent).casefold() == _DERIVED_DIR


def _close(a, b, secs):
    return a > 0 and b > 0 and abs(a - b) <= secs


def make_groups(infos, mode):
    """Agrupa las canciones repetidas (modo «artist» o «title»). Devuelve solo grupos de 2 o más."""
    keyed = {}
    for d in infos:
        t = _norm(d["title"])
        if not usable_title(t):
            continue          # título vacío o solo números: no se puede saber si es la misma canción
        a = _norm_artist(d["artist"])
        key = t if mode == "title" else (a + "|" + t)
        keyed.setdefault(key, []).append(d)
    out = []
    for same in keyed.values():
        named = [d for d in same if _norm_artist(d["artist"])]
        anon = [d for d in same if not _norm_artist(d["artist"])]
        if named:
            # sin artista: solo entra si dura lo mismo (±2 s) que alguna del grupo
            g = named + [d for d in anon if any(_close(d["length"], x["length"], 2) for x in named)]
            anon = [d for d in anon if d not in g]
            if len(g) > 1:
                out.append(g)
        # las que no tienen artista se agrupan entre sí solo si duran lo mismo (±2 s)
        anon.sort(key=lambda d: d["length"])
        while anon:
            first = anon.pop(0)
            g = [first] + [d for d in anon if _close(d["length"], first["length"], 2)]
            anon = [d for d in anon if d not in g]
            if len(g) > 1:
                out.append(g)
    return out


def auto_marks(group, mode):
    """Con el grupo ya ordenado (la mejor primero), dice qué copias se pueden marcar solas para borrar.
    Solo si es seguro: archivo idéntico, o mismo artista (no vacío) y la duración coincide ±3 s con la que se queda."""
    best = group[0]
    marks = [False]
    for d in group[1:]:
        if mode == "hash":
            marks.append(True)
            continue
        ab, ad = _norm_artist(best["artist"]), _norm_artist(d["artist"])
        marks.append(bool(ab) and ab == ad and _close(best["length"], d["length"], 3))
    return marks


class ScanWorker(QThread):
    progress = pyqtSignal(int, int)
    done = pyqtSignal(list)

    def __init__(self, folder, recursive, mode, audio_ext, include_derived=False):
        super().__init__()
        self.folder, self.recursive, self.mode, self.audio_ext = folder, recursive, mode, audio_ext
        self.include_derived = include_derived

    def files(self):
        out = []
        if self.recursive:
            for dp, dirs, fs in os.walk(self.folder):
                # nunca entrar en las carpetas temporales de las descargas de YouTube (ytdl.py)
                dirs[:] = [x for x in dirs if not x.startswith(".mm_descarga_")]
                if not self.include_derived:   # no entrar en «Volumen normalizado» (copias hechas por el programa)
                    dirs[:] = [x for x in dirs if x.casefold() != _DERIVED_DIR]
                out += [os.path.join(dp, f) for f in fs if os.path.splitext(f)[1].lower() in self.audio_ext]
        else:
            try:
                out = [os.path.join(self.folder, f) for f in os.listdir(self.folder)
                       if os.path.splitext(f)[1].lower() in self.audio_ext]
            except OSError:
                pass
        if not self.include_derived:
            out = [f for f in out if not _CONVERTED.search(os.path.splitext(os.path.basename(f))[0])]
        return [f for f in out if os.path.isfile(f)]

    def info(self, path):
        import mutagen
        d = {"path": path, "artist": "", "title": "", "bitrate": 0, "length": 0.0,
             "ext": os.path.splitext(path)[1].lower(), "size": 0, "derived": is_derived(path, self.folder)}
        try:
            d["size"] = os.path.getsize(path)
            f = mutagen.File(path, easy=True)
            if f is not None:
                if f.tags:
                    d["artist"] = str((f.tags.get("artist") or [""])[0])
                    d["title"] = str((f.tags.get("title") or [""])[0])
                i = f.info
                d["bitrate"] = int(getattr(i, "bitrate", 0) or 0)
                d["length"] = float(getattr(i, "length", 0) or 0)
        except Exception:
            pass
        if not d["title"]:   # sin etiquetas: «Artista - Título.mp3»
            base = os.path.splitext(os.path.basename(path))[0]
            if " - " in base:
                a, t = base.split(" - ", 1)
                if not re.fullmatch(r"\s*\d{1,3}\s*", a):   # «01 - Intro»: 01 es el n.º de pista, no el artista
                    d["artist"] = d["artist"] or a
                d["title"] = t
            else:
                d["title"] = re.sub(r"^\d{1,3}[\s._-]+(?=\S)", "", base)   # «01. Canción» → «Canción»
        return d

    @staticmethod
    def digest(path):
        h = hashlib.sha1()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    def run(self):
        files = self.files()
        infos, groups = [], {}
        for n, p in enumerate(files):
            if self.isInterruptionRequested():
                return
            infos.append(self.info(p))
            if n % 10 == 0:
                self.progress.emit(n, len(files))
        if self.mode == "hash":
            by_size = {}
            for d in infos:
                by_size.setdefault(d["size"], []).append(d)
            for same in by_size.values():
                if len(same) < 2:
                    continue
                for d in same:
                    try:
                        groups.setdefault(self.digest(d["path"]), []).append(d)
                    except OSError:
                        pass
        self.progress.emit(len(files), len(files))
        if self.mode == "hash":
            self.done.emit([g for g in groups.values() if len(g) > 1])
        else:
            self.done.emit(make_groups(infos, self.mode))


def quality(d):
    """Cuanto más alto, mejor copia: el original antes que una copia normalizada o convertida;
    luego sin pérdida > más kbps > más grande."""
    return (0 if d.get("derived") else 1, 1 if d["ext"] in LOSSLESS else 0, d["bitrate"], d["size"])


def fmt_size(b):
    return f"{b / 1048576:.1f} MB"


class DupesDialog(QDialog):
    def __init__(self, folder, audio_ext, parent=None, on_changed=None, on_open=None, send2trash=None):
        super().__init__(parent)
        self.folder, self.audio_ext, self.on_changed, self.on_open = folder, audio_ext, on_changed, on_open
        self.trash = send2trash
        self.worker = None
        self.setWindowTitle("Canciones repetidas")
        self.resize(900, 560)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Buscar en"))
        self.scope = QComboBox()
        self.scope.addItem("Esta carpeta", False)
        self.scope.addItem("Esta carpeta y sus subcarpetas", True)
        self.scope.setCurrentIndex(1)
        top.addWidget(self.scope)
        top.addSpacing(12)
        top.addWidget(QLabel("Repetidas si tienen"))
        self.mode = QComboBox()
        self.mode.addItem("El mismo artista y título (recomendado)", "artist")
        self.mode.addItem("Solo el mismo título", "title")
        self.mode.addItem("Exactamente el mismo archivo", "hash")
        top.addWidget(self.mode, 1)
        self.derived = QCheckBox(T("Incluir copias «Volumen normalizado» y «(convertido)»"))
        self.derived.setToolTip(T("Son copias hechas por el programa. Normalmente no hace falta compararlas: "
                                  "si las incluyes, el original siempre se prefiere frente a la copia."))
        top.addWidget(self.derived)
        self.go = QPushButton("🔍 Buscar")
        self.go.setObjectName("accent")
        self.go.clicked.connect(self.start)
        top.addWidget(self.go)
        v.addLayout(top)
        self.where = QLabel(folder)
        self.where.setObjectName("hint")
        v.addWidget(self.where)
        self.bar = QProgressBar()
        self.bar.hide()
        v.addWidget(self.bar)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([T("Archivo"), T("Formato"), T("Calidad"), T("Duración"), T("Tamaño"), T("Carpeta")])
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, 5):
            self.tree.header().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemDoubleClicked.connect(self.open_item)
        from emptyhint import empty_hint
        empty_hint(self.tree, "Pulsa «Buscar» para encontrar canciones repetidas.")
        self.tree.itemChanged.connect(lambda *_: self.update_count())
        v.addWidget(self.tree, 1)
        self.review_n = 0
        self.scan_mode = "artist"
        self.status = QLabel("Pulsa «Buscar». Se marcarán solas las copias de peor calidad; la mejor de cada grupo queda sin marcar.")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        br = QHBoxLayout()
        self.btn_del = QPushButton("🗑 Enviar las marcadas a la papelera")
        self.btn_del.setObjectName("danger")   # F1-17: rojo con la regla QPushButton#danger de core.py (sin ella se ve igual que antes)
        self.btn_del.setEnabled(False)
        self.btn_del.clicked.connect(self.delete_checked)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.close)
        br.addStretch(1)
        br.addWidget(self.btn_del)
        br.addWidget(close)
        v.addLayout(br)

    def start(self):
        if self.worker is not None and self.worker.isRunning():
            return
        self.tree.clear()
        self.go.setEnabled(False)
        self.btn_del.setEnabled(False)
        self.bar.setRange(0, 0)
        self.bar.show()
        self.status.setText(T("Leyendo las canciones…"))
        self.worker = ScanWorker(self.folder, self.scope.currentData(), self.mode.currentData(), self.audio_ext,
                                 self.derived.isChecked())
        self.scan_mode = self.mode.currentData()
        self.worker.progress.connect(lambda n, tot: (self.bar.setRange(0, max(tot, 1)), self.bar.setValue(n)))
        self.worker.done.connect(self.show_groups)
        self.worker.start()

    def show_groups(self, groups):
        self.go.setEnabled(True)
        self.bar.hide()
        self.tree.blockSignals(True)
        groups.sort(key=lambda g: (g[0]["artist"].lower(), g[0]["title"].lower()))
        self.review_n = 0
        for g in groups:
            g.sort(key=quality, reverse=True)
            marks = auto_marks(g, self.scan_mode)
            review = not all(marks[1:])
            self.review_n += review
            name = " – ".join(x for x in (g[0]["artist"], g[0]["title"]) if x)
            top = QTreeWidgetItem([f"{name}  ({len(g)})" + ("   ⚠ " + T("revísalo tú") if review else "")])
            if review:
                top.setToolTip(0, T("En este grupo no se marcó todo solo: falta el artista o la duración es distinta. "
                                    "Puede que sean canciones o versiones diferentes; escúchalas antes de borrar."))
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            top.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.tree.addTopLevelItem(top)
            for i, d in enumerate(g):
                q = "Sin pérdida" if d["ext"] in LOSSLESS else (f"{d['bitrate'] // 1000} kbps" if d["bitrate"] else "—")
                ln = f"{int(d['length'] // 60)}:{int(d['length'] % 60):02d}" if d["length"] else "—"
                it = QTreeWidgetItem([os.path.basename(d["path"]), d["ext"].lstrip(".").upper(), T(q), ln,
                                      fmt_size(d["size"]), os.path.dirname(d["path"])])
                it.setData(0, Qt.ItemDataRole.UserRole, d["path"])
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
                it.setCheckState(0, Qt.CheckState.Checked if marks[i] else Qt.CheckState.Unchecked)
                if i == 0:
                    it.setToolTip(0, T("La mejor copia del grupo"))
                elif not marks[i]:
                    it.setToolTip(0, d["path"] + "\n" + T("No se marcó sola: el artista falta o no coincide, o la duración "
                                                          "es distinta. Escúchala antes de borrar."))
                else:
                    it.setToolTip(0, d["path"])
                top.addChild(it)
            top.setExpanded(True)
        self.tree.blockSignals(False)
        if not groups:
            self.status.setText(T("✔ No hay canciones repetidas."))
        self.update_count()

    def checked(self):
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount()):
                it = top.child(j)
                if it.checkState(0) == Qt.CheckState.Checked:
                    out.append(it.data(0, Qt.ItemDataRole.UserRole))
        return out

    def update_count(self):
        n = self.tree.topLevelItemCount()
        if not n:
            self.btn_del.setEnabled(False)
            return
        sel = self.checked()
        size = sum(os.path.getsize(p) for p in sel if os.path.exists(p))
        self.btn_del.setEnabled(bool(sel))
        txt = T(f"{n} {pick(n, 'grupo', 'grupos')} de repetidas · {len(sel)} {pick(len(sel), 'marcada', 'marcadas')} "
                f"({fmt_size(size)}). Doble clic para ver la canción en la lista.")
        if self.review_n:
            rn = self.review_n   # F1-07: sin «grupo(s)»
            txt += " " + T(f"⚠ En {rn} {pick(rn, 'grupo hay copias', 'grupos hay copias')} que no se marcaron solas "
                           f"(duración o artista distintos): decide tú.")
        self.status.setText(txt)

    def open_item(self, it, _col):
        p = it.data(0, Qt.ItemDataRole.UserRole)
        if p and self.on_open:
            self.on_open(p)

    def delete_checked(self):
        sel = self.checked()
        if not sel:
            return
        # nunca borrar todas las copias de un grupo
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.childCount() and all(top.child(j).checkState(0) == Qt.CheckState.Checked for j in range(top.childCount())):
                QMessageBox.warning(self, T("Canciones repetidas"),
                                    T("En algún grupo están marcadas TODAS las copias. Deja al menos una sin marcar."))
                return
        how = T("a la papelera") if self.trash else T("de forma PERMANENTE")
        if QMessageBox.question(self, T("Canciones repetidas"),
                                T(f"¿Enviar {len(sel)} canción(es) {how}?")) != QMessageBox.StandardButton.Yes:
            return
        fails = []
        for p in sel:
            try:
                if self.trash:
                    self.trash(os.path.normpath(p))
                else:
                    os.remove(p)
            except Exception as e:
                fails.append(f"{os.path.basename(p)}: {e}")
        if fails:
            QMessageBox.warning(self, T("Canciones repetidas"), "\n".join(fails[:15]))
        if self.on_changed:
            self.on_changed()
        self.start()   # vuelve a buscar para mostrar cómo quedó

    def closeEvent(self, e):
        if self.worker is not None and self.worker.isRunning():
            self.worker.requestInterruption()
            self.worker.wait(3000)
        super().closeEvent(e)
