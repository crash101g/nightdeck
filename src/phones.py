#!/usr/bin/python3 -I
# Nightdeck: phones as microphones. Copyright (C) 2026 crash101g. GPL-3.0-or-later.
"""A process of its own, which only runs while phones may join. It has two doors:

* one on the home network, https only, with nothing behind it but the microphone page, pairing and one WebRTC offer;
* one on this computer (127.0.0.1), for the hidden browser that is the other end of WebRTC. It hands the sound over here.

phones.py FOLDER ADDRESS     reads orders and writes news as lines of JSON, and ends when its input ends"""
import array
import base64
import collections
import ctypes
import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import queue
import re
import secrets
import select
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
MOST = 4  # phones at once
PAIR_FOR = 600  # seconds a QR code is good for
FILES = {"/": ("phone.html", "text/html; charset=utf-8"), "/phone.js": ("phone.js", "text/javascript; charset=utf-8"),
         "/phone-sound.js": ("phone-sound.js", "text/javascript; charset=utf-8")}
SAY = threading.Lock()


def say(**what):
    with SAY:
        print(json.dumps(what), flush=True)


# ------------------------------------------------------------------ playing
class Alsa:
    """PipeWire's ALSA door: the quickest way in for a program that hands over its sound itself."""

    def __init__(self, sink, rate, gulp):
        lib = self.lib = ctypes.CDLL("libasound.so.2")
        lib.snd_pcm_writei.restype = ctypes.c_long
        lib.snd_pcm_writei.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_ulong]
        lib.snd_pcm_delay.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_long)]
        lib.snd_pcm_recover.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        lib.snd_pcm_close.argtypes = [ctypes.c_void_p]
        os.environ["PIPEWIRE_LATENCY"] = f"{gulp}/48000"
        self.to, self.rate = ctypes.c_void_p(), rate
        if lib.snd_pcm_open(ctypes.byref(self.to), f"pipewire:NODE={sink}".encode(), 0, 0) < 0:
            raise OSError("no ALSA door")
        if lib.snd_pcm_set_params(self.to, 2, 3, 1, rate, 1, max(5400, gulp * 42)) < 0:
            lib.snd_pcm_close(self.to)
            raise OSError("no ALSA door")

    def write(self, data):
        done = self.lib.snd_pcm_writei(self.to, data, len(data) // 2)
        if done < 0:  # it ran dry
            if self.lib.snd_pcm_recover(self.to, int(done), 1) < 0 or self.lib.snd_pcm_writei(self.to, data, len(data) // 2) < 0:
                raise OSError("the output is gone")

    def delay(self):
        frames = ctypes.c_long()
        return max(0, frames.value) * 1000 / self.rate if self.lib.snd_pcm_delay(self.to, ctypes.byref(frames)) == 0 else 0

    def close(self):
        self.lib.snd_pcm_close(self.to)


class Pulse:
    """The same through libpulse, which is always there but some 10 ms slower."""

    class Spec(ctypes.Structure):
        _fields_ = [("format", ctypes.c_int), ("rate", ctypes.c_uint32), ("channels", ctypes.c_uint8)]

    class Room(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint32) for name in ("maxlength", "tlength", "prebuf", "minreq", "fragsize")]

    def __init__(self, sink, rate, gulp):
        lib = self.lib = ctypes.CDLL("libpulse-simple.so.0")
        lib.pa_simple_new.restype = ctypes.c_void_p
        lib.pa_simple_new.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p,
                                      ctypes.POINTER(self.Spec), ctypes.c_void_p, ctypes.POINTER(self.Room), ctypes.c_void_p]
        lib.pa_simple_write.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p]
        lib.pa_simple_get_latency.restype = ctypes.c_uint64
        lib.pa_simple_get_latency.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.pa_simple_free.argtypes = [ctypes.c_void_p]
        size = max(256, gulp) * 2
        self.to = lib.pa_simple_new(None, b"Nightdeck microphone", 1, sink.encode(), b"Nightdeck microphone", self.Spec(3, rate, 1), None,
                                    self.Room(size * 8, size, size, size // 4, 0xFFFFFFFF), None)
        if not self.to:
            raise OSError("the sound system said no")

    def write(self, data):
        if self.lib.pa_simple_write(self.to, data, len(data), None) < 0:
            raise OSError("the output is gone")

    def delay(self):
        return self.lib.pa_simple_get_latency(self.to, None) / 1000

    def close(self):
        self.lib.pa_simple_free(self.to)


class Voice:
    """Plays one phone. The network delivers unevenly, so a few packets wait here. How many follows from what the network
    usually does: enough for nearly all packets of the last seconds. A rare hiccup is heard as a short gap, and does not make the
    singer late from then on. Those that are never needed are left out, which also makes up for a phone whose clock runs fast."""
    REACH = {0: (0.97, 3), 1: (0.98, 7), 2: (0.995, 11), 3: (0.999, 16)}  # care: share of packets in time, most packets to wait for
    BIT = 64  # samples handed over at a time

    def __init__(self, number, sink, care, gulp):
        self.number, self.sink, self.care, self.gulp = number, sink, care, gulp
        self.late, self.count = collections.deque(maxlen=800), 0  # when the last packets came, against when they were made
        self.waiting, self.lock, self.next, self.newest, self.arrived = {}, threading.Lock(), None, 0, 0.0
        self.size, self.rate, self.extra, self.gaps, self.lost, self.fill, self.card = 256, 48000, 1, 0, 0, 0, 0.0
        self.about, self.alive = {}, True
        threading.Thread(target=self.play, daemon=True).start()

    def packet(self, data):
        """4 bytes number, 2 bytes rate in tens of hertz, 2 empty, then 16-bit samples."""
        if len(data) < 8 + 64 * 2 or len(data) > 8 + 1024 * 2 or len(data) % 2:
            return
        number, rate, _ = struct.unpack("<IHH", data[:8])
        if not 800 <= rate <= 9600:
            return
        with self.lock:
            jump = self.next is not None and not -400 < number - self.next < 400
            if (rate * 10, (len(data) - 8) // 2) != (self.rate, self.size) or jump:
                self.waiting.clear()
                self.next = None
                self.rate, self.size = rate * 10, (len(data) - 8) // 2
                self.late.clear()
            if self.next is None or number >= self.next:
                self.waiting[number] = data[8:]
                self.newest = max(self.newest, number) if self.next is not None else number
            self.arrived = time.monotonic()
            self.late.append(self.arrived - number * self.size / self.rate)
            self.count += 1
            if self.count % 40 == 0 or len(self.late) == 20:
                self.extra = self.usual()

    def usual(self):
        """How many packets to keep besides the one being played."""
        share, most = self.REACH[self.care]
        late = sorted(self.late)
        wait = late[int((len(late) - 1) * share)] - late[0]
        return min(most, max(1 if self.care else 0, round(wait * self.rate / self.size + 0.3)))

    def open(self):
        for door in (Alsa, Pulse):
            try:
                return door(self.sink, self.rate, self.gulp)
            except (OSError, AttributeError):
                continue

    @staticmethod
    def blend(a, b):
        a, b = array.array("h", a), array.array("h", b)
        n = len(a)
        return array.array("h", (int((x * (n - i) + y * i) / n) for i, (x, y) in enumerate(zip(a, b)))).tobytes()

    def play(self):
        try:
            self.run()
        except OSError:
            self.alive = False

    def run(self):
        out, made_for, last, holding = None, None, None, True
        lows, since = collections.deque(maxlen=30), 0  # a sixth of a second
        try:
            while self.alive:
                with self.lock:
                    now, size, fresh = (self.rate, self.size), self.size, time.monotonic() - self.arrived < 0.25
                if now != made_for:
                    if out:
                        out.close()
                    out, made_for, last, holding = self.open(), now, None, True
                    lows.clear()
                    if not out:
                        say(error="The sound system did not take a phone's sound.")
                        return
                nothing, back = bytes(size * 2), False
                with self.lock:
                    if self.next is None and self.waiting:
                        self.next = min(self.waiting)
                    have = max(0, self.newest - self.next + 1) if self.waiting else 0
                    want = 1 + self.extra
                    block = None
                    if holding and have >= want:  # start with exactly as many as wanted
                        while have > want:
                            self.waiting.pop(self.next, None)
                            self.next += 1
                            have -= 1
                        holding, back = False, True
                    if not holding and have:
                        block = self.waiting.pop(self.next, None)
                        self.next += 1
                        if block is None:
                            self.lost += 1
                            block = self.blend(last, nothing) if last else nothing
                        lows.append(have - 1)
                        spare = min(lows) - (want - 1) if len(lows) == lows.maxlen else 0
                        since += 1
                        if spare > 0:  # always more than needed: less delay
                            quiet = max(max(sound := array.array("h", block)), -min(sound)) < 400
                            leave = spare if quiet or spare > 3 else 1 if since > 12 else 0  # far behind: one jump, else step by step
                            more = self.waiting.get(self.next + leave - 1) if leave else None
                            if more:
                                for _ in range(leave):
                                    self.waiting.pop(self.next, None)
                                    self.next += 1
                                block, since = self.blend(block, more), 0
                                lows = collections.deque((low - leave for low in lows), lows.maxlen)
                    self.fill = have
                if block is None:
                    if not holding:
                        holding = True
                        lows.clear()
                        if fresh:  # the network was late, not the phone switched off
                            self.gaps += 1
                        block = self.blend(last, nothing) if last else nothing
                    last = None
                elif back:
                    last, block = block, self.blend(nothing, block)
                else:
                    last = block
                if block is None:  # look again soon: the next packet may be there any moment
                    out.write(bytes(self.BIT * 2))
                else:
                    for at in range(0, len(block), self.BIT * 2):
                        out.write(block[at:at + self.BIT * 2])
                self.card = out.delay()
        finally:
            if out:
                out.close()

    def stats(self):
        ms = 1000 * self.size / self.rate
        about = self.about
        return {"buffer": round(self.fill * ms, 1), "card": round(self.card, 1), "packet": round(ms, 1), "gaps": self.gaps, "lost": self.lost,
                "rtt": about.get("rtt"), "phone": about.get("phone"), "muted": bool(about.get("muted")), "live": time.monotonic() - self.arrived < 1}


# ------------------------------------------------------------------ who may come in
class Phones:
    def __init__(self, folder, address):
        self.folder, self.address, self.lock = folder, address, threading.RLock()
        self.pair, self.until, self.phones, self.voices, self.sinks, self.care = "", 0, {}, {}, {}, 1
        self.failed, self.relay, self.answers, self.key = collections.deque(maxlen=60), None, {}, secrets.token_urlsafe(32)

    def certificate(self):
        """A certificate for this address, made here and kept here. No one vouches for it, so phones ask once."""
        key, cert, note = (os.path.join(self.folder, name) for name in ("key.pem", "cert.pem", "address"))
        try:
            with open(note) as f:
                kept = f.read().split()
            if kept[0] == self.address and time.time() - float(kept[1]) < 300 * 86400 and os.path.exists(key):
                return key, cert
        except (OSError, ValueError, IndexError):
            pass
        os.umask(0o077)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "397",
                        "-keyout", key, "-out", cert, "-subj", "/CN=Nightdeck on this network", "-addext", f"subjectAltName=IP:{self.address}",
                        "-addext", "basicConstraints=critical,CA:FALSE", "-addext", "extendedKeyUsage=serverAuth"],
                       check=True, capture_output=True, timeout=20)
        with open(note, "w") as f:
            f.write(f"{self.address} {time.time()}")
        return key, cert

    def invite(self):
        with self.lock:
            self.pair, self.until = secrets.token_urlsafe(18), time.monotonic() + PAIR_FOR
            return self.pair

    def join(self, code, name):
        with self.lock:
            now = time.monotonic()
            while self.failed and now - self.failed[0] > 60:
                self.failed.popleft()
            if len(self.failed) >= 20:
                raise PermissionError("Too many tries. Wait a minute.")
            good = bool(self.pair) and now < self.until and hmac.compare_digest(code.encode(), self.pair.encode())
            if not good:
                self.failed.append(now)
                raise PermissionError("This code was used or is too old. Scan the new one on the computer.")
            if len(self.phones) >= MOST:
                raise PermissionError(f"There are already {MOST} phones. Remove one on the computer first.")
            self.pair = ""  # each code lets one phone in
            number = next(n for n in range(1, 256) if n not in self.phones)
            session = secrets.token_urlsafe(32)
            self.phones[number] = {"name": name, "session": hashlib.sha256(session.encode()).digest(), "state": "joined"}
        say(phone=number, name=name, state="joined")
        return session

    def who(self, session):
        digest = hashlib.sha256(session.encode()).digest()
        with self.lock:
            return next((n for n, one in self.phones.items() if hmac.compare_digest(one["session"], digest)), None)

    def state(self, number, state):
        with self.lock:
            one = self.phones.get(number)
            if not one or one["state"] == state:
                return
            one["state"] = state
        say(phone=number, name=one["name"], state=state)

    def offer(self, number, sdp):
        """Passes a phone's WebRTC offer to the hidden browser and brings back its answer."""
        if len(sdp) > 20000 or not sdp.startswith("v=0") or re.search(r"^m=(?!application )", sdp, re.M):
            raise ValueError("bad offer")
        relay, box, ticket = self.relay, queue.Queue(1), secrets.token_hex(8)
        if not relay:
            raise RuntimeError("Nightdeck is still getting ready. Try again.")
        self.answers[ticket] = box
        try:
            relay.text({"offer": sdp, "phone": number, "ticket": ticket})
            answer = box.get(timeout=10)
        except queue.Empty:
            raise RuntimeError("No answer from Nightdeck. Try again.") from None
        finally:
            self.answers.pop(ticket, None)
        # only the address on the home network, whatever else this computer has
        return "\r\n".join(line for line in answer.split("\r\n") if not line.startswith("a=candidate:") or line.split()[4] == self.address)

    def remove(self, number):
        with self.lock:
            one = self.phones.pop(number, None)
            voice, self.sinks[number] = self.voices.pop(number, None), None
        if voice:
            voice.alive = False
        if self.relay:
            self.relay.text({"close": number})
        if one:
            say(phone=number, name=one["name"], state="gone")

    def sound(self, number, data):
        voice = self.voices.get(number)
        if voice and voice.alive:
            voice.packet(data)

    def order(self, what):
        do, number = what.get("do"), what.get("phone")
        if do == "invite":
            say(invite=f"https://{self.address}:{self.port}/#{self.invite()}")
        elif do == "uninvite":
            self.pair = ""
        elif do == "remove":
            self.remove(number)
        elif do == "buffer":
            self.care = min(3, max(0, int(what["care"])))
            for voice in list(self.voices.values()):
                voice.care = self.care
        elif do == "play" and number in self.phones:
            old, self.voices[number] = self.voices.get(number), Voice(number, what["sink"], self.care, int(what["gulp"]))
            if old:
                old.alive = False
        elif do == "stop" and (voice := self.voices.pop(number, None)):
            voice.alive = False


# ------------------------------------------------------------------ the two doors
class Base(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 20
    server_version, sys_version = "Nightdeck", ""

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", kind="application/json", extra=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        for name, value in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                            ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), ("X-Frame-Options", "DENY"),
                            ("Cross-Origin-Opener-Policy", "same-origin"), ("Cross-Origin-Resource-Policy", "same-origin"),
                            ("Permissions-Policy", "microphone=(self), camera=(), geolocation=()"),
                            ("Content-Security-Policy", "default-src 'none'; script-src 'self'; worker-src 'self'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"), *extra):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def file(self, name, kind):
        with open(os.path.join(HERE, name), "rb") as f:
            self.reply(200, f.read(), kind)


class Door(Base):
    """For phones."""

    def setup(self):
        self.request.settimeout(8)
        self.request = self.server.tls.wrap_socket(self.request, server_side=True)
        super().setup()

    def fits(self):
        near = ipaddress.ip_address(self.client_address[0])
        return (near.is_private or near.is_link_local) and self.headers.get("Host") == f"{PHONES.address}:{PHONES.port}"

    def do_GET(self):
        if not self.fits():
            return self.reply(403)
        return self.file(*FILES[self.path]) if self.path in FILES else self.reply(404)

    def do_POST(self):
        length = self.headers.get("Content-Length") or ""
        if not re.fullmatch(r"[0-9]{1,5}", length) or int(length) > 32768 or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            return self.reply(413)
        body = self.rfile.read(int(length))
        if not self.fits() or self.headers.get("Origin") != f"https://{PHONES.address}:{PHONES.port}" \
                or self.headers.get("Content-Type") != "application/json":
            return self.reply(403)
        try:
            data = json.loads(body)
            if self.path == "/pair":
                name = re.sub(r"[^\w .'’()-]", "", str(data.get("name") or "")).strip()[:30] or "Phone"
                session = PHONES.join(str(data["code"])[:100], name)
                return self.reply(200, {}, extra=[("Set-Cookie", f"mic={session}; Secure; HttpOnly; SameSite=Strict; Path=/")])
            found = re.search(r"(?:^|;\s*)mic=([\w-]+)", self.headers.get("Cookie") or "")
            number = PHONES.who(found.group(1)) if found else None
            if not number:
                return self.reply(401, {"error": "Scan the code on the computer again."})
            if self.path == "/offer":
                return self.reply(200, {"answer": PHONES.offer(number, str(data["sdp"]))})
            if self.path == "/leave":
                PHONES.remove(number)
                return self.reply(200, {})
            self.reply(404)
        except PermissionError as error:
            self.reply(403, {"error": str(error)})
        except RuntimeError as error:
            self.reply(503, {"error": str(error)})
        except (ValueError, KeyError, TypeError, AttributeError):
            self.reply(400, {"error": "bad request"})


class Relay(Base):
    """For the hidden browser: its page, and one WebSocket."""

    def do_GET(self):
        path, _, key = self.path.partition("?")
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}" or not hmac.compare_digest(key.encode(), PHONES.key.encode()):
            return self.reply(403)
        if path == "/relay":
            return self.reply(200, b'<!doctype html><meta charset="utf-8"><title>Nightdeck microphones</title><script src="/relay.js?%s"></script>' % key.encode(),
                              "text/html; charset=utf-8", [("Content-Security-Policy", "connect-src 'self' ws://127.0.0.1:*")][:0])
        if path == "/relay.js":
            return self.file("relay.js", "text/javascript; charset=utf-8")
        if path != "/socket" or self.headers.get("Origin") != f"http://127.0.0.1:{self.server.server_port}":
            return self.reply(404)
        mark = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        self.close_connection = True
        self.wfile.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + mark + b"\r\n\r\n")
        self.connection.settimeout(None)
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sending, PHONES.relay = threading.Lock(), self
        say(relay=True)
        try:
            while True:
                head = self.need(2)
                size = head[1] & 127
                size = struct.unpack(">H", self.need(2))[0] if size == 126 else size
                if size == 127 or not head[0] & 128 or not head[1] & 128:
                    break
                mask, data = self.need(4), self.need(size)
                key = (mask * (size // 4 + 1))[:size]
                data = (int.from_bytes(data, "big") ^ int.from_bytes(key, "big")).to_bytes(size, "big")
                if head[0] & 15 == 2 and size:
                    PHONES.sound(data[0], data[1:])
                elif head[0] & 15 == 1:
                    self.news(json.loads(data))
                elif head[0] & 15 == 8:
                    break
        except (OSError, ValueError, EOFError):
            pass
        finally:
            if PHONES.relay is self:
                PHONES.relay = None
                say(relay=False)

    def need(self, count):
        data = self.rfile.read(count)
        if len(data) < count:
            raise EOFError
        return data

    def text(self, what):
        data = json.dumps(what).encode()
        head = bytes([129, len(data)]) if len(data) < 126 else b"\x81\x7e" + struct.pack(">H", len(data))
        with self.sending:
            try:
                self.wfile.write(head + data)
            except OSError:
                pass

    def news(self, what):
        if "answer" in what and (box := PHONES.answers.get(what.get("ticket"))):
            box.put_nowait(what["answer"])
        elif "state" in what:
            PHONES.state(what["phone"], what["state"])
        elif "about" in what and (voice := PHONES.voices.get(what["phone"])):
            about = json.loads(what["about"])
            number = lambda name: round(min(5000, max(0, float(about.get(name) or 0))), 1)
            voice.about = {"rtt": number("rtt"), "phone": number("phone"), "muted": about.get("muted") is True}


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, address):
        if not isinstance(sys.exc_info()[1], (OSError, EOFError)):
            super().handle_error(request, address)


def main():
    global PHONES
    folder, address = sys.argv[1], sys.argv[2]
    os.makedirs(folder, mode=0o700, exist_ok=True)
    PHONES = Phones(folder, address)
    key, cert = PHONES.certificate()
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(cert, key)
    door = None
    for port in (48443, 48444, 48445, 0):  # the same one each time, so that phones remember this computer
        try:
            door = Server((address, port), Door)
            break
        except OSError:
            continue
    door.tls, PHONES.port = tls, door.server_port
    relay = Server(("127.0.0.1", 0), Relay)
    for one in (door, relay):
        threading.Thread(target=one.serve_forever, daemon=True).start()
    with open(cert) as f:
        mark = hashlib.sha256(ssl.PEM_cert_to_DER_cert(f.read())).hexdigest().upper()
    say(ready=PHONES.port, relay_url=f"http://127.0.0.1:{relay.server_port}/relay?{PHONES.key}", mark=":".join(mark[i:i + 2] for i in range(0, 64, 2)))
    while True:
        if select.select([sys.stdin], [], [], 0.5)[0]:
            line = sys.stdin.readline()
            if not line:
                os._exit(0)
            try:
                PHONES.order(json.loads(line))
            except (ValueError, KeyError, TypeError) as error:
                print("phones:", repr(error), file=sys.stderr)
        if PHONES.voices:
            say(stats={number: voice.stats() for number, voice in list(PHONES.voices.items())})


if __name__ == "__main__":
    main()
