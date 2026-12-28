"""Basis voor een scherm waar je vanaf het hoofdscherm naartoe veegt."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QWidget


class SidePage(QWidget):
    """
    Toevoegen gaat in DisplayManager met add_side_page(pagina, LEFT of RIGHT).

    Speelt er intussen een plaat, dan blijft deze pagina in beeld. Wordt hij
    RETURN_SECONDS niet aangeraakt, dan komt het hoofdscherm vanzelf terug.
    """

    RETURN_SECONDS = 60

    # Zelf terug willen naar het hoofdscherm: self.home_requested.emit()
    home_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def prepare(self) -> None:
        """
        Net voordat de pagina in beeld schuift, om de inhoud bij te werken.
        Houd dit kort: de veeg wacht erop. showEvent komt pas na de veeg.
        """
