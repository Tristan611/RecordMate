"""
Zoekt bij elk gedraaid nummer de plaat uit de eigen collectie.

Shazam herkent een nummer, maar niet van welke plaat het komt, en noemt vaak een
verzamelalbum. Daarom telt eerst de collectie, en kijkt RecordMate bij een nummer
dat op meer platen staat welke het best past bij wat ervoor en erna klonk.
"""

from dataclasses import replace

from discogs.sides import find_song, is_same_artist, is_similar_artist, is_various
from history.stats import SAME_SPIN_SECONDS, album_key
from history.store import Play

# Hoe onwaarschijnlijk iets is; de reeks platen met de laagste som wint.
OTHER_RECORD = 3.0
NOT_NEXT_SONG = 0.5
LOOSE_TITLE = 0.4
OTHER_ALBUM_NAME = 0.2


def assign_records(plays: list[Play], records, known: dict | None = None) -> list[Play]:
    """
    De nummers met hun plaat. Staat een nummer niet in de collectie, dan telt het
    niet mee: vaak is dat een verkeerd herkende intro. Er wordt niets gewist, dus
    een nieuwe plaat telt alsnog mee zodra die op Discogs staat.

    Is de collectie nog niet opgehaald, dan telt alles mee onder Shazams album.
    In `known` blijft bewaard wat al is opgezocht, zolang de collectie gelijk blijft.
    """
    if not records:
        return plays
    known = {} if known is None else known
    result = []
    for sitting in split_sittings(sorted(plays, key=lambda play: play.started_at)):
        choices = []
        for play in sitting:
            song = (play.title, play.artist, play.album)
            if song not in known:
                known[song] = find_options(play, records)
            choices.append(known[song])
        chosen = choose(choices)
        fill_gaps(sitting, chosen)
        result += [
            replace(play, record=record,
                    counts=record is not None or is_uncertain(play, records))
            for play, record in zip(sitting, chosen)
        ]
    return result


def is_uncertain(play: Play, records) -> bool:
    """Van deze artiest is een nummerlijst nog onbekend, dus misschien klopt het wel."""
    return any(
        not record.songs and is_same_artist(play.artist, record.artists)
        for record in records
    )


def split_sittings(plays: list[Play]) -> list[list[Play]]:
    sittings: list[list[Play]] = []
    for play in plays:
        if not sittings or play.started_at - sittings[-1][-1].ended_at > SAME_SPIN_SECONDS:
            sittings.append([])
        sittings[-1].append(play)
    return sittings


def find_options(play: Play, records) -> dict[tuple, tuple]:
    """
    Per plaat: (plaat, plek van het nummer, kosten). Twee persingen van hetzelfde
    album tellen als één plaat.
    """
    options: dict[tuple, tuple] = {}
    wanted = album_key(play.album, play.artist)
    for record in records:
        if not (is_similar_artist(play.artist, record.artists) or is_various(record.artists)):
            continue
        key = album_key(record.title, record.artist)
        same_name = key == wanted or (
            is_various(record.artists) and key[0] == wanted[0]
        )
        found = find_song(record, play.title, play.artist)
        if found is not None:
            place, exact = found
            cost = (0 if exact else LOOSE_TITLE) + (0 if same_name else OTHER_ALBUM_NAME)
        elif same_name:
            # Nummerlijst ontbreekt of schrijft de titel anders, maar het album klopt.
            place, cost = None, LOOSE_TITLE
        else:
            continue
        if key not in options or cost < options[key][2]:
            options[key] = (record, place, cost)
    return options


def choose(choices: list[dict]) -> list:
    """De waarschijnlijkste plaat per nummer, over de hele luisterbeurt bekeken."""
    chosen = [None] * len(choices)
    steps = []  # (nummer, {plaat: (totale kosten, vorige plaat)})
    for index, options in enumerate(choices):
        if not options:
            continue
        totals = {}
        for key, (_, place, cost) in options.items():
            before = None
            if steps:
                previous_index, previous = steps[-1]

                def total(other):
                    if other != key:
                        return previous[other][0] + OTHER_RECORD
                    last = choices[previous_index][other][1]
                    follows = place is not None and last is not None and place == last + 1
                    return previous[other][0] + (0 if follows else NOT_NEXT_SONG)

                before = min(previous, key=total)
                cost += total(before)
            totals[key] = (cost, before)
        steps.append((index, totals))

    key = None
    for index, totals in reversed(steps):
        if key is None:
            key = min(totals, key=lambda other: totals[other][0])
        chosen[index] = choices[index][key][0]
        key = totals[key][1]
    return chosen


def fill_gaps(sitting: list[Play], chosen: list) -> None:
    """
    Een nummer dat op geen plaat te vinden is, maar wel van dezelfde artiest als de
    plaat ervoor of erna, hoort daarbij: de titel staat dan anders op Discogs.
    """
    matched = list(chosen)
    for index, play in enumerate(sitting):
        if matched[index] is not None:
            continue
        before = next((r for r in reversed(matched[:index]) if r is not None), None)
        after = next((r for r in matched[index + 1:] if r is not None), None)
        for record in (before, after):
            if record is not None and is_same_artist(play.artist, record.artists):
                chosen[index] = record
                break
