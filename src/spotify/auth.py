import requests
import spotipy
from requests.adapters import HTTPAdapter
from spotipy.oauth2 import SpotifyOAuth
from urllib3.util import Retry

from core.config import Config


def make_session() -> requests.Session:
    """
    Probeert een storing bij Spotify kort opnieuw. Bij te veel aanvragen (429)
    wacht spotipy zelf zo lang als Spotify vraagt, soms uren, en hangt dan alles.
    Hier geeft dat meteen een fout; de volgende herkenning probeert het opnieuw.
    """
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=Retry(
        total=3,
        connect=None,
        read=False,
        allowed_methods={"GET", "POST", "PUT", "DELETE"},
        backoff_factor=0.3,
        status_forcelist=(500, 502, 503, 504),
        respect_retry_after_header=False,
    )))
    return session


class SpotifyAuth:

    def __init__(self):
        self.config = Config()

    def authenticate(self):

        if not self.config.spotify_client_id:
            raise ValueError("SPOTIFY_CLIENT_ID ontbreekt in .env")

        if not self.config.spotify_client_secret:
            raise ValueError("SPOTIFY_CLIENT_SECRET ontbreekt in .env")

        auth_manager = SpotifyOAuth(
            client_id=self.config.spotify_client_id,
            client_secret=self.config.spotify_client_secret,
            redirect_uri=self.config.spotify_redirect_uri,
            scope=(
                "user-read-private "
                "user-read-email "
                "user-read-playback-state "
                "user-modify-playback-state"
            ),
            cache_path=".spotify_cache",
            open_browser=True
        )

        return spotipy.Spotify(
            auth_manager=auth_manager, requests_session=make_session()
        )
