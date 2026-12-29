#!/usr/bin/python3 -I
# Nightdeck: the optional AI for karaoke. Copyright (C) 2026 crash101g. GPL-3.0-or-later.
"""Takes the singer out of the music while it plays, with Spleeter, a free model by Deezer. It hears only the sound that
Nightdeck sends to its own karaoke output, and plays the result. Nothing is saved, and it never uses the internet.

voice.py FOLDER test           says how long one step takes on this computer
voice.py FOLDER HOP SINK       plays; reads how much of the voice to keep (0 to 1) as lines, and ends when they end"""
import json
import os
import queue
import subprocess
import sys
import threading
import time

FOLDER = sys.argv[1]
sys.path.insert(0, os.path.join(FOLDER, "lib"))
import numpy as np  # noqa: E402
import onnxruntime  # noqa: E402

RATE, SIZE, STEP = 44100, 4096, 1024  # what the model was made for
SEES, AHEAD, BINS = 64, 6, 1024  # frames it looks at, how many of them are newer than what is played, notes it knows
WINDOW = np.hanning(SIZE + 1)[:SIZE].astype("f4")
LEAD = 0.1  # seconds of silence first, so that a slower step is not heard


def say(**what):
    print(json.dumps(what), flush=True)


class Remover:
    def __init__(self, hop):
        how = onnxruntime.SessionOptions()
        how.intra_op_num_threads = 2
        how.log_severity_level = 3
        how.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.models = [onnxruntime.InferenceSession(os.path.join(FOLDER, name + ".onnx"), how, providers=["CPUExecutionProvider"])
                       for name in ("vocals", "accompaniment")]
        self.hop, self.voice = hop, 0.0
        self.heard = np.zeros((2, (SEES - 1) * STEP + SIZE), "f4")
        self.sum = np.zeros((2, (hop - 1) * STEP + SIZE), "f4")
        self.frames = np.arange(SIZE)[None] + STEP * np.arange(SEES)[:, None]
        self.quiet = 0

    def step(self, new):
        """Takes hop * STEP new samples of both sides, gives as many back, a moment older."""
        size = self.hop * STEP
        self.heard = np.concatenate([self.heard[:, size:], new], 1)
        first = SEES - AHEAD - self.hop
        out = np.concatenate([self.sum[:, size:], np.zeros((2, size), "f4")], 1)
        if np.abs(self.heard).max() > 1e-4:  # paused music costs nothing
            tones = np.fft.rfft(self.heard[:, self.frames] * WINDOW, axis=-1)
            loud = np.abs(tones[:, :, :BINS]).astype("f4")[:, None]
            voice, rest = (model.run(None, {"x": loud})[0][:, 0, first:first + self.hop] ** 2 for model in self.models)
            keep = (rest + 1e-10) / (rest + voice + 2e-10)
            keep = np.concatenate([keep, np.repeat(keep[:, :, -64:].mean(-1, keepdims=True), SIZE // 2 + 1 - BINS, -1)], -1)
            keep = keep + self.voice * (1 - keep)
            parts = np.fft.irfft(tones[:, first:first + self.hop] * keep, SIZE, axis=-1) * WINDOW / 1.5
            for n in range(self.hop):
                out[:, n * STEP:n * STEP + SIZE] += parts[:, n].astype("f4")
        self.sum = out
        return out[:, :size]


def test():
    hop, noise = 11, np.random.default_rng(1)
    remover, took = Remover(hop), []
    for _ in range(30):
        new = noise.normal(0, 0.1, (2, hop * STEP)).astype("f4")
        began = time.perf_counter()
        remover.step(new)
        took.append(time.perf_counter() - began)
    say(took=round(sorted(took[4:])[-4], 4), step=hop * STEP / RATE)  # nearly the slowest


def play(hop, sink):
    remover, size = Remover(hop), hop * STEP
    for _ in range(2):
        remover.step(np.full((2, size), 0.01, "f4"))  # the first ones are slower
    remover.step(np.zeros((2, size), "f4"))
    remover.heard[:], remover.sum[:] = 0, 0
    sound = ["--raw", "--format=s16le", f"--rate={RATE}", "--channels=2"]
    ears = subprocess.Popen(["parec", f"--device={sink}.monitor", "--latency-msec=40", "--client-name=Nightdeck karaoke", *sound],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    mouth = subprocess.Popen(["pacat", "--playback", "--latency-msec=200", "--client-name=Nightdeck karaoke", "--stream-name=Nightdeck karaoke",
                              "--property=state.restore-target=false", "--property=state.restore-props=false", *sound],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def end(code=0):
        for one in (ears, mouth):
            one.kill()
        os._exit(code)

    def told():
        for line in sys.stdin:
            try:
                remover.voice = min(1.0, max(0.0, float(line)))
            except ValueError:
                pass
        end()

    waiting = queue.Queue()

    def hear():
        while len(block := ears.stdout.read(size * 4)) == size * 4:
            waiting.put(block)
        end(1)

    threading.Thread(target=told, daemon=True).start()
    threading.Thread(target=hear, daemon=True).start()
    late, first = [], True
    try:
        while True:
            block = waiting.get()
            if waiting.qsize() * size / RATE > 0.7:  # cannot keep up: go on with the newest sound
                while waiting.qsize():
                    block = waiting.get()
                late = [one for one in late if time.monotonic() - one < 60] + [time.monotonic()]
                if len(late) > 3:
                    end(3)
            new = np.frombuffer(block, "<i2").reshape(-1, 2).T.astype("f4") / 32768
            out = (np.clip(remover.step(new), -1, 1) * 32767).astype("<i2").T.tobytes()
            if first:
                first, out = False, bytes(int(LEAD * RATE) * 4) + out
                say(ready=True, delay=round(((AHEAD - 1) * STEP + SIZE + size) / RATE + LEAD + 0.1, 3))
            mouth.stdin.write(out)
            mouth.stdin.flush()
    except (BrokenPipeError, OSError):
        end(1)


if __name__ == "__main__":
    test() if sys.argv[2] == "test" else play(int(sys.argv[2]), sys.argv[3])
