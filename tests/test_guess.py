import io
from datetime import datetime
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication

from display import guess_game, guess_page
from display.guess_game import (
    ROUNDS,
    SECONDS,
    blur_position,
    make_questions,
    playable,
    points_at,
    prepare_cover,
)
from display.guess_page import GuessPage
from display.manager import RIGHT, DisplayManager
from display.record_picker import Record


def record(title, artist="Artiest", url=None):
    return Record(title=title, artist=artist,
                  large_cover_url=f"https://example.invalid/{title}" if url is None else url)


def picture() -> bytes:
    buffer = io.BytesIO()
    image = Image.effect_noise((300, 200), 90).convert("RGB")
    image.save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture
def page(monkeypatch):
    app = QApplication.instance() or QApplication([])
    widget = GuessPage()
    widget.resize(800, 480)
    widget.records = [record(f"Plaat {number}") for number in range(12)]
    widget.downloads = []
    monkeypatch.setattr(widget, "download", widget.downloads.append)
    widget.show()
    app.processEvents()
    yield widget
    widget.close()


def deliver(page, data=None):
    page.on_cover(page.request_id, prepare_cover(data or picture(), 90))


def press(page, rect):
    page.tap(rect.center())


def option(page, correct: bool):
    index = next(
        index for index, choice in enumerate(page.question.options)
        if (choice is page.question.record) == correct
    )
    return page.option_rect(index)


def test_dubbele_persing_en_plaat_zonder_hoes_doen_niet_mee():
    collection = [
        record("Een"), record("EEN", "Artiest (2)"), record("Twee", url=""),
        record("Drie", url="https://example.invalid/spacer.gif"), record("Vier"),
    ]
    assert [item.title for item in playable(collection)] == ["Een", "Vier"]


def test_vraag_heeft_vier_verschillende_antwoorden_met_het_goede_erbij():
    records = [record(str(number)) for number in range(20)]
    questions = make_questions(records)
    assert len({question.record for question in questions}) == 20
    for question in questions:
        assert len(set(question.options)) == 4
        assert question.record in question.options


def test_hoes_begint_vaag_en_eindigt_scherp():
    cover = prepare_cover(picture(), 120)
    assert blur_position(0) == 0
    assert blur_position(1) == len(cover.steps) - 1

    def contrast(image):
        row = [image.pixelColor(x, 60).lightness() for x in range(120)]
        return sum(abs(a - b) for a, b in zip(row, row[1:]))

    levels = [contrast(step) for step in cover.steps]
    assert levels[0] < levels[6] < levels[-1]
    assert {(step.width(), step.height()) for step in cover.steps} == {(120, 120)}
    assert prepare_cover(b"geen plaatje", 120) is None


def test_sneller_raden_levert_meer_op():
    assert points_at(0) == 100 > points_at(0.5) > points_at(1) == 10


def test_heel_spel_van_start_tot_score(page):
    press(page, page.BUTTON)
    assert page.state == "loading"
    deliver(page)
    for number in range(ROUNDS):
        assert page.state == "guessing"
        press(page, option(page, correct=number != 1))
        assert page.state == "answer"
        if number < ROUNDS - 1:
            deliver(page)
        press(page, page.BUTTON)
    assert page.state == "result"
    assert [points for _, points in page.results] == [100, 0, 100, 100, 100]
    assert len(page.downloads) == ROUNDS
    page.grab()

    press(page, page.RESULT_BUTTON)
    assert page.state == "loading" and page.results == []


def test_tijd_om_geeft_geen_punten(page):
    page.start_game()
    deliver(page)
    page.last_frame -= SECONDS + 1
    page.advance()
    assert page.state == "answer"
    assert page.choice is None and page.score == 0


def test_kapotte_hoes_wordt_vervangen_en_blijft_niet_eindeloos_proberen(page):
    page.start_game()
    page.on_cover(page.request_id, None)
    assert page.state == "loading" and len(page.downloads) == 2
    deliver(page)
    assert page.state == "guessing"

    page.start_game()
    for _ in range(page.MAX_FAILED_COVERS):
        page.on_cover(page.request_id, None)
    assert page.state == "start" and page.message


