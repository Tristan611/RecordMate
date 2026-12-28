from spotify.models import SpotifyTrack


class SpotifySearch:

    def __init__(self, spotify):
        self.spotify = spotify

    def search_isrc(self, isrc):
        """Zoekt exact dezelfde opname, zodat ook de tijden kloppen."""
        return self._first_track(f"isrc:{isrc}")

    def search_track(self, artist, track):
        return self._first_track(f"artist:{artist} track:{track}")

    def _first_track(self, query):
        result = self.spotify.search(
            q=query,
            type="track",
            limit=1
        )

        items = result["tracks"]["items"]

        if not items:
            return None

        item = items[0]
        album = item["album"]
        artists = item["artists"]

        return SpotifyTrack(
            name=item["name"],
            artist=artists[0]["name"],
            album=album["name"],
            uri=item["uri"],
            cover_url=album["images"][0]["url"] if album["images"] else "",
            duration_ms=item["duration_ms"]
        )
