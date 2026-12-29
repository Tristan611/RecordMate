# RecordMate

RecordMate is een vinylmaatje op een Raspberry Pi. Het luistert mee met de platenspeler, herkent welk nummer er speelt en toont de hoes, titel en artiest op een touchscreen. Speelt er niets, dan zie je de klok en het weer.

## Wat het doet

- Nummers herkennen via Shazam
- Het herkende nummer starten op Spotify
- Een draaiende plaat tonen met hoes, titel en artiest
- Een seintje geven als de plaat om moet, met de kanten uit je Discogs-collectie
- Klok en actueel weer in rust, via Open-Meteo
- Bijhouden wat je draait, met een statistiekscherm: veeg op het hoofdscherm naar rechts
- Een willekeurige plaat uit je Discogs-collectie kiezen met de Record Picker
- Raad de plaat: een spelletje waarin een hoes uit je collectie langzaam scherp wordt

Wat er nog gaat komen staat in de [roadmap](ROADMAP.md).

## Hardware

- Raspberry Pi 4 Model B, 4 GB
- Elecrow 7 inch touchscreen, 800 × 480
- Behringer UCA202 USB-geluidskaart, aangesloten op de platenspeler of versterker

## Installeren

Nodig: Raspberry Pi OS met bureaublad en Python 3.13. Het geluid wordt opgenomen met `arecord` uit `alsa-utils`.

```bash
git clone https://github.com/Tristan611/RecordMate.git ~/recordmate
cd ~/recordmate
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
nano .env
```

Vul in `.env` je eigen gegevens in:

| Naam | Waarvoor |
| --- | --- |
| `SPOTIFY_CLIENT_ID` en `SPOTIFY_CLIENT_SECRET` | Je app in het [Spotify-dashboard](https://developer.spotify.com/dashboard) |
| `SPOTIFY_REDIRECT_URI` | Moet precies zo bij je Spotify-app staan |
| `DISCOGS_USERNAME` en `DISCOGS_TOKEN` | Je [Discogs-account](https://www.discogs.com/settings/developers), voor de Record Picker en het seintje om te draaien |

Log daarna één keer in bij Spotify:

```bash
python scripts/spotify_login.py
```

## Starten

```bash
cd ~/recordmate
source venv/bin/activate
python src/app.py
```

`start_recordmate.sh` start de app op het scherm van de Pi en schrijft meldingen naar `recordmate.log`. Het script gaat uit van de map `/home/tristan/recordmate`.

## Bijwerken

```bash
cd ~/recordmate
git pull origin main
source venv/bin/activate
pip install -r requirements.txt
```

## Hoe de code is ingedeeld

| Map | Inhoud |
| --- | --- |
| `src/app.py` | Startpunt van de app |
| `src/recordmate.py` | De luisterlus die alles aanstuurt |
| `src/audio` | Opnemen en geluidsniveau meten |
| `src/recognition` | Herkenning via Shazam |
| `src/spotify` | Inloggen, zoeken en afspelen |
| `src/discogs` | Collectie bewaren, nummers aan een plaat koppelen en het einde van een kant bepalen |
| `src/display` | Schermen, animaties en Record Picker |
| `src/history` | Luistergeschiedenis en statistieken |
| `src/weather` | Weer ophalen |
| `src/core` | Instellingen, statussen en gebeurtenissen |
| `scripts` | Losse hulpjes om één onderdeel op de Pi te proberen |

RecordMate zoekt zelf de UCA202 op, ook als er een microfoon naast hangt. Gebruik je een andere geluidskaart, zoek dan de korte naam op met `arecord -l` (het woord na `card 3:`) en zet die in `.env`, bijvoorbeeld `AUDIO_DEVICE=plughw:CARD=CODEC,DEV=0`. Een naam blijft na een herstart gelijk, een nummer niet altijd.

## Luistergeschiedenis

RecordMate bewaart welke nummers je draait in `~/.local/share/recordmate/geschiedenis.db`, met elke dag een reservekopie ernaast. Dat staat bewust buiten de projectmap: `git pull` raakt het niet en het komt nooit op GitHub. Verhuis je naar een andere SD-kaart, neem die map dan mee.

Een nummer telt mee zodra het twee keer herkend is of twintig seconden in beeld stond. Nummers van dezelfde plaat achter elkaar zijn samen één draaibeurt.

Staat het nummer op een plaat uit je Discogs-collectie, dan telt die plaat, ook als Shazam een verzamelalbum noemt. Staat het op meer platen, dan kijkt RecordMate wat het best past bij de nummers ervoor en erna. Een nummer dat op geen van je platen staat, telt niet mee; vaak is dat een verkeerd herkende intro. Zet een nieuwe plaat dus op Discogs: binnen een uur telt alles wat je er al van draaide alsnog mee.

Wat Shazam noemde blijft bewaard en de plaat wordt steeds opnieuw bepaald, dus oude nummers worden vanzelf mee verbeterd.

Welke platen je op een dag draaide, zie je met `python scripts/gedraaid.py`. Dat leest alleen en verandert niets.

## Sleutels en versiebeheer

- Sleutels staan alleen in `.env`, de Spotify-login alleen in `.spotify_cache`. Beide worden door Git genegeerd, net als opnames en logboeken.
- Elke wijziging krijgt een eigen branch en een pull request naar `main`.
- Is een sleutel toch op GitHub beland, vervang hem dan meteen. Alleen het bestand verwijderen is niet genoeg, want de oude versie blijft in de geschiedenis staan.

## Licentie

[MIT](LICENSE)
