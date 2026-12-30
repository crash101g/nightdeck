# Nightdeck: other devices on the home network, in their browser. Copyright (C) 2026 crash101g. GPL-3.0-or-later.
"""Off until the user turns it on. Then one more door opens, https only and on this computer's home network address alone. Each
device is let in once with a code from this computer's screen, and gets a key of its own that can be taken away again.

A device can search, play, change the queue, read lyrics, use karaoke and the mixer, set the volume, and play the music itself. It never gets to accounts
and sign-ins, the services' own pages, installing the AI, letting in others, or anything that isn't named in MAY."""
import collections
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import select
import socket
import ssl
import subprocess
import threading
import time

import mics
import phones
import qr

HERE = os.path.dirname(os.path.realpath(__file__))
PORTS = (48450, 48451, 48452)  # the same one each time, so that a device finds its way back
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # none that look alike
CODE_FOR = 600  # seconds a code is good for
MOST = 12  # devices that are remembered
KEEP = 60 * 86400  # a device that was not used for this long has to be let in again
CROWD = 80  # connections at once
MAY = {"/web/do", "/search", "/channels", "/channel", "/library", "/lyrics", "/cover", "/suggest", "/queue", "/saved", "/karaoke", "/mics", "/volume", "/sound", "/leave"}
MIC = {"settings", "mute", "music", "dj", "talk"}  # the mixer; adding and testing microphones is done on the computer
NEWS = {b"queue", b"web", b"karaoke", b"mics", b"miclevel", b"sound"}
OPEN = {"/remote.js": "text/javascript; charset=utf-8", "/nightdeck.svg": "image/svg+xml"}  # for a device that isn't in yet
INSIDE = {"/listen-sound.js": "text/javascript; charset=utf-8", "/app.js": "text/javascript; charset=utf-8", "/app.css": "text/css; charset=utf-8"}


def plain(mixer):
    """What a device sees of the microphones: not the code that lets in a phone."""
    return {**mixer, "invite": "", "code": None, "mark": ""}


def volume(new=None):
    """The volume of this computer's speakers in percent."""
    if new is not None:
        subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{min(100, max(0, int(new)))}%"], check=True, capture_output=True, timeout=5)
    said = subprocess.run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], check=True, capture_output=True, text=True, timeout=5,
                          env={**os.environ, "LC_ALL": "C"}).stdout
    return min(100, int(re.search(r"(\d+)%", said).group(1)))


