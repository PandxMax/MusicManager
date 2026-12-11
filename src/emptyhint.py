"""Texto gris en el centro de una tabla o lista vacía («Pulsa Buscar para empezar»), en vez de un recuadro negro."""
from PyQt6.QtCore import QObject, QEvent, Qt
from PyQt6.QtGui import QPainter, QPalette
from PyQt6.QtWidgets import QAbstractItemView
from i18n import tr as T


class _Hint(QObject):
    def __init__(self, view, text):
        super().__init__(view)
        self.view, self.text = view, text

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Paint and obj is self.view.viewport():
            m = self.view.model()
            if m is not None and m.rowCount() == 0 and self.text:
                self.view.viewportEvent(ev)   # primero la tabla se pinta como siempre; el texto va encima
                p = QPainter(obj)
                col = self.view.palette().color(QPalette.ColorRole.PlaceholderText)
                p.setPen(col)
                r = obj.rect().adjusted(24, 12, -24, -12)
                p.drawText(r, int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), T(self.text))
                p.end()
                return True
        return False


def empty_hint(view: QAbstractItemView, text):
    """Pone (o cambia) el texto que se ve mientras la tabla no tiene filas."""
    h = getattr(view, "_empty_hint", None)
    if h is None:
        h = _Hint(view, text)
        view._empty_hint = h
        view.viewport().installEventFilter(h)
    else:
        h.text = text
    view.viewport().update()
    return h
