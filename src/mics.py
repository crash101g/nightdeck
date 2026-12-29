# Nightdeck: live microphones for karaoke. Copyright (C) 2026 crash101g. GPL-3.0-or-later.
"""Every microphone gets a PipeWire filter-chain of its own (strip.py), which plays straight to the speakers. It never meets
the voice removal: that only listens to the music's own output. Phones come in through phones.py.

One thread starts and stops everything, because the guard that ends a chain with Nightdeck is tied to the thread that made it.
Sound is listened to for the level meters, the feedback guard and the delay test. None of it is kept, saved or sent."""
import array
import cmath
import json
import math
import os
import queue
import re
import select
import shutil
import socket
import subprocess
import sys
import threading
import time

import qr
import strip

BUFFERS = {"fast": (64, 0), "normal": (128, 1), "safe": (256, 2), "extra": (512, 3)}  # samples in one go; how careful with the Wi-Fi of phones
STEPS = list(BUFFERS)
HEAR = 16000  # what the meters and the feedback guard listen at
QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}


def ask(*what):
    done = subprocess.run(["pactl", "-f", "json", *what], capture_output=True, text=True, timeout=5)
    return json.loads(done.stdout or "[]")


def spectrum(x):
    """A plain fast Fourier transform; the length is a power of two."""
    n = len(x)
    out = [complex(x[int(f"{i:0{n.bit_length() - 1}b}"[::-1], 2)]) for i in range(n)]
    size = 2
    while size <= n:
        turn = [cmath.exp(-2j * math.pi * k / size) for k in range(size // 2)]
        for start in range(0, n, size):
            for k in range(size // 2):
                a, b = out[start + k], out[start + k + size // 2] * turn[k]
                out[start + k], out[start + k + size // 2] = a + b, a - b
        size *= 2
    return out


class Howl:
    """Feedback is one pure tone that stays put and does not fade. Singing has overtones and moves."""
    SIZE = 512
    SHAPE = [0.5 - 0.5 * math.cos(2 * math.pi * i / 512) for i in range(512)]

    def __init__(self):
        self.pitch, self.times, self.loud = 1.0, 0, 0.0

    def hear(self, block):
        """512 samples; the frequency of a howl, or 0."""
        loud = math.sqrt(sum(x * x for x in block) / len(block)) / 32768
        if loud < 0.03:
            self.times = 0
            return 0
        power = [abs(v) ** 2 for v in spectrum([x * w for x, w in zip(block, self.SHAPE)])[:self.SIZE // 2]]
        top = max(range(4, len(power) - 2), key=power.__getitem__)
        near = sum(power[top - 2:top + 3])
        pure = near / (sum(power[2:]) + 1e-9) > 0.97
        pitch = sum((top + k) * power[top + k] for k in range(-2, 3)) / near
        same = abs(pitch / self.pitch - 1) < 0.004 and loud > self.loud * 0.9  # no voice holds a note this still
        self.times = self.times + 1 if pure and (same or not self.times) else int(pure)
        self.pitch, self.loud = pitch, loud
        if self.times < 16:  # about half a second
            return 0
        self.times = 0
        return pitch * HEAR / self.SIZE


class Mic:
    """One microphone and all that belongs to it."""

    def __init__(self, key, title, source=None, phone=0):
        self.key, self.title, self.source, self.phone = key, title, source, phone
        self.here, self.on, self.settings = True, False, {**strip.DEFAULTS, "boost": strip.PHONE_BOOST if phone else 0}
        self.process, self.node, self.began, self.failed = None, None, 0.0, ""
        self.level, self.clipped, self.notches, self.state, self.stats, self.measured, self.muted = 0.0, 0.0, {}, "", {}, None, False
        self.ear = None
        self.memo = f"phone {title}" if phone else key  # settings are kept under this
        self.name = "nightdeck_mic_" + re.sub(r"\W", "_", key)[-60:]

    def live(self):
        """Whether someone could be heard through it: a phone that has gone away does not count."""
        return bool(self.process) and (not self.phone or self.state == "live")

    def public(self):
        return {"key": self.key, "title": self.title, "kind": "phone" if self.phone else "wired", "here": self.here, "on": self.on, "muted": self.muted,
                "settings": self.settings, "state": self.state, "error": self.failed, "measured": self.measured,
                "notches": [round(hz) for hz in self.notches]}


class Mics:
    def __init__(self, data, runtime, hub, log, browser, control, music, smart=lambda: False):
        self.data, self.runtime, self.hub, self.log = data, runtime, hub, log
        self.browser, self.control, self.music_streams, self.smart = browser, control, music, smart
        self.mics, self.todo, self.lock, self.closing = {}, queue.Queue(), threading.RLock(), False
        self.file = os.path.join(data, "mics.json")
        self.buffer, self.auto, self.music, self.saved = "normal", True, 100, {}
        self.phones, self.address, self.invite, self.until, self.mark, self.error, self.relay = None, "", "", 0, "", "", False
        self.told = 0
        self.dj, self.low, self.sense, self.talk = False, 55, 50, False  # DJ mode, music while talking, how easily, held down
        self.dip, self.spoke, self.ducker = 1.0, 0.0, None  # what is left of the music now
        self.window, self.xruns, self.testing, self.thread, self.watch = None, 0, "", None, 0
        try:
            with open(self.file, encoding="utf-8") as f:
                got = json.load(f)
            self.buffer = got["buffer"] if got.get("buffer") in BUFFERS and got.get("auto") is False else "normal"  # automatic starts over each time
            self.auto, self.music = got.get("auto") is not False, min(100, max(0, int(got.get("music", 100))))
            self.low, self.sense = min(100, max(0, int(got.get("low", 55)))), min(100, max(0, int(got.get("sense", 50))))
            self.saved = {str(key)[:200]: strip.clean({"boost": strip.PHONE_BOOST if key.startswith("phone ") else 0, **one}) for key, one in list(got.get("mics", {}).items())[:50]}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    # ------------------------------------------------------------ what the page sees and asks
    def why_not(self):
        missing = [name for name in ("pipewire", "pactl", "parec", "pw-dump", "pw-cli") if not shutil.which(name)]
        return "Microphones need PipeWire and the pulseaudio-utils package." if missing else ""

    def public(self):
        with self.lock:
            self.told += 1  # an answer and a piece of news can cross on their way: the page keeps the newest
            return {"n": self.told, "no": self.why_not(), "mics": [one.public() for one in self.mics.values() if one.here or one.on], "buffer": self.buffer, "auto": self.auto,
                    "music": self.music, "dj": self.dj, "low": self.low, "sense": self.sense, "talk": self.talk, "phones": bool(self.phones), "ready": self.relay, "invite": self.invite if time.monotonic() < self.until else "",
                    "code": qr.grid(self.invite) if self.invite and time.monotonic() < self.until else None, "mark": self.mark,
                    "error": self.error, "xruns": self.xruns, "testing": self.testing, "milliseconds": round(1000 * BUFFERS[self.buffer][0] / strip.RATE, 1)}

    def tell(self):
        self.hub.send("mics", self.public())

    def do(self, data):
        """An order from the page. Those that take time are left to the thread."""
        if self.why_not():
            raise RuntimeError(self.why_not())
        what, one = data["do"], self.mics.get(str(data.get("key")))
        if not self.thread:
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()
        if what == "look":
            self.watch = time.monotonic()
        elif what == "settings" and one:
            one.settings = strip.clean(data["settings"])
            self.saved[one.memo] = one.settings
            self.put(self.tune, one)
            self.put(self.save)
            return {}
        elif what == "mute" and one:
            one.muted = data["on"] is True
            self.put(self.tune, one)
        elif what in ("on", "off") and one:
            one.on, one.failed, one.muted = what == "on", "", False
            self.put(self.settle)
        elif what == "dj":
            self.dj, self.talk = data["on"] is True, False
            if self.dj and not (self.ducker and self.ducker.is_alive()):
                self.ducker = threading.Thread(target=self.duck, daemon=True)
                self.ducker.start()
        elif what == "talk" and self.dj:
            self.talk = data["on"] is True
        elif what in ("low", "sense"):
            setattr(self, what, min(100, max(0, int(data["value"]))))
            self.put(self.save)
            return {}
        elif what == "music":
            self.music = min(100, max(0, int(data["value"])))
            self.put(self.mix)
            self.put(self.save)
            return {}
        elif what == "buffer" and (data["value"] in BUFFERS or data["value"] == "auto"):
            self.auto = data["value"] == "auto"
            self.buffer = "normal" if self.auto else data["value"]
            self.put(self.again)
            self.put(self.save)
        elif what == "phones":
            self.put(self.open_phones if data["on"] is True else self.close_phones)
        elif what == "invite":
            self.order({"do": "invite"})
        elif what == "remove" and one and one.phone:
            self.order({"do": "remove", "phone": one.phone})
        elif what == "test" and one and not self.testing:
            if not one.process:
                raise RuntimeError("Turn this microphone on first.")
            self.testing = one.key
            threading.Thread(target=self.test, args=(one,), daemon=True).start()
        else:
            raise RuntimeError("That microphone is gone.")
        return self.public()

    def put(self, work, *values):
        if (work, values) not in self.todo.queue:  # a slider sends many: the last values count anyway
            self.todo.put((work, values))

    def save(self):
        new = self.file + ".new"
        with open(new, "w", encoding="utf-8") as f:
            json.dump({"buffer": self.buffer, "auto": self.auto, "music": self.music, "low": self.low, "sense": self.sense, "mics": dict(list(self.saved.items())[-50:])}, f)
        os.replace(new, self.file)

    # ------------------------------------------------------------ the one thread
    def run(self):
        news, seen, counted = None, 0.0, time.monotonic()
        while not self.closing:
            try:
                if not news or news.poll() is not None:
                    news = subprocess.Popen(["pactl", "subscribe"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                    seen = 0
                changed = False
                if select.select([news.stdout], [], [], 0)[0]:
                    text = os.read(news.stdout.fileno(), 65536)
                    changed = b"source #" in text or b"server" in text or b"'new' on sink-input" in text
                if changed or time.monotonic() - seen > 3:
                    seen = time.monotonic()
                    self.find()
                    self.mix()
                self.settle()
                if self.auto and time.monotonic() - counted > 8 and any(one.process for one in self.mics.values()):
                    self.count()
                    counted = time.monotonic()
                work, values = self.todo.get(timeout=0.15)
                work(*values)
            except queue.Empty:
                pass
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
                self.log("microphones:", repr(error))
                time.sleep(0.2)
        if news:
            news.kill()
        for one in self.mics.values():
            self.stop(one)

    def find(self):
        """Microphones that are plugged in. One that comes back keeps its settings, and is on again if it was."""
        found = {}
        for source in ask("list", "sources"):
            about = source.get("properties") or {}
            if source["name"].endswith(".monitor") or source.get("monitor_source") or about.get("device.class") == "monitor" or source["name"].startswith("nightdeck_"):
                continue
            ports = [port for port in source.get("ports") or [] if port.get("availability") != "not available"]
            if source.get("ports") and not ports:
                continue  # a socket with nothing in it
            found[source["name"]] = str(source.get("description") or source["name"])[:80]
        changed = False
        with self.lock:
            for name, title in found.items():
                one = self.mics.get(name)
                if not one:
                    one = self.mics[name] = Mic(name, title, source=name)
                    one.settings = dict(self.saved.get(name, one.settings))
                    changed = True
                elif not one.here:
                    one.here, one.failed, changed = True, "", True
            for one in self.mics.values():
                if one.source and one.here and one.source not in found:
                    one.here, changed = False, True
        if changed:
            self.tell()

    def settle(self):
        """Makes what runs match what is wanted."""
        for one in list(self.mics.values()):
            wanted = one.on and one.here and not one.failed
            if one.process and one.process.poll() is not None:
                self.log("microphones: a chain stopped by itself:", one.process.returncode)
                quick = time.monotonic() - one.began < 5
                self.stop(one)
                if quick and one.here:
                    one.on, one.failed = False, "This microphone stopped working. Turn it on again, or plug it in again."
                self.tell()
            elif wanted and not one.process:
                self.start(one)
                self.tell()
            elif not wanted and one.process:
                self.stop(one)
                self.tell()

    def start(self, one):
        size = BUFFERS[self.buffer][0]
        path = os.path.join(self.runtime, one.name + ".conf")
        text = strip.config(one.name, "Nightdeck microphone", one.source, one.settings, size, self.data, one.muted)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(text)
        guard = shutil.which("setpriv")  # ends it even if Nightdeck is killed
        process = subprocess.Popen(([guard, "--pdeathsig", "TERM"] if guard else []) + ["pipewire", "-c", path], **QUIET)
        for _ in range(30):
            time.sleep(0.05)
            if node := self.number(one.name):
                break
            if process.poll() is not None:
                break
        else:
            node = None
        if not node or process.poll() is not None:
            process.kill()
            process.wait()
            one.on, one.failed = False, "This microphone could not be started. It needs a computer that plays sound with PipeWire."
            return
        one.process, one.node, one.began, one.notches = process, node, time.monotonic(), {}
        if one.phone:
            self.order({"do": "play", "phone": one.phone, "sink": one.name, "gulp": size})
        one.ear = threading.Thread(target=self.listen, args=(one, process), daemon=True)
        one.ear.start()

    def stop(self, one):
        process, one.process, one.level, one.stats = one.process, None, 0.0, {}
        if process:
            if one.phone:
                self.order({"do": "stop", "phone": one.phone})  # before its output is gone
            process.terminate()
            try:
                process.wait(2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def again(self):
        """A new buffer size: every chain starts over."""
        self.order({"do": "buffer", "care": 1 if self.auto else BUFFERS[self.buffer][1]})
        for one in self.mics.values():
            self.stop(one)
        self.settle()
        self.tell()

    @staticmethod
    def number(name):
        done = subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=5)
        for thing in json.loads(done.stdout or "[]"):
            if ((thing.get("info") or {}).get("props") or {}).get("node.name") == name:
                return thing["id"]

    def tune(self, one):
        if one.process and one.node:
            knobs = strip.controls(one.settings, one.muted, list(one.notches))
            subprocess.run(["pw-cli", "set-param", str(one.node), "Props", "{ params = [ %s ] }" % " ".join(f'"{k}" {v}' for k, v in knobs.items())],
                           timeout=5, **QUIET)

    def mix(self):
        """The volume of the music alone. It is left as it is until someone has moved the slider."""
        if self.music < 100 or self.dip < 1 or getattr(self, "mixed", False):
            with self.lock:
                for index, wanted, now, _ in self.levels():
                    if now != wanted:
                        self.loudness(index, wanted)
            self.mixed = self.music < 100 or self.dip < 1

    def levels(self):
        """Each music stream: its number, how loud it should be, how loud it is, and whether it dips. While the AI is at work the music dips
        behind it, or the dip would be heard almost a second late."""
        def now(stream):
            return int(next(iter(stream["volume"].values()))["value_percent"].rstrip("%"))

        smart, dipped = self.smart(), round(self.music * self.dip)
        found = [(one["index"], self.music if smart else dipped, now(one), not smart) for one in self.music_streams()]
        if smart:
            found += [(one["index"], round(100 * self.dip), now(one), True) for one in ask("list", "sink-inputs") if one["properties"].get("media.name") == "Nightdeck karaoke"]
        return found

    @staticmethod
    def loudness(index, percent):
        subprocess.run(["pactl", "set-sink-input-volume", str(index), f"{percent}%"], timeout=5, **QUIET)

    def duck(self):
        """DJ mode: the music goes down quickly when someone talks, and comes back slowly after a short silence."""
        streams = []
        while not self.closing:
            there = [one for one in list(self.mics.values()) if one.live()]
            live = any(not one.muted for one in there)
            if self.talk and not there:  # the button that lets go of the music is gone with the last microphone
                self.talk = False
                self.tell()
            wanted = self.low / 100 if self.dj and live and (self.talk or time.monotonic() - self.spoke < 0.9) else 1.0
            if abs(wanted - self.dip) < 0.005:
                streams = []
                if not self.dj and self.dip == 1:
                    return
                time.sleep(0.03)
                continue
            began = time.monotonic()
            try:
                if not streams:
                    streams = [index for index, _, _, dips in self.levels() if dips]
                    if not streams:  # nothing is playing
                        self.dip = wanted
                        continue
                step = (1 - self.low / 100 + 0.01) / (4 if wanted < self.dip else 16)
                self.dip = max(wanted, self.dip - step) if wanted < self.dip else min(wanted, self.dip + step)
                self.mixed = True
                percent = round(100 * self.dip) if self.smart() else round(self.music * self.dip)
                with self.lock:
                    for index in streams:
                        self.loudness(index, percent)
            except (OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as error:
                self.log("microphones:", repr(error))
                streams = []
            time.sleep(max(0, 0.05 - (time.monotonic() - began)))
        self.dip = 1.0

    def count(self):
        """How often sound did not come in time. When it happens a lot, the buffers grow by one step."""
        done = subprocess.run(["pw-top", "-b", "-n", "2"], capture_output=True, text=True, timeout=8, env={**os.environ, "COLUMNS": "300"})
        total = 0
        for line in done.stdout.split("ID  QUANT")[-1].splitlines():
            if "nightdeck_mic_" in line and "_out" in line:
                parts = line.split()
                total += int(parts[8]) if len(parts) > 8 and parts[8].isdigit() else 0
        new, self.seen_xruns = total - getattr(self, "seen_xruns", total), total
        if new > 0:
            self.xruns += new
        self.rough = getattr(self, "rough", 0) + 1 if new >= 4 else 0
        if self.rough >= 2 and self.auto and self.buffer != STEPS[-1]:
            self.buffer, self.rough = STEPS[STEPS.index(self.buffer) + 1], 0
            self.log("microphones: larger buffers:", self.buffer)
            self.again()

    # ------------------------------------------------------------ listening
    def listen(self, one, process):
        """The level meter and the feedback guard, from what this microphone hears."""
        device = one.source or one.name + ".monitor"
        ear = subprocess.Popen(["parec", f"--device={device}", "--raw", "--format=s16le", f"--rate={HEAR}", "--channels=1", "--latency-msec=40",
                                "--client-name=Nightdeck level meter"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        howl, told, over = Howl(), 0.0, 0
        try:
            while one.process is process and process.poll() is None:
                if not select.select([ear.stdout], [], [], 0.5)[0]:
                    continue
                data = ear.stdout.read(1024)
                if len(data) < 1024:
                    break
                block = array.array("h", data)
                top = max(max(block), -min(block)) / 32768
                one.level = max(top, one.level * 0.8)
                now = time.monotonic()
                enough = 10 ** ((-10 - self.sense * 0.4) / 20)  # -10 to -50 dB, 50 is -30
                over = over + 1 if top * 10 ** (one.settings["boost"] / 20) > enough and not one.muted else 0
                if over > 1:
                    self.spoke = now
                if top > 0.985:
                    one.clipped = now
                if one.settings["guard"] and not one.muted and (hz := howl.hear(block)):
                    one.notches = dict([*((k, v) for k, v in one.notches.items() if abs(k / hz - 1) > 0.04), (hz, now)][-3:])
                    self.put(self.tune, one)
                    self.tell()
                elif one.notches and now - min(one.notches.values()) > 25:  # try without the oldest again
                    one.notches.pop(min(one.notches, key=one.notches.get))
                    self.put(self.tune, one)
                    self.tell()
                if now - told > 0.09:
                    told = now
                    self.hub.send("miclevel", {"key": one.key, "level": round(one.level, 3), "clipped": now - one.clipped < 1.5, "stats": one.stats})
        finally:
            ear.kill()
            ear.wait()
            ear.stdout.close()

    # ------------------------------------------------------------ phones
    @staticmethod
    def home():
        """This computer's address on the home network. Nothing is sent to find it."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect(("192.0.2.1", 9))
                return s.getsockname()[0]
            except OSError:
                return ""

    def open_phones(self):
        if self.phones:
            return
        self.error, self.address = "", self.home()
        if not self.address or self.address.startswith("127."):
            self.error = "This computer is not on a network. Connect it to the same Wi-Fi or router as your phone."
        elif not shutil.which("openssl"):
            self.error = "Phones need the openssl package on this computer."
        if self.error:
            return self.tell()
        env = {**os.environ, "PULSE_PROP": "node.dont-reconnect=true node.dont-fallback=true state.restore-target=false state.restore-props=false",
               "PIPEWIRE_PROPS": '{ node.dont-reconnect = true node.dont-fallback = true media.name = "Nightdeck microphone" }'}
        self.phones = subprocess.Popen([sys.executable, "-I", os.path.join(os.path.dirname(os.path.realpath(__file__)), "phones.py"),
                                        os.path.join(self.data, "phones"), self.address], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
        threading.Thread(target=self.hear_phones, args=(self.phones,), daemon=True).start()
        self.order({"do": "buffer", "care": 1 if self.auto else BUFFERS[self.buffer][1]})
        self.tell()

    def order(self, what):
        phones = self.phones
        if phones:
            try:
                phones.stdin.write(json.dumps(what) + "\n")
                phones.stdin.flush()
            except (OSError, ValueError):
                pass

    def hear_phones(self, phones):
        for line in phones.stdout:
            try:
                self.news(json.loads(line))
            except Exception as error:  # this thread must go on reading
                self.log("phones:", repr(error))
                if not self.relay:
                    self.error = "The part that receives phones did not start. Close it to phones and try again."
                    self.tell()
        if self.phones is phones:
            self.error = "" if self.closing else "The door for phones closed by itself. Open it again."
            self.put(self.close_phones)

    def news(self, what):
        if "stats" in what:
            for one in self.mics.values():
                if one.phone and str(one.phone) in what["stats"]:
                    one.stats = {**what["stats"][str(one.phone)], "gulp": round(1000 * BUFFERS[self.buffer][0] / strip.RATE, 1)}
            return
        if "ready" in what:
            self.mark = what["mark"]
            control = self.control()
            self.window = self.browser.open("microphones", what["relay_url"], "400,300", control=control, flags=["--disable-features=WebRtcHideLocalIpsWithMdns", "--mute-audio"])
            control.started()
            self.order({"do": "invite"})
        elif "relay" in what:
            self.relay = what["relay"]
        elif "invite" in what:
            self.invite, self.until = what["invite"], time.monotonic() + 590
        elif "phone" in what:
            key = f"phone {what['phone']}"
            with self.lock:
                one = self.mics.get(key)
                if what["state"] == "gone":
                    if one:
                        one.on = one.here = False
                        self.put(self.settle)
                elif not one or not one.here:
                    one = self.mics[key] = Mic(key, what["name"], phone=what["phone"])
                    one.settings = dict(self.saved.get(one.memo, one.settings))
                    one.on = True  # scanning the code was the yes
                    self.put(self.settle)
                    self.order({"do": "invite"})  # the last one is used up
                if one:
                    one.state = what["state"]
        elif "error" in what:
            self.error = what["error"]
        self.tell()

    def close_phones(self):
        phones, self.phones = self.phones, None
        self.invite, self.relay = "", False
        for key, one in list(self.mics.items()):
            if one.phone:
                one.on = one.here = False
                self.stop(one)
                self.mics.pop(key, None)
        if phones:
            try:
                phones.stdin.close()
                phones.wait(2)
            except (OSError, subprocess.TimeoutExpired):
                phones.kill()
                phones.wait()
            self.browser.close("microphones", self.window, 3)
        if not self.closing:
            self.tell()

    # ------------------------------------------------------------ how long it really takes
    def test(self, one):
        """Plays short chirps on the speakers. What the speakers play is listened to: first comes the chirp itself, then the same
        chirp as the microphone heard it. The time between is speaker + air + microphone + everything in Nightdeck: the delay
        a singer has. No clocks need to agree."""
        rate, long, times, muted = 12000, 0.04, 6, []
        try:
            size = int(rate * long)
            chirp = [math.sin(2 * math.pi * (1500 * t + (4500 - 1500) / (2 * long) * t * t)) * math.sin(math.pi * i / size) for i in range(size) for t in [i / rate]]
            one.measured = None
            self.tell()
            for other in self.mics.values():  # the others would answer too
                if other is not one and other.process and not other.muted:
                    other.muted = True
                    muted.append(other)
                    self.put(self.tune, other)
            time.sleep(0.4)
            ear = subprocess.Popen(["parec", "--device=@DEFAULT_MONITOR@", "--raw", "--format=s16le", f"--rate={rate}", "--channels=1", "--latency-msec=20"],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            mouth = subprocess.Popen(["pacat", "--playback", "--raw", "--format=s16le", f"--rate={rate}", "--channels=1", "--client-name=Nightdeck delay test"],
                                     stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            sound = array.array("h", [int(x * 12000) for x in chirp] + [0] * int(rate * 0.6))
            mouth.stdin.write(array.array("h", [0] * (rate // 2)).tobytes() + sound.tobytes() * times)
            mouth.stdin.close()
            heard = array.array("h", ear.stdout.read(int(rate * (times * 0.64 + 1.6)) * 2))
            for process in (ear, mouth):
                process.kill()
                process.wait()
            one.measured = self.find_echo(heard, chirp, rate, times) or {"error": "The microphone did not hear the test sound. Pause the music, turn the "
                                                                         "speakers up, hold the microphone near them and try again."}
            if "ms" in one.measured and (s := one.stats):  # how much of it is Nightdeck and the Wi-Fi
                one.measured["ours"] = min(round(one.measured["ms"]), round((s.get("rtt") or 0) / 2 + s["packet"] + s["buffer"] + s["card"] + s["gulp"]))
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            self.log("microphones:", repr(error))
            one.measured = {"error": "The test did not work."}
        finally:
            for other in muted:
                other.muted = False
                self.put(self.tune, other)
            self.testing = ""
            self.tell()

    @staticmethod
    def find_echo(heard, chirp, rate, times):
        def match(at):
            part = heard[at:at + len(chirp)]
            return sum(a * b for a, b in zip(part, chirp))

        found, at, gap = [], 0, int(rate * 0.64)
        while at + gap < len(heard) and len(found) < times:
            start = next((i for i in range(at, len(heard)) if abs(heard[i]) > 2500), None)
            if start is None or start + gap > len(heard) + int(rate * 0.1):
                break
            first = max(range(max(0, start - 90), start + 60), key=match)
            whole = match(first)
            later = [(abs(match(i)), i) for i in range(first + int(rate * 0.004), min(first + int(rate * 0.4), len(heard) - len(chirp)))]
            if later:
                best, where = max(later)
                usual = sorted(value for value, _ in later)[len(later) // 2]
                early = next(i for value, i in later if value > best * 0.7)  # the direct way, not a wall
                top = max((pair for pair in later if early <= pair[1] < early + 30))[1]
                if best > whole * 0.01 and best > usual * 8:
                    found.append((top - first) * 1000 / rate)
            at = first + gap - 60
        if len(found) < 3:
            return None
        found.sort()
        if found[-2] - found[1] > 25:  # guesses, not an echo
            return None
        return {"ms": round(found[len(found) // 2], 1), "low": round(found[0], 1), "high": round(found[-1], 1), "tries": len(found)}

    def close(self):
        self.closing = True
        if self.thread:
            self.thread.join(6)
        if self.phones:
            self.close_phones()
