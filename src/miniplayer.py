"""Modo reproductor: el editor se esconde y queda solo un reproductor pequeño que se puede mover a cualquier parte
de la pantalla. Tiene el diseño del reproductor de la app del celular (portada en tarjeta, título, calidad, barra de
avance, controles y barra de acciones: Cola, Letra, Ajustes, Editar, Calidad) con un fondo que mezcla y difumina los
colores de la portada. «Cola» abre la biblioteca: canciones, carpetas, artistas y géneros, con sus portadas."""
import os
import re
import html
import random
from PyQt6.QtCore import Qt, QRectF, QPointF, QRect, QPoint, QTimer, QSize, QThread, pyqtSignal, QEvent
from PyQt6.QtGui import (QPainter, QPixmap, QImage, QColor, QLinearGradient, QRadialGradient, QBrush, QPainterPath,
                         QCursor, QGuiApplication, QFont, QFontMetrics)
from PyQt6.QtWidgets import (QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout, QTextBrowser, QListWidget,
                             QListWidgetItem, QFrame, QMenu, QSizePolicy, QLineEdit, QStyledItemDelegate, QStyle, QSlider, QApplication)
import icons
from i18n import tr as T
from i18n import pick   # F1-07: «1 canción» / «3 canciones»

M = 16          # margen transparente alrededor (para la sombra)
RADIUS = 26     # esquinas redondeadas
LRC_LINE = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
IDLE_T = "–:–"  # tiempos cuando no suena nada (F1-23)


