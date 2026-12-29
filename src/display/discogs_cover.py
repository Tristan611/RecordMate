"""De hoes van een plaat uit de eigen collectie, opgehaald bij Discogs."""

import requests

TIMEOUT_SECONDS = 15


def download_cover(record) -> bytes:
    """Kan even duren, dus alleen aanroepen buiten het scherm om."""
    if not record.cover_url.startswith("https://"):
        return b""
    response = requests.get(
        record.cover_url, headers={"User-Agent": "RecordMate/1.0"}, timeout=TIMEOUT_SECONDS
    )
    response.raise_for_status()
    return response.content
