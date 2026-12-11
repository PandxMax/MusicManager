"""Reproductor «modo celular»: un panel que sale desde el borde derecho de la ventana. Dentro va el reproductor
(miniplayer.MiniPlayer, el mismo diseño que el modo reproductor). Aquí solo está el panel y el asa del borde."""
from PyQt6.QtCore import Qt, QPoint, QRectF, QPropertyAnimation, QEasingCurve
from PyQt6.QtGui import QPainter, QColor, QPainterPath, QPen, QPalette
from PyQt6.QtWidgets import QFrame, QVBoxLayout, QLabel, QPushButton, QGraphicsDropShadowEffect
import icons
from i18n import tr as T


class EdgeTab(QPushButton):
    """Asa discreta en el borde: «‹» abre el reproductor; con el reproductor abierto se pega a su lado con «›» para cerrarlo."""
    def __init__(self, parent, side="right", tips=("Abrir el reproductor grande", "Cerrar el reproductor grande")):
        super().__init__(parent)
        self.setFixedSize(18, 64)
        self.opened, self.side, self.tips = False, side, tips
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tips[0])
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_open(self, on):
        self.opened = on
        self.setToolTip(self.tips[1] if on else self.tips[0])
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        acc = self.palette().color(QPalette.ColorRole.Highlight)
        hover = self.underMouse()
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        if self.side == "right":
            path.addRoundedRect(QRectF(r.x(), r.y(), r.width() + 12, r.height()), 9, 9)   # redondeada solo por fuera
        else:
            path.addRoundedRect(QRectF(r.x() - 12, r.y(), r.width() + 12, r.height()), 9, 9)
        p.setPen(QPen(QColor(acc.red(), acc.green(), acc.blue(), 230 if hover else 120), 1))
        p.setBrush(QColor(acc) if hover else QColor(28, 26, 38, 235))
        p.drawPath(path)
        col = QColor("white") if hover else QColor(acc).lighter(130)
        point_right = self.opened if self.side == "right" else not self.opened
        icons.draw_glyph(p, "chevron_r" if point_right else "chevron_l", QRectF(2, r.height() / 2 - 7, 14, 14), col)


class MobilePlayer(QFrame):
    """Panel que sale desde el borde derecho. Dentro va el reproductor (el mismo diseño que el modo reproductor,
    miniplayer.MiniPlayer), que se pone con attach_inner y lo ocupa entero. Este panel solo se encarga de abrirse,
    cerrarse y colocarse."""
    WIDTH = 380

    def __init__(self, main, parent, inspect_file=None):
        super().__init__(parent)
        self.main, self.inspect_file = main, inspect_file
        self.inner = None
        self.setFixedWidth(self.WIDTH)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        sh = QGraphicsDropShadowEffect(self)
        sh.setBlurRadius(40)
        sh.setOffset(-6, 0)
        sh.setColor(QColor(0, 0, 0, 170))
        self.setGraphicsEffect(sh)
        self.anim = QPropertyAnimation(self, b"pos", self)
        self.anim.setDuration(260)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.finished.connect(self._anim_done)
        self.anim.valueChanged.connect(lambda _v: self.place_tab())
        self._closing = False
        # por si el reproductor no se pudiera cargar: un aviso en vez de un panel vacío
        self.fallback = QLabel(T("No se pudo cargar el reproductor.\nMira Ayuda → Registro de errores."), self)
        self.fallback.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.fallback.setWordWrap(True)
        self.fallback.setStyleSheet("color: rgba(255,255,255,200); font-size: 13px;")
        v = QVBoxLayout(self)
        v.addWidget(self.fallback)

        self.tab = EdgeTab(parent)
        self.tab.clicked.connect(lambda: self.close_panel() if self.isVisible() and not self._closing else self.open_panel())
        self.tab.hide()   # solo aparece con el estilo «celular» (Ajustes → Reproductor)
        self.hide()

    def attach_inner(self, inner):
        """El panel muestra el reproductor (el de la app del celular) ocupándolo entero."""
        self.inner = inner
        self.fallback.hide()
        inner.setGeometry(self.rect())
        inner.show()
        inner.raise_()

    def resizeEvent(self, e):
        if self.inner is not None:
            self.inner.setGeometry(self.rect())
        super().resizeEvent(e)

    # ------------------------------------------------------------ abrir / cerrar
    def place(self):
        par = self.parentWidget()
        if par is None:
            return
        self.setFixedHeight(par.height())
        if self.anim.state() != QPropertyAnimation.State.Running:
            w = int(max(380, min(520, par.width() * 0.2)))   # pantallas grandes: el panel crece un poco
            if w != self.width():
                self.WIDTH = w
                self.setFixedWidth(w)
        if self.isVisible() and self.anim.state() != QPropertyAnimation.State.Running and not self._closing:
            self.move(par.width() - self.width(), 0)
        self.place_tab()
        if self.isVisible():
            self.raise_()
        self.tab.raise_()

    def place_tab(self):
        par = self.parentWidget()
        if par is None:
            return
        x = (self.x() if self.isVisible() else par.width()) - self.tab.width()
        self.tab.move(x, (par.height() - self.tab.height()) // 2)
        self.tab.raise_()

    def open_panel(self):
        par = self.parentWidget()
        if par is None or not par.isVisible() or par.width() < 200:
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(150, self.open_panel)   # la ventana aún se está colocando: espera un momento
            return
        self.track_changed(self.main.playing_path)
        self._closing = False
        self.setFixedHeight(par.height())
        self.move(par.width(), 0)
        self.show()
        self.raise_()
        self.tab.set_open(True)
        self.anim.stop()
        self.anim.setStartValue(QPoint(par.width(), 0))
        self.anim.setEndValue(QPoint(par.width() - self.width(), 0))
        self.anim.start()
        self.place_tab()
        self.main.cfg.setValue("mobile_open", 1)
        self.main.layout_overlay()

    def close_panel(self):
        par = self.parentWidget()
        self._closing = True
        self.tab.set_open(False)
        self.anim.stop()
        self.anim.setStartValue(self.pos())
        self.anim.setEndValue(QPoint(par.width(), 0))
        self.anim.start()
        self.main.cfg.setValue("mobile_open", 0)

    def _anim_done(self):
        if self._closing:
            self.hide()
            self._closing = False
        else:   # si la ventana cambió de tamaño mientras se abría, se pega otra vez al borde derecho
            par = self.parentWidget()
            if par is not None:
                self.setFixedHeight(par.height())
                self.move(par.width() - self.width(), 0)
        self.place_tab()
        self.main.layout_overlay()

    def paintEvent(self, _):
        """Fondo oscuro con esquinas redondeadas (el reproductor de dentro pinta encima el suyo)."""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        r = QRectF(self.rect())
        path.addRoundedRect(QRectF(0, 0, r.width() + 20, r.height()), 20, 20)
        p.fillPath(path, QColor(40, 34, 64))

    # ------------------------------------------------------------ canción
    def track_changed(self, path):
        if self.inner is not None:
            self.inner.track_changed(path)

    def show_page(self, i):
        """2 = lista de canciones (la biblioteca del reproductor)."""
        if self.inner is not None and i == 2:
            self.inner.open_library()
