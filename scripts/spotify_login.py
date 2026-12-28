"""Log RecordMate (opnieuw) in bij Spotify, ook via SSH zonder browser op de Pi."""

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(PROJECT_ROOT / "src"))
os.chdir(PROJECT_ROOT)

from spotify.auth import SpotifyAuth


def main() -> None:
    spotify = SpotifyAuth().authenticate()

    # Toon de link in de terminal in plaats van een browser op de Pi te openen.
    spotify.auth_manager.open_browser = False

    print("Open de link hieronder op je eigen computer en log in.")
    print("Daarna zie je een pagina die niet laadt. Dat klopt.")
    print("Kopieer het hele adres uit de adresbalk en plak het hier.\n")

    user = spotify.current_user()
    print(f"\nGelukt, ingelogd als {user['display_name'] or user['id']}.")


if __name__ == "__main__":
    main()
