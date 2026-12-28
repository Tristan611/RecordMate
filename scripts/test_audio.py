"""Toont 10 seconden lang het geluidsniveau en bewaart de opname."""

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR / "src"))

from audio.listener import AudioListener, to_wav


def main():
    target = PROJECT_DIR / "recordings" / "latest.wav"
    target.parent.mkdir(exist_ok=True)

    listener = AudioListener()
    listener.start()
    chunks = []

    try:
        for _ in range(20):
            chunks.append(listener.read())
            print(f"Geluidsniveau: {chunks[-1].level:.0f}")
    finally:
        listener.stop()

    target.write_bytes(to_wav(chunks))
    print(f"Opname bewaard: {target}")


if __name__ == "__main__":
    main()