def test_late_hoes_van_vorig_spel_telt_niet(page):
    page.start_game()
    old_request = page.request_id
    page.start_game()
    page.on_cover(old_request, prepare_cover(picture(), 90))
    assert page.state == "loading"


def test_vegen_is_geen_antwoord(page):
    page.start_game()
    deliver(page)
    start = page.option_rect(0).center()
    page.mousePressEvent(SimpleNamespace(position=lambda: start))
    page.mouseReleaseEvent(SimpleNamespace(position=lambda: start + QPointF(120, 0)))
    assert page.state == "guessing"
    page.mousePressEvent(SimpleNamespace(position=lambda: start))
    page.mouseReleaseEvent(SimpleNamespace(position=lambda: start + QPointF(4, 2)))
    assert page.state == "answer"


def test_wegvegen_zet_het_spel_stil(page):
    page.start_game()
    deliver(page)
    page.hide()
    assert not page.frame_timer.isActive()
    page.show()
    assert page.frame_timer.isActive() and page.state == "guessing"


def test_oud_spel_begint_na_een_tijdje_opnieuw(page):
    page.start_game()
    deliver(page)
    page.hide()
    page.prepare()
    assert page.state == "guessing"
    page.hidden_at -= page.RESUME_SECONDS + 1
    page.prepare()
    assert page.state == "start"
    assert page.grab().toImage().pixelColor(460, 416).name() == guess_page.theme.ACCENT


def test_spel_blijft_staan_als_er_een_plaat_begint(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        DisplayManager, "current_time", lambda self: datetime(2026, 12, 28, 20, 0)
    )
    window = DisplayManager()
    monkeypatch.setattr(window.cover_loader, "load", lambda track: None)
    window.show()
    window.finish_swipe(RIGHT)
    game = window.stack.currentWidget()
    assert isinstance(game, GuessPage)
    assert window.home_timer.interval() == GuessPage.RETURN_SECONDS * 1000

    window.show_playing(SimpleNamespace(title="Een", artist="Artiest", album="Album"))
    assert window.stack.currentWidget() is game
    window.go_home()
    assert window.stack.currentWidget() is window.playing_page
    app.removeEventFilter(window)
    window.close()


def test_collectie_ophalen(page, monkeypatch):
    page.records = []
    monkeypatch.delenv("DISCOGS_USERNAME", raising=False)
    page.start_game()
    assert "DISCOGS_USERNAME" in page.message

    def offline(username, token):
        raise guess_page.requests.ConnectionError

    monkeypatch.setattr(guess_page, "load_collection", offline)
    page.show_state("loading")
    page.fetch_collection("naam", "")
    assert page.state == "start" and "Discogs" in page.message

    page.show_state("loading")
    page.on_collection([record("Een")], "")
    assert "te weinig" in page.message
    page.show_state("loading")
    page.on_collection([record(str(number)) for number in range(guess_game.ROUNDS)], "")
    assert page.state == "loading" and page.downloads


def test_nieuwe_platen_doen_mee_zonder_herstart(page, monkeypatch):
    started = []
    monkeypatch.setenv("DISCOGS_USERNAME", "naam")
    monkeypatch.setattr(guess_page.QThreadPool, "globalInstance",
                        lambda: SimpleNamespace(start=started.append))
    page.checked_at -= guess_page.COLLECTION_MAX_AGE
    page.start_game()
    assert page.state == "loading" and started and not page.downloads

    page.on_collection([*page.records, record("Vanavond gekocht")], "")
    assert page.records[-1].title == "Vanavond gekocht" and page.downloads


def test_zonder_verbinding_speelt_het_spel_met_de_vorige_lijst(page):
    page.show_state("loading")
    page.on_collection([], "Discogs is niet bereikbaar.")
    assert len(page.records) == 12 and page.downloads
