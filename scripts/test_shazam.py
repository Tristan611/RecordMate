import os
import sys
import asyncio

sys.path.append(
    os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "src")
    )
)

from recognition.shazam import ShazamRecognizer


async def main():

    recognizer = ShazamRecognizer()

    file_path = sys.argv[1] if len(sys.argv) > 1 else "recordings/latest.wav"
    track = await recognizer.recognize(file_path)

    if track is None:
        print("Geen nummer herkend.")
        return

    print(f"Title : {track.title}")
    print(f"Artist: {track.artist}")
    print(f"Album : {track.album}")
    print(f"Genre : {track.genre}")
    print(f"ISRC  : {track.isrc}")
    print(f"Cover : {track.cover_url}")

if __name__ == "__main__":
    asyncio.run(main())