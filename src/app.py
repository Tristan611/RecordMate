import asyncio
import os
import sys
import traceback

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

DESIGN_WIDTH, DESIGN_HEIGHT = 800, 480


def scale_to_screen() -> None:
    """
    De schermen zijn ontworpen voor 800x480. Stuurt de Pi een hogere resolutie
    naar het touchscreen, dan wordt alles vergroot in plaats van piepklein.
    Qt leest de schaal alleen bij het opstarten, daarom start RecordMate
    zichzelf dan één keer opnieuw.
    """
    if "QT_SCALE_FACTOR" in os.environ:
        return
    probe = QGuiApplication(sys.argv)
    size = probe.primaryScreen().size() * probe.primaryScreen().devicePixelRatio()
    scale = min(size.width() / DESIGN_WIDTH, size.height() / DESIGN_HEIGHT)
    print(f"[DISPLAY] Scherm {size.width()}x{size.height()}, schaal {scale:.2f}", flush=True)
    os.environ["QT_SCALE_FACTOR"] = f"{scale:.4f}"
    os.execv(sys.executable, [sys.executable, *sys.argv])


async def main():
    from display.manager import DisplayManager
    from history.recorder import HistoryRecorder
    from history.store import HistoryStore
    from recordmate import RecordMate

    display = DisplayManager()
    display.setCursor(Qt.CursorShape.BlankCursor)
    display.setGeometry(QGuiApplication.primaryScreen().geometry())
    display.showFullScreen()

    history = HistoryRecorder(HistoryStore())
    display.follow_history(history)
    app = RecordMate(display, history)

    await app.run()


if __name__ == "__main__":
    # Meldingen meteen in recordmate.log zetten. Dit hoort hier, omdat
    # scale_to_screen de app zonder de optie -u opnieuw start.
    sys.stdout.reconfigure(line_buffering=True)

    scale_to_screen()

    import core.config  # noqa: F401  (leest .env voordat de schermen starten)
    from qasync import QEventLoop

    qt_app = QApplication(sys.argv)

    loop = QEventLoop(qt_app)
    asyncio.set_event_loop(loop)

    with loop:
        main_task = loop.create_task(main())
        # Loopt de app vast op een fout, stop dan echt. Anders blijft een dood
        # scherm staan en start start_recordmate.sh RecordMate niet opnieuw.
        main_task.add_done_callback(lambda _: loop.stop())
        loop.run_forever()
        crashed = (
            main_task.done()
            and not main_task.cancelled()
            and main_task.exception() is not None
        )
        if crashed:
            traceback.print_exception(main_task.exception())

    if crashed:
        sys.exit(1)
