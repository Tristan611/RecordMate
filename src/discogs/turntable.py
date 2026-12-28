"""Onthoudt welke plaat er waarschijnlijk op de draaitafel ligt."""

from discogs.sides import Placement, SideEnd


class Turntable:
    """
    Een nummer staat vaak op meer platen: het album, een verzamelaar, of een
    plaat die niet in de collectie zit. Daarom telt een kant pas als zeker
    wanneer de nummers in de volgorde van die plaat voorbijkomen.
    """

    # Zoveel plekken verder mag, voor als een nummer niet werd herkend.
    MAX_STEP = 2

    def __init__(self):
        self.placements: list[Placement] = []
        self.confirmed = False

    def update(self, placements: list[Placement], after_stop: bool) -> SideEnd | None:
        """Verwerkt het volgende nummer. Geeft alleen iets terug als het zeker is."""
        following = [
            now for now in placements
            if any(self._follows(before, now, after_stop) for before in self.placements)
        ]
        self.confirmed = bool(following)
        self.placements = following or placements

        if not self.placements:
            return None
        ends = [placement.side_end() for placement in self.placements]
        # Meerdere persingen: alleen een seintje als ze hetzelfde zeggen.
        if None in ends or not all(end.advises_same_as(ends[0]) for end in ends):
            return None
        # Van een single staat er maar één nummer op een kant. Die begint na stilte.
        single = after_stop and all(len(p.side.songs) == 1 for p in self.placements)
        if not (self.confirmed or single):
            return None
        return next((end for end in ends if end.seconds), ends[0])

    def _follows(self, before: Placement, now: Placement, after_stop: bool) -> bool:
        if before.record.id != now.record.id:
            return False
        if now.side_index != before.side_index:
            # Omgedraaid: dat kan alleen na stilte, en dan begint die kant net.
            return after_stop and now.song_index < self.MAX_STEP
        step = now.song_index - before.song_index
        if step == 0:
            # Hetzelfde nummer na een stil stuk verandert niets aan de zekerheid.
            return after_stop and self.confirmed
        return 0 < step <= self.MAX_STEP