def fmt(ms):
    s = max(0, int((ms or 0) // 1000))
    return f"{s // 60}:{s % 60:02d}"


def envelope(arr, n=96):
    """Forma de onda (volumen a lo largo de la canción) a partir del análisis del visualizador."""
    try:
        import numpy as np
        a = np.asarray(arr, dtype=np.float32)
        if a.ndim != 2 or len(a) < 8:
            return []
        e = a.mean(axis=1)
        v = np.array([c.mean() if len(c) else 0.0 for c in np.array_split(e, n)], dtype=np.float32)
        lo, hi = float(np.percentile(v, 4)), float(v.max())
        v = np.clip((v - lo) / max(hi - lo, 1e-3), 0, 1) ** 1.3
        return [float(x) for x in v]
    except Exception:
        return []


def placeholder_wave(seed, n=96):
    """Onda de relleno (suave y siempre igual para la misma canción) mientras se analiza el audio."""
    rnd = random.Random(seed)
    out, v = [], 0.5
    for i in range(n):
        v = min(1.0, max(0.15, v + rnd.uniform(-0.22, 0.22)))
        edge = min(1.0, i / 8.0, (n - 1 - i) / 8.0)   # empieza y termina más bajito
        out.append(v * (0.35 + 0.65 * edge))
    return out


def resample(vals, n):
    if not vals:
        return [0.3] * n
    m = len(vals)
    out = []
    for i in range(n):
        a = int(i * m / n)
        b = max(a + 1, int((i + 1) * m / n))
        seg = vals[a:b]
        out.append(sum(seg) / len(seg))
    return out


def make_noise():
    """Pequeña textura de «grano» (como en la imagen de ejemplo) que se repite sobre el fondo."""
    img = QImage(96, 96, QImage.Format.Format_ARGB32)
    rnd = random.Random(7)
    for y in range(96):
        for x in range(96):
            g = rnd.randint(0, 255)
            img.setPixelColor(x, y, QColor(g, g, g, rnd.randint(0, 255)))
    return QPixmap.fromImage(img)


def pick_colors(img):
    """Colores del fondo sacados de la portada (como en la app del celular): el color que domina, más apagado
    arriba, y uno más oscuro para el medio. Devuelve (arriba, medio)."""
    if img is None or img.isNull():
        return QColor(42, 35, 64), QColor(21, 19, 31)
    small = img.scaled(20, 20, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    r = g = b = wsum = 0.0
    for y in range(20):
        for x in range(20):
            c = small.pixelColor(x, y)
            _h, s, v, _a = c.getHsvF()
            w = 0.12 + s * v * 1.6   # los colores vivos pesan más que los grises
            r, g, b, wsum = r + c.red() * w, g + c.green() * w, b + c.blue() * w, wsum + w
    base = QColor(int(r / wsum), int(g / wsum), int(b / wsum))
    h, s, l, _ = base.getHslF()
    h = max(h, 0.0)
    top = QColor.fromHslF(h, min(s * 1.1, 0.72), min(max(l, 0.20), 0.36))
    mid = QColor.fromHslF(h, min(s, 0.55), min(max(l * 0.45, 0.07), 0.15))
    return top, mid


def bottom_colors(img):
    """Color de la parte de abajo de la portada (para que la portada se funda sin cortes) y uno más oscuro."""
    if img is None or img.isNull():
        return QColor(46, 38, 72), QColor(16, 13, 26)
    small = img.scaled(24, 24, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    r = g = b = n = 0
    for y in range(17, 24):
        for x in range(24):
            c = small.pixelColor(x, y)
            r, g, b, n = r + c.red(), g + c.green(), b + c.blue(), n + 1
    base = QColor(r // n, g // n, b // n)
    h, sat, l, _ = base.getHslF()
    h = max(h, 0.0)
    l2, s2 = min(max(l, 0.14), 0.36), min(sat, 0.70)
    return QColor.fromHslF(h, s2, l2), QColor.fromHslF(h, min(1.0, s2), l2 * 0.40)


class PillBtn(QPushButton):
    """Botón con icono y texto (por ejemplo «← Editor»): se entiende a simple vista para qué sirve."""

    def __init__(self, kind, text, parent=None):
        super().__init__(parent)
        self.kind, self.text_ = kind, text
        f = QFont(self.font())
        f.setPixelSize(12)
        f.setBold(True)
        self.f = f
        self.setFixedSize(QFontMetrics(f).horizontalAdvance(text) + 40, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_label(self, kind, text):
        self.kind, self.text_ = kind, text
        self.setFixedSize(QFontMetrics(self.f).horizontalAdvance(text) + 40, 30)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        hov = self.underMouse()
        p.setPen(QColor(255, 255, 255, 110 if hov else 60))
        p.setBrush(QColor(255, 255, 255, 60) if hov else QColor(0, 0, 0, 95))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.save()
        icons.draw_glyph(p, self.kind, QRectF(9, 8, 14, 14), QColor(255, 255, 255))
        p.restore()
        p.setFont(self.f)
        p.setPen(QColor(255, 255, 255))
        p.drawText(QRectF(27, 0, r.width() - 34, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self.text_)


QUALITY = {0: ("Hi-Res", QColor(0xB3, 0x88, 0xFF)), 1: ("Sin pérdida", QColor(0x2E, 0xCC, 0x71)),
           2: ("Alta", QColor(0x4F, 0xC3, 0xF7)), 3: ("Media", QColor(0xF3, 0x9C, 0x12)), 4: ("Baja", QColor(0xE7, 0x4C, 0x3C))}


def quality_of(info):
    """(formato, detalle, nivel) como en la app del celular: Hi-Res, Sin pérdida, Alta (≥256 kbps), Media, Baja."""
    info = info or {}
    codec = str(info.get("codec") or "—")
    bits = re.search(r"(\d+)\s*bits", str(info.get("enc", "")))
    bits = int(bits.group(1)) if bits else 0
    sr = re.match(r"([\d.]+)", str(info.get("freq", "")))
    sr = float(sr.group(1)) if sr else 0.0
    kb = re.match(r"(\d+)", str(info.get("bitrate", "")))
    kb = int(kb.group(1)) if kb else 0
    lossless = codec.upper() in ("FLAC", "ALAC", "WAV", "AIFF")
    parts = []
    if lossless and bits:
        parts.append(f"{bits} bit")
    if sr:
        parts.append(f"{sr:g} kHz")
    if kb:
        parts.append(f"{kb} kbps")
    if lossless and (bits > 16 or sr > 48):
        lvl = 0
    elif lossless:
        lvl = 1
    elif kb >= 256:
        lvl = 2
    elif kb >= 160:
        lvl = 3
    elif kb > 0:
        lvl = 4
    else:
        lvl = 5
    return ("" if codec == "—" else codec.upper()), " · ".join(parts), lvl


def parse_lyrics(text):
    lrc = []
    for ln in (text or "").splitlines():
        stamps = LRC_LINE.findall(ln)
        words = LRC_LINE.sub("", ln).strip()
        for mm, ss in stamps:
            try:
                lrc.append((int((int(mm) * 60 + float(ss.replace(":", "."))) * 1000), words))
            except ValueError:
                pass
    lrc.sort()
    return lrc, LRC_LINE.sub("", text or "").strip()


class IconBtn(QPushButton):
    """Botón redondo dibujado: «plain» (icono blanco) o «white» (círculo blanco con el icono oscuro y un brillo
    alrededor, como el botón grande de reproducir de la app del celular)."""

    def __init__(self, kind, size=36, style="plain", pad=0.27, parent=None):
        super().__init__(parent)
        self.kind, self.style_, self.pad, self.active = kind, style, pad, False
        self.dim = False   # F1-23: sin canción, los controles se ven apagados (siguen funcionando)
        self.glow = QColor(255, 255, 255)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_kind(self, kind):
        if kind != self.kind:
            self.kind = kind
            self.update()

    def set_active(self, on):
        self.active = bool(on)
        self.update()

    def set_dim(self, on):
        if bool(on) != self.dim:
            self.dim = bool(on)
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        hov, down = self.underMouse(), self.isDown()
        p.setPen(Qt.PenStyle.NoPen)
        if self.style_ == "white":
            g = QRadialGradient(r.center(), r.width() / 2)   # brillo suave del color de la canción
            gc = QColor(self.glow)
            gc.setAlpha(120)
            g.setColorAt(0.62, gc)
            gc.setAlpha(0)
            g.setColorAt(1.0, gc)
            p.setBrush(QBrush(g))
            p.drawEllipse(r)
            r = r.adjusted(r.width() * 0.11, r.height() * 0.11, -r.width() * 0.11, -r.height() * 0.11)
            p.setBrush(QColor(225, 225, 230) if down else QColor(244, 244, 248) if hov else QColor(255, 255, 255))
            p.drawEllipse(r)
            col = QColor(20, 20, 28)
        elif self.style_ == "glass":   # botoncito discreto sobre la portada
            p.setBrush(QColor(0, 0, 0, 165 if hov else 105))
            p.drawEllipse(r)
            col = QColor(255, 255, 255, 255 if hov else (90 if self.dim else 225))
        else:
            if hov:
                p.setBrush(QColor(255, 255, 255, 30))
                p.drawEllipse(r)
            col = QColor(255, 255, 255) if (self.active or hov or self.kind in ("prev", "next")) else QColor(255, 255, 255, 165)
            if self.dim and not hov:
                col = QColor(255, 255, 255, 90)
            if self.active:
                p.setBrush(QColor(255, 255, 255, 235))
                p.drawEllipse(QPointF(r.center().x(), r.bottom() - 2.5), 2, 2)
        pad = r.width() * self.pad
        gr = r.adjusted(pad, pad, -pad, -pad)
        if down:
            gr.translate(0, 0.7)
        if self.kind == "play":   # el triángulo se ve mejor un poquito a la derecha
            gr.translate(r.width() * 0.03, 0)
        p.save()
        icons.draw_glyph(p, self.kind, gr, col)
        p.restore()


class WaveSeek(QWidget):
    """Barra de avance con la forma de la canción (la onda): lo escuchado en blanco, lo que falta tenue, y un punto
    donde va la canción. Clic o arrastrar = ir a ese punto."""
    seek = pyqtSignal(int)
    BW, GAP = 3, 2

    def __init__(self, parent=None, dense=False):
        super().__init__(parent)
        self.levels, self.pos, self.dur = [], 0, 0
        self.drag, self.hover = None, None
        self.empty = False   # F1-23: «Nada sonando»: onda plana y tenue, sin punto ni avance
        self.dense, self.accent = dense, QColor(255, 214, 90)
        if dense:   # barrita compacta: onda fina, lo escuchado de color y un punto donde va la canción
            self.BW, self.GAP = 2, 2
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(22 if dense else 42)

    def set_levels(self, lv):
        self.levels = list(lv or [])
        self.update()

    def set_empty(self, on):
        on = bool(on)
        if on != self.empty:
            self.empty = on
            self.drag = None
            self.setCursor(Qt.CursorShape.ArrowCursor if on else Qt.CursorShape.PointingHandCursor)
            self.update()

    def set_pos(self, pos, dur):
        """Solo se repinta cuando el punto avanza al menos un píxel (no en cada aviso del reproductor)."""
        self.pos, self.dur = pos or 0, dur or 0
        _, x0, tw = self.geo()
        k = int(x0 + tw * (self.pos / self.dur if self.dur else 0.0))
        if k != getattr(self, "_k", None) or self.drag is not None:
            self._k = k
            self.update()

    def geo(self):
        w = self.width() - (2 if self.dense else 12)
        n = max(16, int((w + self.GAP) // (self.BW + self.GAP)))
        tw = n * self.BW + (n - 1) * self.GAP
        return n, (self.width() - tw) / 2.0, tw

    def frac_at(self, x):
        _, x0, tw = self.geo()
        return min(1.0, max(0.0, (x - x0) / max(1.0, tw)))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        n, x0, tw = self.geo()
        if self.empty:   # sin canción: barritas bajas e iguales, todas tenues (no parece «escuchada entera»)
            maxh = (self.height() - 2) if self.dense else (self.height() - 8)
            bw = self.BW
            p.setBrush(QColor(255, 255, 255, 50))
            for i in range(n):
                bh = max(2.0 if self.dense else 4.0, maxh * 0.18)
                p.drawRoundedRect(QRectF(x0 + i * (bw + self.GAP), self.height() / 2.0 - bh / 2, bw, bh), bw / 2, bw / 2)
            return
        lv = resample(self.levels, n)
        frac = self.drag if self.drag is not None else (self.pos / self.dur if self.dur else 0.0)
        hov = self.frac_at(self.hover) if self.hover is not None and self.drag is None else None
        cy, maxh = self.height() / 2.0, self.height() - 8
        if self.dense:
            maxh = self.height() - 2
            rest = QColor(255, 255, 255, 105)
            for i, v in enumerate(lv):
                x = x0 + i * (self.BW + self.GAP)
                c = (x + self.BW / 2 - x0) / tw
                bh = max(2.0, maxh * (0.10 + 0.90 * v))
                p.setBrush(self.accent if c <= frac else (QColor(255, 255, 255, 170) if hov is not None and c <= hov else rest))
                p.drawRoundedRect(QRectF(x, cy - bh / 2, self.BW, bh), 1, 1)
            if self.dur:
                p.setBrush(QColor(255, 255, 255))
                p.drawEllipse(QPointF(x0 + tw * frac, cy), 4.5, 4.5)
            return
        for i, v in enumerate(lv):
            x = x0 + i * (self.BW + self.GAP)
            c = (x + self.BW / 2 - x0) / tw
            bh = max(4.0, maxh * (0.12 + 0.88 * v))
            if c <= frac:
                col = QColor(255, 255, 255, 235)
            elif hov is not None and c <= hov:
                col = QColor(255, 255, 255, 130)
            else:
                col = QColor(255, 255, 255, 64)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(x, cy - bh / 2, self.BW, bh), self.BW / 2, self.BW / 2)
        if self.dur:   # el punto (como la bolita de la barra del celular)
            fx = x0 + tw * frac
            p.setBrush(QColor(0, 0, 0, 70))
            p.drawEllipse(QPointF(fx, cy + 1), 8.5, 8.5)
            p.setBrush(QColor(255, 255, 255))
            p.drawEllipse(QPointF(fx, cy), 7.5, 7.5)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.dur and not self.empty:
            self.drag = self.frac_at(e.position().x())
            self.update()

    def mouseMoveEvent(self, e):
        n, x0, _ = self.geo()
        old = int((self.hover - x0) // (self.BW + self.GAP)) if self.hover is not None else None
        self.hover = e.position().x()
        if self.drag is not None:
            self.drag = self.frac_at(self.hover)
            self.update()
        elif int((self.hover - x0) // (self.BW + self.GAP)) != old:
            self.update()

    def mouseReleaseEvent(self, e):
        if self.drag is not None:
            ms = int(self.drag * self.dur)
            self.pos, self.drag = ms, None
            self.seek.emit(ms)
            self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.update()


class QualityRow(QWidget):
    """[MP3]  44.1 kHz · 320 kbps  (Alta)  — igual que en la app del celular."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fmt, self.detail, self.lvl = "", "", 5
        self.left = False   # alineada a la izquierda (portada grande) o al centro (portada normal)
        self.setFixedHeight(24)

    def set(self, fmt, detail, lvl):
        self.fmt, self.detail, self.lvl = fmt, detail, lvl
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fb = QFont(self.font())
        fb.setPixelSize(11)
        fb.setBold(True)
        fd = QFont(self.font())
        fd.setPixelSize(12)
        mb, md = QFontMetrics(fb), QFontMetrics(fd)
        parts = []
        if self.fmt:
            parts.append(("chip", self.fmt, mb.horizontalAdvance(self.fmt) + 14))
        if self.detail:
            parts.append(("text", self.detail, md.horizontalAdvance(self.detail) + 16))
        if self.lvl in QUALITY:
            lab = T(QUALITY[self.lvl][0])
            parts.append(("lvl", lab, mb.horizontalAdvance(lab) + 18))
        total = sum(w for _k, _t, w in parts) + 4 * max(0, len(parts) - 1)
        x = 0 if self.left else (self.width() - total) / 2
        h = self.height()
        for kind, text, w in parts:
            if kind == "chip":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 36))
                p.drawRoundedRect(QRectF(x, 3, w, h - 6), 5, 5)
                p.setPen(QColor("white"))
                p.setFont(fb)
                p.drawText(QRectF(x, 0, w, h), Qt.AlignmentFlag.AlignCenter, text)
            elif kind == "text":
                p.setPen(QColor(255, 255, 255, 170))
                p.setFont(fd)
                p.drawText(QRectF(x, 0, w, h), Qt.AlignmentFlag.AlignCenter, text)
            else:
                col = QUALITY[self.lvl][1]
                bg = QColor(col)
                bg.setAlpha(48)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(bg)
                p.drawRoundedRect(QRectF(x, 2, w, h - 4), (h - 4) / 2, (h - 4) / 2)
                p.setPen(col.lighter(115))
                p.setFont(fb)
                p.drawText(QRectF(x, 0, w, h), Qt.AlignmentFlag.AlignCenter, text)
            x += w + 4


class ActionBtn(QPushButton):
    """Botón de la barra de abajo: icono y texto debajo (Cola, Letra, Ajustes, Editar, Calidad)."""

    def __init__(self, kind, label):
        super().__init__()
        self.kind, self.label, self.active = kind, label, False
        self.setFixedSize(58, 50)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_active(self, on):
        self.active = bool(on)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.underMouse() or self.active:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 40 if self.active else 24))
            p.drawRoundedRect(r, 14, 14)
        ic = QRectF(r.center().x() - 11, r.top() + 5 + (0.6 if self.isDown() else 0), 22, 22)
        p.save()
        icons.draw_glyph(p, self.kind, ic, QColor(255, 255, 255, 235 if (self.active or self.underMouse()) else 215))
        p.restore()
        f = QFont(self.font())
        f.setPixelSize(10)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 220 if self.active else 165))
        p.drawText(QRectF(r.left(), r.top() + 29, r.width(), 16), Qt.AlignmentFlag.AlignCenter,
                   QFontMetrics(f).elidedText(self.label, Qt.TextElideMode.ElideRight, int(r.width())))


class ActionBar(QWidget):
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 20))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 22, 22)


class Panel(QWidget):
    """Letra encima de la portada, sobre un vidrio oscuro."""

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 225))   # F1-24: antes 190 (la portada se transparentaba detrás del texto)
        p.drawRoundedRect(QRectF(self.rect()), 18, 18)


class GlyphIcon(QWidget):
    """Icono dibujado suelto (por ejemplo el micrófono del estado «sin letra»)."""

    def __init__(self, kind, size=32, alpha=120, parent=None):
        super().__init__(parent)
        self.kind, self.alpha = kind, alpha
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        icons.draw_glyph(p, self.kind, QRectF(self.rect()), QColor(255, 255, 255, self.alpha))


class ElideLabel(QLabel):
    """Una sola línea: si el texto no cabe se corta con «…» (el texto entero queda en el globito)."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setWordWrap(False)
        self.setText(text)

    def setText(self, text):
        self._full = text or ""
        self._elide()

    def full_text(self):
        return self._full

    def _elide(self):
        w = self.width() - self.contentsMargins().left() - self.contentsMargins().right()
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(0, w)) if w > 20 else self._full
        super().setText(shown)
        self.setToolTip(self._full if shown != self._full else "")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()


KIND_R, KEY_R, TITLE_R, SUB_R, RIGHT_R, REP_R = (Qt.ItemDataRole.UserRole + i for i in range(6))


def _hidden_dir(dp, name):
    """Igual que el árbol de carpetas: no se muestran las carpetas ocultas o de sistema."""
    if name.startswith("."):
        return True
    full = os.path.join(dp, name)
    if os.path.islink(full):
        return True
    try:
        return bool(os.stat(full, follow_symlinks=False).st_file_attributes & 0x6)
    except AttributeError:
        return False
    except OSError:
        return True


def app_closing(main, mark=False):
    """¿Se está cerrando el programa? (marca main._closing y la propiedad «closing» de la aplicación).
    mark=True: marcarlo."""
    app = QApplication.instance()
    if mark:
        try:
            main._closing = True
        except Exception:
            pass
        if app is not None:
            app.setProperty("closing", True)
        return True
    return bool(getattr(main, "_closing", False) or (app is not None and app.property("closing")))


class LibraryWorker(QThread):
    """Recorre las carpetas del árbol (todas sus subcarpetas) y lee las etiquetas que falten, en segundo plano."""
    listed = pyqtSignal(object)            # estructura: carpetas, subcarpetas, canciones
    progress = pyqtSignal(int, int)        # leídas, total
    done = pyqtSignal(object)              # {ruta: (título, artista, álbum, género)}

    def __init__(self, roots, known, prev, read_fn, exts):
        super().__init__()
        self.roots, self.known, self.prev, self.read_fn, self.exts = roots, known, prev, read_fn, exts

    def run(self):
        order, children, direct, files = [], {}, {}, []
        walked = []
        for root in sorted(self.roots, key=len):
            nr = os.path.normcase(os.path.normpath(root))
            if any(nr == w or nr.startswith(w.rstrip("\\/") + os.sep) for w in walked):
                continue   # está dentro de otra carpeta del árbol: ya se recorrió (sin repetir canciones)
            walked.append(nr)
            for dp, dns, fns in os.walk(root):
                if self.isInterruptionRequested():
                    return
                dns[:] = sorted((d for d in dns if not _hidden_dir(dp, d)), key=str.lower)
                order.append(dp)
                children[dp] = [os.path.join(dp, d) for d in dns]
                fl = [os.path.join(dp, f) for f in sorted(fns, key=str.lower)
                      if os.path.splitext(f)[1].lower() in self.exts]
                direct[dp] = fl
                files += fl
        self.listed.emit({"order": order, "children": children, "direct": direct, "files": files})
        tags, todo = {}, []
        for f in files:
            t = self.prev.get(f)
            if t is not None:
                tags[f] = t
            else:
                todo.append(f)
        for i, f in enumerate(todo):
            if self.isInterruptionRequested():
                return
            t = self.known.get(f)
            if t is None and self.read_fn is not None:
                try:
                    t = self.read_fn(f)
                except Exception:
                    t = None
            t = t or {}
            tags[f] = (str(t.get("title") or ""), str(t.get("artist") or t.get("albumartist") or ""),
                       str(t.get("album") or ""), str(t.get("genre") or ""))
            if i % 120 == 119:
                self.progress.emit(i + 1, len(todo))
        self.done.emit(tags)


class RowDelegate(QStyledItemDelegate):
    """Fila de la biblioteca: portada (o icono), título, subtítulo y, a la derecha, cuántas canciones."""
    H = 56

    def __init__(self, page):
        super().__init__(page)
        self.page = page

    def sizeHint(self, opt, idx):
        return QSize(max(10, opt.rect.width()), self.H)

    def paint(self, p, opt, idx):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(opt.rect).adjusted(2, 1, -4, -1)
        kind = idx.data(KIND_R)
        playing = kind == "song" and idx.data(KEY_R) == self.page.main.playing_path
        # F1-25: el fondo resaltado es solo de la canción que suena; «Reproducir…» se distingue por su botón blanco
        if opt.state & QStyle.StateFlag.State_MouseOver or playing:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 40 if playing else 20))
            p.drawRoundedRect(r, 12, 12)
        ic = QRectF(r.left() + 5, r.center().y() - 21, 42, 42)
        pm = self.page.pix.get(idx.data(REP_R)) if idx.data(REP_R) else None
        path = QPainterPath()
        if kind == "artist":
            path.addEllipse(ic)
        else:
            path.addRoundedRect(ic, 8, 8)
        p.setPen(Qt.PenStyle.NoPen)
        if kind == "playall":   # botón redondo blanco con el triángulo oscuro (como el Play grande)
            hov = bool(opt.state & QStyle.StateFlag.State_MouseOver)
            cr = ic.adjusted(3, 3, -3, -3)
            p.setBrush(QColor(244, 244, 248) if hov else QColor(255, 255, 255))
            p.drawEllipse(cr)
            gr = cr.adjusted(cr.width() * 0.29, cr.height() * 0.29, -cr.width() * 0.29, -cr.height() * 0.29)
            gr.translate(cr.width() * 0.03, 0)
            p.save()
            icons.draw_glyph(p, "play", gr, QColor(20, 20, 28))
            p.restore()
        elif pm is not None and not pm.isNull():
            p.save()
            p.setClipPath(path)
            src = QRectF(pm.rect())
            side = min(src.width(), src.height())
            p.drawPixmap(ic, pm, QRectF(src.center().x() - side / 2, src.center().y() - side / 2, side, side))
            p.restore()
            if kind == "folder":   # carpetita sobre la portada, para distinguirla de una canción
                b = QRectF(ic.right() - 17, ic.bottom() - 17, 19, 19)
                p.setBrush(QColor(0, 0, 0, 185))
                p.drawRoundedRect(b, 5, 5)
                p.save()
                icons.draw_glyph(p, "folder", b.adjusted(3, 3, -3, -3), QColor(255, 255, 255, 230))
                p.restore()
        else:
            p.fillPath(path, QColor(255, 255, 255, 26))
            glyph = {"song": "note", "folder": "folder", "artist": "person", "genre": "tag", "info": "info",
                     "playall": "play"}.get(kind, "note")
            p.save()
            icons.draw_glyph(p, glyph, ic.adjusted(11, 11, -11, -11), QColor(255, 255, 255, 200))
            p.restore()
        if playing:   # sonando: barritas encima de la portada
            p.fillPath(path, QColor(0, 0, 0, 120))
            p.save()
            icons.draw_glyph(p, "eqbars", ic.adjusted(11, 11, -11, -11), QColor(255, 255, 255))
            p.restore()
        right = idx.data(RIGHT_R) or ""
        f = QFont(opt.font)
        f.setPixelSize(11)
        f.setBold(True)
        rw = QFontMetrics(f).horizontalAdvance(right) + 10 if right else 0
        if right:
            p.setFont(f)
            p.setPen(QColor(255, 255, 255, 150))
            p.drawText(QRectF(r.right() - rw - 6, r.top(), rw, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, right)
        tx = ic.right() + 11
        tw = r.right() - rw - 8 - tx
        title, sub = idx.data(TITLE_R) or "", idx.data(SUB_R) or ""
        ft = QFont(opt.font)
        ft.setPixelSize(13)
        ft.setBold(True)
        fs = QFont(opt.font)
        fs.setPixelSize(11)
        p.setFont(ft)
        p.setPen(QColor(255, 255, 255))
        if sub:
            p.drawText(QRectF(tx, r.top() + 8, tw, 19), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(ft).elidedText(title, Qt.TextElideMode.ElideRight, int(tw)))
            p.setFont(fs)
            p.setPen(QColor(255, 255, 255, 150))
            p.drawText(QRectF(tx, r.top() + 27, tw, 17), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(fs).elidedText(sub, Qt.TextElideMode.ElideRight, int(tw)))
        else:
            p.drawText(QRectF(tx, r.top(), tw, r.height()), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(ft).elidedText(title, Qt.TextElideMode.ElideRight, int(tw)))
        p.restore()


class NowStrip(QWidget):
    """Debajo de la biblioteca: lo que suena ahora (clic = volver al reproductor)."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setFixedHeight(54)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        h = QHBoxLayout(self)
        h.setContentsMargins(58, 0, 8, 0)
        h.setSpacing(4)
        self.lbl = QLabel("")
        self.lbl.setProperty("no_i18n", True)   # título y artista de la canción: no se traducen
        self.lbl.setStyleSheet("QLabel { color: white; font-size: 12px; background: transparent; }")
        self.lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        mini = page.mini
        self.b_play = IconBtn("play", 44, "white", 0.27)
        self.b_play.clicked.connect(mini.main.toggle_play)
        self.b_next = IconBtn("next", 34, pad=0.28)
        self.b_next.clicked.connect(lambda: mini.main.step_play(1))
        h.addWidget(self.lbl, 1)
        h.addWidget(self.b_play)
        h.addWidget(self.b_next)

    def update_now(self):
        m = self.page.main
        path = m.playing_path
        if not path:
            self.lbl.setText("<span style='color:rgba(255,255,255,160)'>" + html.escape(T("Nada sonando")) + "</span>")
        else:
            t = m.val(path, "title") or os.path.splitext(os.path.basename(path))[0]
            a = m.val(path, "artist")
            fm = self.lbl.fontMetrics()
            wmax = max(60, self.lbl.width() - 4)
            self.lbl.setText(f"<b>{html.escape(fm.elidedText(t, Qt.TextElideMode.ElideRight, wmax))}</b><br>"
                             f"<span style='color:rgba(255,255,255,160)'>"
                             f"{html.escape(fm.elidedText(a, Qt.TextElideMode.ElideRight, wmax))}</span>")
        pl = m.player
        playing = False
        if pl is not None:
            from PyQt6.QtMultimedia import QMediaPlayer
            playing = pl.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self.b_play.set_kind("pause" if playing else "play")
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 26))
        p.drawRoundedRect(r, 16, 16)
        cr = QRectF(r.left() + 8, r.center().y() - 19, 38, 38)
        path = QPainterPath()
        path.addRoundedRect(cr, 8, 8)
        p.setClipPath(path)
        img = self.page.mini.img
        if img is not None and not img.isNull():
            p.drawImage(cr, img)
        else:
            p.fillRect(cr, QColor(120, 90, 220))
        p.setClipping(False)

    def mouseReleaseEvent(self, e):
        self.page.mini.close_library()


class LibraryPage(QWidget):
    """Biblioteca dentro del modo reproductor: todas las canciones de la carpeta que se estaba editando (con todas
    sus subcarpetas), la estructura de carpetas, los artistas y los géneros."""
    TABS = (("songs", "Canciones"), ("folders", "Carpetas"), ("artists", "Artistas"), ("genres", "Géneros"))

    def __init__(self, mini):
        super().__init__(mini)
        self.mini, self.main = mini, mini.main
        self.roots, self.files, self.tags, self.loaded, self.scanning = [], [], {}, False, False
        self.order, self.children, self.direct, self.fcount = [], {}, {}, {}
        self.worker, self.tab, self.stack = None, "songs", []
        self.read_pct = 0
        self.pix, self.rep = {}, {}   # portadas pequeñas ya cargadas · canción que representa a cada carpeta
        import thumbs
        self.thumbs = thumbs.ThumbWorker(160, mini.inspect_file, mini.read_fn, mini.folder_img_fn)
        self.thumbs.ready.connect(self.on_thumb)
        self._tgen = 1   # el hilo de portadas arranca la primera vez que hace falta (no al abrir el programa)
        self._vis = QTimer(self)
        self._vis.setSingleShot(True)
        self._vis.setInterval(60)
        self._vis.timeout.connect(self.request_visible)
        self._repaint = QTimer(self)
        self._repaint.setSingleShot(True)
        self._repaint.setInterval(90)
        self._repaint.timeout.connect(lambda: self.list.viewport().update())
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 14, 14, 8)
        v.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(2)
        self.b_back = IconBtn("chevron_l", 32, pad=0.26)
        self.b_back.setToolTip(T("Atrás"))
        self.b_back.clicked.connect(self.go_back)
        self.h_title = QLabel(T("Biblioteca"))
        self.h_title.setProperty("no_i18n", True)   # a veces muestra el nombre de una carpeta (los textos fijos ya van con T)
        self.h_title.setStyleSheet("QLabel { color: white; font-size: 18px; font-weight: 800; background: transparent; }")
        self.h_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.b_queue = IconBtn("queue", 32, pad=0.25)
        self.b_queue.setToolTip(T("Ver qué canciones están en la lista de reproducción (lo que va a sonar)"))
        self.b_queue.clicked.connect(lambda: self.set_tab("queue" if self.tab != "queue" else "songs"))
        self.b_ref = IconBtn("refresh", 32, pad=0.27)
        self.b_ref.setToolTip(T("Volver a leer las carpetas"))
        self.b_ref.clicked.connect(lambda: self.open_for(force=True))
        self.b_close = IconBtn("close", 32, pad=0.30)
        self.b_close.setToolTip(T("Cerrar la biblioteca (Esc)"))
        self.b_close.clicked.connect(self.mini.close_library)
        head.addWidget(self.b_back)
        head.addWidget(self.h_title, 1)
        head.addWidget(self.b_queue)
        head.addWidget(self.b_ref)
        head.addWidget(self.b_close)
        v.addLayout(head)
        self.h_sub = ElideLabel("")   # F1-02: siempre una línea (antes pasaba a dos y la lista saltaba)
        self.h_sub.setProperty("no_i18n", True)   # sus textos ya llegan traducidos con T(); el recorte no se re-traduce
        self.h_sub.setStyleSheet("QLabel { color: rgba(255,255,255,175); font-size: 11px; font-weight: 700; "
                                 "background: transparent; }")
        self.h_sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        v.addWidget(self.h_sub)
        chips = QHBoxLayout()
        chips.setSpacing(5)
        self.chips = {}
        for key, label in self.TABS:
            b = QPushButton(T(label))
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setStyleSheet(
                # F1-02: con «border: none» Qt las dibujaba cuadradas; con borde transparente salen en píldora
                "QPushButton { color: rgba(255,255,255,200); background: rgba(255,255,255,22); "
                "border: 1px solid transparent; border-radius: 13px; padding: 5px 9px; font-size: 11px; font-weight: 800; }"
                "QPushButton:hover { background: rgba(255,255,255,40); }"
                "QPushButton:checked { background: rgba(255,255,255,235); color: #111; }")
            b.clicked.connect(lambda _c, k=key: self.set_tab(k))
            self.chips[key] = b
            chips.addWidget(b)
        chips.addStretch(1)
        v.addLayout(chips)
        self.search = QLineEdit()
        self.search.setPlaceholderText(T("Buscar…"))
        self.search.setClearButtonEnabled(True)
        self.search.setStyleSheet(
            "QLineEdit { background: rgba(255,255,255,22); color: white; border: 1px solid transparent; "
            "border-radius: 15px; padding: 5px 12px; font-size: 12px; selection-background-color: rgba(255,255,255,90); }"
            "QLineEdit:focus { border: 1px solid rgba(255,255,255,90); }")
        self._st = QTimer(self)
        self._st.setSingleShot(True)
        self._st.setInterval(200)
        self._st.timeout.connect(self.render)
        self.search.textChanged.connect(lambda _t: self._st.start())
        v.addWidget(self.search)
        self.list = QListWidget()
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setUniformItemSizes(True)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setItemDelegate(RowDelegate(self))
        self.list.setStyleSheet(
            "QListWidget { background: transparent; border: none; outline: none; }"
            "QListWidget::item { background: transparent; }"
            "QScrollBar:vertical { background: transparent; width: 6px; margin: 2px 0; }"
            "QScrollBar::handle:vertical { background: rgba(255,255,255,80); border-radius: 3px; min-height: 30px; }"
            "QScrollBar::add-line, QScrollBar::sub-line { height: 0; }"
            "QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }")
        self.list.itemClicked.connect(self.on_click)
        self.list.verticalScrollBar().valueChanged.connect(lambda _v: self._vis.start())
        v.addWidget(self.list, 1)
        self.strip = NowStrip(self)
        v.addWidget(self.strip)
        self.chips["songs"].setChecked(True)

    # ------------------------------------------------------------ portadas de la lista
    def request_visible(self):
        """Pide las portadas de las filas que se ven (y unas cuantas más abajo), las primeras primero."""
        n = self.list.count()
        if not n or not self.isVisible():
            return
        vp = self.list.viewport()
        first = self.list.indexAt(QPoint(8, 4)).row()
        last = self.list.indexAt(QPoint(8, vp.height() - 4)).row()
        first = max(0, first)
        last = n - 1 if last < 0 else last
        want = []
        meta = getattr(self.main, "meta", {}) or {}
        for i in range(first, min(n, last + 14)):
            p = self.list.item(i).data(REP_R)
            if not p or p in self.pix or p in want:
                continue
            m = meta.get(p)
            if m and m.get("icon") is not None:   # el editor ya la tenía
                self.pix[p] = m["icon"].pixmap(84, 84)
                continue
            want.append(p)
        if want:
            self._tgen += 1
            if not self.thumbs.isRunning():
                self.thumbs.start()
            self.thumbs.request(self._tgen, want)
        else:
            self.list.viewport().update()

    def on_thumb(self, gen, path, img, lyrics, tags):
        if img is not None and not img.isNull():
            self.pix[path] = QPixmap.fromImage(img.scaled(84, 84, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                                          Qt.TransformationMode.SmoothTransformation))
        else:
            self.pix[path] = None
        if len(self.pix) > 700:   # con miles de canciones no se guardan todas en memoria: se sueltan las más viejas
            for k in list(self.pix)[:150]:
                del self.pix[k]
        if not self._repaint.isActive():
            self._repaint.start()

    def shutdown(self):
        for w in list(getattr(self, "_workers", ())):
            w.requestInterruption()
            w.wait(2000)
        self.thumbs.stop()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(QRectF(r.left(), r.top(), r.width(), r.height() + RADIUS), RADIUS, RADIUS)
        p.setClipPath(path)
        g = QLinearGradient(0, 0, 0, r.height())   # fondo opaco (antes se transparentaba lo de detrás)
        c1, c2 = QColor(self.mini.col), QColor(self.mini.col2)
        c1 = QColor.fromHslF(max(c1.hslHueF(), 0.0), c1.hslSaturationF(), c1.lightnessF() * 0.62)
        g.setColorAt(0, c1)
        g.setColorAt(1, c2)
        p.fillRect(r, QBrush(g))

    def showEvent(self, e):
        self._vis.start()
        self.strip.update_now()
        QTimer.singleShot(0, self.strip.update_now)   # cuando ya tiene su ancho (para recortar bien los textos)
        super().showEvent(e)

    # ------------------------------------------------------------ datos
    def open_for(self, force=False):
        """Siempre refleja el árbol de carpetas tal como está ahora: si agregaste o quitaste carpetas (o canciones),
        se vuelve a recorrer. Mientras tanto se ve lo de la última vez; las etiquetas ya leídas no se releen."""
        roots = list(self.main.tree_roots()) if hasattr(self.main, "tree_roots") else []
        self.roots = [(lab, p) for lab, p in roots if p and os.path.isdir(p)]
        if not self.roots:
            self.files, self.loaded = [], True
            self.render()
            self.h_sub.setText(T("Agrega carpetas al árbol del editor para ver su música aquí."))
            return
        if self.worker is not None and not force:
            self.render()
            return
        if self.worker is not None:
            self.worker.requestInterruption()
        if not self.files:   # el panel del editor y la ventanita comparten lo ya leído (no se lee todo dos veces)
            for other in (getattr(getattr(self.main, "mini", None), "lib", None),
                          getattr(getattr(getattr(self.main, "mobile", None), "inner", None), "lib", None)):
                if other is not None and other is not self and other.files:
                    self.order, self.children, self.direct = other.order, other.children, other.direct
                    self.files, self.tags = other.files, dict(other.tags)
                    self.index_folders()
                    for k, v in list(other.pix.items())[-300:]:
                        self.pix.setdefault(k, v)
                    break
        self.loaded, self.read_pct, self.scanning = False, 0, True
        known = dict(getattr(self.main, "tags_cache", {}) or {})
        # «Volver a leer» (force): se leen otra vez todas las etiquetas, sin reutilizar las de antes
        prev = {} if force else dict(self.tags)
        w = LibraryWorker([p for _l, p in self.roots], known, prev, self.mini.read_fn, self.mini.exts)
        w.listed.connect(lambda st, w=w: self.on_listed(w, st))
        w.progress.connect(lambda n, t, w=w: self.on_progress(w, n, t))
        w.done.connect(lambda tg, w=w: self.on_done(w, tg))
        w.finished.connect(lambda w=w: self._worker_done(w))
        self._workers = getattr(self, "_workers", set())
        self._workers.add(w)   # se guarda hasta que termine (no se destruye un hilo en marcha)
        self.worker = w
        w.start()
        self.render()

    def forget_tags(self, paths):
        """Olvida lo leído de estas canciones (se guardaron etiquetas nuevas): se muestran con lo que sabe el
        editor y la próxima vez que se abra la biblioteca se vuelven a leer del archivo."""
        n = 0
        for p in paths or ():
            if self.tags.pop(p, None) is not None:
                n += 1
            self.pix.pop(p, None)   # la portada también pudo cambiar
        if n and self.isVisible():
            self.render(keep=True)
        else:
            self.list.viewport().update()
            self.strip.update_now()

    def _worker_done(self, w):
        self._workers.discard(w)
        if self.worker is w:
            self.worker = None

    def on_listed(self, w, st):
        if w is not self.worker:
            return
        self.scanning = False
        same = st["files"] == self.files and st["children"] == self.children
        self.order, self.children, self.direct = st["order"], st["children"], st["direct"]
        self.files = st["files"]
        if same:   # nada cambió en las carpetas: la lista se queda como está (no salta mientras la miras)
            self.update_sub()
            return
        self.index_folders()
        first = self.list.count() <= 1
        if self.stack:   # si la carpeta en la que estabas ya no existe, se vuelve atrás
            self.stack = [x for x in self.stack if x[0] != "folder" or x[1] in self.children]
        self.render(keep=True)
        if first:
            self.focus_playing()

    def on_progress(self, w, n, total):
        if w is not self.worker:
            return
        self.read_pct = int(n * 100 / max(1, total))
        self.update_sub()

    def on_done(self, w, tags):
        if w is not self.worker:
            return
        same = tags == self.tags
        self.tags, self.loaded = tags, True
        if same:
            self.update_sub()
        else:
            self.render(keep=True)

    def index_folders(self):
        """Cuántas canciones hay en cada carpeta (con sus subcarpetas) y qué portada la representa."""
        self.fcount, self.rep = {}, {}
        for d in reversed(self.order):   # de las más profundas hacia arriba
            fl = self.direct.get(d, [])
            n = len(fl)
            rp = fl[0] if fl else None
            for c in self.children.get(d, ()):
                n += self.fcount.get(c, 0)
                if rp is None:
                    rp = self.rep.get(c)
            self.fcount[d] = n
            if rp:
                self.rep[d] = rp

    def info(self, f):
        t = self.tags.get(f)
        if t is None:
            mt = self.main.tags_cache.get(f) if hasattr(self.main, "tags_cache") else None
            if mt:
                t = (mt.get("title") or "", mt.get("artist") or "", mt.get("album") or "", mt.get("genre") or "")
        if t is None:
            t = ("", "", "", "")
        return t

    def groups(self, idx):
        """Canciones por artista (idx 1) o género (idx 3). «Bunbury» y «BUNBURY» son el mismo: se juntan sin mirar
        mayúsculas y se muestra la forma más usada (si empatan, la que no va toda en mayúsculas)."""
        buckets, spell = {}, {}
        for f in self.files:
            val = self.info(f)[idx].strip()
            names = [x.strip() for x in re.split(r"[;,]", val) if x.strip()] if idx == 3 else [val]
            for nm in names or [""]:
                k = " ".join(nm.casefold().split())
                buckets.setdefault(k, []).append(f)
                cnt = spell.setdefault(k, {})
                cnt[nm] = cnt.get(nm, 0) + 1
        out = {}
        for k, files in buckets.items():
            best = max(spell[k].items(), key=lambda kv: (kv[1], not kv[0].isupper(), kv[0]))[0]
            out[best] = files
        return out

    # ------------------------------------------------------------ navegación
    def set_tab(self, key):
        self.tab = key
        self.stack = []
        for k, b in self.chips.items():
            b.setAutoExclusive(False)
            b.setChecked(k == key)
        self.b_queue.set_active(key == "queue")
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.render()
        if key in ("queue", "songs"):
            self.focus_playing()

    def focus_playing(self):
        """Deja a la vista (centrada) la canción que está sonando, si está en la lista que se muestra."""
        cur = self.main.playing_path
        if not cur:
            return
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(KIND_R) == "song" and it.data(KEY_R) == cur:
                self.list.doItemsLayout()
                self.list.scrollToItem(it, QListWidget.ScrollHint.PositionAtCenter)
                return

    def members_of(self, top):
        """Todas las canciones de una carpeta (con sus subcarpetas), de un artista o de un género."""
        if top[0] == "folder":
            out, todo = [], [top[1]]
            while todo:
                d = todo.pop(0)
                out += self.direct.get(d, [])
                todo = list(self.children.get(d, ())) + todo
            return out
        rows = [self.song_row(f) for f in self.groups(1 if top[0] == "artist" else 3).get(top[1], [])]
        rows.sort(key=lambda r: (r[3].lower(), r[2].lower()))
        return [r[1] for r in rows]

    def go_back(self):
        if self.stack:
            self.stack.pop()
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self.render()
        else:
            self.mini.close_library()

    def on_click(self, it):
        kind, key = it.data(KIND_R), it.data(KEY_R)
        if kind == "song":
            if self.tab == "queue":   # ya es la lista que suena: solo salta a esa canción
                seq, _pl = self.main.play_seq()
            else:
                seq = [self.list.item(i).data(KEY_R) for i in range(self.list.count())
                       if self.list.item(i).data(KIND_R) == "song"]
            self.mini.play_from_library(key, seq)
            self.list.viewport().update()
        elif kind == "playall":
            seq = self.members_of(self.stack[-1]) if self.stack else []
            if seq:
                self.mini.play_from_library(seq[0], seq)
                self.list.viewport().update()
        elif kind in ("folder", "artist", "genre"):
            self.stack.append((kind, key))
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self.render()
            self.list.scrollToTop()

    def song_row(self, f, show_folder=False):
        t, a, al, _g = self.info(f)
        title = t or os.path.splitext(os.path.basename(f))[0]
        sub = " · ".join(x for x in (a, al) if x)
        if not sub or show_folder:
            sub = sub or os.path.basename(os.path.dirname(f))
        return ("song", f, title, sub, "", f)

    def update_sub(self):
        n = len(self.files)
        if not self.files and (self.scanning or self.worker is not None):
            txt = T("Buscando canciones…")
        else:
            txt = (T(f"{len(self.roots)} {pick(len(self.roots), 'carpeta', 'carpetas')}") + "  ·  "
                   + T(f"{n} {pick(n, 'canción', 'canciones')}"))   # F1-02 + F1-07
            if not self.loaded and self.worker is not None:
                txt += "  ·  " + (T("revisando carpetas…") if self.scanning else T(f"leyendo etiquetas {self.read_pct} %"))
        top = self.stack[-1] if self.stack else None
        if top is not None:
            cnt = getattr(self, "_shown_songs", 0)
            txt = T(f"{cnt} {pick(cnt, 'canción', 'canciones')}")
            if top[0] == "folder":
                subs = len(self.children.get(top[1], ()))
                if subs:
                    tot = self.fcount.get(top[1], 0)
                    txt = T(f"{subs} {pick(subs, 'carpeta', 'carpetas')}") + "  ·  " \
                        + T(f"{tot} {pick(tot, 'canción en total', 'canciones en total')}") \
                        + ("  ·  " + T(f"{cnt} aquí") if cnt else "")
        elif self.tab == "queue":
            ns = getattr(self, '_shown_songs', 0)
            txt = T(f"{ns} {pick(ns, 'canción', 'canciones')}") + "  ·  " + T("en el orden en que van a sonar")
        elif self.tab in ("artists", "genres") and self.files:
            g = getattr(self, "_shown_groups", 0)
            what = {"artists": T(f"{g} artistas"), "genres": T(f"{g} géneros")}[self.tab]
            txt = txt + f"  ·  {what}"
        if self.search.text().strip():
            txt = T(f"{getattr(self, '_shown_rows', 0)} resultados") + "  ·  " + txt
        self.h_sub.setText(txt)

    def folder_row(self, d, label=None):
        return ("folder", d, label or os.path.basename(os.path.normpath(d)) or d, "",
                str(self.fcount.get(d, 0)), self.rep.get(d))

    def render(self, keep=False):
        """keep=True: se vuelve a llenar por una revisión en segundo plano; la lista se queda donde estaba."""
        sb = self.list.verticalScrollBar()
        old_v = sb.value() if keep else 0
        q = self.search.text().strip().lower()
        top = self.stack[-1] if self.stack else None
        rows = []
        self._shown_groups = 0
        if top is None:
            self.h_title.setText({"songs": T("Todas las canciones"), "folders": T("Carpetas"), "queue": T("En reproducción"),
                                  "artists": T("Artistas"), "genres": T("Géneros")}.get(self.tab, T("Biblioteca")))
        else:
            self.h_title.setText(os.path.basename(os.path.normpath(top[1])) if top[0] == "folder"
                                 else (top[1] or T("(sin nombre)")))
        self.b_back.setVisible(top is not None)
        if self.tab == "folders" and top is None:   # las carpetas principales del árbol, tal cual
            for lab, p in self.roots:
                rows.append(self.folder_row(p, re.sub(r"^\W+\s*", "", lab) or lab))
        elif self.files:
            if self.tab == "songs" and top is None:
                rows = [self.song_row(f) for f in self.files]
                rows.sort(key=lambda r: r[2].lower())
            elif top is not None and top[0] in ("artist", "genre"):
                members = self.groups(1 if top[0] == "artist" else 3).get(top[1], [])
                rows = [self.song_row(f) for f in members]
                rows.sort(key=lambda r: (r[3].lower(), r[2].lower()))
            elif top is not None and top[0] == "folder":   # dentro de una carpeta: subcarpetas y luego canciones
                rows = [self.folder_row(d) for d in self.children.get(top[1], ())]
                rows += [self.song_row(f) for f in self.direct.get(top[1], [])]
            elif self.tab == "queue":   # lo que está en la lista de reproducción ahora mismo, en su orden
                try:
                    seq, _pl = self.main.play_seq()
                except Exception:
                    seq = []
                rows = [self.song_row(f) for f in seq]
            else:
                idx = 1 if self.tab == "artists" else 3
                gr = self.groups(idx)
                self._shown_groups = len(gr)
                for name in sorted(gr, key=lambda n: (n == "", n.lower())):
                    rows.append(("artist" if idx == 1 else "genre", name,
                                 name or (T("(sin artista)") if idx == 1 else T("(sin género)")), "", str(len(gr[name])),
                                 gr[name][0]))
                if not self.loaded:
                    rows.insert(0, ("info", "", T("Leyendo etiquetas…"), T(f"{self.read_pct} % — la lista se completa sola"),
                                    "", None))
        if top is not None and self.files and not q:   # arriba de una carpeta, artista o género: reproducirlo entero
            n_all = self.fcount.get(top[1], 0) if top[0] == "folder" else len(rows)
            if n_all:
                what = {"folder": T("Reproducir esta carpeta"), "artist": T("Reproducir este artista"),
                        "genre": T("Reproducir este género")}[top[0]]
                rows.insert(0, ("playall", top[1], what, T(f"{n_all} canciones") +
                                (" · " + T("incluye las subcarpetas") if top[0] == "folder" and self.children.get(top[1]) else ""),
                                "", None))
        if q:
            rows = [r for r in rows if r[0] == "info" or q in r[2].lower() or q in r[3].lower()
                    or (r[0] == "song" and q in os.path.basename(r[1]).lower())]
        self._shown_songs = sum(1 for r in rows if r[0] == "song")
        self._shown_rows = sum(1 for r in rows if r[0] != "info")
        self.list.setUpdatesEnabled(False)
        self.list.clear()
        for kind, key, title, sub, right, rp in rows:
            it = QListWidgetItem()
            it.setData(REP_R, rp)
            it.setData(KIND_R, kind)
            it.setData(KEY_R, key)
            it.setData(TITLE_R, title)
            it.setData(SUB_R, sub)
            it.setData(RIGHT_R, right)
            if kind in ("song", "folder"):
                it.setToolTip(key)
            self.list.addItem(it)
        if not rows:
            empty = QListWidgetItem()
            empty.setData(KIND_R, "info")
            busy = self.scanning or (self.worker is not None and not self.files)
            empty.setData(TITLE_R, T("Buscando canciones…") if busy else T("No hay canciones aquí."))
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(empty)
        self.list.setUpdatesEnabled(True)
        if old_v:
            self.list.doItemsLayout()
            sb.setValue(min(old_v, sb.maximum()))
        self.update_sub()
        self._vis.start()


class CompactPlayer(QWidget):
    """«Solo la portada»: una ventanita con la portada, anterior / pausa / siguiente y una barrita con la onda de la
    canción. Se mueve arrastrando y se agranda o achica tirando de los bordes o las esquinas."""
    CM = 10     # margen transparente (sombra)
    STRIP = 68  # franja de abajo (título, tiempos, barrita y volumen): la portada queda entera y limpia arriba
    EDGE = 7    # zona de los bordes para cambiar el tamaño

    def __init__(self, mini):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.mini, self.main = mini, mini.main
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("Music Manager")
        try:
            self.setWindowIcon(self.main.windowIcon())
        except Exception:
            pass
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(230 + 2 * self.CM, 190 + self.STRIP + 2 * self.CM)
        self._bg, self._bg_key = None, None
        self._press, self._moved = None, False
        if mini.top:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.b_prev = IconBtn("prev", 38, "glass", 0.28, parent=self)
        self.b_play = IconBtn("play", 62, "white", 0.27, parent=self)
        self.b_next = IconBtn("next", 38, "glass", 0.28, parent=self)
        self.name = QLabel("", self)   # título · artista, en la franja de abajo
        self.name.setProperty("no_i18n", True)
        self.name.setStyleSheet("QLabel { color: white; font-size: 12px; background: transparent; }")
        self.name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.b_prev.setToolTip(T("Anterior"))
        self.b_play.setToolTip(T("Reproducir / pausa (Espacio)"))
        self.b_next.setToolTip(T("Siguiente"))
        self.b_prev.clicked.connect(lambda: self.main.step_play(-1))
        self.b_next.clicked.connect(lambda: self.main.step_play(1))
        self.b_play.clicked.connect(self.main.toggle_play)
        self.wave = WaveSeek(self, dense=True)
        self.wave.seek.connect(mini.do_seek)
        self.t_pos, self.t_left = QLabel("0:00", self), QLabel("-0:00", self)
        for l in (self.t_pos, self.t_left):
            l.setStyleSheet("QLabel { color: rgba(255,255,255,190); font-size: 10px; font-weight: 600; background: transparent; }")
            l.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.t_left.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.b_vol = IconBtn("vol2", 26, pad=0.20, parent=self)
        self.b_vol.setToolTip(T("Volumen (clic: barrita · rueda del ratón: subir / bajar)"))
        self.b_vol.clicked.connect(lambda: mini.volpop.open_above(self.b_vol))
        self.main.vol.valueChanged.connect(lambda _x: self.b_vol.set_kind(vol_kind(self.main)))
        # un solo botoncito discreto, siempre en el mismo sitio (nada aparece ni desaparece sobre la portada);
        # lo demás (volver al editor, siempre encima…) está en el clic derecho
        self.b_full = IconBtn("expand", 28, "glass", 0.27, self)
        self.b_full.setToolTip(T("Volver al reproductor completo (Esc) · clic derecho: más opciones"))
        self.b_full.clicked.connect(mini.leave_compact)
        self.b_x = IconBtn("close", 28, "glass", 0.30, self)   # ✕: cierra la ventanita y vuelve al editor
        self.b_x.setToolTip(T("Cerrar y volver al editor"))
        self.b_x.clicked.connect(self.main.exit_mini)
        self.lbl = QLabel("", self)
        self.lbl.setStyleSheet("QLabel { color: white; font-size: 12px; font-weight: 700; background: transparent; }")
        self.lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.lbl.hide()   # solo se muestra un momento al cambiar el volumen
        self._save = QTimer(self)
        self._save.setSingleShot(True)
        self._save.setInterval(400)
        self._save.timeout.connect(self.save_geo)
        self._tit = QTimer(self)
        self._tit.setSingleShot(True)
        self._tit.setInterval(120)
        self._tit.timeout.connect(self.set_title)
        pl = self.main.player
        if pl is not None:
            pl.positionChanged.connect(self.on_pos)
            pl.durationChanged.connect(lambda _ms: self.sync())
            pl.playbackStateChanged.connect(lambda _st: self.sync())
        self.resize(280 + 2 * self.CM, 280 + self.STRIP + 2 * self.CM)

    # ------------------------------------------------------------ abrir / tamaño / posición
    def save_geo(self):
        if self.isVisible():
            self.main.cfg.setValue("mini_c_geo", f"{self.x()},{self.y()},{self.width()},{self.height()}")

    def open_near(self, geo):
        try:
            x, y, w, h = (int(t) for t in str(self.main.cfg.value("mini_c_geo", "") or "").split(","))
        except (ValueError, TypeError):
            w, h = 280 + 2 * self.CM, 280 + self.STRIP + 2 * self.CM
            x, y = geo.right() - w, geo.top()
        scr = QGuiApplication.screenAt(QPoint(x + w // 2, y + 30)) or QGuiApplication.primaryScreen()
        ag = scr.availableGeometry()
        w, h = max(self.minimumWidth(), min(w, ag.width())), max(self.minimumHeight(), min(h, ag.height()))
        x = min(max(x, ag.left() - self.CM), ag.right() - w + self.CM)
        y = min(max(y, ag.top() - self.CM), ag.bottom() - h + self.CM)
        self.setGeometry(x, y, w, h)
        self.track_changed()
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def card(self):
        return QRectF(self.CM, self.CM, self.width() - 2 * self.CM, self.height() - 2 * self.CM)

    def cover_pm(self):
        img = self.mini.img
        if getattr(self, "_cpm_key", None) != id(img):
            side = 900
            sc = img if max(img.width(), img.height()) <= side else img.scaled(
                side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self._cpm, self._cpm_key = QPixmap.fromImage(sc), id(img)
        return self._cpm

    def cover_area(self):
        r = self.card()
        return QRectF(r.left(), r.top(), r.width(), r.height() - self.STRIP)

    def resizeEvent(self, e):
        r, ca = self.card(), self.cover_area()
        # franja de abajo (nada de esto tapa la portada): título · artista y el volumen; debajo, tiempos y barrita
        self.b_vol.move(int(r.right() - 10 - self.b_vol.width()), int(ca.bottom() + 8))
        self.name.setGeometry(int(r.left() + 14), int(ca.bottom() + 9), int(self.b_vol.x() - r.left() - 20), 22)
        sy = ca.bottom() + 38
        self.t_pos.setGeometry(int(r.left() + 14), int(sy), 30, self.wave.height())
        self.t_left.setGeometry(int(r.right() - 14 - 34), int(sy), 34, self.wave.height())
        wx = self.t_pos.x() + self.t_pos.width() + 4
        self.wave.setGeometry(int(wx), int(sy), max(40, int(self.t_left.x() - 4 - wx)), self.wave.height())
        # botones sobre la parte de abajo de la portada
        cy = ca.bottom() - 8 - self.b_play.height() / 2
        cx = r.center().x()
        self.b_play.move(int(cx - self.b_play.width() / 2), int(cy - self.b_play.height() / 2))
        self.b_prev.move(int(cx - self.b_play.width() / 2 - 12 - self.b_prev.width()), int(cy - self.b_prev.height() / 2))
        self.b_next.move(int(cx + self.b_play.width() / 2 + 12), int(cy - self.b_next.height() / 2))
        self.b_x.move(int(r.right() - 8 - self.b_x.width()), int(r.top() + 8))
        self.b_full.move(int(self.b_x.x() - 6 - self.b_full.width()), int(r.top() + 8))
        self.lbl.setGeometry(int(r.left() + 14), int(r.top() + 12), int(r.width() - 60), 18)
        self._bg_key = None
        self._save.start()
        self._tit.start()   # el título se recorta al terminar de cambiar el tamaño (no a cada paso)
        super().resizeEvent(e)

    def moveEvent(self, e):
        self._save.start()
        super().moveEvent(e)

    # ------------------------------------------------------------ dibujo
    def bg_pixmap(self):
        dpr = self.devicePixelRatioF()
        hov = self.lbl.isVisible()
        key = (id(self.mini.img), self.width(), self.height(), dpr, hov)
        if self._bg_key == key and self._bg is not None:
            return self._bg
        pm = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = self.card()
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(self.CM, 0, -1):
            p.setBrush(QColor(0, 0, 0, 10))
            p.drawRoundedRect(r.adjusted(-i * 0.8, -i * 0.5, i * 0.8, i * 1.0), 18 + i, 18 + i)
        path = QPainterPath()
        path.addRoundedRect(r, 18, 18)
        p.setClipPath(path)
        img = self.mini.img
        ca = self.cover_area()
        # franja de abajo como un vidrio: la portada difuminada debajo, oscurecida con su propio color
        st = QRectF(r.left(), ca.bottom(), r.width(), self.STRIP)
        base = QColor(self.mini.colb2)
        p.fillRect(r, base)
        if self.mini.blur2 is not None:
            b2 = self.mini.blur2
            p.drawPixmap(st, b2, QRectF(0, b2.height() * 0.72, b2.width(), b2.height() * 0.28))
            veil = QColor(base)
            veil.setAlpha(150)
            p.fillRect(st, veil)
            p.fillRect(st, QColor(0, 0, 0, 70))
        if img is not None:
            if self.mini.blur2 is not None:   # si la ventana no es cuadrada, los lados se rellenan con la portada difuminada
                p.drawPixmap(ca, self.mini.blur2, QRectF(self.mini.blur2.rect()))
                p.fillRect(ca, QColor(0, 0, 0, 90))
            pm_c = self.cover_pm()   # copia mediana ya preparada: cambiar el tamaño no reescala la imagen original
            k = min(ca.width() / pm_c.width(), ca.height() / pm_c.height())
            w_, h_ = pm_c.width() * k, pm_c.height() * k   # la portada ENTERA, sin recortar
            p.drawPixmap(QRectF(ca.center().x() - w_ / 2, ca.center().y() - h_ / 2, w_, h_), pm_c, QRectF(pm_c.rect()))
        else:
            rg = QRadialGradient(QPointF(ca.left() + ca.width() * 0.4, ca.top() + ca.height() * 0.35), ca.width() * 0.9)
            rg.setColorAt(0, QColor(96, 82, 150))
            rg.setColorAt(1, QColor(34, 30, 52))
            p.fillRect(ca, QBrush(rg))
            p.save()
            icons.draw_glyph(p, "note", QRectF(ca.center().x() - ca.width() * 0.14, ca.top() + ca.height() * 0.2,
                                               ca.width() * 0.28, ca.width() * 0.28), QColor(255, 255, 255, 90))
            p.restore()
        p.setPen(QColor(255, 255, 255, 26))   # línea finita que separa la portada de la franja
        p.drawLine(QPointF(st.left(), st.top() + 0.5), QPointF(st.right(), st.top() + 0.5))
        p.setPen(Qt.PenStyle.NoPen)
        if hov:
            g2 = QLinearGradient(0, r.top(), 0, r.top() + 110)
            g2.setColorAt(0, QColor(0, 0, 0, 190))
            g2.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(QRectF(r.left(), r.top(), r.width(), 110), QBrush(g2))
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QColor(255, 255, 255, 30))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 18, 18)
        # asa de la esquina: se ve que se puede agrandar
        p.setPen(QColor(255, 255, 255, 150))
        for k in (5, 9, 13):
            p.drawLine(QPointF(r.right() - k, r.bottom() - 3), QPointF(r.right() - 3, r.bottom() - k))
        p.end()
        self._bg, self._bg_key = pm, key
        return pm

    def paintEvent(self, e):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        dpr = self.devicePixelRatioF()
        r = QRectF(e.rect())
        p.drawPixmap(r, self.bg_pixmap(), QRectF(r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr))

    # ------------------------------------------------------------ canción
    def set_title(self):
        path = self.mini.path
        if not path:
            txt = T("Nada sonando")
        else:
            t = self.main.val(path, "title") or os.path.splitext(os.path.basename(path))[0]
            a = self.main.val(path, "artist")
            txt = t + (f"  ·  {a}" if a else "")
        self.title_txt = txt
        if path:
            fm = self.name.fontMetrics()
            w_ = max(40, self.name.width())
            tt = fm.elidedText(t, Qt.TextElideMode.ElideRight, int(w_ * 0.62))
            aa = fm.elidedText(a or "", Qt.TextElideMode.ElideRight, max(20, w_ - fm.horizontalAdvance(tt) - 30))
            self.name.setText(f"<b>{html.escape(tt)}</b>" + (f"<span style='color:rgba(255,255,255,170)'>  ·  {html.escape(aa)}</span>" if aa else ""))
        else:
            self.name.setText(f"<span style='color:rgba(255,255,255,170)'>{html.escape(txt)}</span>")

    def track_changed(self):
        self._bg_key = None
        self.wave.set_levels(self.mini.wave.levels)
        self.wave.set_empty(not self.mini.path)   # F1-23
        for b in (self.b_prev, self.b_next):
            b.set_dim(not self.mini.path)
        c = QColor(self.mini.colb)
        self.wave.accent = QColor.fromHslF(max(c.hslHueF(), 0.0), min(1.0, max(c.hslSaturationF(), 0.55)), 0.68)
        self.b_play.glow = QColor(self.mini.col).lighter(150)
        self.b_vol.set_kind(vol_kind(self.main))
        self.set_title()
        self.sync()
        self.update()

    def sync(self):
        pl = self.main.player
        if pl is None:
            return
        from PyQt6.QtMultimedia import QMediaPlayer
        self.b_play.set_kind("pause" if pl.playbackState() == QMediaPlayer.PlaybackState.PlayingState else "play")
        self.on_pos(pl.position(), force=True)

    def on_pos(self, ms, force=False):
        if not self.isVisible() and not force:
            return
        if not self.mini.path:   # F1-23: «Nada sonando»
            self.t_pos.setText(IDLE_T)
            self.t_left.setText(IDLE_T)
            return
        pl = self.main.player
        dur = pl.duration() if pl is not None else 0
        self.wave.set_pos(ms, dur)
        a = fmt(ms)
        if a != self.t_pos.text() or force:
            self.t_pos.setText(a)
            self.t_left.setText("-" + fmt(max(0, dur - ms)))

    # ------------------------------------------------------------ ratón: mover y cambiar tamaño
    def edges_at(self, pos):
        r = self.card()
        e = Qt.Edge(0)
        z = self.EDGE
        if pos.x() <= r.left() + z:
            e |= Qt.Edge.LeftEdge
        elif pos.x() >= r.right() - z:
            e |= Qt.Edge.RightEdge
        if pos.y() <= r.top() + z:
            e |= Qt.Edge.TopEdge
        elif pos.y() >= r.bottom() - z:
            e |= Qt.Edge.BottomEdge
        if not e and pos.x() >= r.right() - 18 and pos.y() >= r.bottom() - 18:
            e = Qt.Edge.RightEdge | Qt.Edge.BottomEdge   # el asa de la esquina es más grande
        return e

    def edge_cursor(self, e):
        L, R, Tp, B = Qt.Edge.LeftEdge, Qt.Edge.RightEdge, Qt.Edge.TopEdge, Qt.Edge.BottomEdge
        if e in (L | Tp, R | B):
            return Qt.CursorShape.SizeFDiagCursor
        if e in (R | Tp, L | B):
            return Qt.CursorShape.SizeBDiagCursor
        if e in (L, R):
            return Qt.CursorShape.SizeHorCursor
        if e in (Tp, B):
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        ed = self.edges_at(e.position())
        wh = self.windowHandle()
        if ed and wh is not None and wh.startSystemResize(ed):
            return
        self._press, self._moved = e.globalPosition().toPoint(), False

    def mouseMoveEvent(self, e):
        if not (e.buttons() & Qt.MouseButton.LeftButton):
            self.setCursor(self.edge_cursor(self.edges_at(e.position())))
            return
        if self._press is None:
            return
        gp = e.globalPosition().toPoint()
        if (gp - self._press).manhattanLength() > 5 and not self._moved:
            self._moved = True
            wh = self.windowHandle()
            if wh is not None and wh.startSystemMove():
                self._press = None

    def mouseReleaseEvent(self, e):
        self._press = None

    def mouseDoubleClickEvent(self, e):
        self.main.toggle_play()

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if d:
            vs = self.main.vol
            vs.setValue(max(0, min(100, vs.value() + (5 if d > 0 else -5))))
            self.lbl.setText(T(f"Volumen {vs.value()} %"))
            self.show_hover(True)
            self._tgen = getattr(self, "_tgen", 0) + 1
            QTimer.singleShot(1300, lambda g=self._tgen: g == self._tgen and self.show_hover(False))

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key.Key_Space:
            self.main.toggle_play()
        elif k == Qt.Key.Key_Left:
            self.mini.skip(-5000)
        elif k == Qt.Key.Key_Right:
            self.mini.skip(5000)
        elif k == Qt.Key.Key_Escape:
            self.mini.leave_compact()
        else:
            super().keyPressEvent(e)

    def show_hover(self, on):
        """Solo para el aviso de volumen (un momento, arriba). La portada no cambia al pasar el ratón."""
        self.lbl.setVisible(on)
        self._bg_key = None
        self.update()

    def contextMenuEvent(self, e):
        self.mini.show_menu(e.globalPos())

    def closeEvent(self, e):
        if app_closing(self.main):
            e.accept()
            return
        e.ignore()
        self.main.exit_mini()


class VolPopup(QWidget):
    """Barrita de volumen desplegable: aparece encima del botón de volumen y se cierra al hacer clic fuera."""

    def __init__(self, main):
        super().__init__(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.main = main
        self.setFixedSize(54, 196)
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 10, 8, 8)
        v.setSpacing(4)
        self.pct = QLabel("")
        self.pct.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pct.setStyleSheet("QLabel { color: white; font-size: 11px; font-weight: 800; background: transparent; }")
        self.sl = QSlider(Qt.Orientation.Vertical)
        self.sl.setRange(0, 100)
        self.sl.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sl.setStyleSheet(
            "QSlider::groove:vertical { width: 6px; background: rgba(255,255,255,60); border-radius: 3px; }"
            "QSlider::sub-page:vertical { background: rgba(255,255,255,60); border-radius: 3px; }"
            "QSlider::add-page:vertical { background: white; border-radius: 3px; }"
            "QSlider::handle:vertical { height: 16px; width: 16px; margin: 0 -5px; border-radius: 8px; background: white; }")
        self.b_mute = IconBtn("vol2", 30, pad=0.24)
        self.b_mute.setToolTip(T("Silenciar"))
        self.b_mute.clicked.connect(self.main.toggle_mute)
        self.b_mute.clicked.connect(lambda: QTimer.singleShot(0, self.sync))
        v.addWidget(self.pct)
        v.addWidget(self.sl, 1, Qt.AlignmentFlag.AlignHCenter)
        v.addWidget(self.b_mute, 0, Qt.AlignmentFlag.AlignHCenter)
        self.sl.valueChanged.connect(self.main.vol.setValue)
        self.main.vol.valueChanged.connect(lambda _x: self.sync())

    def sync(self):
        x = self.main.vol.value()
        self.sl.blockSignals(True)
        self.sl.setValue(x)
        self.sl.blockSignals(False)
        self.pct.setText(f"{x} %")
        self.b_mute.set_kind(vol_kind(self.main))

    def open_above(self, btn):
        self.sync()
        g = btn.mapToGlobal(QPoint(btn.width() // 2, 0))
        self.move(g.x() - self.width() // 2, g.y() - self.height() - 4)
        self.show()

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if d:
            self.main.vol.setValue(max(0, min(100, self.main.vol.value() + (5 if d > 0 else -5))))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(255, 255, 255, 40))
        p.setBrush(QColor(22, 22, 28, 245))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 16, 16)


def vol_kind(main):
    x = main.vol.value()
    try:
        if main.audio.isMuted():
            return "vol0"
    except Exception:
        pass
    return "vol0" if x == 0 else ("vol1" if x < 34 else "vol2" if x < 67 else "vol3")


class _NoCompact:
    """El reproductor del editor no tiene ventanita «solo la portada» (eso es del modo reproductor)."""
    class wave:
        @staticmethod
        def set_levels(lv):
            pass

    def isVisible(self):
        return False

    def hide(self):
        pass

    def track_changed(self):
        pass


class MiniPlayer(QWidget):
    """Diseño como el reproductor de la app del celular (portada en tarjeta, título, calidad, barra de avance,
    controles y barra de acciones), con el fondo que mezcla y difumina los colores de la portada."""
    BASE_W = 330
    EXTRA = 386   # alto que no es la portada (barra de arriba, textos, onda, controles, acciones)

    def __init__(self, main, inspect_file=None, tech_fn=None, read_fn=None, exts=None, folder_img_fn=None, parent=None):
        self.embedded = parent is not None   # dentro del editor (panel de la derecha) o ventanita aparte
        if self.embedded:
            super().__init__(parent)
        else:
            super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.m = 0 if self.embedded else M
        self.main, self.inspect_file, self.tech_fn = main, inspect_file, tech_fn
        self.read_fn, self.folder_img_fn = read_fn, folder_img_fn
        self.exts = set(exts or {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".mp4"})
        if not self.embedded:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setWindowTitle("Music Manager")
            try:
                self.setWindowIcon(main.windowIcon())
            except Exception:
                pass
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.path, self.img = None, None
        self.col, self.col2 = pick_colors(None)
        self.blur, self._bg, self._bg_key = None, None, None
        self.noise = make_noise()
        self.lrc, self.lrc_idx, self.plain = [], -1, ""
        self._lyr_w, self._lyr_path, self._lyr_hit = None, None, False   # búsqueda de letra del estado vacío (F1-24)
        self._press, self._moved, self._drag_off = None, False, None
        self.tech_text = ""
        self.top = bool(int(main.cfg.value("mini_top", 0) or 0))
        if self.top and not self.embedded:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

        if self.embedded:
            self.W, self.H = max(300, parent.width()), max(560, parent.height())
        else:
            scr = QGuiApplication.primaryScreen()
            ah = scr.availableGeometry().height() if scr is not None else 900
            self.W = max(270, min(self.BASE_W, ah - 2 * self.m - 8 - self.EXTRA + 52))
            self.H = self.W - 52 + self.EXTRA
            self.setFixedSize(self.W + 2 * self.m, self.H + 2 * self.m)
        self.calc_rects()
        cm = str(main.cfg.value("mini_cover2", "fit"))
        self.cover_mode = cm if cm in ("fit", "full", "card") else "fit"
        self.colb, self.colb2 = bottom_colors(None)
        self.blur2 = None

        v = QVBoxLayout(self)
        v.setContentsMargins(self.m + 12, self.m + 8, self.m + 12, self.m + 12)
        v.setSpacing(0)
        # ---- barra de arriba
        topw = QWidget()
        topw.setFixedHeight(46)
        th = QHBoxLayout(topw)
        th.setContentsMargins(0, 0, 0, 0)
        if self.embedded:   # en el editor: flecha para esconder el panel y botón para pasar al modo reproductor
            self.b_down = IconBtn("chevron_r", 36, pad=0.27)
            self.b_down.setToolTip(T("Cerrar el reproductor grande"))
            self.b_down.clicked.connect(lambda: self.parentWidget().close_panel())
            self.b_compact = IconBtn("mini", 34, pad=0.25)
            self.b_compact.setToolTip(T("Separar el reproductor en su propia ventana (el editor sigue abierto)"))
            self.b_compact.clicked.connect(lambda: self.main.enter_mini(True))
        else:
            self.b_down = PillBtn("arrow_l", T("Editor"))
            self.b_down.setToolTip(T("Volver al editor (Esc)"))
            self.b_down.clicked.connect(self.go_editor)
            self.b_compact = IconBtn("mini", 34, pad=0.25)
            self.b_compact.setToolTip(T("Solo la portada: ventanita pequeña con anterior, pausa y siguiente"))
            self.b_compact.clicked.connect(self.enter_compact)
        cap = QVBoxLayout()
        cap.setSpacing(0)
        self.cap1 = QLabel(T("REPRODUCIENDO"))
        self.cap1.setStyleSheet("QLabel { color: rgba(255,255,255,160); font-size: %dpx; letter-spacing: %dpx; "
                                "background: transparent; }" % ((11, 2) if self.embedded else (10, 1)))
        self.cap2 = QLabel("")
        self.cap2.setStyleSheet("QLabel { color: rgba(255,255,255,220); font-size: 12px; font-weight: 600; "
                                "background: transparent; }")
        for l in (self.cap1, self.cap2):
            l.setAlignment(Qt.AlignmentFlag.AlignCenter)
            l.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            l.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # si no cabe, se recorta (no se monta)
            cap.addWidget(l)
        if not self.embedded:
            self.cap1.hide()   # en la ventanita, arriba van los botones: queda solo «8 de 10»
        self.b_more = IconBtn("morev", 34, pad=0.25)
        self.b_more.setToolTip(T("Más opciones"))
        self.b_more.clicked.connect(lambda: self.show_menu(self.b_more.mapToGlobal(QPoint(0, self.b_more.height()))))
        right = [self.b_compact, self.b_more]
        if not self.embedded:   # ✕: cierra la ventana del reproductor y vuelve al editor
            self.b_x = IconBtn("close", 34, pad=0.30)
            self.b_x.setToolTip(T("Cerrar el reproductor y volver al editor"))
            self.b_x.clicked.connect(self.main.exit_mini)
            right.append(self.b_x)
        if self.embedded:   # en el panel: además, botón para dejar SOLO el reproductor (el editor se esconde)
            self.b_solo = IconBtn("expand", 34, pad=0.27)
            self.b_solo.setToolTip(T("Solo el reproductor: esconde el editor · Ctrl+M"))
            self.b_solo.clicked.connect(lambda: self.main.enter_mini(False))
            right.insert(0, self.b_solo)
        lw, rw = QWidget(), QWidget()
        for w_, items, al in ((lw, (self.b_down,), Qt.AlignmentFlag.AlignLeft), (rw, right, Qt.AlignmentFlag.AlignRight)):
            w_.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
            hl = QHBoxLayout(w_)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(2)
            for it_ in items:
                hl.addWidget(it_)
        th.addWidget(lw)
        th.addLayout(cap, 1)
        th.addWidget(rw)
        v.addWidget(topw)
        from PyQt6.QtWidgets import QSpacerItem
        self.cover_gap = QSpacerItem(0, 6 + self.S + 18, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        v.addItem(self.cover_gap)   # la portada se dibuja en el fondo (así no se redibuja a cada rato)
        # ---- título, artista y calidad
        self.title = QLabel("—")
        self.title.setStyleSheet("QLabel { color: white; font-size: 20px; font-weight: 800; background: transparent; }")
        self.sub = QLabel("")
        self.sub.setStyleSheet("QLabel { color: rgba(255,255,255,205); font-size: 14px; background: transparent; }")
        for l in (self.title, self.sub):
            l.setAlignment(Qt.AlignmentFlag.AlignCenter)
            l.setProperty("no_i18n", True)   # título y artista de la canción: no se traducen
            l.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        v.addWidget(self.title)
        v.addSpacing(2)
        v.addWidget(self.sub)
        v.addSpacing(8)
        self.quality = QualityRow()
        v.addWidget(self.quality)
        v.addSpacing(8)
        # ---- barra de avance (la onda) y tiempos
        self.wave = WaveSeek()
        self.wave.seek.connect(self.do_seek)
        v.addWidget(self.wave)
        tr_ = QHBoxLayout()
        tr_.setContentsMargins(4, 0, 4, 0)
        self.t_pos, self.t_left = QLabel("0:00"), QLabel("-0:00")
        for l in (self.t_pos, self.t_left):
            l.setStyleSheet("QLabel { color: rgba(255,255,255,190); font-size: 12px; background: transparent; }")
        self.b_vol = IconBtn("vol2", 26, pad=0.20)
        self.b_vol.setToolTip(T("Volumen (clic: barrita · rueda del ratón: subir / bajar)"))
        self.volpop = VolPopup(main)
        self.b_vol.clicked.connect(lambda: self.volpop.open_above(self.b_vol))
        main.vol.valueChanged.connect(lambda _x: self.b_vol.set_kind(vol_kind(self.main)))
        tr_.addWidget(self.t_pos)
        tr_.addStretch(1)
        tr_.addWidget(self.b_vol)
        tr_.addStretch(1)
        tr_.addWidget(self.t_left)
        v.addLayout(tr_)
        v.addSpacing(2)
        # ---- controles
        ctr = QHBoxLayout()
        ctr.setContentsMargins(0, 0, 0, 0)
        self.b_shuffle = IconBtn("shuffle", 42, pad=0.25)
        self.b_shuffle.setToolTip(T("Aleatorio"))
        self.b_shuffle.clicked.connect(self.toggle_shuffle)
        self.b_prev = IconBtn("prev", 54, pad=0.25)
        self.b_prev.setToolTip(T("Anterior"))
        self.b_prev.clicked.connect(lambda: self.main.step_play(-1))
        self.b_play = IconBtn("play", 88, "white", 0.27)
        self.b_play.setToolTip(T("Reproducir / pausa (Espacio)"))
        self.b_play.clicked.connect(self.main.toggle_play)
        self.b_next = IconBtn("next", 54, pad=0.25)
        self.b_next.setToolTip(T("Siguiente"))
        self.b_next.clicked.connect(lambda: self.main.step_play(1))
        self.b_repeat = IconBtn("loop", 42, pad=0.25)
        self.b_repeat.setToolTip(T("Repetir: no / todas / una"))
        self.b_repeat.clicked.connect(self.cycle_repeat)
        for i, b in enumerate((self.b_shuffle, self.b_prev, self.b_play, self.b_next, self.b_repeat)):
            if i:
                ctr.addStretch(1)
            ctr.addWidget(b)
        v.addLayout(ctr)
        v.addStretch(1)
        # ---- barra de acciones
        self.bar = ActionBar()
        self.bar.setFixedHeight(56)
        bh = QHBoxLayout(self.bar)
        bh.setContentsMargins(6, 3, 6, 3)
        bh.setSpacing(0)
        self.a_queue = ActionBtn("queue", T("Cola"))
        self.a_queue.setToolTip(T("Todas las canciones, carpetas, artistas y géneros"))
        self.a_queue.clicked.connect(self.toggle_library)
        self.a_lyr = ActionBtn("mic", T("Letra"))
        self.a_lyr.setToolTip(T("Letra de la canción (L)"))
        self.a_lyr.clicked.connect(self.toggle_lyrics)
        self.a_fx = ActionBtn("eqbars", T("Ajustes"))
        self.a_fx.setToolTip(T("Ajustes de la canción: graves, agudos, tempo, tono, velocidad, bucle, eco…"))
        self.a_fx.clicked.connect(self.main.open_fx)
        self.a_edit = ActionBtn("edit", T("Editar"))
        self.a_edit.setToolTip(T("Editar los datos y la portada de esta canción en el editor"))
        self.a_edit.clicked.connect(self.edit_song)
        self.a_q = ActionBtn("wave", T("Calidad"))
        self.a_q.setToolTip(T("Espectrograma y análisis de calidad de esta canción"))
        self.a_q.clicked.connect(self.quality_song)
        for i, b in enumerate((self.a_queue, self.a_lyr, self.a_fx, self.a_edit, self.a_q)):
            if i:
                bh.addStretch(1)
            bh.addWidget(b)
        v.addWidget(self.bar)

        # ---- letra encima de la portada
        self.panel = Panel(self)
        self.panel.setGeometry(self.cover_rect.toRect())
        pv = QVBoxLayout(self.panel)
        pv.setContentsMargins(14, 10, 8, 10)
        pv.setSpacing(4)
        self.p_head = QLabel(T("LETRA"))
        self.p_head.setStyleSheet("QLabel { color: rgba(255,255,255,165); font-size: 10px; font-weight: 800; "
                                  "letter-spacing: 1px; background: transparent; }")
        pv.addWidget(self.p_head)
        self.lyr = QTextBrowser()
        self.lyr.setProperty("no_i18n", True)   # la letra de la canción
        self.lyr.setOpenLinks(False)
        self.lyr.setFrameShape(QFrame.Shape.NoFrame)
        self.lyr.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.lyr.setStyleSheet("QTextBrowser { background: transparent; color: rgba(255,255,255,175); font-size: 14px; "
                               "border: none; }")
        pv.addWidget(self.lyr, 1)
        # F1-24: estado vacío centrado (icono + texto + botón «Buscar letra») en lugar de una frase suelta arriba
        self.lyr_empty = QWidget()
        ev = QVBoxLayout(self.lyr_empty)
        ev.setContentsMargins(8, 0, 14, 0)
        ev.setSpacing(10)
        ev.addStretch(1)
        self.lyr_icon = GlyphIcon("mic", 32, 120)
        ev.addWidget(self.lyr_icon, 0, Qt.AlignmentFlag.AlignHCenter)
        self.lyr_msg = QLabel(T("Esta canción no tiene letra."))
        self.lyr_msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lyr_msg.setWordWrap(True)
        self.lyr_msg.setStyleSheet("QLabel { color: rgba(255,255,255,200); font-size: 13px; background: transparent; }")
        ev.addWidget(self.lyr_msg)
        self.b_find_lyr = QPushButton(T("Buscar letra"))
        self.b_find_lyr.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_find_lyr.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.b_find_lyr.setFixedHeight(30)
        self.b_find_lyr.setToolTip(T("Buscar la letra de esta canción en internet (LRCLIB, NetEase y lyrics.ovh)"))
        self.b_find_lyr.setStyleSheet(
            "QPushButton { color: white; background: rgba(255,255,255,40); border: 1px solid transparent; "
            "border-radius: 14px; padding: 0 16px; font-size: 12px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,255,255,62); }"
            "QPushButton:pressed { background: rgba(255,255,255,30); }")
        self.b_find_lyr.clicked.connect(self.find_lyrics)
        ev.addWidget(self.b_find_lyr, 0, Qt.AlignmentFlag.AlignHCenter)
        ev.addStretch(1)
        pv.addWidget(self.lyr_empty, 1)
        self.lyr_empty.hide()
        self.panel.hide()

        self.apply_cover_mode()

        # ---- biblioteca («Cola»): ocupa todo menos la barra de acciones
        self.lib = LibraryPage(self)
        self.lib.setGeometry(self.m, self.m, self.W, self.H - 12 - 56 - 8)
        self.lib.hide()

        # «solo la portada»: ventanita pequeña que se puede agrandar (solo en la ventanita aparte)
        self.compact = _NoCompact() if self.embedded else CompactPlayer(self)
        if not self.embedded:
            # si se cierra el editor con el reproductor separado abierto, el reproductor también se cierra (antes
            # quedaba vivo y al cerrarlo volvía a mostrar el editor a medio cerrar)
            main.installEventFilter(self)

        self._save_pos = QTimer(self)
        self._save_pos.setSingleShot(True)
        self._save_pos.setInterval(400)
        self._save_pos.timeout.connect(lambda: self.main.cfg.setValue("mini_pos", f"{self.x()},{self.y()}"))
        self._toast = QTimer(self)
        self._toast.setSingleShot(True)
        self._toast.timeout.connect(self.update_caption)

        pl = main.player
        if pl is not None:
            pl.positionChanged.connect(self.on_pos)
            pl.durationChanged.connect(self.on_dur)
            pl.playbackStateChanged.connect(self.on_state)

    # ------------------------------------------------------------ medidas
    def calc_rects(self):
        m = self.m
        self.S = max(110, min(self.W - 52, self.H - self.EXTRA))   # lado de la portada (según el alto disponible)
        self.cover_rect = QRectF(m + (self.W - self.S) / 2, m + 8 + 46 + 6, self.S, self.S)
        # portada grande: ocupa todo el ancho y llega hasta debajo del título (título y artista van encima)
        self.full_rect = QRectF(m, m, self.W, 8 + 46 + 6 + self.S + 18 + 84)
        # portada entera a todo el ancho (si no hay alto suficiente, se recorta un poco arriba y abajo)
        self.fit_rect = QRectF(m, m, self.W, min(self.W, self.S + 78 + 70))

    def resizeEvent(self, e):
        if self.embedded and (self.width(), self.height()) != (self.W, self.H) and self.width() > 50:
            self.W, self.H = self.width(), self.height()
            self.calc_rects()
            self.cover_gap.changeSize(0, 6 + self.S + 18, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            self.layout().invalidate()
            self.panel.setGeometry(self.cover_rect.toRect())
            self.lib.setGeometry(0, 0, self.W, self.H - 12 - 56 - 8)
            self._bg_key = None
            if self.path:
                wmax = self.W - 40
                t = self.title.toolTip() or self.title.text()
                self.title.setText(self.title.fontMetrics().elidedText(t, Qt.TextElideMode.ElideRight, wmax))
        super().resizeEvent(e)

    # ------------------------------------------------------------ ventanita «solo la portada»
    def in_use(self):
        return self.isVisible() or self.compact.isVisible()

    def open_window(self):
        """Abre el modo reproductor como se dejó la última vez: completo o solo la portada."""
        self.sync_mode()
        if int(self.main.cfg.value("mini_compact", 0) or 0):
            self.enter_compact()
        else:
            self.show()
            self.raise_()
            self.activateWindow()
            self.setFocus()

    def enter_compact(self):
        self.main.cfg.setValue("mini_compact", 1)
        self.compact.open_near(self.frameGeometry())
        self.hide()

    def leave_compact(self):
        self.main.cfg.setValue("mini_compact", 0)
        self.compact.hide()
        self.track_changed(self.path)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def leave(self):
        self.compact.hide()
        self.hide()

    # ------------------------------------------------------------ colocar en pantalla
    def place_initial(self, main_geo):
        pos = None
        try:
            x, y = (int(t) for t in str(self.main.cfg.value("mini_pos", "") or "").split(","))
            pos = QPoint(x, y)
        except (ValueError, TypeError):
            pos = None
        scr = QGuiApplication.screenAt(pos + QPoint(self.width() // 2, 40)) if pos is not None else None
        if scr is None:   # primera vez (o la pantalla ya no está): a la derecha de donde estaba el editor
            scr = QGuiApplication.screenAt(main_geo.center()) or QGuiApplication.primaryScreen()
            pos = QPoint(main_geo.right() - self.width() - 10, main_geo.top() + (main_geo.height() - self.height()) // 2)
        ag = scr.availableGeometry()
        x = min(max(pos.x(), ag.left() - self.m), ag.right() - self.width() + self.m)
        y = min(max(pos.y(), ag.top() - self.m), ag.bottom() - self.height() + self.m)
        self.move(x, y)

    def moveEvent(self, e):
        if self.isVisible():
            self._save_pos.start()
        super().moveEvent(e)

    def set_top(self, on):
        self.top = bool(on)
        self.main.cfg.setValue("mini_top", 1 if self.top else 0)
        vis, pos = self.isVisible(), self.pos()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.top)
        if vis:
            self.move(pos)
            self.show()
        cvis, cg = self.compact.isVisible(), self.compact.geometry()
        self.compact.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.top)
        if cvis:
            self.compact.setGeometry(cg)
            self.compact.show()

    # ------------------------------------------------------------ portada normal o grande difuminada
    def set_cover_mode(self, mode):
        self.cover_mode = mode if mode in ("fit", "full", "card") else "fit"
        self.main.cfg.setValue("mini_cover2", self.cover_mode)
        self.apply_cover_mode()
        self.track_changed(self.path)
        for other in (getattr(self.main, "mini", None), getattr(getattr(self.main, "mobile", None), "inner", None)):
            if other is not None and other is not self and other.cover_mode != self.cover_mode:
                other.cover_mode = self.cover_mode   # el del editor y la ventanita usan el mismo estilo
                other.apply_cover_mode()

    def apply_cover_mode(self):
        full = self.cover_mode == "full"
        al = (Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter) if full else Qt.AlignmentFlag.AlignCenter
        for l in (self.title, self.sub):
            l.setAlignment(al)
            l.setContentsMargins(6 if full else 0, 0, 0, 0)
        self.title.setStyleSheet("QLabel { color: white; font-size: %dpx; font-weight: 800; background: transparent; }"
                                 % (23 if full else 20))
        self.quality.left = full
        self.quality.setContentsMargins(0, 0, 0, 0)
        self.quality.update()
        self._bg_key = None
        self.update()

    def art_rect(self):
        return {"full": self.full_rect, "fit": self.fit_rect}.get(self.cover_mode, self.cover_rect)

    # ------------------------------------------------------------ fondo (se dibuja una vez por canción)
    def card(self):
        return QRectF(self.m, self.m, self.W, self.H)

    def border_path(self, r):
        bp = QPainterPath()
        if not self.embedded:
            bp.addRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
        return bp

    def bg_pixmap(self):
        """Sombra, degradado con los colores de la portada, la portada muy difuminada que se mezcla con el fondo,
        grano y la portada nítida en su tarjeta. Todo en una imagen: al repintar solo se copia el trozo necesario."""
        dpr = self.devicePixelRatioF()
        key = (id(self.img), self.W, self.H, dpr, self.cover_mode)
        if self._bg_key == key and self._bg is not None:
            return self._bg
        pm = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = self.card()
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(self.m, 0, -1):   # sombra suave alrededor de la ventanita
            p.setBrush(QColor(0, 0, 0, 7))
            p.drawRoundedRect(r.adjusted(-i * 0.8, -i * 0.5, i * 0.8, i * 1.0), RADIUS + i, RADIUS + i)
        path = QPainterPath()
        if self.embedded:   # pegado al borde derecho del editor: solo se redondea el lado izquierdo
            path.addRoundedRect(QRectF(r.left(), r.top(), r.width() + 40, r.height()), 20, 20)
        else:
            path.addRoundedRect(r, RADIUS, RADIUS)
        p.setClipPath(path)
        if self.cover_mode == "fit":
            self.paint_fit_cover(p, r, dpr)
            p.setClipping(False)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QColor(255, 255, 255, 22))
            p.drawPath(self.border_path(r))
            p.end()
            self._bg, self._bg_key = pm, key
            return pm
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        g.setColorAt(0.0, self.col)
        g.setColorAt(0.48, self.col2)
        g.setColorAt(1.0, QColor(14, 14, 20))
        p.fillRect(r, QBrush(g))
        if self.blur is not None:   # la portada enorme y difuminada, que se desvanece hacia abajo (la «mezcla»)
            lay = QPixmap(pm.size())
            lay.setDevicePixelRatio(dpr)
            lay.fill(Qt.GlobalColor.transparent)
            q = QPainter(lay)
            q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            q.drawPixmap(QRectF(r.left() - 40, r.top() - 30, r.width() + 80, r.height() * 0.95), self.blur,
                         QRectF(self.blur.rect()))
            q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            fade = QLinearGradient(0, r.top(), 0, r.top() + r.height() * 0.78)
            fade.setColorAt(0.0, QColor(0, 0, 0, 255))
            fade.setColorAt(0.45, QColor(0, 0, 0, 200))
            fade.setColorAt(1.0, QColor(0, 0, 0, 0))
            q.fillRect(QRectF(0, 0, self.width(), self.height()), QBrush(fade))
            q.end()
            p.setOpacity(0.62)
            p.drawPixmap(0, 0, lay)
            p.setOpacity(1.0)
        g2 = QLinearGradient(0, r.top(), 0, r.bottom())   # un poco más oscuro arriba y abajo: el texto se lee bien
        g2.setColorAt(0.0, QColor(0, 0, 0, 70))
        g2.setColorAt(0.25, QColor(0, 0, 0, 10))
        g2.setColorAt(0.6, QColor(0, 0, 0, 30))
        g2.setColorAt(1.0, QColor(0, 0, 0, 110))
        p.fillRect(r, QBrush(g2))
        p.setOpacity(0.045)   # grano
        p.drawTiledPixmap(r.toRect(), self.noise)
        p.setOpacity(1.0)
        if self.cover_mode == "full":
            self.paint_full_cover(p, r, dpr)
            p.setClipping(False)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QColor(255, 255, 255, 22))
            p.drawPath(self.border_path(r))
            p.end()
            self._bg, self._bg_key = pm, key
            return pm
        # portada en su tarjeta, con sombra
        cr = self.cover_rect
        for i in range(14, 0, -1):
            p.setBrush(QColor(0, 0, 0, 9))
            p.drawRoundedRect(cr.adjusted(-i * 0.7, -i * 0.3, i * 0.7, i * 1.1), 18 + i, 18 + i)
        cp = QPainterPath()
        cp.addRoundedRect(cr, 18, 18)
        p.save()
        p.setClipPath(cp)
        if self.img is not None:
            sc = self.img.scaled(int(cr.width() * dpr), int(cr.height() * dpr), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                 Qt.TransformationMode.SmoothTransformation)
            sx, sy = (sc.width() - cr.width() * dpr) / 2, (sc.height() - cr.height() * dpr) / 2
            p.drawImage(cr, sc, QRectF(sx, sy, cr.width() * dpr, cr.height() * dpr))
        else:
            rg = QRadialGradient(QPointF(cr.left() + cr.width() * 0.35, cr.top() + cr.height() * 0.3), cr.width())
            rg.setColorAt(0, QColor(70, 62, 100))
            rg.setColorAt(1, QColor(34, 34, 46))
            p.fillRect(cr, QBrush(rg))
            icons.draw_glyph(p, "note", cr.adjusted(cr.width() * 0.33, cr.height() * 0.33, -cr.width() * 0.33,
                                                    -cr.height() * 0.33), QColor(255, 255, 255, 80))
        p.restore()
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QColor(255, 255, 255, 22))
        p.drawPath(self.border_path(r))
        p.end()
        self._bg, self._bg_key = pm, key
        return pm

    def masked(self, size, dpr, draw, stops):
        """Dibuja algo en una capa y lo va volviendo transparente hacia abajo según `stops` [(pos, alfa)]."""
        lay = QPixmap(int(size.width() * dpr), int(size.height() * dpr))
        lay.setDevicePixelRatio(dpr)
        lay.fill(Qt.GlobalColor.transparent)
        q = QPainter(lay)
        q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw(q)
        q.resetTransform()
        q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        g = QLinearGradient(0, 0, 0, size.height())
        for pos, a in stops:
            g.setColorAt(pos, QColor(0, 0, 0, a))
        q.fillRect(QRectF(0, 0, size.width(), size.height()), QBrush(g))
        q.end()
        return lay

    def paint_fit_cover(self, p, r, dpr):
        """Portada entera, adaptada al ancho (sin recortarla ni estirarla), que se difumina hacia abajo y se funde
        con un fondo del mismo color que su parte de abajo."""
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        g.setColorAt(0.0, self.colb)
        g.setColorAt(0.52, self.colb)
        g.setColorAt(0.80, self.colb2)
        g.setColorAt(1.0, QColor(14, 14, 20))
        p.fillRect(r, QBrush(g))
        fr = self.fit_rect

        def draw(q):
            if self.img is not None:
                if abs(fr.width() - fr.height()) < 2:
                    sc = self.img.scaled(int(fr.width() * dpr), int(fr.height() * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation)
                    w_, h_ = sc.width() / dpr, sc.height() / dpr
                    q.drawImage(QRectF((fr.width() - w_) / 2, 0, w_, h_), sc)   # si no es cuadrada, se ve entera igual
                else:   # poco alto (panel del editor en pantallas bajas): a todo el ancho, recortando arriba y abajo
                    sc = self.img.scaled(int(fr.width() * dpr), int(fr.height() * dpr),
                                         Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
                    sx, sy = (sc.width() - fr.width() * dpr) / 2, (sc.height() - fr.height() * dpr) / 2
                    q.drawImage(QRectF(0, 0, fr.width(), fr.height()), sc, QRectF(sx, sy, fr.width() * dpr, fr.height() * dpr))
            else:
                rg = QRadialGradient(QPointF(fr.width() * 0.4, fr.height() * 0.35), fr.width() * 0.8)
                rg.setColorAt(0, QColor(96, 82, 150))
                rg.setColorAt(1, QColor(46, 38, 72))
                q.fillRect(QRectF(0, 0, fr.width(), fr.height()), QBrush(rg))
                icons.draw_glyph(q, "note", QRectF(fr.width() * 0.34, fr.height() * 0.26, fr.width() * 0.32, fr.width() * 0.32),
                                 QColor(255, 255, 255, 90))
        lay = self.masked(fr.size(), dpr, draw, [(0.0, 255), (0.56, 255), (0.80, 120), (1.0, 0)])
        p.drawPixmap(fr.topLeft(), lay)
        top = QLinearGradient(0, fr.top(), 0, fr.top() + 90)   # sombra arriba: se leen los botones sobre portadas claras
        top.setColorAt(0, QColor(0, 0, 0, 125))
        top.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(fr.left(), fr.top(), fr.width(), 90), QBrush(top))
        p.setOpacity(0.045)
        p.drawTiledPixmap(r.toRect(), self.noise)
        p.setOpacity(1.0)

    def paint_full_cover(self, p, r, dpr):
        """Portada grande: nítida arriba, cada vez más difuminada hacia abajo y fundida con el fondo (como en la
        imagen de ejemplo); encima, sombras suaves para que se lean la barra de arriba y el título."""
        fr = self.full_rect
        ext = QRectF(fr.left(), fr.top(), fr.width(), fr.height() * 1.28)   # la parte difuminada baja un poco más
        if self.img is None:
            rg = QRadialGradient(QPointF(fr.left() + fr.width() * 0.35, fr.top() + fr.height() * 0.3), fr.width())
            rg.setColorAt(0, QColor(70, 62, 100))
            rg.setColorAt(1, QColor(34, 34, 46))
            lay = self.masked(ext.size(), dpr, lambda q: (q.fillRect(QRectF(0, 0, ext.width(), fr.height()), QBrush(rg)),
                              icons.draw_glyph(q, "note", QRectF(fr.width() * 0.34, fr.height() * 0.2, fr.width() * 0.32,
                                                                   fr.width() * 0.32), QColor(255, 255, 255, 70))),
                              [(0.0, 255), (0.55, 255), (0.78, 0), (1.0, 0)])
            p.drawPixmap(ext.topLeft(), lay)
        else:
            def crop(q, rect, img):
                sc = img.scaled(int(rect.width() * dpr), int(rect.height() * dpr),
                                Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
                sx, sy = (sc.width() - rect.width() * dpr) / 2, (sc.height() - rect.height() * dpr) / 2
                q.drawImage(rect, sc, QRectF(sx, sy, rect.width() * dpr, rect.height() * dpr))
            soft = self.blur2.toImage() if self.blur2 is not None else self.img
            # 1) la versión difuminada, más larga, que se desvanece en el fondo
            lay = self.masked(ext.size(), dpr, lambda q: crop(q, QRectF(0, 0, ext.width(), ext.height()), soft),
                              [(0.0, 255), (0.62, 255), (0.86, 90), (1.0, 0)])
            p.drawPixmap(ext.topLeft(), lay)
            # 2) la nítida encima, que se va borrando: abajo queda la difuminada (la «difuminación»)
            lay2 = self.masked(fr.size(), dpr, lambda q: crop(q, QRectF(0, 0, fr.width(), fr.height()), self.img),
                               [(0.0, 255), (0.50, 255), (0.80, 40), (1.0, 0)])
            p.drawPixmap(fr.topLeft(), lay2)
        top = QLinearGradient(0, fr.top(), 0, fr.top() + 110)   # sombra arriba (barra de «REPRODUCIENDO»)
        top.setColorAt(0, QColor(0, 0, 0, 130))
        top.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(fr.left(), fr.top(), fr.width(), 110), QBrush(top))
        bot = QLinearGradient(0, fr.top() + fr.height() * 0.5, 0, ext.bottom())   # sombra abajo (título)
        bot.setColorAt(0, QColor(0, 0, 0, 0))
        bot.setColorAt(0.55, QColor(0, 0, 0, 95))
        bot.setColorAt(1, QColor(0, 0, 0, 40))
        p.fillRect(QRectF(fr.left(), fr.top() + fr.height() * 0.5, fr.width(), ext.bottom() - fr.top() - fr.height() * 0.5),
                   QBrush(bot))
        p.setOpacity(0.045)   # grano encima de todo, como en la foto
        p.drawTiledPixmap(r.toRect(), self.noise)
        p.setOpacity(1.0)

    def paintEvent(self, e):
        p = QPainter(self)
        if not self.embedded:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        dpr = self.devicePixelRatioF()
        r = QRectF(e.rect())
        p.drawPixmap(r, self.bg_pixmap(), QRectF(r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr))

    # ------------------------------------------------------------ canción
    def set_cover(self, img):
        self.img = img if img is not None and not img.isNull() else None
        self.col, self.col2 = pick_colors(self.img)
        self.colb, self.colb2 = bottom_colors(self.img)
        if self.img is not None:
            tiny = self.img.scaled(8, 8, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            mid = tiny.scaled(40, 40, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self.blur = QPixmap.fromImage(mid.scaled(240, 240, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                     Qt.TransformationMode.SmoothTransformation))
            sm = self.img.scaled(18, 18, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            sm = sm.scaled(54, 54, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self.blur2 = QPixmap.fromImage(sm.scaled(360, 360, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                     Qt.TransformationMode.SmoothTransformation))
        else:
            self.blur = self.blur2 = None
        self.b_play.glow = QColor(self.col).lighter(150)
        self._bg_key = None

    def track_changed(self, path):
        self.path = path
        m = self.main
        if not path:
            self.title.setText(T("Nada sonando"))
            self.sub.setText(T("Toca «Cola» para elegir una canción"))
            self.set_cover(None)
            self.quality.set("", "", 5)
            self.wave.set_levels([])
            self.set_idle(True)
            self.update_caption()
            self.sync_all()
            self.update()
            self.compact.track_changed()
            return
        title = m.val(path, "title") or os.path.splitext(os.path.basename(path))[0]
        artist = m.val(path, "artist") or T("Artista desconocido")
        wmax = self.W - 40
        self.title.setText(self.title.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, wmax))
        self.title.setToolTip(title)
        self.sub.setText(self.sub.fontMetrics().elidedText(artist, Qt.TextElideMode.ElideRight, wmax))
        album = m.val(path, "album")
        self.sub.setToolTip(" - ".join(x for x in (artist, album) if x))
        data = None
        try:
            data = m.cover_data_of(path)
        except Exception:
            pass
        self.set_cover(QImage.fromData(data) if data else None)
        info = {}
        try:
            info = self.tech_fn(path) if self.tech_fn else {}
        except Exception:
            info = {}
        self.quality.set(*quality_of(info))
        try:
            pend = m.pending.get(path, {})
            text = pend.get("lyrics")
            if text is None:
                text = (self.inspect_file(path) if self.inspect_file else {}).get("lyrics", "")
        except Exception:
            text = ""
        self.lrc, self.plain = parse_lyrics(text or "")
        self.lrc_idx = -1
        if self.panel.isVisible():
            self.render_lyrics()
        viz = getattr(m, "viz", None)
        arr = getattr(viz, "data", None)
        lv = envelope(arr) if arr is not None else []
        self.wave.set_levels(lv or placeholder_wave(path))
        self.set_idle(False)
        self.update_caption()
        self.sync_all()
        self.lib.list.viewport().update()
        self.lib.strip.update_now()
        self.update()
        self.compact.track_changed()

    def set_idle(self, on):
        """F1-23: sin canción la onda queda plana y tenue, los tiempos en «–:–» y los controles secundarios apagados."""
        self.wave.set_empty(on)
        for b in (self.b_shuffle, self.b_prev, self.b_next, self.b_repeat):
            b.set_dim(on)
        if on:
            self.t_pos.setText(IDLE_T)
            self.t_left.setText(IDLE_T)
            self.lrc, self.lrc_idx, self.plain = [], -1, ""   # no dejar la letra de la canción anterior
        elif self.t_pos.text() == IDLE_T:   # vuelve a haber canción: hasta que llegue la duración real
            self.t_pos.setText("0:00")
            self.t_left.setText("-0:00")
        if self.panel.isVisible():
            self.render_lyrics()

    def update_caption(self):
        """«1483 de 3786»: qué número es la canción en la lista que se está recorriendo."""
        self.cap1.setText(T("REPRODUCIENDO"))
        txt = ""
        try:
            seq, _ = self.main.play_seq()
            if self.path in seq:
                import i18n
                word = {"en": "of", "ru": "из"}.get(getattr(i18n, "CUR", "es"), "de")
                txt = f"{seq.index(self.path) + 1} {word} {len(seq)}"
        except Exception:
            pass
        self.cap2.setText(txt)

    def set_viz(self, path, arr):
        """Llega el análisis del audio de la canción que suena: la onda pasa a ser la real."""
        if path == self.path and arr is not None:
            lv = envelope(arr)
            if lv:
                self.wave.set_levels(lv)
                self.compact.wave.set_levels(lv)

    def toast(self, text):
        """Mensaje cortito arriba (volumen, aleatorio…) en lugar del «1483 de 3786»."""
        self.cap2.setText(text)
        self._toast.start(1400)

    # ------------------------------------------------------------ letra
    def toggle_lyrics(self):
        if self.lib.isVisible():
            self.close_library()
        on = not self.panel.isVisible()
        self.panel.setVisible(on)
        self.a_lyr.set_active(on)
        if on:
            self.render_lyrics()
            self.panel.raise_()

    def render_lyrics(self):
        if self.lrc:
            rows = []
            for i, (_, w) in enumerate(self.lrc):
                if i == self.lrc_idx:
                    rows.append(f"<p id='cur' style='color:white; font-size:17px; font-weight:800; margin:9px 0'>"
                                f"{html.escape(w) or '♪'}</p>")
                else:
                    rows.append(f"<p style='margin:9px 0'>{html.escape(w) or '♪'}</p>")
            self.lyr.setHtml("<div style='text-align:center'>" + "".join(rows) + "</div>")
            if self.lrc_idx >= 0:
                self.lyr.scrollToAnchor("cur")
                sb = self.lyr.verticalScrollBar()
                sb.setValue(max(0, sb.value() - self.lyr.height() // 3))
        elif self.plain:
            self.lyr.setHtml("<div style='text-align:center; line-height:150%'>"
                             + html.escape(self.plain).replace("\n", "<br>") + "</div>")
        else:   # F1-24: estado vacío centrado
            self.lyr.clear()
            self.lyr.hide()
            self.lyr_msg.setText(T("Esta canción no tiene letra.") if self.path else T("Nada sonando"))
            self.b_find_lyr.setVisible(bool(self.path) and hasattr(self.main, "pending"))
            busy = False
            try:
                busy = self._lyr_w is not None and self._lyr_w.isRunning()
            except RuntimeError:
                pass
            self.b_find_lyr.setEnabled(not busy)
            self.b_find_lyr.setText(T("Buscando letra…") if busy else T("Buscar letra"))
            self.lyr_empty.show()
            return
        self.lyr_empty.hide()
        self.lyr.show()

    def find_lyrics(self):
        """«Buscar letra» del estado vacío: busca SOLO la letra de la canción que suena (no la que esté elegida en el
        editor), sin cuadros de mensaje. Si aparece, queda pendiente en naranja (sin guardar), como la del editor."""
        path = self.path
        m = self.main
        if not path or not hasattr(m, "pending"):
            return
        w = getattr(self, "_lyr_w", None)
        try:
            if w is not None and w.isRunning():   # ya hay una búsqueda en marcha
                self.toast(T("Buscando letra…"))
                return
        except RuntimeError:
            pass
        try:
            from workers import LrclibWorker
            val = getattr(m, "val", None)
            artist = val(path, "artist") if val else ""
            title = (val(path, "title") if val else "") or os.path.splitext(os.path.basename(path))[0]
            album = val(path, "album") if val else ""
            pl = getattr(m, "player", None)
            secs = int((pl.duration() if pl is not None else 0) or 0) // 1000
            synced = bool(int(m.cfg.value("prefer_synced", 1) or 0)) if hasattr(m, "cfg") else True
        except Exception:
            return
        w = LrclibWorker([(path, artist, title, album, secs)], synced)
        w.got.connect(self._lyrics_found)
        w.finished_all.connect(lambda p=path: self._lyrics_end(p, None))
        w.failed.connect(lambda _msg, p=path: self._lyrics_end(p, T("No se pudo conectar con los servicios de letras.")))
        self._lyr_w, self._lyr_path, self._lyr_hit = w, path, False
        self.b_find_lyr.setEnabled(False)
        self.b_find_lyr.setText(T("Buscando letra…"))
        w.start()

    def _lyrics_found(self, path, text):
        if not text:
            return
        self._lyr_hit = True
        m = self.main
        try:   # igual que lyrics_got del editor: pendiente (naranja) hasta que se pulse «Guardar»
            m.pending.setdefault(path, {})["lyrics"] = text
            m.mark_items()
            if len(m.cur_paths) == 1 and m.current_path() == path:
                m.show_current(path, 1)
            m.update_dirty()
        except Exception:
            pass
        if path != self.path:
            return
        self.lrc, self.plain = parse_lyrics(text)
        self.lrc_idx = -1
        self.toast(T("Letra encontrada (sin guardar)"))
        if self.panel.isVisible():
            self.render_lyrics()

    def _lyrics_end(self, path, err):
        self.b_find_lyr.setEnabled(True)
        self.b_find_lyr.setText(T("Buscar letra"))
        if self._lyr_hit or path != self.path or not self.lyr_empty.isVisible():
            return
        self.lyr_msg.setText(err or T("Ningún servicio (LRCLIB, NetEase, lyrics.ovh) tiene la letra de esta canción."))

    # ------------------------------------------------------------ biblioteca («Cola»)
    def toggle_library(self):
        if self.lib.isVisible():
            self.close_library()
        else:
            self.open_library()

    def open_library(self):
        if self.panel.isVisible():
            self.toggle_lyrics()
        self.lib.open_for()
        self.lib.show()
        self.lib.raise_()
        QTimer.singleShot(0, self.lib.focus_playing)   # se abre donde está la canción que suena
        self.a_queue.set_active(True)

    def close_library(self):
        self.lib.hide()
        self.a_queue.set_active(False)
        self.setFocus()

    def play_from_library(self, path, seq):
        m = self.main
        m.pl_active = False
        m.mini_seq = list(seq)   # «siguiente» y «anterior» recorren esta lista
        m.play_file(path)

    # ------------------------------------------------------------ acciones
    def go_editor(self):
        """Botón de arriba a la izquierda: con las dos ventanas abiertas esconde el editor (queda solo el
        reproductor); con el editor escondido lo vuelve a mostrar. El reproductor sigue abierto en los dos casos."""
        self.main.set_mini_detached(not getattr(self.main, "mini_detached", False))

    def show_editor(self):
        """Para «Editar» y «Calidad»: el editor a la vista y al frente, sin cerrar el reproductor."""
        m = self.main
        if not getattr(m, "mini_detached", False):
            m.set_mini_detached(True)
        if m.isMinimized():
            m.showNormal()
        m.raise_()
        m.activateWindow()

    def sync_mode(self):
        if self.embedded:
            return
        if getattr(self.main, "mini_detached", False):
            self.b_down.set_label("minus", T("Ocultar editor"))
            self.b_down.setToolTip(T("Esconde el editor: queda solo el reproductor"))
        else:
            self.b_down.set_label("arrow_l", T("Mostrar editor"))
            self.b_down.setToolTip(T("Vuelve a mostrar el editor (el reproductor sigue abierto) · Esc"))

    def edit_song(self):
        p = self.path
        if not self.embedded:
            self.show_editor()
        if p and os.path.isfile(p):
            self.main.go_to_folder(p)

    def quality_song(self):
        p = self.path
        if not self.embedded:
            self.show_editor()
        if p and os.path.isfile(p):
            self.main.go_to_folder(p)
            QTimer.singleShot(300, self.main.open_spectrum)

    def show_menu(self, gpos):
        m = QMenu(self)
        if self.embedded:
            m.addAction(T("Separar el reproductor (dos ventanas)"), lambda: self.main.enter_mini(True))
            m.addAction(T("Modo reproductor (solo el reproductor)"), lambda: self.main.enter_mini(False))
        else:
            if getattr(self.main, "mini_detached", False):
                m.addAction(T("Esconder el editor (solo el reproductor)"), lambda: self.main.set_mini_detached(False))
            else:
                m.addAction(T("Mostrar también el editor (dos ventanas)"), lambda: self.main.set_mini_detached(True))
            m.addAction(T("Cerrar el reproductor y volver al editor"), self.main.exit_mini)
            a = m.addAction(T("Siempre encima de las demás ventanas"))
            a.setCheckable(True)
            a.setChecked(self.top)
            a.triggered.connect(lambda on: self.set_top(on))
            m.addAction(T("Minimizar"), self.showMinimized)
            m.addSeparator()
            if self.compact.isVisible():
                m.addAction(T("Reproductor completo"), self.leave_compact)
            else:
                m.addAction(T("Solo la portada (ventanita pequeña)"), self.enter_compact)
        m.addSeparator()
        for mode, label in (("fit", T("Portada difuminada (entera)")), ("full", T("Portada difuminada extendida")),
                            ("card", T("Portada normal (tarjeta)"))):
            act = m.addAction(label)
            act.setCheckable(True)
            act.setChecked(self.cover_mode == mode)
            act.triggered.connect(lambda _on, md=mode: self.set_cover_mode(md))
        m.addSeparator()
        mute = False
        try:
            mute = self.main.audio.isMuted()
        except Exception:
            pass
        m.addAction(T("Quitar silencio") if mute else T("Silenciar"), self.main.toggle_mute)
        m.addAction(T(f"Volumen: {self.main.vol.value()} % (rueda del ratón)")).setEnabled(False)
        if not self.embedded:
            m.addSeparator()
            m.addAction(T("Cerrar el programa"), self.main.quit_from_mini)
        m.exec(gpos)

    # ------------------------------------------------------------ reproductor
    def on_pos(self, ms):
        if not self.isVisible():
            return
        if not self.path:   # F1-23: el reproductor puede quedarse con la posición de la última canción
            return
        pl = self.main.player
        dur = pl.duration() if pl is not None else 0
        self.wave.set_pos(ms, dur)
        a, b = fmt(ms), "-" + fmt(max(0, dur - ms))
        if a != self.t_pos.text():   # solo cuando cambia el segundo
            self.t_pos.setText(a)
            self.t_left.setText(b)
        if self.lrc:
            idx = -1
            for i, (t, _) in enumerate(self.lrc):
                if t <= ms + 150:
                    idx = i
                else:
                    break
            if idx != self.lrc_idx:
                self.lrc_idx = idx
                if self.panel.isVisible():
                    self.render_lyrics()

    def on_dur(self, ms):
        if not self.path:
            self.t_pos.setText(IDLE_T)
            self.t_left.setText(IDLE_T)
            return
        pl = self.main.player
        pos = pl.position() if pl is not None else 0
        self.wave.set_pos(pos, ms)
        self.t_pos.setText(fmt(pos))
        self.t_left.setText("-" + fmt(max(0, ms - pos)))

    def on_state(self, st):
        from PyQt6.QtMultimedia import QMediaPlayer
        self.b_play.set_kind("pause" if st == QMediaPlayer.PlaybackState.PlayingState else "play")
        if self.lib.isVisible():
            self.lib.strip.update_now()

    def sync_modes(self):
        self.b_shuffle.set_active(bool(self.main.shuffle))
        rep = self.main.repeat
        self.b_repeat.set_kind("loop1" if rep == "one" else "loop")
        self.b_repeat.set_active(rep != "off")

    def sync_all(self):
        pl = self.main.player
        if pl is not None:
            self.on_dur(pl.duration())
            self.on_state(pl.playbackState())
        self.sync_modes()
        self.b_vol.set_kind(vol_kind(self.main))

    def toggle_shuffle(self):
        self.main.set_shuffle(not self.main.shuffle)
        self.sync_modes()
        self.toast(T("Aleatorio: sí") if self.main.shuffle else T("Aleatorio: no"))

    def cycle_repeat(self):
        nxt = {"off": "all", "all": "one", "one": "off"}.get(self.main.repeat, "off")
        self.main.set_repeat(nxt)
        self.sync_modes()
        self.toast({"off": T("Repetir: desactivado"), "all": T("Repetir: todas"), "one": T("Repetir: esta canción")}[nxt])

    def do_seek(self, ms):
        pl = self.main.player
        if pl is not None:
            pl.setPosition(ms)

    def skip(self, d):
        pl = self.main.player
        if pl is not None and pl.duration() > 0:
            pl.setPosition(max(0, min(pl.duration() - 500, pl.position() + d)))

    def change_vol(self, d):
        vs = self.main.vol
        vs.setValue(max(0, min(100, vs.value() + d)))
        self.toast(T(f"Volumen {vs.value()} %"))

    # ------------------------------------------------------------ ratón y teclado
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and not self.embedded:
            self._press = e.globalPosition().toPoint()
            self._moved = False
            self._drag_off = None
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._press is None or not (e.buttons() & Qt.MouseButton.LeftButton):
            return
        gp = e.globalPosition().toPoint()
        if self._drag_off is not None:
            self.move(gp - self._drag_off)
            return
        if (gp - self._press).manhattanLength() > 5 and not self._moved:
            self._moved = True
            wh = self.windowHandle()
            if wh is not None and wh.startSystemMove():   # el sistema mueve la ventana (suave, con «snap» de Windows)
                self._press = None
                return
            self._drag_off = self._press - self.pos()   # por si el sistema no lo permite: se mueve a mano
            self.move(gp - self._drag_off)

    def mouseReleaseEvent(self, e):
        self._press, self._drag_off = None, None
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.art_rect().contains(e.position()) and not self.lib.isVisible():
            self.main.toggle_play()   # doble clic en la portada = reproducir / pausa (como en el celular)

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if d:
            self.change_vol(5 if d > 0 else -5)

    def keyPressEvent(self, e):
        if self.embedded:
            return super().keyPressEvent(e)
        k = e.key()
        if k == Qt.Key.Key_Space:
            self.main.toggle_play()
        elif k == Qt.Key.Key_Left:
            self.skip(-5000)
        elif k == Qt.Key.Key_Right:
            self.skip(5000)
        elif k == Qt.Key.Key_Up:
            self.change_vol(5)
        elif k == Qt.Key.Key_Down:
            self.change_vol(-5)
        elif k == Qt.Key.Key_Escape:
            if self.lib.isVisible():
                self.lib.go_back()
            elif self.panel.isVisible():
                self.toggle_lyrics()
            elif not getattr(self.main, "mini_detached", False):
                self.main.set_mini_detached(True)
        elif k == Qt.Key.Key_L:
            self.toggle_lyrics()
        else:
            super().keyPressEvent(e)

    def contextMenuEvent(self, e):
        self.show_menu(e.globalPos())

    def showEvent(self, e):
        self.sync_all()
        self.update_caption()
        super().showEvent(e)

    def eventFilter(self, obj, ev):
        if obj is self.main and ev.type() == QEvent.Type.Close:
            QTimer.singleShot(0, self._after_main_close)   # aún no se sabe si el cierre se acepta: se mira después
        return False

    def _after_main_close(self):
        m = self.main
        try:
            if m.isVisible():
                return   # el cierre se canceló
        except RuntimeError:
            pass
        if not self.in_use():
            return
        app_closing(m, True)
        # cerrar (no solo esconder): así Qt ve que ya no queda ninguna ventana abierta y el programa termina
        self.compact.close()
        self.close()

    def closeEvent(self, e):   # Alt+F4 o cerrar desde la barra de tareas: vuelve al editor
        if app_closing(self.main):
            e.accept()
            return
        e.ignore()
        self.main.exit_mini()

    def shutdown(self):
        """Al cerrar el programa: detiene los hilos de la biblioteca."""
        try:
            self.lib.shutdown()
        except Exception:
            pass
