"""Spelregels en hoezen voor Raad de plaat, los van het tekenen."""

import io
import random
import re
from dataclasses import dataclass

from PIL import Image, ImageFilter
from PySide6.QtGui import QImage

from display.record_picker import Record
from display.theme import accent_from_cover, blurred_backdrop

ROUNDS = 5
OPTIONS = 4
SECONDS = 24
# De laatste seconden is de hoes helemaal scherp.
SHARP_AT = 0.88
MAX_POINTS, MIN_POINTS = 100, 10

# Vervaging als deel van de hoesbreedte. Elke stap is ongeveer 0,7 keer de
# vorige, zodat overvloeien tussen twee stappen op echt scherpstellen lijkt.
BLUR_STEPS = (0.11, 0.08, 0.056, 0.04, 0.028, 0.02, 0.014, 0.01, 0.007, 0.005, 0.0035, 0.002, 0)


@dataclass(frozen=True)
class Question:
    record: Record
    options: tuple[Record, ...]


@dataclass(frozen=True)
class GuessCover:
    steps: list[QImage]
    backdrop: QImage
    accent: str


def artist_name(record: Record) -> str:
    """Discogs nummert artiesten met dezelfde naam, zoals "Queen (2)"."""
    return re.sub(r" \(\d+\)(?=,|$)", "", record.artist)


def playable(collection: list[Record]) -> list[Record]:
    """Elke plaat één keer, ook als je er twee persingen van hebt."""
    unique = {}
    for record in collection:
        url = record.large_cover_url
        if url.startswith("https://") and "spacer.gif" not in url:
            unique.setdefault((artist_name(record).casefold(), record.title.casefold()), record)
    return list(unique.values())


def make_questions(records: list[Record]) -> list[Question]:
    """Alle platen in willekeurige volgorde; wat overblijft is reserve bij een kapotte hoes."""
    questions = []
    for record in random.sample(records, len(records)):
        others = random.sample([other for other in records if other is not record], OPTIONS - 1)
        options = [record, *others]
        random.shuffle(options)
        questions.append(Question(record, tuple(options)))
    return questions


def points_at(progress: float) -> int:
    return round(MAX_POINTS - (MAX_POINTS - MIN_POINTS) * min(1.0, progress))


def blur_position(progress: float) -> float:
    """Plek in BLUR_STEPS; 2.5 is halverwege stap 2 en 3. Het begin blijft langer vaag."""
    return min(1.0, progress / SHARP_AT) ** 1.5 * (len(BLUR_STEPS) - 1)


def prepare_cover(data: bytes, side: int) -> GuessCover | None:
    """
    Maakt alle vervagingen vooraf, buiten het scherm om. Tijdens het spel
    hoeft de Pi dan alleen twee kant-en-klare plaatjes te laten overvloeien.
    """
    try:
        image = Image.open(io.BytesIO(data)).convert("RGB")
    except (OSError, ValueError):
        return None
    short = min(image.size)
    left, top = (image.width - short) // 2, (image.height - short) // 2
    image = image.crop((left, top, left + short, top + short))

    steps = []
    for blur in BLUR_STEPS:
        small = min(side, round(3 / blur)) if blur else side
        step = image.resize((small, small), Image.Resampling.LANCZOS)
        if blur:
            step = step.filter(ImageFilter.GaussianBlur(blur * small))
        if small != side:
            step = step.resize((side, side), Image.Resampling.BICUBIC)
        steps.append(
            QImage(step.tobytes(), side, side, side * 3, QImage.Format.Format_RGB888)
            .convertToFormat(QImage.Format.Format_RGB32)
        )
    return GuessCover(steps, blurred_backdrop(image), accent_from_cover(image))
