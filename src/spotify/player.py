class SpotifyPlayer:

    def __init__(self, spotify):
        self.spotify = spotify

    def get_devices(self):
        return self.spotify.devices()["devices"]

    def get_playback(self):
        return self.spotify.current_playback()

    def play_track(self, track_uri, device_id=None, position_ms=None):
        self.spotify.start_playback(
            device_id=device_id,
            uris=[track_uri],
            position_ms=position_ms,
        )

    def seek(self, position_ms):
        self.spotify.seek_track(position_ms)

    def pause(self):
        self.spotify.pause_playback()
