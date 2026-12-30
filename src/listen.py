# Nightdeck: the music on another device, in its browser. Copyright (C) 2026 crash101g. GPL-3.0-or-later.
"""A copy of what Nightdeck's music services play goes to the devices that ask for it, while they ask for it. It is taken off
beside the way to the speakers, which stays as it is. Other programs and microphones are not in it, and nothing is saved.

While someone listens, the speakers of the computer can be switched off. If the last listener is then lost, the music pauses, as it
does when headphones are pulled out."""
import collections
import json
import os
import select
import shutil
import subprocess
import threading
import time

RATE = 48000
BLOCK = RATE // 50 * 4  # 20 ms of 16 bit stereo
LATE = 50  # blocks that wait for a slow device before the oldest are dropped
MOST = 4  # listeners at once
GRACE = 12  # seconds a lost device has to come back
NAME = "nightdeck_listen"
QUIET = {"stdin": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}


def pactl(*what):
    return subprocess.run(["pactl", *what], check=True, capture_output=True, text=True, timeout=5, env={**os.environ, "LC_ALL": "C"}).stdout


def wanted(dump, services):
    """The links to make and to cut, so that every Nightdeck sound that goes to the speakers also goes to the tap, and nothing else."""
    nodes, ports, links = {}, collections.defaultdict(list), []
    for one in dump:
        info = one.get("info") or {}
        props, kind = info.get("props") or {}, one.get("type", "")
        if kind.endswith(":Node"):
            nodes[one["id"]] = props
        elif kind.endswith(":Port"):
            ports[props.get("node.id")].append((one["id"], info.get("direction"), props.get("audio.channel")))
        elif kind.endswith(":Link"):
            links.append((info["output-node-id"], info["output-port-id"], info["input-node-id"], info["input-port-id"]))
    tap = next((key for key, props in nodes.items() if props.get("node.name") == NAME), None)
    if tap is None:
        return set(), set()
    into = {side: port for port, way, side in ports[tap] if way == "input"}
    there, found = {(a, b) for _, a, to, b in links if to == tap}, set()
    for key, props in nodes.items():
        if props.get("media.class") != "Stream/Output/Audio" or props.get("nightdeck.service") not in services and props.get("media.name") != "Nightdeck karaoke":
            continue
        ends = {nodes.get(to, {}).get("node.name") for start, _, to, _ in links if start == key} - {NAME, None}
        if not ends or "nightdeck_karaoke" in ends:  # goes through karaoke first, whose result is taken instead
            continue
        for port, way, side in ports[key]:
            for to in ([into.get(side)] if side in into else into.values()) if way == "output" else ():
                if to:
                    found.add((port, to))
    return found - there, there - found


