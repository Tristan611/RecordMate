"""Kleuren, lettertype en tekenhulpjes die alle schermen delen."""

import colorsys
import io
from pathlib import Path

from PIL import Image, ImageFilter
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
)

ACCENT = "#d7a47a"
INK = "#0c0a0b"
TEXT = "#fbf4ec"
MUTED = "#b9aca3"
BACKDROP_LIGHTNESS = 58

FONT_DIR = Path(__file__).parent / "fonts"
_family: str | None = None


def font(size: float, weight: QFont.Weight = QFont.Weight.Medium) -> QFont:
    global _family
    if _family is None:
        for path in sorted(FONT_DIR.glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(path))
        _family = "Manrope" if "Manrope" in QFontDatabase.families() else "Sans Serif"
    result = QFont(_family)
    result.setPixelSize(round(size))
    result.setWeight(weight)
    return result


def canvas(widget, width: float, height: float) -> QPixmap:
    """Doorzichtige pixmap in logische maten, scherp op elke schermschaal."""
    ratio = widget.devicePixelRatioF()
    pixmap = QPixmap(max(1, round(width * ratio)), max(1, round(height * ratio)))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    return pixmap


def smooth(painter: QPainter) -> None:
    painter.setRenderHints(
        QPainter.RenderHint.Antialiasing
        | QPainter.RenderHint.SmoothPixmapTransform
        | QPainter.RenderHint.TextAntialiasing
    )


def round_pen(color, width: float) -> QPen:
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    return pen


def draw_cropped(painter: QPainter, target: QRectF, pixmap: QPixmap) -> None:
    """Vul target volledig en snijd het teveel van de afbeelding af."""
    scale = min(pixmap.width() / target.width(), pixmap.height() / target.height())
    width, height = target.width() * scale, target.height() * scale
    source = QRectF(
        (pixmap.width() - width) / 2, (pixmap.height() - height) / 2, width, height
    )
    painter.drawPixmap(target, pixmap, source)


def fit_text(text: str, width: float, sizes, weight) -> tuple[QFont, str]:
    """Kies de grootste letter waarbij de tekst past, en kort hem anders in."""
    for size in sizes:
        chosen = font(size, weight)
        if QFontMetricsF(chosen).horizontalAdvance(text) <= width:
            return chosen, text
    return chosen, QFontMetricsF(chosen).elidedText(
        text, Qt.TextElideMode.ElideRight, width
    )


def accent_from_cover(image: Image.Image) -> str:
    """De meest sprekende kleur van de hoes, licht genoeg voor tekst."""
    small = image.resize((64, 64))
    colors = small.quantize(12).convert("RGB").getcolors(64 * 64) or []

    def score(entry):
        _, lightness, saturation = colorsys.rgb_to_hls(*(c / 255 for c in entry[1]))
        return entry[0] ** 0.5 * saturation * (1 - abs(2 * lightness - 1))

    best = max(colors, key=score, default=None)
    if best is None:
        return ACCENT
    hue, lightness, saturation = colorsys.rgb_to_hls(*(c / 255 for c in best[1]))
    if saturation * (1 - abs(2 * lightness - 1)) < 0.12:
        return ACCENT
    red, green, blue = colorsys.hls_to_rgb(
        hue, max(0.68, min(lightness, 0.8)), min(saturation, 0.85)
    )
    return QColor.fromRgbF(red, green, blue).name()


def blurred_backdrop(image: Image.Image) -> QImage:
    """Klein vervagen en daarna vergroten kost de Pi bijna niets."""
    blurred = image.resize((96, 96)).filter(ImageFilter.GaussianBlur(9))
    return QImage(
        blurred.tobytes(), 96, 96, 96 * 3, QImage.Format.Format_RGB888
    ).copy()


def read_cover(data: bytes) -> tuple[QPixmap, QImage, str] | None:
    """Hoes, sterk vervaagde achtergrond en accentkleur; None als het geen beeld is."""
    cover = QPixmap()
    if not cover.loadFromData(data):
        return None
    try:
        image = Image.open(io.BytesIO(data)).convert("RGB")
    except (OSError, ValueError):
        return None
    return cover, blurred_backdrop(image), accent_from_cover(image)


def paint_backdrop(painter: QPainter, rect: QRectF, image: QImage | None) -> None:
    """Achtergrond: de vervaagde hoes, of een warme donkere gloed."""
    painter.fillRect(rect, QColor(INK))
    if image is not None:
        draw_cropped(painter, rect, QPixmap.fromImage(image))
        # Een lichte hoes extra dempen, anders straalt het hele scherm in een donkere kamer.
        light = image.scaled(
            1, 1, mode=Qt.TransformationMode.SmoothTransformation
        ).pixelColor(0, 0).lightness()
        dim = min(0.82, max(0.45, 1 - BACKDROP_LIGHTNESS / max(light, 1)))
        painter.fillRect(rect, QColor(8, 6, 8, round(255 * dim)))
    else:
        for x, y, radius, color in (
            (0.12, 0.0, 0.75, "#4a2c1e"),
            (0.95, 1.0, 0.7, "#2a2338"),
        ):
            center = QPointF(rect.width() * x, rect.height() * y)
            glow = QRadialGradient(center, rect.width() * radius)
            edge = QColor(color)
            edge.setAlpha(0)
            glow.setColorAt(0, QColor(color))
            glow.setColorAt(1, edge)
            painter.fillRect(rect, glow)
    # Onderaan donkerder, zodat titel en knoppen altijd leesbaar zijn.
    shade = QLinearGradient(0, 0, 0, rect.height())
    shade.setColorAt(0, QColor(0, 0, 0, 40))
    shade.setColorAt(0.55, QColor(0, 0, 0, 50))
    shade.setColorAt(1, QColor(0, 0, 0, 190))
    painter.fillRect(rect, shade)
