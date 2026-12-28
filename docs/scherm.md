# Het scherm van RecordMate

Alle schermen zijn ontworpen voor 800x480. Bij het opstarten leest `src/app.py`
de resolutie van het scherm uit en vergroot alles in verhouding.

## Instellen via `.env`

Alles is optioneel; zonder regel in `.env` geldt de standaard.

| Naam | Betekenis | Standaard |
| --- | --- | --- |
| `LOCATION_NAME` | Plaats voor het weer | `Hoogeveen` |
| `PHOTOS_DIR` | Map met eigen foto's | `photos` |
| `DIM_START` | Vanaf wanneer het scherm dimt | `23:00` |
| `DIM_END` | Tot wanneer het scherm gedimd blijft | `07:00` |

## Eigen foto's

Zet `.jpg`, `.png` of `.webp` in de map `photos`. Git negeert de inhoud van die
map, dus foto's komen nooit op GitHub. HEIC-bestanden van een iPhone eerst
omzetten naar JPG. Zonder foto's toont het rustscherm een grote plaat.

## Plaat omdraaien

RecordMate zoekt elk herkend nummer op in je Discogs-collectie. Ongeveer 30
seconden voor het einde van een kant staat er "Bijna tijd om te draaien", en
daarna welke kant er op moet. Dat blijft staan tot het volgende nummer is
herkend, tot je het scherm aanraakt, of hooguit drie minuten.

Er komt alleen een seintje als het zeker genoeg is:

- `DISCOGS_TOKEN` staat in `.env`, want zonder geeft Discogs geen nummerlijsten;
- de plaat staat in je collectie en Discogs vermeldt de kanten (A1, B1);
- minstens twee nummers kwamen in de volgorde van die plaat voorbij, of het is
  een single;
- heb je meerdere persingen, dan geven ze allemaal hetzelfde aan.

De eerste keer haalt RecordMate elke 3 seconden één nummerlijst op, dus 300
platen duren ongeveer een kwartier. In het logboek staat dan hoeveel platen
een bruikbare kantindeling hebben. Daarna komt alles van de Pi zelf, uit
`~/.cache/recordmate/discogs`. Heb je iets op Discogs verbeterd, gooi die map
dan weg en start RecordMate opnieuw.

## Dimmen

's Nachts wordt het beeld donkerder en toont het rustscherm alleen de klok.
Aanraken maakt het scherm 30 seconden wakker.

## Testen

```bash
pip install pytest
python -m pytest tests
```