class Remote:
    def __init__(self, data, hub, log, app, server, handler, sound=None):
        self.data, self.file, self.hub, self.log, self.app = data, os.path.join(data, "remote.json"), hub, log, app
        self.sound = sound
        self.make, self.handler = server, type("Door", (Guard, handler), {"remote": self})
        self.lock, self.turning = threading.RLock(), threading.Lock()
        self.server, self.address, self.error, self.mark = None, "", "", ""
        self.code, self.until, self.failed, self.here = "", 0.0, collections.deque(maxlen=60), collections.Counter()
        self.wanted, self.home, self.devices = False, "", {}
        try:
            with open(self.file, encoding="utf-8") as f:
                got = json.load(f)
            self.wanted, self.home = got["on"] is True, str(got["address"])
            for one in got["devices"][:MOST]:
                if re.fullmatch(r"[0-9a-f]{64}", one["key"]) and time.time() - float(one["seen"]) < KEEP:
                    self.devices[str(one["id"])] = {"name": str(one["name"])[:30], "key": one["key"], "seen": float(one["seen"])}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            log("devices could not be read:", error)

    def save(self):
        with self.lock:
            text = json.dumps({"on": self.wanted, "address": self.home, "devices": [{"id": name, **one} for name, one in self.devices.items()]})
            with open(os.open(self.file + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(self.file + ".new", self.file)

    # ------------------------------------------------------------ for the window on this computer
    def public(self):
        with self.lock:
            on, code = bool(self.server), self.code if time.monotonic() < self.until else ""
            link = f"https://{self.address}:{self.server.server_port}/" if on else ""
            return {"on": on, "link": link, "code": code, "picture": qr.grid(f"{link}#{code}") if on and code else None, "mark": self.mark, "error": self.error,
                    "devices": [{"id": name, "name": one["name"], "here": self.here[name] > 0} for name, one in self.devices.items()]}

    def tell(self, say=""):
        self.hub.send("devices", {**self.public(), "say": say})

    def do(self, data):
        what = data["do"]
        if what == "on":
            self.start()
            if self.server and not self.devices:
                self.invite()
        elif what == "off":
            self.stop()
            self.wanted = False
            self.save()
        elif what == "code" and self.server:
            self.invite()
        elif what == "remove":
            self.remove(str(data["id"]))
        else:
            raise ValueError("Turn this on first.")
        self.tell()
        return self.public()

    def again(self):
        """At the start: open again if it was on, but only at the address it was turned on for."""
        if not self.wanted:
            return
        for _ in range(20):  # the network may still be coming up
            if mics.Mics.home():
                break
            time.sleep(1)
        if mics.Mics.home() == self.home:
            self.start()
        else:
            self.error = "This stayed off because the computer has another network address than last time. Turn it on if you trust this network."
        self.tell()

    def start(self):
        with self.turning:
            if self.server:
                return
            self.error, address = "", mics.Mics.home()
            if not address or address.startswith("127.") or not ipaddress.ip_address(address).is_private:
                self.error = "This computer is not on a home network. Connect it to your Wi-Fi or router first."
                return
            try:
                folder = os.path.join(self.data, "phones")  # one certificate for both doors
                os.makedirs(folder, mode=0o700, exist_ok=True)
                key, cert = phones.Phones(folder, address).certificate()
                tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                tls.minimum_version = ssl.TLSVersion.TLSv1_2
                tls.load_cert_chain(cert, key)
                with open(cert) as f:
                    mark = hashlib.sha256(ssl.PEM_cert_to_DER_cert(f.read())).hexdigest().upper()
                server = None
                for port in PORTS:
                    try:
                        server = self.make((address, port), self.handler)
                        break
                    except OSError:
                        continue
                if not server:
                    raise OSError("no free port")
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                self.log("devices:", error)
                self.error = "This could not be opened. It needs the openssl package and one of the ports 48450 to 48452."
                return
            server.tls, server.app, server.places = tls, self.app, threading.BoundedSemaphore(CROWD)
            with self.lock:
                self.address, self.mark = address, ":".join(mark[i:i + 2] for i in range(0, 64, 2))
                self.server, self.wanted, self.home = server, True, address
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.save()

    def stop(self):
        with self.turning:
            with self.lock:
                server, self.server, self.code = self.server, None, ""
            if server:
                server.shutdown()
                server.server_close()

    def invite(self):
        with self.lock:
            letters = "".join(secrets.choice(LETTERS) for _ in range(8))
            self.code, self.until = letters[:4] + "-" + letters[4:], time.monotonic() + CODE_FOR

    def remove(self, name):
        with self.lock:
            self.devices.pop(name, None)
            self.save()

    # ------------------------------------------------------------ for the devices
    def join(self, code, name):
        with self.lock:
            now = time.monotonic()
            while self.failed and now - self.failed[0] > 60:
                self.failed.popleft()
            if len(self.failed) >= 20:
                raise PermissionError("Too many tries. Wait a minute.")
            tidy = re.sub(r"[^A-Z0-9]", "", code.upper())
            if not self.code or now > self.until or not hmac.compare_digest(tidy, self.code.replace("-", "")):
                self.failed.append(now)
                raise PermissionError("That code is wrong, used or too old. Get a new one in Nightdeck on the computer, under Devices.")
            if len(self.devices) >= MOST:
                raise PermissionError(f"There are already {MOST} devices. Remove one on the computer first.")
            self.code = ""  # each code lets one device in
            session, device = secrets.token_urlsafe(32), secrets.token_hex(6)
            self.devices[device] = {"name": name, "key": hashlib.sha256(session.encode()).hexdigest(), "seen": time.time()}
            self.save()
        self.tell(f"“{name}” can now control Nightdeck.")
        return session

    def who(self, session):
        digest = hashlib.sha256(session.encode()).hexdigest()
        with self.lock:
            for name, one in self.devices.items():
                if hmac.compare_digest(one["key"], digest):
                    if time.time() - one["seen"] > 86400:
                        one["seen"] = time.time()
                        self.save()
                    return name
        return None

    def present(self, name, by):
        with self.lock:
            self.here[name] += by
        self.tell()


class Guard:
    """Goes in front of the handler that serves the window on this computer: nothing gets there that isn't allowed here."""
    server_version, sys_version = "Nightdeck", ""
    remote = device = None

    def setup(self):
        self.placed = self.server.places.acquire(blocking=False)
        if not self.placed:
            raise ConnectionError("too many connections")
        try:
            self.request.settimeout(8)
            self.request = self.server.tls.wrap_socket(self.request, server_side=True)
            super().setup()
        except BaseException:
            self.leave_place()
            raise

    def leave_place(self):
        if self.placed:
            self.placed = False
            self.server.places.release()

    def finish(self):
        try:
            super().finish()
        finally:
            self.leave_place()

    def fits(self):
        """Sent from the home network, to this very address, while the door is open."""
        near = ipaddress.ip_address(self.client_address[0])
        return self.remote.server is self.server and (near.is_private or near.is_link_local) \
            and self.headers.get("Host") == f"{self.remote.address}:{self.server.server_port}"

    def ours(self):
        return False  # what only the window on this computer may do

    def allowed(self):
        found = re.search(r"(?:^|;\s*)__Host-nightdeck=([\w-]+)", self.headers.get("Cookie") or "")
        self.device = self.remote.who(found.group(1)) if self.fits() and found else None
        return bool(self.device)

    def refuse(self, code, text):
        self.close_connection = True
        length = self.headers.get("Content-Length") or ""
        if code != 413 and re.fullmatch(r"[0-9]{1,5}", length):  # taken in and thrown away, or the answer would not arrive
            self.connection.settimeout(5)
            self.rfile.read(int(length))
        self.reply(code, {"error": text}, extra=[("Connection", "close")])

    def send(self, name, kind, change=lambda data: data):
        with open(os.path.join(HERE, name), "rb") as f:
            self.reply(200, change(f.read()), kind, [("Cache-Control", "no-cache")])

    def do_GET(self):
        if not self.fits():
            return self.refuse(403, "no")
        path, _, _ = self.path.partition("?")
        try:
            if path in OPEN:
                return self.send(path[1:], OPEN[path])
            if not self.allowed():
                return self.send("remote.html", "text/html; charset=utf-8") if path == "/" else self.refuse(403, "Connect this device first.")
            if path == "/":
                return self.send("index.html", "text/html; charset=utf-8", lambda page: page.replace(b'<html lang="en">', b'<html lang="en" data-remote="1">', 1))
            if path in INSIDE:
                return self.send(path[1:], INSIDE[path])
            if path == "/events":
                self.remote.present(self.device, 1)
                try:
                    return self.events()
                finally:
                    self.remote.present(self.device, -1)
            if path == "/listen":
                return self.listen()
            if path.startswith("/webart/"):
                return self.cover(path[8:])
            self.reply(404)
        except (ConnectionError, TimeoutError, ssl.SSLError):
            pass

    def listen(self):
        """The music itself, as plain sound without an end. See listen.py."""
        if self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            return self.refuse(403, "no")
        sound = self.remote.sound
        try:
            key, box, bell = sound.join(self.device)
        except RuntimeError as error:
            return self.refuse(409, str(error))
        self.close_connection = True
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 65536)  # what waits here is only late
            self.timeout = 5  # a device that takes nothing for this long is asleep or gone
            self.connection.settimeout(5)
            self.send_response(200)
            for name, value in (("Content-Type", "application/octet-stream"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Connection", "close")):
                self.send_header(name, value)
            self.end_headers()
            looked = 0
            while not sound.closed:
                bell.wait(0.5)
                bell.clear()
                blocks = []
                while box:
                    blocks.append(box.popleft())
                if blocks:
                    self.wfile.write(b"".join(blocks))
                if time.monotonic() - looked > 0.5:
                    looked = time.monotonic()
                    if self.gone():
                        break
        except OSError:
            pass
        finally:
            sound.leave(key)

    def do_POST(self):
        length = self.headers.get("Content-Length") or ""
        if not re.fullmatch(r"[0-9]{1,6}", length) or int(length) > 400_000 or self.headers.get("Transfer-Encoding"):
            return self.refuse(413, "too much")
        if not self.fits() or self.headers.get("Origin") != f"https://{self.remote.address}:{self.server.server_port}" \
                or self.headers.get("Content-Type") != "application/json":
            return self.refuse(403, "no")
        if self.path == "/pair":
            return self.pair(int(length))
        if not self.allowed():
            return self.refuse(401, "This device is not connected any more. Load the page again.")
        if self.path not in MAY:
            return self.refuse(403, "That is only possible on the computer itself.")
        super().do_POST()

    def pair(self, length):
        if length > 2000:
            return self.refuse(413, "too much")
        try:
            data = json.loads(self.rfile.read(length))
            name = re.sub(r"[^\w .'’()-]", "", str(data.get("name") or "")).strip()[:30] or "Device"
            session = self.remote.join(str(data["code"])[:40], name)
            self.reply(200, {}, extra=[("Set-Cookie", f"__Host-nightdeck={session}; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age={KEEP}")])
        except PermissionError as error:
            self.reply(403, {"error": str(error)})
        except (ValueError, KeyError, TypeError, AttributeError):
            self.reply(400, {"error": "bad request"})

    def special(self, path, data):
        """Orders that are different for a device. True if one was dealt with here."""
        if path == "/mics" and data.get("do") not in MIC:
            raise RuntimeError("That is only possible on the computer itself.")
        if path == "/volume":
            try:
                self.reply(200, {"volume": volume(data.get("value"))})
            except (subprocess.SubprocessError, AttributeError):
                raise RuntimeError("The volume can't be changed from here.") from None
            return True
        if path == "/leave":
            self.remote.remove(self.device)
            self.remote.tell()
            self.reply(200, {})
            return True
        return False

    def answer(self, path, found):
        return plain(found) if path == "/mics" and "mics" in found else found

    # the live news
    def first(self, news):
        return {**news, "mics": plain(news["mics"])}

    def passes(self, text):
        kind, _, rest = text.partition(b"\n")
        kind = kind.removeprefix(b"event: ")
        if kind not in NEWS:
            return None
        if kind == b"mics":
            return b"event: mics\ndata: " + json.dumps(plain(json.loads(rest.removeprefix(b"data: ")))).encode() + b"\n\n"
        return text

    def gone(self):
        if self.remote.server is not self.server or self.device not in self.remote.devices:
            return True
        if not self.connection.pending() and not select.select([self.connection], [], [], 0)[0]:
            return False
        self.connection.settimeout(0.5)
        try:
            return True if self.connection.recv(1) == b"" else False
        except (ssl.SSLWantReadError, TimeoutError, socket.timeout):
            return False
        finally:
            self.connection.settimeout(self.timeout)
