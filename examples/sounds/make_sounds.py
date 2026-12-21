"""Generate the demo sound effects as .wav files next to this script.

The .wav files are build products (not kept in git); run this once after
cloning, before compiling the demos:

    python3 examples/sounds/make_sounds.py
    python3 main.py examples/fps_demo.nc
    python3 main.py examples/platformer_demo.nc
"""
import math
import random
import struct
import wave
from pathlib import Path

RATE = 22050
OUT = Path(__file__).resolve().parent


def write(name: str, samples: list[float]) -> None:
    frames = b"".join(
        struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767)) for s in samples
    )
    with wave.open(str(OUT / name), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(frames)
    print(name, len(samples), "samples")


def tone(freq0: float, freq1: float, seconds: float, kind: str = "square") -> list[float]:
    n = int(RATE * seconds)
    out, phase = [], 0.0
    for i in range(n):
        freq = freq0 + (freq1 - freq0) * i / n
        phase += freq / RATE
        env = 1.0 - i / n
        if kind == "square":
            value = 0.5 if phase % 1.0 < 0.5 else -0.5
        elif kind == "noise":
            value = random.uniform(-1, 1)
        else:
            value = math.sin(2 * math.pi * phase)
        out.append(value * env * env)
    return out


def mix(*tracks: list[float]) -> list[float]:
    n = max(len(t) for t in tracks)
    return [sum(t[i] if i < len(t) else 0.0 for t in tracks) for i in range(n)]


random.seed(42)
# FPS
write("shot.wav", mix(tone(0, 0, 0.12, "noise"), tone(900, 120, 0.12, "sine")))
write("hit.wav", tone(1400, 900, 0.07))
write("kill.wav", tone(700, 80, 0.30, "sine"))
write("hurt.wav", tone(220, 110, 0.18))
write("reload.wav", mix(tone(500, 300, 0.05), [0.0] * 3000 + tone(800, 500, 0.05)))
# Platformer
write("jump.wav", tone(300, 900, 0.16))
write("coin.wav", tone(1320, 1320, 0.06) + tone(1760, 1760, 0.14))
write("stomp.wav", tone(500, 60, 0.18, "sine"))
write("goal.wav", tone(523, 523, 0.12) + tone(659, 659, 0.12)
      + tone(784, 784, 0.12) + tone(1047, 1047, 0.30))
