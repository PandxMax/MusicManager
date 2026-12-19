"""Vista «Detalles» de la lista de canciones (como Mp3tag o el Explorador): columnas con título, intérprete, álbum,
bitrate, frecuencia, códec… que se pueden ordenar con un clic, cambiar de ancho y ocultar.
Se dibuja sobre la misma lista de siempre, así la selección, el arrastre y todo lo demás siguen funcionando igual."""
import os, re, time
from PyQt6.QtCore import Qt, QSize, QRect, QObject, QEvent, QTimer, QPoint
from PyQt6.QtGui import QStandardItemModel, QStandardItem, QColor, QBrush
from PyQt6.QtWidgets import (QHeaderView, QStyledItemDelegate, QStyle, QStyleOptionViewItem, QApplication, QMenu,
                             QAbstractItemView)
from i18n import tr as T

# clave, título, ancho inicial, a la derecha
COLUMNS = [
    ("file", "Nombre de archivo", 230, False), ("title", "Título", 180, False), ("artist", "Intérprete", 150, False),
    ("album", "Álbum", 150, False), ("albumartist", "Intérprete del álbum", 140, False), ("genre", "Género", 100, False),
    ("date", "Año", 55, True), ("tracknumber", "Pista", 50, True), ("discnumber", "Disco", 50, True),
    ("composer", "Compositor", 130, False), ("dur", "Duración", 70, True), ("bitrate", "Tasa de bits", 90, True),
    ("freq", "Frecuencia", 85, True), ("codec", "Códec", 70, False), ("enc", "Codificación", 120, False),
    ("tag", "Etiqueta", 110, False), ("ch", "Canales", 70, False), ("size", "Tamaño", 80, True),
    ("mtime", "Modificado", 125, False),
]
HIDDEN_DEFAULT = {"albumartist", "discnumber", "composer", "enc", "ch", "mtime"}
TAG_KEYS = {"title", "artist", "album", "albumartist", "genre", "date", "tracknumber", "discnumber", "composer"}
TECH_KEYS = {"dur", "bitrate", "freq", "codec", "enc", "tag", "ch", "size"}
SORTS = [("file", "Nombre de archivo"), ("title", "Título"), ("artist", "Intérprete"), ("album", "Álbum"),
         ("genre", "Género"), ("date", "Año"), ("tracknumber", "Pista"), ("dur", "Duración"), ("bitrate", "Tasa de bits"),
         ("size", "Tamaño"), ("mtime", "Fecha de modificación")]
ROW_H = 26
# F1-13: columnas que se ensanchan para llenar el sitio libre (como «Stretch», pero sin bajar nunca del ancho que la
# usuaria les dio: si no cabe todo, sale la barra horizontal igual que antes). Las de números se ajustan a su contenido.
FLEX_KEYS = ("file", "title")
FIT_KEYS = ("date", "tracknumber", "discnumber")
PATH_ROLE = Qt.ItemDataRole.UserRole
KIND_ROLE = Qt.ItemDataRole.UserRole.value + 1


def _num(text):
    m = re.search(r"\d+(?:[.,]\d+)?", text or "")
    return float(m.group(0).replace(",", ".")) if m else -1.0


def sort_value(main, path, key, tech_info):
    """Valor para ordenar (números como números, textos sin distinguir mayúsculas)."""
    if key == "file":
        return (0, os.path.basename(path).lower())
    if key == "mtime":
        try:
            return (0, os.path.getmtime(path))
        except OSError:
            return (1, 0)
    if key in ("tracknumber", "discnumber", "date"):
        v = _num(main.val(path, key))
        return (0 if v >= 0 else 1, v)
    if key in TAG_KEYS:
        v = (main.val(path, key) or "").lower()
        return (0 if v else 1, v)     # los vacíos al final
    t = tech_info(path)
    if key == "dur":
        d = t.get("dur", "")
        if ":" in d:
            mm, ss = d.split(":", 1)
            return (0, int(_num(mm)) * 60 + int(_num(ss)))
        return (1, 0)
    if key in ("bitrate", "freq"):
        v = _num(t.get(key, ""))
        return (0 if v >= 0 else 1, v)
    if key == "size":
        try:
            return (0, os.path.getsize(path))
        except OSError:
            return (1, 0)
    return (0, (t.get(key) or "").lower())


