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

## Dimmen

's Nachts wordt het beeld donkerder en toont het rustscherm alleen de klok.
Aanraken maakt het scherm 30 seconden wakker.

## Kies een plaat

De knop op het rustscherm laat platen uit je Discogs-collectie voorbijrollen
tot de streep op één plaat stopt. Elke plaat heeft evenveel kans, alleen de
vorige keuze doet niet meteen weer mee.

- De kleur onder een hoes hoort bij het genre op Discogs.
- Ongeveer één op de twaalf keer wint een gouden plaat. Die draait zich om en
  krijgt een feestelijker slot. Een gouden plaat is geen aparte plaat uit je kast.
- Het geluid wordt door RecordMate zelf berekend (`src/display/picker_sound.py`).
- Hoezen blijven bewaard in `~/.cache/recordmate/discogs`, hoogstens 80 MB.

Aanpassen kan bovenin `RecordPicker` (`GOLD_CHANCE`) en `SpinPath` (`DURATION`).

## Testen

```bash
pip install pytest
python -m pytest tests
```
