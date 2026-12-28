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

## Testen

```bash
pip install pytest
python -m pytest tests
```