_MTIME = {}


def cell_text(main, path, key, tech_info, missing=None):
    """Texto de una celda. Con missing (un set) no se lee nada del disco al pintar: solo lo que ya está en memoria;
    lo que falta se apunta en missing (se lee luego poco a poco) y la celda queda vacía mientras tanto."""
    if key == "file":
        return os.path.basename(path)
    if key in TAG_KEYS:
        if missing is None:
            return main.val(path, key)
        ch = main.pending.get(path)
        if ch and key in ch:
            return ch[key]
        t = main.tags_cache.get(path)
        if t is None:
            missing.add(path)
            return ""
        return t.get(key, "")
    if key == "mtime":
        import time
        now = time.monotonic()
        e = _MTIME.get(path)
        if e is None or now - e[1] > 5:   # no se pregunta al disco en cada repintado
            try:
                e = (time.strftime("%d/%m/%Y %H:%M", time.localtime(os.path.getmtime(path))), now)
            except OSError:
                e = ("", now)
            _MTIME[path] = e
        return e[0]
    if missing is None:
        info = tech_info(path)
    else:
        from core import tech_cached
        info = tech_cached(path)
        if info is None:
            missing.add(path)
            return ""
    v = info.get(key, "")
    return "" if v in ("—", "-") else T(v)


class DetailsDelegate(QStyledItemDelegate):
    def __init__(self, ctl):
        super().__init__(ctl.list)
        self.ctl = ctl

    def sizeHint(self, option, index):
        return QSize(max(200, self.ctl.header.length()), ROW_H)

    def updateEditorGeometry(self, editor, option, index):
        """Al renombrar en la vista detalles, el cuadro de edición va solo en la columna del nombre."""
        h = self.ctl.header
        x = option.rect.x() + h.sectionPosition(0) + 28
        w = max(120, h.sectionSize(0) - 30)
        editor.setGeometry(QRect(x, option.rect.y() + 1, w, option.rect.height() - 2))

    def paint(self, p, option, index):
        if index.data(Qt.ItemDataRole.UserRole) in getattr(self.ctl.list, "cut_paths", ()):
            p.save()
            p.setOpacity(0.42)   # cortado (Ctrl+X)
            self._paint(p, option, index)
            p.restore()
            return
        self._paint(p, option, index)

    def _paint(self, p, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text_all, icon = opt.text, opt.icon
        opt.text, opt.icon = "", opt.icon.__class__()
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, p, opt.widget)   # fondo y selección
        path = index.data(PATH_ROLE)
        is_dir = index.data(KIND_ROLE) == "dir"
        sel = bool(opt.state & QStyle.StateFlag.State_Selected)
        fg = index.data(Qt.ItemDataRole.ForegroundRole)
        col = (opt.palette.color(opt.palette.ColorRole.HighlightedText) if sel else
               (fg.color() if isinstance(fg, QBrush) else opt.palette.color(opt.palette.ColorRole.Text)))
        h = self.ctl.header
        r = option.rect
        p.save()
        p.setPen(col)
        f = opt.font
        p.setFont(f)
        fm = p.fontMetrics()
        for vis in range(h.count()):
            logical = h.logicalIndex(vis)
            if h.isSectionHidden(logical):
                continue
            key, _t, _w, right = COLUMNS[logical]
            x = r.x() + h.sectionPosition(logical)
            w = h.sectionSize(logical)
            cell = QRect(x + 6, r.y(), w - 12, r.height())
            if key == "file":
                if not icon.isNull():
                    icon.paint(p, QRect(x + 4, r.y() + 3, 20, 20))
                cell = QRect(x + 30, r.y(), w - 36, r.height())
                text = text_all if is_dir else os.path.basename(path or "")
            elif is_dir or not path:
                continue
            else:
                text = cell_text(self.ctl.main, path, key, self.ctl.tech_info, self.ctl.missing)
            if not text:
                continue
            al = (Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter
            p.drawText(cell, al, fm.elidedText(text, Qt.TextElideMode.ElideRight, max(4, cell.width())))
        p.restore()


class _Missing(set):
    """Rutas pintadas sin datos en memoria; al apuntar una se programa su lectura."""
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl

    def add(self, p):
        if p in self or p in self.ctl.gone:
            return
        super().add(p)
        t = getattr(self.ctl, "fill_timer", None)
        if t is not None and not t.isActive():
            t.start()


class DetailsView(QObject):
    """Controla la cabecera de columnas y el modo detalles de la lista."""
    def __init__(self, main, lst, tech_info):
        super().__init__(lst)
        self.main, self.list, self.tech_info = main, lst, tech_info
        self.enabled = False
        self.normal_delegate = lst.itemDelegate()
        self.model = QStandardItemModel(0, len(COLUMNS), self)
        for i, (_k, title, _w, _r) in enumerate(COLUMNS):
            self.model.setHorizontalHeaderItem(i, QStandardItem(T(title)))
        self.header = QHeaderView(Qt.Orientation.Horizontal, lst)
        self.header.setModel(self.model)
        self.header.setSectionsClickable(True)
        self.header.setSectionsMovable(True)
        self.header.setSortIndicatorShown(True)
        self.header.setHighlightSections(False)
        self.header.setStretchLastSection(False)
        self.header.setMinimumSectionSize(40)
        self.header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.header.customContextMenuRequested.connect(self.header_menu)
        self.header.sectionClicked.connect(self.on_click)
        self.header.sectionResized.connect(self.on_resized)
        self.header.sectionMoved.connect(lambda *_: self.relayout())
        self.header.hide()
        self.delegate = DetailsDelegate(self)
        # lo que aún no está en memoria se lee de a poco fuera del pintado (antes se leía del disco fila por fila
        # al pintar y la ventana se trababa al abrir carpetas grandes en «Detalles»)
        self.gone = set()
        self.missing = _Missing(self)
        self.fill_timer = QTimer(self)
        self.fill_timer.setSingleShot(True)
        self.fill_timer.setInterval(60)
        self.fill_timer.timeout.connect(self.fill_some)
        cfg = main.cfg
        hidden = str(cfg.value("det_hidden", ",".join(HIDDEN_DEFAULT)) or "")
        hidden = {x for x in hidden.split(",") if x}
        widths = str(cfg.value("det_widths", "") or "").split(",")
        for i, (k, _t, w, _r) in enumerate(COLUMNS):
            try:
                w = int(widths[i]) if i < len(widths) and widths[i] else w
            except ValueError:
                pass
            self.header.resizeSection(i, w)
            self.header.setSectionHidden(i, k in hidden)
        state = cfg.value("det_state")
        if state is not None:
            try:
                self.header.restoreState(state)
            except Exception:
                pass
        # F1-13: ancho «base» de las columnas que se estiran (lo que la usuaria eligió, sin el relleno)
        self._fitting, self.flex_base, self.flex_extra = False, {}, {}
        for i, (k, _t, w, _r) in enumerate(COLUMNS):
            if k in FLEX_KEYS:
                try:
                    w = int(widths[i]) if i < len(widths) and widths[i] else w
                except ValueError:
                    pass
                self.flex_base[i], self.flex_extra[i] = max(40, w), 0
                self.header.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
            elif k in FIT_KEYS:
                self.header.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        lst.horizontalScrollBar().valueChanged.connect(self.header.setOffset)
        lst.installEventFilter(self)
        lst.viewport().installEventFilter(self)   # el viewport cambia de tamaño DESPUÉS que la lista
        self.update_indicator()

    def fill_some(self):
        """Lee etiquetas y datos técnicos de unas pocas filas que se pintaron vacías y vuelve a pintar."""
        if not self.enabled:
            self.missing.clear()
            return
        main, lst = self.main, self.list
        # solo las filas que se ven ahora (si bajaste rápido, las que ya pasaron no hace falta leerlas aquí: las lee
        # el hilo de miniaturas); las que no dé tiempo se vuelven a apuntar al repintar
        vp = lst.viewport().rect()
        a, b = lst.indexAt(vp.topLeft()), lst.indexAt(QPoint(4, vp.bottom()))
        r0 = a.row() if a.isValid() else 0
        r1 = b.row() if b.isValid() else lst.count() - 1
        vis = set()
        for r in range(max(0, r0), min(lst.count(), r1 + 1, r0 + 200)):
            it = lst.item(r)
            if it is not None:
                vis.add(it.data(PATH_ROLE))
        todo = [p for p in self.missing if p in vis]
        self.missing.clear()
        t0 = time.monotonic()
        for p in todo:
            if time.monotonic() - t0 > 0.05:   # como mucho ~50 ms seguidos: la ventana no se traba
                break
            try:
                if os.path.isfile(p):
                    main.tags_of(p)
                    self.tech_info(p)
                else:
                    self.gone.add(p)
            except Exception:
                self.gone.add(p)   # no se pudo leer: no se reintenta en cada repintado
        lst.viewport().update()

    # ------------------------------------------------------------ activar / desactivar
    def set_enabled(self, on):
        self.enabled = on
        lst = self.list
        if on:
            lst.setItemDelegate(self.delegate)
            lst.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            lst.setUniformItemSizes(True)
            self.header.show()
            lst.setViewportMargins(0, self.header.sizeHint().height(), 0, 0)
        else:
            lst.setItemDelegate(self.normal_delegate)
            self.header.hide()
            lst.setViewportMargins(0, 0, 0, 0)
        self.place()
        self.relayout()

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Type.Resize, QEvent.Type.Show) and (
                obj is self.list or obj is self.list.viewport()):
            self.place()
            if obj is self.list:   # la geometría del viewport aún es la vieja: se vuelve a colocar enseguida
                QTimer.singleShot(0, self.place)
        return False

    def place(self):
        if not self.enabled:
            return
        vp = self.list.viewport().geometry()
        h = self.header.sizeHint().height()
        self.header.setGeometry(vp.x(), vp.y() - h, vp.width(), h)
        self.header.raise_()
        if self.fit_flex():
            self.relayout()
        self.header.setOffset(self.list.horizontalScrollBar().value())

    def on_resized(self, logical, old, new):
        if getattr(self, "_fitting", True):   # rellenando (o aún montándose): no es la usuaria
            return
        if logical in self.flex_base:
            # la usuaria arrastró una columna que se estira: su nueva base es lo que dejó menos el relleno de ahora
            self.flex_base[logical] = max(40, new - self.flex_extra.get(logical, 0))
            self.flex_extra[logical] = new - self.flex_base[logical]
        self.relayout()

    def fit_flex(self):
        """F1-13: reparte el sitio libre entre Nombre de archivo y Título (sin barra horizontal si todo cabe).
        Devuelve True si cambió algún ancho."""
        h = self.header
        idx = [i for i in self.flex_base if not h.isSectionHidden(i)]
        if not idx or getattr(self, "_fitting", True):
            return False
        vw = self.list.viewport().width()
        others = sum(h.sectionSize(i) for i in range(len(COLUMNS)) if not h.isSectionHidden(i) and i not in idx)
        extra = max(0, vw - others - sum(self.flex_base[i] for i in idx))
        changed = False
        self._fitting = True
        try:
            for n, i in enumerate(idx):
                share = extra // len(idx) + (extra % len(idx) if n == 0 else 0)
                self.flex_extra[i] = share
                want = self.flex_base[i] + share
                if h.sectionSize(i) != want:
                    h.resizeSection(i, want)
                    changed = True
        finally:
            self._fitting = False
        return changed

    def set_column(self, i, on):
        """Muestra u oculta una columna; si la muestras, la lista se desplaza para que la veas."""
        h = self.header
        h.setSectionHidden(i, not on)
        if on and h.sectionSize(i) < 40:
            h.resizeSection(i, COLUMNS[i][2])
        self.relayout()
        if on:
            def reveal():
                sb = self.list.horizontalScrollBar()
                x, w, vw = h.sectionPosition(i), h.sectionSize(i), self.list.viewport().width()
                if x < sb.value() or x + w > sb.value() + vw:
                    sb.setValue(max(0, min(sb.maximum(), x + w - vw + 20)))
                self.place()
            QTimer.singleShot(0, reveal)

    def relayout(self):
        if self.enabled:
            # con «tamaños iguales» la lista guarda el ancho de la fila: hay que olvidarlo para que el nuevo ancho
            # (más o menos columnas) llegue a la barra de desplazamiento horizontal
            self.list.setUniformItemSizes(False)
            self.list.setUniformItemSizes(True)
            self.list.doItemsLayout()
            self.list.viewport().update()
            self.place()
        self.save()

    def save(self):
        cfg = self.main.cfg
        cfg.setValue("det_hidden", ",".join(k for i, (k, _t, _w, _r) in enumerate(COLUMNS) if self.header.isSectionHidden(i)))
        base = getattr(self, "flex_base", {})   # F1-13: de las que se estiran se guarda su ancho sin el relleno
        cfg.setValue("det_widths", ",".join(str(base.get(i, self.header.sectionSize(i))) for i in range(len(COLUMNS))))
        cfg.setValue("det_state", self.header.saveState())

    # ------------------------------------------------------------ ordenar
    def on_click(self, logical):
        key = COLUMNS[logical][0]
        if key not in dict(SORTS) and key not in TAG_KEYS and key not in TECH_KEYS:
            return
        desc = (not self.main.sort_desc) if self.main.sort_key == key else False
        self.main.set_sort(key, desc)

    def update_indicator(self):
        keys = [c[0] for c in COLUMNS]
        k = getattr(self.main, "sort_key", "file")
        if k in keys:
            self.header.setSortIndicator(keys.index(k), Qt.SortOrder.DescendingOrder if self.main.sort_desc
                                         else Qt.SortOrder.AscendingOrder)
        else:
            self.header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)

    # ------------------------------------------------------------ columnas visibles
    def header_menu(self, pos):
        m = QMenu(self.header)
        m.addAction(T("Columnas visibles")).setEnabled(False)
        for i, (k, title, _w, _r) in enumerate(COLUMNS):
            a = m.addAction(T(title))
            a.setCheckable(True)
            a.setChecked(not self.header.isSectionHidden(i))
            a.setEnabled(k != "file")
            a.toggled.connect(lambda on, i=i: self.set_column(i, on))
        m.addSeparator()
        m.addAction(T("Restablecer columnas"), self.reset_columns)
        m.exec(self.header.mapToGlobal(pos))

    def reset_columns(self):
        for i, (k, _t, w, _r) in enumerate(COLUMNS):
            vis = self.header.visualIndex(i)
            if vis != i:
                self.header.moveSection(vis, i)
            self.header.resizeSection(i, w)
            self.header.setSectionHidden(i, k in HIDDEN_DEFAULT)
            if i in getattr(self, "flex_base", {}):
                self.flex_base[i], self.flex_extra[i] = w, 0
        self.place()
        self.relayout()
