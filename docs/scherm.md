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

## Vegen tussen schermen

Rust en afspelen vormen samen het hoofdscherm. Links en rechts daarvan staan
zijpagina's: veeg je met je vinger naar rechts, dan komt de linkerpagina in
beeld, en andersom. Begint er een plaat, dan blijft een zijpagina staan. Wordt
hij een minuut niet aangeraakt, dan komt het hoofdscherm vanzelf terug.

Een scherm toevoegen:

1. Maak een klasse die erft van `SidePage` (`src/display/side_page.py`).
2. Voeg hem in `DisplayManager.__init__` toe met
   `self.add_side_page(MijnPagina(), LEFT)` of `RIGHT`. De eerste pagina staat
   het dichtst bij het hoofdscherm, elke volgende een veeg verder.

- `prepare()` wordt aangeroepen vlak voordat de pagina in beeld schuift.
- `RETURN_SECONDS` bepaalt na hoeveel seconden zonder aanraking het
  hoofdscherm terugkomt.
- `self.home_requested.emit()` gaat direct terug.
- Begint een veeg op een knop, dan laat RecordMate die knop buiten beeld los.
  Laat een tik daarom pas tellen bij het loslaten, zoals `QPushButton` doet.

## Vergeten parels

Ligt er niets op, dan verschijnt op het rustscherm elke tien minuten twee
minuten lang een plaat in het midden van de vinylplaat. Dat is er een die je
eerder vaker draaide en nu minstens 45 dagen niet. Is die er nog niet, dan komt
er een uit je Discogs-collectie die je de laatste tijd niet hebt gedraaid. De
tijden staan bovenin `IdlePage`.

## Raad de plaat

Veeg vanaf het hoofdscherm met je vinger naar links. Een hoes uit je
Discogs-collectie wordt in 24 seconden scherp, met vier platen om uit te
kiezen. Snel goed raden levert tot 100 punten op, en een spel duurt vijf platen.
Het spel gebruikt dezelfde `DISCOGS_USERNAME` en `DISCOGS_TOKEN` als de Record
Picker en heeft minstens vijf vinylplaten met een hoes nodig.

- `guess_game.py`: spelregels, tempo en vervagen. Alle vervagingen worden
  vooraf gemaakt, buiten het scherm om, zodat het op de Pi vloeiend blijft.
- `guess_page.py`: het scherm zelf.

## Kies een plaat

De knop op het rustscherm laat platen uit je Discogs-collectie voorbijrollen
tot de streep op één plaat stopt. Elke plaat heeft evenveel kans, alleen de
vorige keuze doet niet meteen weer mee.

- De kleur onder een hoes hoort bij het genre op Discogs.
- Ongeveer één op de twaalf keer wint een gouden plaat. Die draait zich om en
  krijgt een feestelijker slot. Een gouden plaat is geen aparte plaat uit je kast.
- Nieuwe platen op Discogs doen vanzelf mee. Is de lijst ouder dan tien minuten,
  dan haalt de knop hem eerst opnieuw op. Raad de plaat doet dat ook.
- Het geluid wordt door RecordMate zelf berekend (`src/display/picker_sound.py`).
- Hoezen blijven bewaard in `~/.cache/recordmate/discogs/hoezen`, hoogstens 80 MB.

Aanpassen kan bovenin `RecordPicker` (`GOLD_CHANCE`) en `SpinPath` (`DURATION`).

## Testen

```bash
pip install pytest
python -m pytest tests
```
