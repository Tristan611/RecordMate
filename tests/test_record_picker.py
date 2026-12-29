import asyncio
import io
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication

from display import record_picker
from display.picker_sound import SAMPLE_RATE, PickerSound
from display.record_picker import Record, RecordPicker, load_collection
from display.record_reel import SpinPath, landing_offset


def picture(color) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (300, 300), color).save(buffer, "PNG")
    return buffer.getvalue()


RECORDS = [
    Record(f"Plaat {index}", "Artiest", f"https://example.invalid/{index}.jpg",
           f"https://example.invalid/{index}-groot.jpg", "Rock", 1970 + index)
    for index in range(6)
]


@pytest.fixture
def picker(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(RecordPicker, "COVER_DIR", tmp_path / "discogs")
    played = []
    monkeypatch.setattr(PickerSound, "play", lambda self, *values: played.append(values))
    window = RecordPicker(lambda: None)
    window.requests = []
    window.played = played
    monkeypatch.setattr(window, "get_cover", window.requests.append)
    window.collection = list(RECORDS)
    window.resize(800, 480)
    window.show()
    app.processEvents()
    yield window
    window.close()


def finish(picker):
    """Loop de hele animatie door zonder te wachten."""
    picker.spin_animation.stop()
    picker.move_reel(1.0)
    picker.center_winner(1.0)
    picker.settled()
    picker.hold.stop()
    picker.start_reveal()
    picker.reveal_animation.stop()
    for step in range(11):
        picker.set_progress(step / 10)
        picker.grab()
    picker.reveal_done()


@pytest.mark.parametrize("chance", (0, 1))
def test_band_stopt_op_de_gekozen_plaat(picker, monkeypatch, chance):
    monkeypatch.setattr(picker, "GOLD_CHANCE", chance)
    picker.spin()
    assert not picker.again.isEnabled()
    picker.move_reel(1.0)
    assert round(picker.reel.position) == picker.WINNER
    assert picker.reel.records[picker.WINNER] == picker.winner
    assert (picker.WINNER in picker.reel.golden) == bool(chance)
    finish(picker)
    assert picker.again.isEnabled()
    assert picker.played[0][-1] == bool(chance)


def test_niet_twee_keer_dezelfde_plaat_achter_elkaar(picker):
    for _ in range(12):
        previous = picker.last_pick
        picker.spin()
        finish(picker)
        assert picker.winner != previous


def test_een_enkele_plaat_zonder_hoes_werkt_ook(picker):
    picker.collection = [Record("Enige", "Artiest")]
    picker.spin()
    finish(picker)
    assert picker.last_pick.title == "Enige"


def test_scherpe_hoes_mag_te_laat_komen(picker):
    picker.spin()
    finish(picker)
    before = picker.sleeve
    picker.store_cover(picker.winner.large_cover_url, picture("red"))
    assert picker.sleeve is not before


def test_wegklikken_stopt_alles(picker):
    picker.spin()
    picker.hide()
    assert picker.spin_animation.state() == picker.spin_animation.State.Stopped
    assert not picker.hold.isActive() and not picker.cover_wait.isActive()


def test_tikken_vallen_op_de_naad_tussen_twee_platen():
    path = SpinPath(3, 40 + landing_offset())
    ticks = path.crossings()
    assert len(ticks) == 37
    assert ticks == sorted(ticks)
    for index, moment in enumerate(ticks):
        progress = moment * 1000 / SpinPath.DURATION
        assert path.position(progress) == pytest.approx(3.5 + index, abs=0.01)


def test_geluid_loopt_door_tot_na_de_onthulling(picker):
    sound = PickerSound(picker)
    for golden in (False, True):
        track = sound.render([0.5, 1.0], 2.0, 2.5, golden)
        assert len(track) > 4 * SAMPLE_RATE
        assert 0.2 < abs(track).max() < 1


def test_lange_titel_blijft_binnen_drie_regels():
    QApplication.instance() or QApplication([])
    _, lines = RecordPicker.wrap_title("Een heel lange titel die maar doorgaat " * 5, 300)
    assert len(lines) == 3


def test_collectie_leest_alleen_vinyl(monkeypatch):
    def release(number, kind, **info):
        return {"id": number, "basic_information": {
            "title": "Titel", "artists": [{"name": "Nirvana (2)"}],
            "formats": [{"name": kind}], **info}}

    data = {"pagination": {"pages": 1}, "releases": [
        release(1, "Vinyl", thumb="klein", cover_image="groot", genres=["Rock"], year=1991),
        release(2, "CD"), release(3, "Vinyl"),
    ]}
    session = SimpleNamespace(get=lambda *args, **kwargs: SimpleNamespace(
        raise_for_status=lambda: None, json=lambda: data))

    class Session:
        def __enter__(self): return session
        def __exit__(self, *args): pass

    monkeypatch.setattr(record_picker.requests, "Session", Session)
    assert load_collection("naam", "") == [
        Record("Titel", "Nirvana", "klein", "groot", "Rock", 1991), Record("Titel", "Nirvana"),
    ]


@pytest.mark.parametrize("online", (True, False))
def test_nieuwe_platen_doen_mee_zonder_herstart(picker, monkeypatch, online):
    new = [*RECORDS, Record("Vanavond gekocht", "Artiest")]

    def load(username, token):
        if not online:
            raise record_picker.requests.ConnectionError
        return new

    monkeypatch.setenv("DISCOGS_USERNAME", "naam")
    monkeypatch.setattr(record_picker, "load_collection", load)
    picker.checked_at -= record_picker.COLLECTION_MAX_AGE
    asyncio.run(picker.fetch_collection())
    # Zonder verbinding draait de band gewoon met de vorige lijst.
    assert picker.collection == (new if online else RECORDS)
    assert picker.winner in picker.collection
    picker.spin()
    assert picker.loading_task is None


def test_oude_lijst_wordt_eerst_bijgewerkt(picker, monkeypatch):
    fetched = []

    async def fetch():
        fetched.append(True)

    monkeypatch.setattr(picker, "fetch_collection", fetch)

    async def press():
        picker.spin()
        assert picker.loading_task is None
        picker.checked_at -= record_picker.COLLECTION_MAX_AGE
        picker.spin()
        await picker.loading_task

    asyncio.run(press())
    assert fetched == [True]
