from recognition.shazam import ShazamRecognizer


class RecognitionManager:

    def __init__(self):
        self.recognizer = ShazamRecognizer()

    async def recognize(self, audio: str | bytes):
        return await self.recognizer.recognize(audio)