class Listen:
    def __init__(self, runtime, hub, log, services, pause):
        self.mark, self.hub, self.log, self.services, self.pause = os.path.join(runtime, "speakers-off"), hub, log, services, pause
        self.lock, self.ears, self.process, self.muted, self.closed = threading.RLock(), {}, None, "", False
        try:  # left behind by a crash
            with open(self.mark) as f:
                self.muted = f.read().strip()
            self.speakers(True)
        except OSError:
            pass

    def public(self):
        with self.lock:
            return {"listening": sorted({name for name, _ in self.ears.values()}), "speakers": not self.muted}

    def tell(self):
        self.hub.send("sound", self.public())

    # ------------------------------------------------------------ the speakers of the computer
    def speakers(self, on):
        with self.lock:
            if on and self.muted:
                try:
                    pactl("set-sink-mute", self.muted, "0")
                except subprocess.SubprocessError as error:  # that output is not there any more
                    self.log("speakers:", error)
                self.muted = ""
                try:
                    os.remove(self.mark)
                except OSError:
                    pass
            elif not on and not self.muted:
                if not self.ears:
                    raise RuntimeError("Play the sound on this device first.")
                name = pactl("get-default-sink").strip()
                with open(os.open(self.mark, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                    f.write(name)
                pactl("set-sink-mute", name, "1")
                self.muted = name
        self.tell()

    def lost(self):
        """The last listener is gone. The room must not suddenly fill with music."""
        time.sleep(GRACE)
        with self.lock:
            if self.ears or not self.muted or self.closed:
                return
        try:
            self.pause()
            time.sleep(1)
        finally:
            self.speakers(True)

    # ------------------------------------------------------------ the sound
    def join(self, name):
        with self.lock:
            if self.closed or len(self.ears) >= MOST:
                raise RuntimeError(f"Up to {MOST} devices can listen at once.")
            if not all(shutil.which(one) for one in ("pw-record", "pw-dump", "pw-link", "pactl")):
                raise RuntimeError("Listening on a device needs PipeWire and its tools (pipewire-bin) on the computer.")
            box, bell = collections.deque(maxlen=LATE), threading.Event()
            self.ears[id(box)] = (name, (box, bell))
            if not self.process:
                self.process = True
                threading.Thread(target=self.run, daemon=True).start()
        self.tell()
        return id(box), box, bell

    def leave(self, key):
        with self.lock:
            self.ears.pop(key, None)
            last = not self.ears and self.muted
        self.tell()
        if last:
            threading.Thread(target=self.lost, daemon=True).start()

    def run(self):
        """Lives as long as someone listens. The guard ends the recorder together with this thread."""
        guard, began = shutil.which("setpriv"), 0
        while True:
            with self.lock:
                if not self.ears or self.closed:
                    self.process = None
                    return
            if time.monotonic() - began < 2:
                time.sleep(2)
            began = time.monotonic()
            props = '{ node.name = "%s" node.description = "Nightdeck on another device" node.autoconnect = false node.always-process = true state.restore-props = false }' % NAME
            tap = subprocess.Popen(([guard, "--pdeathsig", "KILL"] if guard else []) + ["pw-record", "--raw", "--target", "0", "--latency", "40ms", "--rate", str(RATE),
                                   "--channels", "2", "--format", "s16", "-P", props, "-"], stdout=subprocess.PIPE, **QUIET)
            threading.Thread(target=self.follow, args=(tap,), daemon=True).start()
            try:
                self.pump(tap)
            finally:
                tap.kill()
                tap.wait()
                tap.stdout.close()

    def pump(self, tap):
        out, rest = tap.stdout.fileno(), b""
        while True:
            ready = select.select([out], [], [], 0.5)[0]
            with self.lock:
                ears = [ear for _, ear in self.ears.values()]
            if not ears or self.closed:
                return
            if not ready:
                continue
            new = os.read(out, 65536)
            if not new:
                return self.log("listen: the recorder stopped")
            rest += new
            while len(rest) >= BLOCK:
                block, rest = rest[:BLOCK], rest[BLOCK:]
                for box, bell in ears:
                    box.append(block)
                    bell.set()

    def follow(self, tap):
        """New songs and services bring new sounds: each is tapped as soon as it is there."""
        news = subprocess.Popen(["pactl", "subscribe"], stdout=subprocess.PIPE, **QUIET)
        try:
            while tap.poll() is None:
                try:
                    dump = json.loads(subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=5).stdout or "[]")
                    new, old = wanted(dump, self.services)
                    for way, start, end in [("-d", *pair) for pair in old] + [("-L", *pair) for pair in new]:
                        subprocess.run(["pw-link", way, str(start), str(end)], stdout=subprocess.DEVNULL, timeout=5, **QUIET)
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                    self.log("listen:", error)
                end = time.monotonic() + 1.5
                while (left := end - time.monotonic()) > 0 and tap.poll() is None:
                    if news.poll() is not None:
                        time.sleep(min(0.3, left))
                    elif select.select([news.stdout], [], [], min(0.3, left))[0] and b"sink-input" in os.read(news.stdout.fileno(), 65536):
                        time.sleep(0.03)
                        break
        finally:
            news.kill()
            news.wait()
            news.stdout.close()

    def close(self):
        with self.lock:
            self.closed = True
            self.ears.clear()
        self.speakers(True)
