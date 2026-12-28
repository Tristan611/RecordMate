from dataclasses import dataclass
from datetime import datetime, timedelta
import os

import requests


@dataclass
class WeatherData:
    temperature: float
    description: str
    weather_code: int


class WeatherManager:
    CACHE_DURATION = timedelta(minutes=15)
    RETRY_AFTER = timedelta(minutes=1)

    def __init__(self):
        self.place = os.getenv("LOCATION_NAME", "").strip() or "Hoogeveen"
        self.coordinates: tuple[float, float] | None = None
        self.last_failure: datetime | None = None
        self.last_update: datetime | None = None
        self.cached_weather: WeatherData | None = None

    def get_weather(self) -> WeatherData | None:
        #
        # Gebruik cache wanneer deze nog geldig is.
        #
        if (
            self.cached_weather is not None
            and self.last_update is not None
            and datetime.now() - self.last_update < self.CACHE_DURATION
        ):
            return self.cached_weather

        # Zonder internet niet bij elke luisterronde opnieuw wachten.
        if (
            self.last_failure is not None
            and datetime.now() - self.last_failure < self.RETRY_AFTER
        ):
            return self.cached_weather

        try:
            latitude, longitude = self._find_coordinates()
            response = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": latitude,
                    "longitude": longitude,
                    "current": "temperature_2m,weather_code",
                },
                timeout=5,
            )

            response.raise_for_status()

            current = response.json()["current"]

            weather = WeatherData(
                temperature=current["temperature_2m"],
                description=self._weather_description(
                    current["weather_code"]
                ),
                weather_code=current["weather_code"],
            )

            self.cached_weather = weather
            self.last_update = datetime.now()
            self.last_failure = None

            print("[WEATHER] Nieuw weer opgehaald.")

            return weather

        except Exception as e:
            print(f"[WEATHER] {e}")
            self.last_failure = datetime.now()

            #
            # Bij een fout gebruiken we de laatst bekende data.
            #
            return self.cached_weather

    def _find_coordinates(self) -> tuple[float, float]:
        """Zoekt de ingestelde plaats één keer op bij Open-Meteo."""
        if self.coordinates is None:
            response = requests.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": self.place, "count": 1, "language": "nl"},
                timeout=5,
            )
            response.raise_for_status()
            results = response.json().get("results")
            if not results:
                raise ValueError(f"Plaats niet gevonden: {self.place}")
            self.coordinates = results[0]["latitude"], results[0]["longitude"]

        return self.coordinates

    def _weather_description(self, code: int) -> str:
        mapping = {
            0: "Helder",
            1: "Overwegend helder",
            2: "Licht bewolkt",
            3: "Bewolkt",
            45: "Mist",
            48: "Rijpmist",
            51: "Motregen",
            53: "Motregen",
            55: "Zware motregen",
            56: "IJzel",
            57: "IJzel",
            61: "Regen",
            63: "Regen",
            65: "Zware regen",
            66: "IJzel",
            67: "IJzel",
            71: "Sneeuw",
            73: "Sneeuw",
            75: "Zware sneeuw",
            77: "Sneeuw",
            80: "Regenbuien",
            81: "Regenbuien",
            82: "Zware regenbuien",
            85: "Sneeuwbuien",
            86: "Sneeuwbuien",
            95: "Onweer",
            96: "Onweer",
            99: "Onweer",
        }

        return mapping.get(code, "Onbekend")