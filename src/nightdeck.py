#!/usr/bin/python3 -I
# Nightdeck: a nightclub "Big Player" for six music services.
# Copyright (C) 2026 crash101g. GPL-3.0-or-later. Visuals come from Homeflix.
"""Each service plays in its own web player, in a browser on a screen nobody sees, driven through MPRIS media controls
and a private pipe. Its page is shown inside Nightdeck's own window. Only sign-ins open a normal browser window. The
browser keeps the sign-ins; nothing here reads them."""
import base64
import array
import fcntl
import hashlib
import http.server
import io
import json
import math
import os
import platform
import queue
import re
import secrets
import select
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tarfile
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import zipfile

from gi.repository import Gio, GLib

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)  # our own files; Python was told to look nowhere else
import listen  # noqa: E402
import mics  # noqa: E402
import remote  # noqa: E402

MARK = str(os.stat(__file__).st_mtime_ns)  # tells an updated Nightdeck from the one that is still running

VERSION = "1.11.0-test52"
NAME = "nightdeck-one-window"  # its own folders, so the installed Nightdeck and its sign-ins are left alone
DATA = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), NAME)
RUNTIME = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or DATA, NAME)

WEB = {
    "applemusic": ("Apple Music", "https://music.apple.com/", "https://music.apple.com/us/search?term={q}"),
    "spotify": ("Spotify", "https://open.spotify.com/", "https://open.spotify.com/search/{q}"),
    "soundcloud": ("SoundCloud", "https://soundcloud.com/", "https://soundcloud.com/search?q={q}"),
    "ytmusic": ("YouTube Music", "https://music.youtube.com/", "https://music.youtube.com/search?q={q}"),
    "amazon": ("Amazon Music", "https://music.amazon.com/", "https://music.amazon.com/search/{q}"),
    # Its search page takes no search words in the address, so they have to be typed there.
    "siriusxm": ("SiriusXM", "https://www.siriusxm.com/player", "https://www.siriusxm.com/player/search"),
}
# Where "Sign in" goes when it differs from the front page.
WEB_LOGIN = {"spotify": "https://accounts.spotify.com/login?continue=https%3A%2F%2Fopen.spotify.com%2F",
             "siriusxm": "https://www.siriusxm.com/player/login"}
# All but Apple Music are shown in Nightdeck as a live picture of their own page, which passes on clicks and typing.
VIEWED = {"spotify", "soundcloud", "ytmusic", "amazon", "siriusxm"}
# These play inside Nightdeck, on the hidden screen.
INSIDE = {"applemusic"} | VIEWED
FREE = {"ytmusic"}  # works without an account
# Their own player bar would sit right above ours. It is hidden unless asked for; the music is not affected.
BARS = {"spotify": 'aside[data-testid="now-playing-bar"]', "soundcloud": ".playControls", "ytmusic": "ytmusic-player-bar,#player-bar-background",
        # Amazon has two versions of its site and picks one: first the older one's bar, then the newer one's, also in its full-page player
        "amazon": '#transport,[data-mini-player],:is(section,[role="region"])>div:last-child:has([data-testid*="MiniPlayer_"])',
        "siriusxm": 'footer[class*="BaseLayout"][class*="footer"]'}
BAR = """(on,what)=>{let s=window.__nightdeckBar;if(!s){s=window.__nightdeckBar=new CSSStyleSheet();document.adoptedStyleSheets=[...document.adoptedStyleSheets,s]}
  s.replaceSync(on||!what?'':what+'{display:none!important}')}"""
# Up to the start of the list or page in the middle of the picture.
TOP = """()=>{let e=document.elementFromPoint(innerWidth/2,innerHeight/2);while(e?.shadowRoot){const i=e.shadowRoot.elementFromPoint(innerWidth/2,innerHeight/2);if(!i||i===e)break;e=i}
  for(;e;e=e.assignedSlot||e.parentElement||e.getRootNode().host)if(e.scrollTop>0)e.scrollTop=0;scrollTo(0,0)}"""
# Pages that ask for a password. That is done in a normal window instead.
SIGNED_OUT = {"spotify": re.compile(r"https://accounts\.spotify\.com/"), "soundcloud": re.compile(r"https://(secure\.soundcloud\.com/|soundcloud\.com/signin)"),
              "ytmusic": re.compile(r"https://accounts\.(google|youtube)\.com/"), "amazon": re.compile(r"https://(www\.)?amazon\.[a-z.]+/a[px]/"),
              "siriusxm": re.compile(r"https://www\.siriusxm\.com/player/(welcome|login)")}
IMAGES = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF8": "image/gif", b"RIFF": "image/webp"}


def log(*a):
    print("nightdeck:", *a, file=sys.stderr, flush=True)


# ------------------------------------------------------------------ browsers
# In order of preference: what to run, or the Flatpak app.
BROWSERS = ["microsoft-edge-stable", "microsoft-edge", "com.microsoft.Edge", "google-chrome-stable", "google-chrome",
            "brave-browser", "vivaldi-stable", "chromium", "chromium-browser", "com.google.Chrome",
            "com.brave.Browser", "org.chromium.Chromium"]
# Browsers name their media controls after their process number. In a Flatpak that number is counted per window and
# is always the same, so a second window would get no controls. Use up some numbers first, and note the one it got.
NUMBERED = """n=$1; note=$2; shift 2
while [ "$n" -gt 0 ]; do (:) & n=$((n-1)); done; wait
"$@" & echo $! >"$note"; wait $!"""
# A browser takes its orders on file 3 and answers on file 4. No network port is opened, so no other program can.
PIPED = 'r=$1 w=$2; shift 2; exec 3<&"$r" 4>&"$w" {r}<&- {w}>&-; exec "$@"'


class Screen:
    """A screen nobody sees. The music pages play there; only sign-in windows open on the real one."""

    def __init__(self):
        self.process, self.env = None, None
        program = shutil.which("Xvfb")
        if not program:
            return
        self.key, self.auth = secrets.token_bytes(16), os.path.join(RUNTIME, "screen-key")
        self.write("0")
        ours, theirs = os.pipe()
        guard = shutil.which("setpriv")  # ends the screen even if Nightdeck is killed
        self.process = subprocess.Popen(([guard, "--pdeathsig", "TERM"] if guard else []) + [
            program, "-displayfd", str(theirs), "-screen", "0", "1280x900x24", "-nolisten", "tcp", "-noreset",
            "-auth", self.auth], pass_fds=(theirs,), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True)
        os.close(theirs)
        with open(ours) as f:
            number = f.readline().strip()
        if not number.isdigit():
            return self.close()
        self.write(number)
        self.env = {k: v for k, v in os.environ.items() if k != "WAYLAND_DISPLAY"}
        self.env.update(DISPLAY=":" + number, XAUTHORITY=self.auth, XDG_SESSION_TYPE="x11")

    def write(self, number):
        """The key a program needs to get onto this screen, in the X server's own file format."""
        parts = (os.uname().nodename.encode(), number.encode(), b"MIT-MAGIC-COOKIE-1", self.key)
        data = (256).to_bytes(2, "big") + b"".join(len(p).to_bytes(2, "big") + p for p in parts)
        with open(os.open(self.auth, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            f.write(data)

    def close(self):
        if self.process:
            self.process.terminate()
            self.process.wait()
        self.process, self.env = None, None


class Browser:
    """A Chromium-type browser: the only kind with app windows and the DRM these players need."""

    def __init__(self):
        self.cmd, self.flatpak, self.command, self.extra, self.screen = None, None, None, [], None
        chosen, flatpak = os.environ.get("NIGHTDECK_BROWSER"), shutil.which("flatpak")
        for name in ([chosen] if chosen else []) + BROWSERS:
            path = shutil.which(name)
            if path:
                self.cmd = [path]
                return
            if flatpak and re.fullmatch(r"\w+(\.[\w-]+){2,}", name):
                about = subprocess.run([flatpak, "info", "--show-metadata", name], capture_output=True, text=True)
                command = re.search(r"^command=(.+)$", about.stdout, re.M)
                if about.returncode == 0 and command:
                    self.cmd, self.flatpak, self.command = [flatpak, "run", name], name, command.group(1).strip()
                    return

    def real_path(self, path):
        """Where a file the browser put in /tmp really is: a Flatpak browser has a /tmp of its own."""
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        if self.flatpak and runtime and path.startswith("/tmp/"):
            return os.path.join(runtime, ".flatpak", self.flatpak, "tmp"), path[5:]
        return "/tmp", path[5:] if path.startswith("/tmp/") else ""

    def folder(self, profile):
        base = os.path.expanduser(f"~/.var/app/{self.flatpak}/data/{NAME}") if self.flatpak else DATA
        return os.path.join(base, "profiles", profile)

    def open(self, profile, url, size=None, spare=0, control=None, flags=()):
        """Open a window. With spare, a Flatpak browser's process number is written to number_file(profile)."""
        if not self.cmd:
            raise RuntimeError("Install Microsoft Edge, Google Chrome or Brave first. Nightdeck needs one of them.")
        folder = self.folder(profile)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        cmd = self.cmd
        if self.flatpak and spare:
            cmd = cmd[:2] + ["--command=sh"] + cmd[2:] + ["-c", NUMBERED, "sh", str(spare), self.number_file(profile),
                                                          self.command]
        cmd = cmd + [f"--app={url}", f"--user-data-dir={folder}", "--no-first-run",
                          "--no-default-browser-check", "--disable-background-mode",
                          f"--class=nightdeck-{profile}", *flags] + self.extra
        if size:
            cmd.append(f"--window-size={size}")
        ends, env = (), None
        if control:
            if not self.screen or not self.screen.env:
                raise RuntimeError("The hidden screen is missing. Install the xvfb package and start Nightdeck again.")
            # its sound gets a mark, by which Karaoke knows it; and nothing about where it is played is remembered
            ends, env = control.ends, {**self.screen.env, "PULSE_PROP": f"nightdeck.service={profile} state.restore-target=false state.restore-props=false"}
            # these windows cover each other, and a covered one would stop drawing and slow down
            cmd += ["--ozone-platform=x11", "--autoplay-policy=no-user-gesture-required",
                    "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
                    "--disable-background-timer-throttling"]
            cmd = ["/bin/bash", "-c", PIPED, "bash", *map(str, ends), *cmd, "--remote-debugging-pipe"]
        return subprocess.Popen(cmd, env=env, pass_fds=ends, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)

    def number_file(self, profile):
        return os.path.join(self.folder(profile), ".nightdeck-number")

    def running(self, profile, main=False):
        """Every process using this profile, or only the browser's main one. Its folder is ours alone, so the
        user's own windows never match."""
        mark = re.compile(rb"[\0 ]--user-data-dir=" + re.escape(os.fsencode(self.folder(profile))) + rb"(?:[\0 ]|$)")
        found = []
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    line = f.read()
                if mark.search(line) and not (main and (b"--type=" in line or line.startswith((b"bwrap\0", b"sh\0")))):
                    found.append(int(pid))
            except OSError:
                pass
        return found

    def close(self, profile, process, wait=8):
        """Close a window. A Flatpak browser outlives the command that started it, so ask the browser itself. Only
        its main process is asked: it then saves its files and closes the rest."""
        for sig, seconds in ((signal.SIGTERM, wait), (signal.SIGKILL, 5)):
            for pid in self.running(profile, main=sig == signal.SIGTERM):
                try:
                    os.kill(pid, sig)
                except OSError:
                    pass
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                if process:
                    process.poll()
                if not self.running(profile):
                    return
                time.sleep(0.2)


class Control:
    """Orders to one browser window: open an address, or run one of the scripts below in the service's own page."""

    def __init__(self):
        theirs_in, self.out = os.pipe()
        self.into, theirs_out = os.pipe()
        self.ends = tuple(fcntl.fcntl(end, fcntl.F_DUPFD_CLOEXEC, 10) for end in (theirs_in, theirs_out))
        os.close(theirs_in)
        os.close(theirs_out)
        self.lock, self.count, self.waiting, self.page, self.dead = threading.Lock(), 0, {}, None, False
        self.frame, self.frames, self.fresh, self.viewer, self.address = b"", 0, threading.Condition(), None, ""
        self.bar, self.bar_script, self.hides, self.main = False, None, "", None
        self.aside, self.aside_lock, self.aside_end = None, threading.Lock(), None

    def started(self):
        for end in self.ends:
            os.close(end)
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        rest = b""
        while True:
            try:
                data = os.read(self.into, 1 << 18)
            except OSError:
                data = b""
            if not data:
                break
            *whole, rest = (rest + data).split(b"\0")
            for text in whole:
                message = json.loads(text)
                if message.get("method") == "Page.javascriptDialogOpening" and message["params"].get("type") == "beforeunload":
                    # "Leave this page?" when the next song needs another address
                    self.send("Page.handleJavaScriptDialog", {"accept": True}, message.get("sessionId"))
                self.heard(message)
                box = self.waiting.pop(message.get("id"), None)
                if box:
                    box.put(message)
        with self.lock:
            self.dead = True
            os.close(self.into)
            os.close(self.out)
        for box in list(self.waiting.values()):
            box.put({"error": {"message": "The window was closed."}})

    def heard(self, message):
        """News from the page: a new picture of it, or a new address."""
        about, news = message.get("params") or {}, message.get("method")
        if news == "Page.screencastFrame":
            try:
                self.send("Page.screencastFrameAck", {"sessionId": about["sessionId"]}, message.get("sessionId"))
            except RuntimeError:
                return
            with self.fresh:
                self.frame, self.frames = base64.b64decode(about["data"]), self.frames + 1
                self.fresh.notify_all()
        elif news == "Page.frameNavigated" and not about["frame"].get("parentId"):
            self.address, self.main = about["frame"]["url"], about["frame"]["id"]
        elif news == "Page.navigatedWithinDocument" and about["frameId"] == self.main:
            self.address = about["url"]

    def show_bar(self, on):
        """Show or hide the service's own player bar, now and on every page it opens next."""
        self.bar = on
        if self.bar_script:
            self.on_page("Page.removeScriptToEvaluateOnNewDocument", {"identifier": self.bar_script})
        self.bar_script = self.on_page("Page.addScriptToEvaluateOnNewDocument", {"source": f"({BAR})(...{json.dumps([on, self.hides])})"})["identifier"]
        self.run(BAR, on, self.hides)

    def view(self, width, height, sharp):
        """Pictures of the page, a new one whenever it changes. Only the latest viewer gets them."""
        me = self.viewer = object()
        self.on_page("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": sharp,
                                                            "mobile": False})
        if not self.bar_script:
            self.show_bar(self.bar)
        self.on_page("Page.stopScreencast", {})
        seen = self.frames
        self.on_page("Page.startScreencast", {"format": "jpeg", "quality": 85, "maxWidth": int(width * sharp),
                                              "maxHeight": int(height * sharp)})
        try:
            while self.viewer is me and not self.dead:
                with self.fresh:
                    self.fresh.wait_for(lambda: self.frames != seen, 2)
                    seen, picture = self.frames, self.frame
                if self.viewer is me:
                    yield picture  # the same one again after two quiet seconds, which shows whether anyone still looks
        finally:
            if self.viewer is me:
                self.viewer = None
                try:
                    self.on_page("Page.stopScreencast", {})
                except RuntimeError:
                    pass

    def back(self, wanted):
        """Go back one page, if the page before is one that wanted() accepts."""
        past = self.on_page("Page.getNavigationHistory", {})
        before = past["entries"][:past["currentIndex"]]
        if not before or not wanted(before[-1]["url"]):
            return False
        self.on_page("Page.navigateToHistoryEntry", {"entryId": before[-1]["id"]})
        return True

    KEYS = {"Enter": 13, "Backspace": 8, "Tab": 9, "Escape": 27, "Delete": 46, "Home": 36, "End": 35, "PageUp": 33,
            "PageDown": 34, "ArrowLeft": 37, "ArrowUp": 38, "ArrowRight": 39, "ArrowDown": 40}

    def touch(self, events):
        """Pass on what was done to the picture."""
        page = self.attach()
        for event in events[:200]:
            kind = event["do"]
            if kind in ("move", "down", "up", "wheel"):
                about = {"type": {"move": "mouseMoved", "down": "mousePressed", "up": "mouseReleased", "wheel": "mouseWheel"}[kind],
                         "x": float(event["x"]), "y": float(event["y"])}
                if kind == "wheel":
                    about.update(deltaX=float(event["dx"]), deltaY=float(event["dy"]))
                else:
                    held = bool(event.get("held"))
                    about.update(button="left" if held or kind != "move" else "none", buttons=int(held and kind != "up"),
                                 clickCount=0 if kind == "move" else min(3, max(1, int(event.get("count") or 1))))
                self.send("Input.dispatchMouseEvent", about, page)
            elif kind in ("text", "key"):
                # passwords belong in the sign-in window, which nothing here can read
                if self.run("()=>{let e=document.activeElement;while(e?.shadowRoot?.activeElement)e=e.shadowRoot.activeElement;"
                            "return e?.type==='password'||e?.tagName==='IFRAME'}"):
                    raise RuntimeError("Nightdeck doesn't pass on passwords. Sign in under Accounts instead.")
                if kind == "text":
                    self.send("Input.insertText", {"text": str(event["text"])[:500]}, page)
                elif event["key"] in self.KEYS:
                    about = {"key": event["key"], "code": event["key"], "windowsVirtualKeyCode": self.KEYS[event["key"]],
                             "modifiers": 8 if event.get("shift") else 0}
                    enter = {"text": "\r"} if event["key"] == "Enter" else {}
                    self.send("Input.dispatchKeyEvent", {"type": "keyDown" if enter else "rawKeyDown", **about, **enter}, page)
                    self.send("Input.dispatchKeyEvent", {"type": "keyUp", **about}, page)

    def send(self, method, params=None, page=None, box=None):
        with self.lock:
            if self.dead:
                raise RuntimeError("The window was closed.")
            self.count += 1
            message = {"id": self.count, "method": method, "params": params or {}}
            if page:
                message["sessionId"] = page
            if box:
                self.waiting[self.count] = box
            try:
                os.write(self.out, json.dumps(message).encode() + b"\0")
            except OSError:
                raise RuntimeError("The window was closed.") from None
            return self.count

    def call(self, method, params=None, page=None, wait=15):
        box = queue.Queue()
        number = self.send(method, params, page, box)
        try:
            answer = box.get(timeout=wait)
        except queue.Empty:
            self.waiting.pop(number, None)
            raise RuntimeError("The window did not answer in time.") from None
        if "error" in answer:
            raise RuntimeError(answer["error"].get("message", "The window refused."))
        return answer.get("result", {})

    def attach(self):
        if self.page:
            return self.page
        end = time.monotonic() + 20
        while time.monotonic() < end:
            pages = [t for t in self.call("Target.getTargets")["targetInfos"]
                     if t["type"] == "page" and t["targetId"] != (self.aside or ("",))[0] and t["url"].startswith(("https://", "about:", "edge://newtab", "chrome://newtab"))]
            if pages:
                self.page = self.call("Target.attachToTarget", {"targetId": pages[0]["targetId"], "flatten": True})["sessionId"]
                self.call("Page.enable", page=self.page)
                return self.page
            time.sleep(0.3)
        raise RuntimeError("The window did not open.")

    def on_page(self, method, params, wait=15):
        for again in (True, False):
            try:
                return self.call(method, params, self.attach(), wait)
            except RuntimeError as error:
                if not again or "session" not in str(error).lower():
                    raise
                self.page = None  # that page was closed; look for another

    def go(self, url):
        self.on_page("Page.navigate", {"url": url})

    def run(self, script, *values, wait=15, page=None):
        """Run a fixed script. Values are passed as JSON, never pasted in as code."""
        about = {"expression": f"({script})(...{json.dumps(values)})", "awaitPromise": True, "returnByValue": True, "userGesture": True}
        answer = self.call("Runtime.evaluate", about, page, wait) if page else self.on_page("Runtime.evaluate", about, wait)
        if "exceptionDetails" in answer:
            about = answer["exceptionDetails"].get("exception", {}).get("description", "The page refused.")
            raise RuntimeError(about.split("\n")[0].removeprefix("Error: ")[:200])
        return answer.get("result", {}).get("value")


    def run_aside(self, home, script, *values, wait=30):
        """Run a script in a second page, so that the one that plays is left alone. It closes a minute after its last use.
        If it was opened for another address, it goes to this one first."""
        with self.aside_lock:
            if self.aside_end:
                self.aside_end.cancel()
            self.attach()  # first, so that the two are never mixed up
            try:
                for again in (True, False):
                    if not self.aside:
                        target = self.call("Target.createTarget", {"url": "about:blank", "newWindow": True, "background": True})["targetId"]
                        self.aside = (target, None)
                        page = self.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
                        self.aside = (target, page)
                        self.call("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 2000, "deviceScaleFactor": 1, "mobile": False}, page)
                        self.aside_at = None
                    if self.aside_at != home:
                        self.call("Page.navigate", {"url": home}, self.aside[1])
                        self.aside_at = home
                    try:
                        return patiently(self, script, *values, wait=wait, page=self.aside[1])
                    except RuntimeError as error:
                        if not again or "session" not in str(error).lower():
                            raise
                        self.aside = None  # that page was closed; open another
            finally:
                self.aside_end = threading.Timer(60, self.close_aside)
                self.aside_end.daemon = True
                self.aside_end.start()

    def close_aside(self):
        with self.aside_lock:
            aside, self.aside = self.aside, None
            if aside and not self.dead:
                try:
                    self.call("Target.closeTarget", {"targetId": aside[0]})
                except RuntimeError:
                    pass


def patiently(control, script, *values, wait=15, page=None):
    """Run a script in a page that may still be loading."""
    for left in (4, 3, 2, 1, 0):
        try:
            return control.run(script, *values, wait=wait, page=page)
        except RuntimeError as error:
            if not left or not re.search("context|navigat|parse URL", str(error), re.I):
                raise
            time.sleep(1)


# ------------------------------------------------------------------ events to the page
class Hub:
    def __init__(self):
        self.subs, self.lock, self.last_gone = [], threading.Lock(), None
        self.far = []  # other devices: they don't keep Nightdeck open

    def join(self, far=False):
        q = queue.Queue(maxsize=400)
        q.behind = False
        with self.lock:
            (self.far if far else self.subs).append(q)
        return q

    def leave(self, q):
        with self.lock:
            if q in self.far:
                return self.far.remove(q)
            self.subs.remove(q)
            if not self.subs:
                self.last_gone = time.monotonic()

    def send(self, kind, data):
        text = f"event: {kind}\ndata: {json.dumps(data)}\n\n".encode()
        with self.lock:
            for q in self.subs + self.far:
                try:
                    q.put_nowait(text)
                except queue.Full:
                    q.behind = True  # it missed something


HUB = Hub()


# ------------------------------------------------------------------ web players over MPRIS
def picture_type(data):
    return next((kind for magic, kind in IMAGES.items() if data.startswith(magic)), None)


class WebPlayers:
    """Each service gets its own browser profile, so its own process and its own MPRIS name."""

    PLAYER = "org.mpris.MediaPlayer2.Player"

    def __init__(self, browser):
        self.browser, self.windows, self.states = browser, {}, {}
        self.lock = threading.Lock()
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error as error:
            log("no session bus:", error.message)
            self.bus = None
        threading.Thread(target=self.poll, daemon=True).start()

    def dbus(self, dest, path, iface, method, args, reply=None):
        return self.bus.call_sync(dest, path, iface, method, args, GLib.VariantType(reply) if reply else None,
                                  Gio.DBusCallFlags.NONE, 1500, None)

    def names(self):
        if not self.bus:
            return set()
        try:
            found = self.dbus("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                              "ListNames", None, "(as)").unpack()[0]
        except GLib.Error:
            return set()
        return {n for n in found if n.startswith("org.mpris.MediaPlayer2.")}

    def pid_of(self, name):
        try:
            return self.dbus("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                             "GetConnectionUnixProcessID", GLib.Variant("(s)", (name,)), "(u)").unpack()[0]
        except GLib.Error:
            return 0

    @staticmethod
    def descends(pid, root):
        """Whether pid is root or was started by it (a browser's launcher script may exec or fork)."""
        for _ in range(12):
            if pid == root:
                return True
            try:
                with open(f"/proc/{pid}/stat") as f:
                    pid = int(f.read().rsplit(")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                return False
            if pid <= 1:
                return False
        return False

    def open(self, service, search="", login=False):
        label, home, find = WEB[service]
        if login:
            home = WEB_LOGIN.get(service, home)
        url = find.format(q=urllib.parse.quote(search, safe="")) if search else home
        with self.lock:
            window = self.live(service)
            if window and login and window["control"]:
                self.shut(service)  # services may refuse a sign-in in a window that is being controlled
                window = None
            if window and window["control"]:
                window["control"].go(url)
            elif window:
                self.browser.open(service, url, "1180,860")  # goes to the running browser, then exits
            else:
                self.start(service, url, not login and service in INSIDE)
        return {"opened": label, **self.accounts()}

    def live(self, service):
        window = self.windows.get(service)
        return window if window and window["process"].poll() is None else None

    def start(self, service, url, controlled):
        try:
            os.unlink(self.browser.number_file(service))
        except FileNotFoundError:
            pass
        control = Control() if controlled else None
        if control:
            control.hides = BARS.get(service, "")
        try:
            process = self.browser.open(service, url, "1180,860", 50 + 20 * list(WEB).index(service), control)  # the installed Nightdeck counts from 40
        except (RuntimeError, OSError):
            if control:
                for end in (*control.ends, control.into, control.out):
                    os.close(end)
            raise
        if control:
            control.started()
        self.windows[service] = {"process": process, "name": None, "control": control}

    def shut(self, service):
        window = self.windows.pop(service, None)
        self.browser.close(service, window and window["process"])
        self.states.pop(service, None)

    def control(self, service, url):
        """The window's controls, opening it at url if needed. A sign-in window has none, so it is opened again."""
        with self.lock:
            window = self.live(service)
            if window and window["control"] and not window["control"].dead:
                return window["control"], False
            if window:
                self.shut(service)
            self.start(service, url, True)
            return self.windows[service]["control"], True

    def hide(self, service):
        """After signing in: close the visible window and carry on where nobody sees it."""
        if service not in INSIDE:
            return
        try:
            self.control(service, WEB[service][1])
        except (RuntimeError, OSError) as error:
            log(f"{service}:", error)

    def viewed(self, service):
        """The controls of a service whose page is shown here."""
        if service not in VIEWED:
            raise RuntimeError("That service has a window of its own.")
        control = self.controlled(service)
        if not control or control.dead:
            control = self.control(service, WEB[service][1])[0]
        return control

    def look(self, service):
        """Whether its page asks for a sign-in. That is then done in a normal window, not through here."""
        control = self.viewed(service)
        control.address = control.run("()=>location.href")
        return bool(SIGNED_OUT[service].match(control.address)) or service == "soundcloud" and control.run(
            """()=>[...document.querySelectorAll('iframe[src^="https://secure.soundcloud.com/"]')].some(f=>f.checkVisibility({visibilityProperty:true,opacityProperty:true})&&f.clientHeight>250)""")

    def touch(self, service, events):
        control = self.viewed(service)
        if SIGNED_OUT[service].match(control.address):
            raise RuntimeError(f"Sign in to {WEB[service][0]} under Accounts first.")
        control.touch(events)

    def back(self, service):
        """Never back to a sign-in page, or to the empty page the window started with."""
        return self.viewed(service).back(lambda url: url.startswith("https://") and not SIGNED_OUT[service].match(url))

    def look_for(self, service, text):
        """Open its search page and type there. False if there is no box to type in."""
        control = self.viewed(service)
        find = WEB[service][2]
        control.go(find.format(q=urllib.parse.quote(text, safe="")))
        if "{q}" in find:
            return True
        end = time.monotonic() + 12
        while time.monotonic() < end:
            time.sleep(0.5)
            try:
                if control.run("""()=>{if(document.readyState!=='complete')return false;const b=[...document.querySelectorAll('input')].find(e=>/^(search|text)$/.test(e.type)
                        &&e.getClientRects().length&&/search/i.test([e.type,e.name,e.id,e.placeholder,e.getAttribute('aria-label'),e.getAttribute('role')].join(' ')));
                        if(!b)return false;b.focus();b.select();return document.activeElement===b}"""):
                    control.send("Input.insertText", {"text": text}, control.attach())
                    return True
            except RuntimeError:  # the page is changing over
                pass
        return False

    def controlled(self, service):
        window = self.live(service)
        return window and window["control"]

    def find(self, service):
        window = self.windows.get(service)
        if not window:
            return None
        names = self.names()
        if window["name"] in names:
            return window["name"]
        window["name"] = None
        if self.browser.flatpak:
            try:
                with open(self.browser.number_file(service)) as f:
                    end = f".instance{int(f.read())}"
            except (OSError, ValueError):
                return None
            window["name"] = next((n for n in names if n.endswith(end)), None)
        else:
            window["name"] = next((n for n in names if self.descends(self.pid_of(n), window["process"].pid)), None)
        return window["name"]

    def read(self, service):
        window = self.windows.get(service)
        if not window:
            return None
        if window["process"].poll() is not None:
            return None
        name = self.find(service)
        if not name:
            return {"open": True, "status": "Stopped"}
        try:
            props = self.dbus(name, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "GetAll",
                              GLib.Variant("(s)", (self.PLAYER,)), "(a{sv})").unpack()[0]
        except GLib.Error:
            return {"open": True, "status": "Stopped"}
        meta = props.get("Metadata") or {}
        length = meta.get("mpris:length", 0) / 1000
        if length > 7 * 24 * 3600 * 1000:  # live radio: browsers give the largest number there is
            length = 0
        return {"open": True, "status": props.get("PlaybackStatus", "Stopped"),
                "title": meta.get("xesam:title", ""), "artist": ", ".join(meta.get("xesam:artist") or []),
                "album": meta.get("xesam:album", ""), "art": meta.get("mpris:artUrl", ""),
                "length": length, "position": self.position(name),
                "track": str(meta.get("mpris:trackid", "/")),
                "can_next": bool(props.get("CanGoNext")), "can_previous": bool(props.get("CanGoPrevious")),
                "can_seek": bool(props.get("CanSeek"))}

    def position(self, name):
        try:
            return self.dbus(name, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "Get",
                             GLib.Variant("(ss)", (self.PLAYER, "Position")), "(v)").unpack()[0] / 1000
        except GLib.Error:
            return 0

    def poll(self):
        while True:
            time.sleep(0.7)
            for service in list(self.windows):
                state = self.read(service)
                old = self.states.get(service)
                if state is None:
                    self.windows.pop(service, None)
                    self.states.pop(service, None)
                    HUB.send("web", {"service": service, "open": False})
                    continue
                self.states[service] = state
                if state["status"] == "Playing" and (old or {}).get("status") != "Playing":
                    self.pause_all(but=service)
                if state != old:
                    HUB.send("web", self.public(service, state))

    @staticmethod
    def public(service, state):
        # The page fetches the cover from us; the address changes with the picture.
        out = {k: v for k, v in state.items() if k not in ("art", "track")}
        out["service"] = service
        out["cover"] = f"/webart/{service}?v={abs(hash(state['art']))}" if state.get("art") else ""
        return out

    def all(self):
        return [self.public(s, st) for s, st in self.states.items()]

    def command(self, service, action, value=0):
        name = self.windows.get(service) and self.find(service)
        if not name:
            raise RuntimeError(f"Start a song in the {WEB[service][0]} window first.")
        args, method = None, {"play": "Play", "pause": "Pause", "toggle": "PlayPause", "next": "Next",
                              "previous": "Previous", "seek": "SetPosition"}[action]
        if action == "seek":
            args = GLib.Variant("(ox)", (self.states[service].get("track") or "/", int(value * 1000)))
        try:
            self.dbus(name, "/org/mpris/MediaPlayer2", self.PLAYER, method, args)
        except GLib.Error as error:
            raise RuntimeError(error.message) from None

    def pause_all(self, but=None):
        for service, state in list(self.states.items()):
            if service != but and state.get("status") == "Playing":
                try:
                    self.command(service, "pause")
                except RuntimeError:
                    pass

    def hush(self):
        """Pause every service, whatever it was last seen doing: a song may be about to start."""
        for service in list(self.windows):
            try:
                self.command(service, "pause")
            except (RuntimeError, KeyError):
                pass

    def art(self, service):
        """The cover Chrome saved for its media controls. Anything but a small picture in /tmp is refused."""
        url = (self.states.get(service) or {}).get("art", "")
        if not url.startswith("file:///"):
            return b""
        base, name = self.browser.real_path(os.path.normpath(urllib.parse.unquote(url[7:])))
        base = os.path.realpath(base)
        path = os.path.realpath(os.path.join(base, name))
        if not name or not path.startswith(base + "/"):
            return b""
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with open(fd, "rb") as f:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > 8_000_000:
                return b""
            data = f.read()
        return data if picture_type(data) else b""

    def saved(self):
        """Services whose browser profile is still on this computer. Only looks whether the folder exists."""
        return [service for service in WEB if os.path.isdir(self.browser.folder(service))]

    def ready_file(self, service):
        return os.path.join(self.browser.folder(service), ".nightdeck-ready")

    def ready(self, service):
        """Remember that the user pressed Done. The note is in the profile, so signing out removes it too."""
        if os.path.isdir(self.browser.folder(service)):
            with open(self.ready_file(service), "w"):
                pass

    def accounts(self):
        saved = self.saved()
        return {"saved": saved, "ready": [service for service in saved if os.path.exists(self.ready_file(service))]}

    def sign_out(self, service):
        window = self.windows.get(service)
        self.browser.close(service, window and window["process"])
        folder = self.browser.folder(service)
        for _ in range(5):  # the browser may still be writing its last files
            shutil.rmtree(folder, ignore_errors=True)
            if not os.path.exists(folder):
                return
            time.sleep(0.5)
        raise RuntimeError(f"Couldn't delete the saved {WEB[service][0]} sign-in. Close its window and try again.")

    def close(self):
        for service, window in list(self.windows.items()):
            self.browser.close(service, window["process"], 3)


# ------------------------------------------------------------------ search
AGENT = {"User-Agent": f"Nightdeck/{VERSION}"}


def fetch(url, body=None, extra=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {**AGENT, **({"Content-Type": "application/json"} if data else {}), **(extra or {})}
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=12) as answer:
        return json.loads(answer.read(8_000_000))


def every(tree, key):
    """Every value stored under key, however deep, in order."""
    if isinstance(tree, dict):
        for k, v in tree.items():
            if k == key:
                yield v
            else:
                yield from every(v, key)
    elif isinstance(tree, list):
        for v in tree:
            yield from every(v, key)


def milliseconds(text):
    return sum(int(n) * 60 ** i for i, n in enumerate(reversed(text.split(":")))) * 1000


def song(service, key, title, artist, album="", length=0, art=""):
    return {"service": service, "id": key, "title": title, "artist": artist, "album": album, "length": length, "art": art}


def dated(one, date):
    """With the day it came out, for sorting. Only Apple Music and SoundCloud tell."""
    found = re.match(r"\d{4}(-\d\d){0,2}", str(date or ""), re.A)
    return {**one, "date": found[0]} if found else one


def search_apple(text, limit=20):
    query = urllib.parse.urlencode({"term": text, "media": "music", "entity": "song", "limit": limit, "country": "US"})
    return [dated(song("applemusic", str(r["trackId"]), r.get("trackName", ""), r.get("artistName", ""), r.get("collectionName", ""),
                 r.get("trackTimeMillis", 0), r.get("artworkUrl100", "").replace("100x100", "200x200")), r.get("releaseDate"))
            for r in fetch("https://itunes.apple.com/search?" + query).get("results", [])
            if r.get("trackId") and r.get("isStreamable", True)]


def youtube(what, body):
    client = {"clientName": "WEB_REMIX", "clientVersion": time.strftime("1.%Y%m%d.01.00", time.gmtime()), "hl": "en", "gl": "US"}
    return fetch(f"https://music.youtube.com/youtubei/v1/{what}?prettyPrint=false", {"context": {"client": client}, **body},
                 {"Origin": "https://music.youtube.com"})


def youtube_song(key, title, runs, length, pictures):
    """The line under a title reads artist • album • length, with the artists as separate pieces."""
    parts = "".join(r.get("text", "") for r in runs).split(" • ")
    if parts and re.fullmatch(r"\d+(:\d\d)+", parts[-1]):
        length = parts.pop()
    elif len(parts) > 1 and re.fullmatch(r"\d{4}", parts[-1]):
        parts.pop()  # the year
    album = parts[1] if len(parts) > 1 and not re.search(r"\b(views|plays)$", parts[1]) else ""
    art = pictures[-1]["url"] if pictures else ""
    return song("ytmusic", key, title, parts[0] if parts else "", album, milliseconds(length) if length else 0, art)


def youtube_pages(text, pages):
    """Its search gives 20 songs at a time. The fixed letters ask for songs only."""
    answer = youtube("search", {"query": text, "params": "EgWKAQIIAWoKEAkQBRAKEAMQBA=="})
    yield answer
    for _ in range(pages - 1):
        more = next((c["nextContinuationData"]["continuation"] for part in every(answer, "continuations") for c in part
                     if "nextContinuationData" in c), None)
        if not more:
            return
        try:
            answer = youtube("search", {"continuation": more})
        except (OSError, ValueError) as error:  # what was found so far is still good
            log("YouTube Music, more songs:", error)
            return
        yield answer


def search_youtube(text, deep=False):
    found = []
    for row in every(list(youtube_pages(text, 5 if deep else 1)), "musicResponsiveListItemRenderer"):
        columns = [c.get("musicResponsiveListItemFlexColumnRenderer", {}).get("text", {}).get("runs", []) for c in row.get("flexColumns", [])]
        key = next((w.get("videoId") for w in every(row, "watchEndpoint") if w.get("videoId")), None)
        if key and len(columns) > 1 and columns[0]:
            found.append(youtube_song(key, columns[0][0].get("text", ""), columns[1], "",
                                      next(every(row.get("thumbnail", {}), "thumbnails"), [])))
    return found


def similar(key):
    """What YouTube Music would play after a song."""
    answer = youtube("next", {"videoId": key, "playlistId": "RDAMVM" + key, "params": "wAEB", "isAudioOnly": True})
    return [youtube_song(row["videoId"], "".join(r.get("text", "") for r in row.get("title", {}).get("runs", [])),
                         row.get("longBylineText", {}).get("runs", []),
                         next((r.get("text", "") for r in row.get("lengthText", {}).get("runs", [])), ""),
                         row.get("thumbnail", {}).get("thumbnails", []))
            for row in every(answer, "playlistPanelVideoRenderer") if row.get("videoId") and row["videoId"] != key]


# Runs in the user's own SoundCloud window, so it needs that window open and does not disturb what it plays.
# It asks the way that page itself does; if that ever changes, the first ten on its plain search page are read instead.
SOUNDCLOUD_SEARCH = """async q=>{
  try{let key;  // not there yet while the page is still loading
    for(let i=0;i<25&&!(key=window.__sc_hydration?.find(x=>x.hydratable==='apiClient')?.data?.id);i++)await new Promise(r=>setTimeout(r,200));
    const r=await fetch('https://api-v2.soundcloud.com/search/tracks?limit=100&client_id='+encodeURIComponent(key)+'&q='+encodeURIComponent(q));
    const rows=(await r.json()).collection.map(t=>({id:new URL(t.permalink_url).pathname,title:t.title||'',artist:t.user?.username||'',length:t.full_duration||t.duration||0,date:t.release_date||t.created_at||'',art:(t.artwork_url||t.user?.avatar_url||'').replace('-large.','-t200x200.')}))
      .filter(r=>/^\\/[\\w-]+\\/[\\w-]+$/.test(r.id));
    if(rows.length)return rows}catch{}
  const page=await(await fetch('/search/sounds?q='+encodeURIComponent(q))).text();
  const inner=[...new DOMParser().parseFromString(page,'text/html').querySelectorAll('noscript')].map(n=>n.innerHTML).join('');
  const box=document.implementation.createHTMLDocument('');box.body.innerHTML=inner;
  let links=[...box.querySelectorAll('li h2 a')];
  if(!links.length){const t=document.implementation.createHTMLDocument('');t.body.innerHTML=box.body.textContent;links=[...t.querySelectorAll('li h2 a')]}
  const rows=links.map(a=>({id:a.getAttribute('href'),title:a.textContent.trim()})).filter(r=>/^\\/[\\w-]+\\/[\\w-]+$/.test(r.id)).slice(0,10);
  return Promise.all(rows.map(async r=>{try{
    const o=await(await fetch('/oembed?format=json&url='+encodeURIComponent('https://soundcloud.com'+r.id))).json();
    const tail=o.author_name&&' by '+o.author_name;
    return{...r,artist:o.author_name||r.id.split('/')[1],title:tail&&o.title.endsWith(tail)?o.title.slice(0,-tail.length):r.title,art:o.thumbnail_url||''}
  }catch{return{...r,artist:r.id.split('/')[1],art:''}}}))}"""


def search_soundcloud(text):
    return [dated(song("soundcloud", str(r["id"]), str(r["title"]), str(r["artist"]), length=int(r.get("length", 0)), art=str(r["art"])), r.get("date"))
            for r in patiently(WEBPLAYERS.viewed("soundcloud"), SOUNDCLOUD_SEARCH, text, wait=20) or []]


# Spotify's own search page, read as it is shown. Going by its front page first makes sure no old results are read.
SPOTIFY_GO = """const nap=t=>new Promise(r=>setTimeout(r,t)),rows=()=>[...document.querySelectorAll('[data-testid="tracklist-row"]')],
    to=p=>{history.pushState({},'',p);dispatchEvent(new PopStateEvent('popstate',{state:{}}))},
    find=async(q,ok)=>{for(let i=0;i<60&&!document.querySelector('[data-testid="search-input"]');i++)await nap(200);
      to('/');for(let i=0;i<25&&rows().length;i++)await nap(100);
      for(let n=0;n<2;n++){to('/search/'+encodeURIComponent(q)+'/tracks');for(let i=0;i<35;i++){await nap(150);const x=ok();if(x)return x}}return null};"""
# It keeps only the rows near the visible ones, so for more they are read while going down the list.
SPOTIFY_SEARCH = "async(q,deep)=>{" + SPOTIFY_GO + """
  if(!await find(q,()=>rows().length))return[];await nap(250);
  const all=new Map(),read=()=>{for(const x of rows().map(one))if(x&&!all.has(x.id))all.set(x.id,x)},one=r=>{const t=r.querySelector('a[href^="/track/"]'),a=[...r.querySelectorAll('a[href^="/artist/"]')];
    return t&&{id:t.getAttribute('href').split('/')[2].split('?')[0],title:t.textContent.trim(),artist:a.map(x=>x.textContent.trim()).join(', '),album:r.querySelector('a[href^="/album/"]')?.textContent.trim()||'',
      length:[...r.querySelectorAll('div')].map(d=>d.textContent.trim()).find(x=>/^\\d+(:\\d\\d)+$/.test(x))||'',art:r.querySelector('img')?.src||''}};
  read();
  if(deep)for(let end=Date.now()+8000,still=0;all.size<100&&still<4&&Date.now()<end;){const n=all.size;rows().at(-1)?.scrollIntoView({block:still%2?'start':'end'});await nap(350);read();still=all.size>n?0:still+1}
  return[...all.values()].slice(0,100)}"""


def search_spotify(text, deep=False):
    return [song("spotify", str(r["id"]), str(r["title"]), str(r["artist"]), str(r["album"]), milliseconds(str(r["length"]) or "0"), str(r["art"]))
            for r in WEBPLAYERS.viewed("spotify").run_aside(WEB["spotify"][1], SPOTIFY_SEARCH, text, deep) or []]


# Amazon has two versions of its site and picks one: the older keeps a song's details in
# elements of its own, the newer in links. Neither tells how long a song is.
AMAZON_SEARCH = """async(q,deep)=>{const nap=t=>new Promise(r=>setTimeout(r,t)),all=new Map(),rows=()=>[...document.querySelectorAll('music-horizontal-item,a[data-testid="TrackItem_Title"]')];
  const one=e=>{const its=k=>e.getAttribute(k)||'';if(e.tagName!=='A')return{id:/[?&]trackAsin=(\\w+)/.exec(its('primary-href'))?.[1],title:its('primary-text'),artist:its('secondary-text'),art:its('image-src')};
    const box=e.closest('[data-testid^="HorizontalItem"]');return{id:/\\/tracks\\/(\\w+)/.exec(e.getAttribute('href'))?.[1],title:e.textContent,artist:box?.querySelector('a[href^="/artists/"]')?.textContent,album:box?.querySelector('a[href^="/albums/"]')?.textContent,art:box?.querySelector('img')?.src}};
  const read=()=>{for(const x of rows().map(one))if(x.id&&x.title&&!all.get(x.id)?.art)all.set(x.id,Object.fromEntries(Object.entries(x).map(([k,v])=>[k,typeof v==='string'?v.trim():''])))};
  for(let i=0;i<60&&!all.size;i++){await nap(200);read()}
  if(all.size){await nap(800);read()}  // the covers come a little later
  if(deep)for(let end=Date.now()+12000,still=0;all.size&&all.size<100&&still<5&&Date.now()<end;){const n=all.size;rows().at(-1)?.scrollIntoView({block:still%2?'start':'end'});await nap(450);read();still=all.size>n?0:still+1}
  return[...all.values()].slice(0,100)}"""
EXPLICIT = re.compile(r"\s*\[Explicit\]", re.I)


def search_amazon(text, deep=False):
    page = WEB["amazon"][1] + "search/" + urllib.parse.quote(text, safe="") + "/songs"
    return [song("amazon", r["id"], EXPLICIT.sub("", r["title"]), re.sub(r"\s*\[feat\.? ([^\]]*)\]", r" feat. \1", r["artist"]), EXPLICIT.sub("", r.get("album", "")), 0,
                 re.sub(r"\._[^/]*_(\.\w+)$", r"._UX200_\1", r["art"]))
            for r in WEBPLAYERS.viewed("amazon").run_aside(page, AMAZON_SEARCH, text, deep) or [] if re.fullmatch(PLAY["amazon"][0], r["id"])]


SEARCHES = {"applemusic": lambda text, deep: search_apple(text, 200), "spotify": search_spotify, "ytmusic": search_youtube,
            "soundcloud": lambda text, deep: search_soundcloud(text), "amazon": search_amazon}
SLOWER = ("spotify", "ytmusic", "amazon")  # these give a first page at once, and the rest when asked again with deep


def search_one(service, text, deep=False):
    """What one service finds. Only services that are set up are asked."""
    if service not in WEBPLAYERS.accounts()["ready"]:
        raise RuntimeError(f"Set up {WEB[service][0]} under Accounts first.")
    if WEBPLAYERS.live(service) and not WEBPLAYERS.controlled(service):
        raise RuntimeError(f"Finish signing in to {WEB[service][0]}, then press Done under Accounts.")
    try:
        return SEARCHES[service](text, deep)
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        log(f"{service} search:", error)
        raise RuntimeError(f"{WEB[service][0]} did not answer.") from None


class Channels:
    """SiriusXM's public channel guide. It is fetched as a whole and searched here, so what is typed isn't sent to them."""
    GUIDE = "https://www.siriusxm.com/channels"

    def __init__(self):
        self.known, self.when, self.lock = [], 0, threading.Lock()

    def guide(self):
        with self.lock:
            if not self.known or time.monotonic() - self.when > 12 * 3600:
                with urllib.request.urlopen(urllib.request.Request(self.GUIDE, headers=AGENT), timeout=20) as answer:
                    page = answer.read(12_000_000).decode("utf-8", "replace")
                data, read, found = "".join(json.loads(part)[1] for part in re.findall(
                    r"self\.__next_f\.push\((\[1,.*?\])\)</script>", page, re.S)), json.JSONDecoder(), {}
                for start in re.finditer(r'\{"artistsYouHear":', data):
                    try:
                        one = read.raw_decode(data, start.start())[0]
                        number = one.get("streamingChannelNumber")
                        if number and re.fullmatch(r"[0-9a-f-]{36}", one["uuid"]):
                            found.setdefault(one["uuid"], one)
                    except (ValueError, KeyError, TypeError):
                        continue
                if not found:
                    raise ValueError("the channel guide looks different")
                self.known, self.when = list(found.values()), time.monotonic()
            return self.known

    def picture(self, one):
        key = re.match(r"/((?:if|aem)/[\w./-]+)", str((one.get("web_2_0_image") or {}).get("url") or ""))
        ask = json.dumps({"key": key[1], "edits": [{"resize": {"width": 200, "height": 200}}, {"format": {"type": "jpeg"}}]},
                         separators=(",", ":")) if key else ""
        return SXM_PICTURES + base64.b64encode(ask.encode()).decode() if ask else ""

    def search(self, text):
        """The channels that go with some words: by name first, then by who they play, then by what they are about."""
        words = [w for w in re.split(r"[^\w]+", simple(text)) if w]
        if not words:
            return []
        look, hits = re.compile(r"\b" + r"[^\w]+".join(words) + r"\b"), []
        for one in self.guide():
            stars = [str(a) for a in one.get("artistsYouHear") or []] + [str(a.get("name")) for a in (one.get("featured_talents") or {}).get("talents") or []]
            star = next((a for a in stars if look.search(simple(a))), None)
            about = [str(one.get(k) or "") for k in ("shortDescription", "genreTitle", "mediumDescription", "longDescription")]
            rank = 0 if look.search(simple(str(one["displayName"]))) else 1 if star else 2 if any(look.search(simple(a)) for a in about) else 3
            if rank < 3:
                hits.append((rank, one["streamingChannelNumber"], {"id": one["uuid"], "name": str(one["displayName"])[:120], "number": one["streamingChannelNumber"],
                             "about": about[0][:200], "plays": (star or "")[:120], "art": self.picture(one)}))
        return [one for _, _, one in sorted(hits, key=lambda x: x[:2])][:40]


CHANNELS = Channels()


def simple(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


def plain(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    return re.sub(r"[^\w]+", "", "".join(c for c in text if not unicodedata.combining(c)))


def same(one):
    """Two services' copies of a song share this: its title, and the first of its artists."""
    title = re.sub(r"\s*[(\[](feat|ft|with)\b[^)\]]*[)\]]", "", one["title"], flags=re.I)
    return plain(title), plain(re.split(r",|&| feat\.? | x ", one["artist"], flags=re.I)[0])


def merge(lists):
    """One list, a turn from each service at a time. Copies of a song become one row."""
    rows, seen = [], {}
    for turn in range(max(map(len, lists), default=0)):
        for found in lists:
            if turn < len(found):
                one = found[turn]
                row = seen.get(same(one))
                if row is None:
                    seen[same(one)] = row = {"versions": []}
                    rows.append(row)
                if all(v["service"] != one["service"] for v in row["versions"]):
                    row["versions"].append(one)
    for row in rows:
        row["versions"].sort(key=lambda v: list(PLAY).index(v["service"]))
    return rows


class Covers:
    """Large covers for services that only give a small one, found in Apple's public search by title and artist. No
    account is involved. Songs that play inside Nightdeck are never looked up: their cover is known."""
    EXTRA = re.compile(r"\s*(?:[(\[][^)\]]*\b(?:feat|ft|with|remaster(?:ed)?|official|audio|lyrics?)\b[^)\]]*[)\]]|"
                       r"\s-\s[^-]*\bremaster(?:ed)?\b.*$)", re.I)

    def __init__(self):
        self.known, self.lock = {}, threading.Lock()

    def key(self, title, artist):
        return plain(self.EXTRA.sub("", title)), plain(re.split(r",|&| feat\.? | x ", artist, flags=re.I)[0])

    def find(self, state):
        title, artist, album = (str(state.get(k) or "")[:200] for k in ("title", "artist", "album"))
        key = self.key(title, artist)
        if not all(key) or key[0] in ("advertisement", "spotify"):
            return ""
        with self.lock:
            if (key, album) in self.known:
                return self.known[key, album]
        same_song = [s for s in search_apple(f"{self.EXTRA.sub('', title)} {re.split(',|&', artist)[0]}")
                     if self.key(s["title"], s["artist"]) == key and re.match(r"https://[\w-]+\.mzstatic\.com/", s["art"])]
        same_album = [s for s in same_song if album and plain(self.EXTRA.sub("", s["album"])) == plain(self.EXTRA.sub("", album))]
        art = (same_album or same_song or [{"art": ""}])[0]["art"]
        with self.lock:
            if len(self.known) > 500:
                self.known.clear()
            self.known[key, album] = art
        return art


COVERS = Covers()


class Lyrics:
    """Words of the song that is on, from LRCLIB, a free public library. It is only asked while the user has lyrics open,
    and gets the title, the first artist and the length, but not who asks or on which service."""
    HOME = "https://lrclib.net/api/"
    STAMP = re.compile(r"\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]")

    def __init__(self):
        self.known, self.lock = {}, threading.Lock()

    def names(self, service, state):
        """What the song may be called there: some write the artist in the title, and radio does it the other way round."""
        title, artist = (EXPLICIT.sub("", str(state.get(k) or ""))[:200].strip() for k in ("title", "artist"))
        if service == "siriusxm":
            who, dash, what = artist.partition(" - ")
            return [(what, who.split("/")[0])] if dash else []
        found = [(title, artist)]
        left, dash, right = title.partition(" - ")
        if dash:
            found += [(right, left)]
        return found

    def ask(self, what, **about):
        try:
            return fetch(self.HOME + what + "?" + urllib.parse.urlencode(about), extra={"User-Agent": "music-player/1.0"})
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise

    def lines(self, text):
        """[[milliseconds, words], ...] from lines like "[01:02.50] words"."""
        found = []
        for line in text.splitlines()[:1000]:
            stamps = self.STAMP.findall(line)
            words = re.sub(r"<[\d:.]+>", "", self.STAMP.sub("", line)).strip()[:300]
            found += [[int((int(m) * 60 + float(s.replace(":", "."))) * 1000), words] for m, s in stamps]
        return sorted(found, key=lambda one: one[0])

    def find(self, service, state):
        length = round((state.get("length") or 0) / 1000)
        for title, artist in self.names(service, state):
            key = COVERS.key(title, artist)
            if not all(key) or key[0] in ("advertisement", "spotify"):
                continue
            with self.lock:
                known = self.known.get((key, length))
            if known is None:
                known = self.look(COVERS.EXTRA.sub("", title), re.split(",|&", artist)[0].strip(), key, length)
                with self.lock:
                    if len(self.known) > 300:
                        self.known.clear()
                    self.known[key, length] = known
            if known:
                return known
        return {}

    def look(self, title, artist, key, length):
        rows = []
        if 0 < length <= 3600:  # it takes no longer ones
            rows = [self.ask("get", track_name=title, artist_name=artist, duration=length)]
        far = lambda row: abs((row.get("duration") or 0) - length) if length else 0
        fits = lambda row: row and COVERS.key(str(row.get("trackName")), str(row.get("artistName"))) == key
        rows = [row for row in rows if fits(row)]
        if not any(row.get("syncedLyrics") for row in rows):
            rows += [row for row in self.ask("search", track_name=title, artist_name=artist) or [] if fits(row)]
        rows.sort(key=far)
        for row in rows:  # the timing only fits a recording of the same length
            lines = self.lines(row["syncedLyrics"]) if length and far(row) <= 3 and row.get("syncedLyrics") else []
            if lines:
                return {"lines": lines, "timed": True}
        for row in rows:
            text = row.get("plainLyrics") or self.STAMP.sub("", row.get("syncedLyrics") or "")
            if text.strip():
                return {"lines": [[0, line.strip()[:300]] for line in text.strip().splitlines()[:1000]], "timed": False}
        return {"instrumental": True} if any(row.get("instrumental") for row in rows) else {}


LYRICS = Lyrics()
SXM_PICTURES = "https://imgsrv-sxm-prod-device.streaming.siriusxm.com/"


def page_art(state, control):
    """The largest picture the service's page offers for what is playing. Our own browser only passes on a small copy."""
    page = control.run("""()=>{const m=navigator.mediaSession.metadata;if(!m)return null;const size=a=>a.sizes?parseInt(a.sizes)||0:1e4;
      return{title:m.title,artist:m.artist,art:[...m.artwork].sort((a,b)=>size(b)-size(a))[0]?.src||''}}""", wait=5)
    same = page and page["title"] == state.get("title") and page["artist"] == state.get("artist")
    return page["art"] if same else ""


def large_cover(service, state):
    """The service's own cover in its large size, or else the one Apple has for the same song."""
    control = WEBPLAYERS.viewed(service)
    if service == "siriusxm":
        return sxm_cover(state, control)
    art = page_art(state, control)
    large = {  # the size is part of these addresses
        "spotify": lambda: re.sub(r"^(https://i\.scdn\.co/image/ab67616d0000)[0-9a-f]{4}", r"\1b273", art),
        "ytmusic": lambda: re.sub(r"=w\d+-h\d+.*$", "=w1000-h1000-l90-rj", art),
        "soundcloud": lambda: re.sub(r"-(?:t\d+x\d+|large|crop|badge|small)(\.\w+)(?:\?.*)?$", r"-t500x500\1", art),
        "amazon": lambda: re.sub(r"\._[^/]*_(\.\w+)$", r"\1", art)}[service]()
    if re.match(r"https://(i\.scdn\.co/image/ab67616d0000b273|[\w-]+\.googleusercontent\.com/|[\w-]+\.sndcdn\.com/|m\.media-amazon\.com/)", large):
        return large
    try:
        return COVERS.find(state) or large
    except (RuntimeError, OSError, ValueError) as error:
        log("cover:", error)
        return large


def sxm_cover(state, control):
    """The large cover of what SiriusXM plays: the song's from Apple if it is there, or else SiriusXM's own picture."""
    artist, dash, title = str(state.get("artist") or "").partition(" - ")  # "Artist/Artist - Song" on music channels
    try:
        found = COVERS.find({"title": title, "artist": artist.split("/")[0]}) if dash else ""
    except (RuntimeError, OSError, ValueError) as error:
        log("cover:", error)
        found = ""
    if found:
        return found
    art = page_art(state, control)
    if not art.startswith(SXM_PICTURES):
        return ""
    try:  # the address says which picture, and how large it should be
        key = str(json.loads(base64.b64decode(urllib.parse.unquote(art[len(SXM_PICTURES):]) + "=="))["key"])
    except (ValueError, KeyError, TypeError):
        return ""
    text = json.dumps({"key": key, "edits": [{"resize": {"width": 1000, "height": 1000}}, {"format": {"type": "jpeg"}}]}, separators=(",", ":"))
    return SXM_PICTURES + base64.b64encode(text.encode()).decode()  # as it is: their server refuses %3D for =


# ------------------------------------------------------------------ Apple Music: the user's library and the whole catalog
# Asked by Apple's own page in the hidden window. Only names, lengths and cover addresses come back; the sign-in stays
# in that page. Every request only reads.
LISTS = {  # what: (address, shape of its id, whether it needs the sign-in)
    "playlists": ("/v1/me/library/playlists", None, True),
    "albums": ("/v1/me/library/albums", None, True),
    "songs": ("/v1/me/library/songs", None, True),
    "playlist": ("/v1/me/library/playlists/{id}/tracks", r"p\.[A-Za-z0-9]{1,80}", True),
    "album": ("/v1/me/library/albums/{id}/tracks", r"l\.[A-Za-z0-9]{1,80}", True),
    "apple-playlist": ("/v1/catalog/{store}/playlists/{id}/tracks", r"pl\.[A-Za-z0-9._-]{1,80}", False),
    "apple-album": ("/v1/catalog/{store}/albums/{id}/tracks", r"[0-9]{1,20}", False),
    "artist": ("/v1/catalog/{store}/artists/{id}", r"[0-9]{1,20}", False),
    "search": ("/v1/catalog/{store}/search", None, False),
    "discover": ("/v1/catalog/{store}/charts", None, False),
}
# What a tile opens, by Apple's name for it.
OPENS = {"library-playlists": "playlist", "library-albums": "album", "playlists": "apple-playlist", "albums": "apple-album",
         "artists": "artist"}
APPLE_ASK = """async(what,path,text,offset,mine)=>{
  let m;for(let i=0;i<150&&!(m=window.MusicKit?.getInstance?.());i++)await new Promise(r=>setTimeout(r,200));
  if(!m)throw Error('Apple Music did not load. Try again.');
  if(mine||what==='discover')for(let i=0;i<40&&!m.isAuthorized;i++)await new Promise(r=>setTimeout(r,200));
  if(mine&&!m.isAuthorized)return{signin:true};
  const store=/^[a-z]{2}$/.test(m.storefrontId)?m.storefrontId:'us';
  const ask=async(p,q)=>{const r=await m.api.music(p.replace('{store}',store),q);
    if(r.status===404)return{data:[]};if(mine&&(r.status===401||r.status===403))return{signin:true};
    if(r.status>=400||!r.data)throw Error('Apple Music did not answer. Try again.');return r.data};
  const row=x=>{const a=x.attributes||{},p=a.playParams||{};
    return{id:x.id,type:x.type,play:p.catalogId||p.id||'',kind:p.kind||'',name:a.name||'',artist:a.artistName||a.curatorName||'',album:a.albumName||'',length:a.durationInMillis||0,date:a.releaseDate||'',
      art:(a.artwork?.url||'').replace('{w}','200').replace('{h}','200').replace('{f}','jpg').replace('{c}','')}};
  const group=(title,data)=>({title,rows:(data||[]).map(row)}),after=n=>{const f=/[?&]offset=(\\d+)/.exec(n||'');return f?+f[1]:null};
  if(what==='search'&&offset){  // 25 is the most it gives at a time
    const found=[];let next=offset;
    for(let i=0;i<4&&next!=null;i++){const s=(await ask(path,{term:text,types:'songs',limit:25,offset:next})).results?.songs;found.push(...(s?.data||[]));next=after(s?.next)}
    return{next,groups:[group('Songs',found)]}}
  if(what==='search'){
    const d=await ask(path,{term:text,types:'songs,albums,playlists,artists',limit:25}),r=d.results||{};
    return{next:after(r.songs?.next),groups:[['songs','Songs'],['artists','Artists'],['albums','Albums'],['playlists','Playlists']].map(([k,t])=>group(t,r[k]?.data))}}
  if(what==='discover'){
    const charts=ask(path,{types:'songs,albums,playlists',limit:25}).then(d=>['playlists','albums','songs'].flatMap(k=>(d.results?.[k]||[]).slice(0,1).map(c=>group(c.name,c.data))));
    const yours=m.isAuthorized?ask('/v1/me/recommendations',{limit:10}).then(d=>(d.data||[]).map(g=>group(g.attributes?.title?.stringForDisplay||'For you',g.relationships?.contents?.data))).catch(()=>[]):[];
    return{next:null,groups:[...await yours,...await charts]}}
  if(what==='artist'){
    const part=async([k,t])=>[t,await ask(path+'/view/'+k,{limit:100,...(offset?{offset}:{})})];
    const all=await Promise.all([['top-songs','Top songs'],...(offset?[]:[['full-albums','Albums'],['singles','Singles and EPs']])].map(part));
    return{next:after(all[0][1].next),groups:all.map(([t,d])=>group(t,d.data))}}
  const d=await ask(path,{limit:100,offset});
  if(d.signin)return d;if(!Array.isArray(d.data))throw Error('Apple Music did not answer. Try again.');
  return{next:after(d.next),groups:[group('',d.data)]}}"""


def apple_row(r):
    """A song that can be played, a tile that can be opened, or nothing."""
    kind, key = OPENS.get(r["type"]), str(r["id"])
    if kind:
        if re.fullmatch(LISTS[kind][1], key, re.A) and r["name"]:
            return {"open": kind, "id": key, "name": str(r["name"])[:300], "artist": str(r["artist"])[:300], "art": str(r["art"])[:600]}
    elif r["type"] in ("songs", "library-songs") and r["kind"] == "song" and re.fullmatch(PLAY["applemusic"][0], str(r["play"]), re.A):
        return dated(checked({"service": "applemusic", "id": r["play"], "title": r["name"],
                              **{k: r[k] for k in ("artist", "album", "length", "art")}}), r["date"])
    return None


def apple(what, key="", offset=0):
    path, shape, mine = LISTS[what]
    if shape:
        if not re.fullmatch(shape, key, re.A):
            raise ValueError("Nightdeck can't open that list.")
        path = path.replace("{id}", key)
    if WEBPLAYERS.live("applemusic") and not WEBPLAYERS.controlled("applemusic"):
        raise RuntimeError("Finish signing in on the Apple Music window, then press Done under Accounts.")
    control, _ = WEBPLAYERS.control("applemusic", WEB["applemusic"][1])
    for left in (3, 2, 1, 0):
        try:
            answer = control.run(APPLE_ASK, what, path, key[:200], max(0, offset), mine, wait=60)
            break
        except RuntimeError as error:  # the page was still loading
            if not left or not re.search("context|navigat", str(error), re.I):
                raise
            time.sleep(1)
    if answer.get("signin"):
        raise RuntimeError("Apple Music says you're not signed in. Sign in again under Accounts.")
    groups = []
    for g in answer["groups"]:
        rows = [row for row in map(apple_row, g["rows"]) if row]
        for songs in (True, False):  # a recommendation can hold both
            part = [row for row in rows if ("service" in row) == songs]
            if part:
                groups.append({"title": str(g["title"])[:200], "songs": songs, "rows": part})
    return {"groups": groups, "next": answer["next"]}


# ------------------------------------------------------------------ the queue: songs from any service, one after another
# For each service: what a song's id looks like, its page, how to start it, and what its player is doing now.
WAIT = "const until=async(f,s=20)=>{for(let i=0;i<s*5;i++){const x=f();if(x)return x;await new Promise(r=>setTimeout(r,200))}throw Error('The player did not load.')};"
# Whoever is signed in gets another page for a song than whoever is not: a newer one, inside a frame. The search page is the
# same for both, so a song is started there, by its own address. The page of the song is what is tried if that fails.
SOUNDCLOUD_BUTTON = """const frame=()=>[...document.querySelectorAll('iframe')].find(f=>{try{return f.clientHeight>200&&f.contentWindow.location.pathname.endsWith(id)}catch{return false}});
  const button=()=>{for(const a of document.querySelectorAll('#content a[href]'))if(a.pathname===id){const b=a.closest('.sound,.searchItem,li')?.querySelector('.sc-button-play');if(b)return b}
    if(location.pathname!==id)return null;const old=document.querySelector('.fullHero .sc-button-play');if(old)return old;
    for(let e=frame()?.contentDocument.querySelector('h1');e;e=e.parentElement){const b=e.querySelector('button[aria-label^="Play"],button[aria-label^="Pause"]');if(b)return b}return null};"""
# The button is there before the page listens to it. Pressed too early it does nothing, or asks for a sign-in. So this waits,
# presses, and tells what came of it: "" when the song plays. Deck.insist tries again.
SOUNDCLOUD_PLAY = "async(id,title,again=false,press=true)=>{" + SOUNDCLOUD_BUTTON + """
  const nap=t=>new Promise(r=>setTimeout(r,t)),badge=()=>document.querySelector('.playbackSoundBadge__titleLink');
  const plays=()=>{const b=button();return!!b&&(b.classList.contains('sc-button-pause')||/^Pause/.test(b.ariaLabel||''))||badge()?.pathname===id&&!!document.querySelector('.playControl.playing')};
  const asks=()=>!!document.querySelector('.auth-modal')?.checkVisibility();
  for(let i=0;!button();i++){if(i>50)return'missing';if(i>20&&i%5===0)scrollTo(0,document.body.scrollHeight);await nap(200)}
  if(press){if(plays())return'';await nap(again?1500:800);
    if(asks()){document.querySelector('.auth-modal').click();document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',keyCode:27,bubbles:true}));await nap(500)}
    if(!plays())button()?.click()}
  for(let i=0,on=0;i<20;i++){await nap(200);on=plays()?on+1:0;if(on>2)return'';if(asks()&&i>4)break}
  return asks()?'asks':'nothing'}"""
PLAY = {
    "applemusic": (r"\d{1,20}|i\.[A-Za-z0-9]{1,60}", "https://music.apple.com/us/", "async id=>{" + WAIT + """
        const m=await until(()=>window.MusicKit?.getInstance?.());try{m.autoplayEnabled=false}catch{}
        await m.setQueue({song:id});clearInterval(window.__nightdeck?.timer);const full=window.__nightdeck?.full||+localStorage.getItem('nightdeck-full');if(full)m.volume=full;localStorage.removeItem('nightdeck-full');
        window.__nightdeck={asked:id,got:String(m.queue?.items?.[0]?.id||id)};m.play().catch(()=>{});return m.isAuthorized?'':'preview'}""",
        """()=>{const m=window.MusicKit?.getInstance?.();if(!m)return null;
        const n=String(m.nowPlayingItem?.id||''),k=window.__nightdeck;
        return{id:k&&n===k.next?.got?k.next.asked:k&&n===k.got?k.asked:n,on:m.playbackState===2,ended:[5,10].includes(m.playbackState),pos:m.currentPlaybackTime||0,dur:m.currentPlaybackDuration||0}}"""),
    # Its player never says which song it plays by number, only by name: see Deck.heard.
    "spotify": (r"[A-Za-z0-9]{22}", "https://open.spotify.com/", "async(id,title)=>{" + SPOTIFY_GO + """
        for(let i=0;i<60&&!document.querySelector('[data-testid="search-input"]');i++)await nap(200);
        if(document.querySelector('[data-testid="login-button"]'))throw Error('Sign in again under Accounts.');
        const press=b=>{if(!b)return false;b.click();return true};to('/track/'+id);await nap(800);
        // Often the page of its album opens instead. The large button there starts the album, so the song's own is pressed.
        for(let i=0;i<60;i++,await nap(200)){if(!decodeURIComponent(location.href).includes(id))continue;
          if(location.pathname.startsWith('/album/')){const r=rows().find(r=>[...r.querySelectorAll('[role="gridcell"] div')].some(d=>!d.children.length&&d.textContent.trim()===title));if(press(r?.querySelector('button')))return''}
          else if(document.querySelector('main h1')?.textContent.trim()===title&&press(document.querySelector('main [data-testid="action-bar-row"] [data-testid="play-button"]')))return''}
        throw Error('It did not offer that song.')}""", None),
    "ytmusic": (r"[\w-]{11}", "https://music.youtube.com/watch?v={id}", None,
        """()=>{const p=document.querySelector('#movie_player'),v=document.querySelector('video');if(!p?.getVideoData||!v)return null;
        const ad=p.classList.contains('ad-showing');return{id:p.getVideoData()?.video_id||'',ad,on:!v.paused,ended:!ad&&v.ended,pos:v.currentTime||0,dur:v.duration||0}}"""),
    "soundcloud": (r"/[\w-]+/[\w-]+", "https://soundcloud.com/search/sounds?q={find}", SOUNDCLOUD_PLAY,
        """()=>{const a=document.querySelector('.playbackSoundBadge__titleLink'),t=document.querySelector('.playbackTimeline__progressWrapper');if(!a)return null;
        return{id:new URL(a.href).pathname,on:!!document.querySelector('.playControl.playing'),ended:false,pos:+t?.getAttribute('aria-valuenow')||0,dur:+t?.getAttribute('aria-valuemax')||0}}"""),
    # The newer version of its site starts the song by itself; on the older one its play button is pressed. See Deck.heard.
    "amazon": (r"B[0-9A-Z]{9}", "https://music.amazon.com/tracks/{id}?do=play", """async()=>{const nap=t=>new Promise(r=>setTimeout(r,t));
        const on=()=>navigator.mediaSession?.playbackState==='playing'||[...document.querySelectorAll('audio,video')].some(v=>!v.paused);
        const button=()=>document.querySelector('music-button#detailHeaderButton1[icon-name="play"]')||[...document.querySelectorAll('main button,[data-testid="Page"] button')].find(b=>b.textContent.trim()==='Play');
        for(let i=0,seen=0;i<80;i++){await nap(250);if(on())return'';if(button()&&++seen>14){button().click();return''}}
        throw Error('It did not offer that song.')}""", None),
}


# Smooth transitions. Apple's player allows one song at a time, so songs can't overlap: the next one is lined up in the
# player itself, and the volume goes down at the end of one and up at the start of the other.
LINE_UP = """async id=>{const m=window.MusicKit?.getInstance?.(),k=window.__nightdeck;if(!m||!k)return false;
  const before=m.queue.items.length;await m.playNext({song:id});if(m.queue.items.length<=before)return false;
  k.next={asked:id,got:String(m.queue.items[m.queue.position+1]?.id||id)};clearInterval(k.timer);
  k.full=m.volume>=.3?m.volume:.5;localStorage.setItem('nightdeck-full',k.full);const from=String(m.nowPlayingItem?.id||'');let since=0,none=0,level=1,gone=false;
  const stop=()=>{m.volume=k.full;localStorage.removeItem('nightdeck-full');clearInterval(k.timer)};
  k.timer=setInterval(()=>{const now=String(m.nowPlayingItem?.id||''),t=m.currentPlaybackTime||0,a=document.querySelector('audio')?.currentTime||0;
    if(!now){if((none+=.05)>20)stop();return}  // between two songs the player names none for a moment
    if(now===from){const left=(m.currentPlaybackDuration||0)-(Math.abs(a-t)<1.5?a:t),want=m.currentPlaybackDuration?Math.sin(Math.PI/2*Math.min(1,Math.max(0,left/5))):1;
      level+=Math.max(-.08,Math.min(.08,want-level));m.volume=k.full*level;
      // this player stops after a song, so it is told to go on just as the sound has faded out
      if(!gone&&m.playbackState===2&&m.currentPlaybackDuration&&left<.4){gone=true;m.volume=0;m.skipToNextItem().catch(()=>{})}}
    else if(now!==k.next.got)stop();
    else{if(m.playbackState===2)since+=.05;m.volume=k.full*Math.min(1,.15+since/1.5);if(since>=1.5)stop()}},50);
  return true}"""


class Settings:
    """Choices kept between starts, in one small file."""

    def __init__(self):
        self.path, self.values = os.path.join(DATA, "settings.json"), {"smooth": False}
        try:
            with open(self.path) as f:
                self.values["smooth"] = bool(json.load(f).get("smooth", False))
        except (OSError, ValueError, AttributeError):
            pass

    def set(self, smooth):
        self.values["smooth"] = smooth
        with open(self.path + ".new", "w") as f:
            json.dump(self.values, f)
        os.replace(self.path + ".new", self.path)


def checked(one):
    """A song as sent by our page, with nothing else in it."""
    service, key = one["service"], str(one["id"])
    if service not in PLAY or not re.fullmatch(PLAY[service][0], key, re.A):
        raise ValueError("Nightdeck can't play that song.")
    return song(service, key, *(str(one.get(k) or "")[:300] for k in ("title", "artist", "album")),
                int(one.get("length") or 0), str(one.get("art") or "")[:600])


def keep(path, values):
    """Write a small file in one go, so that it is never left half written."""
    with open(path + ".new", "w") as f:
        json.dump(values, f)
    os.replace(path + ".new", path)


def queued(items):
    """Songs from a file or from our page, with the mark on those the user added."""
    return [{**checked(one), **({"mine": True} if one.get("mine") else {})} for one in items[:1000]]


class Saved:
    """Queues the user gave a name, in one file on this computer."""

    def __init__(self):
        self.path, self.lock, self.queues = os.path.join(DATA, "queues.json"), threading.Lock(), {}
        try:
            with open(self.path) as f:
                self.queues = {str(name)[:80]: queued(items) for name, items in json.load(f).items()}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            log("saved queues could not be read:", error)
            try:  # kept aside, so that the next save doesn't write over it
                os.replace(self.path, self.path + ".unreadable")
            except OSError:
                pass

    def public(self):
        with self.lock:
            return [{"name": name, "songs": len(items), "services": sorted({one["service"] for one in items}, key=list(PLAY).index)}
                    for name, items in self.queues.items()]

    def save(self, name, items, replace):
        name = " ".join(name.split())[:80]
        if not name or not items:
            raise RuntimeError("Give the queue a name first." if items else "There is nothing in the queue to save.")
        with self.lock:
            if name in self.queues and not replace:
                return False
            if len(self.queues) >= 100 and name not in self.queues:
                raise RuntimeError("That is a lot of saved queues. Delete one first.")
            queues = {**self.queues, name: items}
            keep(self.path, queues)
            self.queues = queues
        return True

    def delete(self, name):
        with self.lock:
            queues = {k: v for k, v in self.queues.items() if k != name}
            keep(self.path, queues)
            self.queues = queues


class Deck:
    def __init__(self):
        self.items, self.at, self.state, self.begin = [], -1, "idle", False
        self.path, self.written = os.path.join(DATA, "queue.json"), None
        try:  # the queue from last time; it waits until the user presses play
            with open(self.path) as f:
                was = json.load(f)
            self.items = queued(was["items"])
            self.at = min(max(0, int(was["at"])), len(self.items) - 1)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            log("the last queue could not be read:", error)
        self.lock, self.wake, self.last, self.since = threading.RLock(), threading.Event(), None, 0
        self.held = False  # the window is gone: nothing new is started
        self.over = False  # the list was played to its end
        self.due = False  # play goes on with the song at self.at, which was added or stopped before it was heard
        self.lined, self.gap = None, 0  # the song waiting in Apple's player, to follow by itself; when the last one ended
        threading.Thread(target=self.run, daemon=True).start()

    def public(self):
        with self.lock:
            return {"items": list(self.items), "at": self.at, "state": self.state, "due": self.due, "smooth": SETTINGS.values["smooth"]}

    def tell(self, note=""):
        with self.lock:
            now = {"items": list(self.items), "at": self.at}
            if now != self.written:
                try:
                    keep(self.path, now)
                    self.written = now
                except OSError as error:
                    log("the queue could not be saved:", error)
        HUB.send("queue", {**self.public(), "note": note})

    def start(self, at):
        with self.lock:
            if not 0 <= at < len(self.items):
                return
            self.at, self.state, self.begin = at, "loading", True
            self.over = self.due = False
        self.wake.set()
        self.tell()

    def play(self, items, at=0):
        items = [checked(one) for one in items[:200]]
        if not 0 <= at < len(items):
            raise ValueError("Nightdeck can't play that song.")
        with self.lock:
            waiting = [one for one in self.items[max(0, self.at + (self.state != "idle")):] if one.get("mine")]
            self.items = items[:at + 1] + waiting + items[at + 1:]  # songs the user added are kept, and come first
            self.start(at)

    def load(self, items):
        """A saved queue takes the place of this one."""
        with self.lock:
            self.items = [dict(one) for one in items]
            self.start(0)

    def add(self, one):
        """After the song that is on and what was added before, ahead of the rest of a list. It never starts by itself."""
        with self.lock:
            at = max(0, self.at + (self.state != "idle" or 0 <= self.at < len(self.items)))
            while at < len(self.items) and self.items[at].get("mine"):
                at += 1
            self.items.insert(at, {**checked(one), "mine": True})
            if self.over or self.at < 0:  # nothing else is waiting, so it is what play starts with
                self.at, self.over, self.due = at, False, True
        self.tell()

    def arrange(self, was, order):
        """Put the songs that are still to come in another order: was is how the page knew them, order their new places."""
        with self.lock:
            first = self.at + 1
            coming = self.items[first:]
            if [one["service"] + one["id"] for one in coming] != was or sorted(order) != list(range(len(coming))):
                raise ValueError("The queue just changed. Try that again.")
            self.items[first:] = [coming[n] for n in order]
        self.tell()

    def remove(self, at):
        with self.lock:
            if 0 <= at < len(self.items) and (at != self.at or self.state == "idle"):
                self.items.pop(at)
                self.at -= at < self.at
                if self.at >= len(self.items):  # it was the last one, and nothing is left to go on with
                    self.at, self.over, self.due = len(self.items) - 1, bool(self.items), False
        self.tell()

    def clear(self):
        """Forget the list. The song that is on plays to its end."""
        with self.lock:
            self.items, self.at, self.state, self.begin = [], -1, "idle", False
            self.over = self.due = False
        self.tell()

    def halt(self):
        """Stop a song that is still being opened. Its page may start it later all the same, and is then paused."""
        with self.lock:
            if self.state != "loading":
                return
            self.state, self.begin, self.due = "idle", False, True
            service = self.items[self.at]["service"]
        self.tell()

        def quiet():
            end = time.monotonic() + 60
            while time.monotonic() < end and self.state == "idle":
                if (WEBPLAYERS.read(service) or {}).get("status") == "Playing":
                    try:
                        return WEBPLAYERS.command(service, "pause")
                    except RuntimeError:
                        pass
                time.sleep(0.1)
        threading.Thread(target=quiet, daemon=True).start()

    def step(self, by):
        with self.lock:
            self.start(self.at + by)

    def finish(self):
        with self.lock:
            if self.at + 1 < len(self.items):
                return self.start(self.at + 1)
            self.state, self.over = "idle", True
        self.tell()

    def run(self):
        while True:
            self.wake.wait(0.7 if self.state in ("loading", "on") else None)
            self.wake.clear()
            if self.held:
                continue
            with self.lock:
                begin, self.begin = self.begin, False
                one = self.items[self.at] if 0 <= self.at < len(self.items) else None
            if not one or self.state == "idle":
                continue
            try:
                if begin:
                    self.launch(one)
                else:
                    self.watch(one)
            except (RuntimeError, OSError) as error:
                log(f"{one['service']}:", error)
                if begin or not WEBPLAYERS.controlled(one["service"]):
                    self.stop(one, f"{WEB[one['service']][0]}: {error}" if begin else "")
            except Exception as error:  # a surprise from one song must not end the queue
                log("queue:", repr(error))
                self.stop(one, "That song could not be played.")

    def stop(self, one, note):
        with self.lock:
            if self.begin or self.state == "idle" or not (0 <= self.at < len(self.items)) or self.items[self.at] is not one:
                return  # something else was chosen meanwhile, or it was stopped
            self.state = "idle"
        self.tell(note)

    def launch(self, one):
        service, key = one["service"], one["id"]
        _, page, script, _ = PLAY[service]
        url = page.replace("{id}", key).replace("{find}", urllib.parse.quote(f"{one['title']} {one['artist']}"[:150], safe=""))
        WEBPLAYERS.pause_all(but=service)
        self.last, self.since, self.lined = None, time.monotonic(), None
        control, new = WEBPLAYERS.control(service, url)
        if not new and ("{" in page or not control.run("a=>location.href.startsWith(a)", WEB[service][1])):
            control.go(url)
        if script:
            for again in (True, False):
                try:
                    note = control.run(script, key, one["title"], wait=60)
                    break
                except RuntimeError as error:  # the page was still changing over
                    if not again or not re.search("context|navigat|did not load", str(error), re.I):
                        raise
                    time.sleep(1)
            if service == "soundcloud" and note:
                self.insist(control, one, note)
            if note == "preview":
                self.tell("Apple Music plays short previews until you sign in under Accounts.")

    def insist(self, control, one, note):
        """SoundCloud didn't start: press once more, then like a hand does, with the mouse, and then on the song's own page."""
        script, key = PLAY["soundcloud"][2], one["id"]
        for way in ("again", "hand", "page", "again", "hand"):
            log("soundcloud: the song did not start:", note)
            with self.lock:
                if self.begin or self.state == "idle":
                    return  # another song was chosen, or it was stopped
            if note == "missing" and way != "page":  # nothing there to press
                continue
            at = way == "hand" and control.run("id=>{" + SOUNDCLOUD_BUTTON + """const b=button();if(!b)return null;b.scrollIntoView({block:'center'});
                const r=b.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2,f=b.ownerDocument!==document&&frame().getBoundingClientRect();
                return b.contains(b.ownerDocument.elementFromPoint(x,y))?[x+(f?f.x:0),y+(f?f.y:0)]:null}""", key)
            if at:
                spot = {"x": at[0], "y": at[1], "held": True}
                control.touch([{**spot, "do": "move", "held": False}, {**spot, "do": "down"}, {**spot, "do": "up"}])
            if way == "page":
                control.go(f"https://soundcloud.com{key}")
            for once_more in (True, False):
                try:
                    note = control.run(script, key, one["title"], True, not at, wait=30)
                    break
                except RuntimeError as error:  # the page was still changing over
                    if not once_more or not re.search("context|navigat", str(error), re.I):
                        raise
                    time.sleep(1)
            if not note:
                return
        log("soundcloud: the song did not start:", note)
        raise RuntimeError({"asks": "It asks you to sign in. Do that again under Accounts.",
                            "missing": "Its page did not show that song."}.get(note, "Its Play button did nothing."))

    def heard(self, one):
        """What a service plays, from its media controls: the song is known by its title and first artist."""
        state = WEBPLAYERS.read(one["service"])
        if not state or not state.get("title"):
            return None
        on, pos, dur, last = state["status"] == "Playing", state["position"] / 1000, state["length"] / 1000, self.last
        played = {**one, "title": EXPLICIT.sub("", state["title"]), "artist": state["artist"]}
        if one["service"] == "amazon":  # it was sent to that one song, and writes its artists in more than one way
            ours = same(played)[0] == same(one)[0]
        else:
            ours = plain(state["title"]) == plain(one["title"]) and same(played)[1] == same(one)[1]
        near = last and last["dur"] and last["pos"] > last["dur"] - 8
        return {"id": one["id"] if ours else "another", "on": on, "ad": not ours and plain(state["title"]) in ("advertisement", "spotify"),
                "ended": bool(ours and not on and near and (pos < 2 or pos > dur - 1.5)), "pos": pos, "dur": dur}

    def watch(self, one):
        control = WEBPLAYERS.controlled(one["service"])
        if not control:
            return self.stop(one, "")
        script = PLAY[one["service"]][3]
        now = control.run(script, wait=5) if script else self.heard(one)
        with self.lock:
            if self.begin or self.state == "idle" or not (0 <= self.at < len(self.items)) or self.items[self.at] is not one:
                return
        if not now or now.get("ad"):
            self.since = time.monotonic() if now else self.since
            return
        ours, last = now["id"] == one["id"], self.last
        if self.state == "loading":
            if ours and now["on"]:
                self.state, self.last = "on", now
                HISTORY.add(one)
                self.tell()
            elif one["service"] == "amazon" and not ours and now["on"] and time.monotonic() - self.since > 15:
                WEBPLAYERS.pause_all()
                log("amazon: it plays another song than the one asked for")
                self.tell("Amazon Music played a different song. Some of its plans only shuffle, so this one was skipped.")
                self.finish()
            elif time.monotonic() - self.since > 40:
                self.stop(one, f"That song didn't start. Under Accounts, open {WEB[one['service']][0]} to see if it is asking you something.")
            return
        if not ours and self.lined and now["id"] == self.lined["id"]:
            return self.follow(now)
        if not now["id"] and self.lined and self.lined["id"]:
            # between the two songs: Apple's player was told to go on, and is only helped if it doesn't
            self.gap = self.gap or time.monotonic()
            if time.monotonic() - self.gap < 4:
                return
        near = last and last["dur"] and last["pos"] > last["dur"] - 8
        if now["ended"] and (ours or not now["id"]) or not ours and near:
            self.finish()
        elif not ours and now["id"]:
            self.stop(one, "")  # the user picked something in the window itself: leave it alone
        elif ours:
            self.last = now
            if now["dur"] and now["dur"] - now["pos"] < 15 and not self.lined:
                self.line_up(one, control)

    def line_up(self, one, control):
        with self.lock:
            after = self.items[self.at + 1] if self.at + 1 < len(self.items) else None
        if not SETTINGS.values["smooth"] or not after or one["service"] != "applemusic" or after["service"] != "applemusic" \
                or after["id"] == one["id"] or one["album"] and one["album"] == after["album"]:
            return  # an album is played as it was made, without fades
        self.lined, self.gap = after, 0
        try:
            if not control.run(LINE_UP, after["id"], wait=10):
                self.lined = {"id": None}
        except RuntimeError as error:  # it is then simply started when this one ends
            log("transition:", error)
            self.lined = {"id": None}

    def follow(self, now):
        """Apple's player went on to the song that was lined up."""
        with self.lock:
            lined, self.lined = self.lined, None
            if self.at + 1 >= len(self.items) or self.items[self.at + 1] is not lined:
                return self.finish()  # the queue was changed in the last seconds
            self.at += 1
            self.state, self.last = "on", now
        HISTORY.add(lined)
        self.tell()


# ------------------------------------------------------------------ what was played, and suggestions from it
class History:
    """Songs started from Nightdeck, kept in one file on this computer."""

    def __init__(self):
        self.path, self.lock, self.cache = os.path.join(DATA, "history.json"), threading.Lock(), None
        try:
            with open(self.path) as f:
                self.songs = [{**checked(s), "at": float(s["at"])} for s in json.load(f)]
        except FileNotFoundError:
            self.songs = []
        except (OSError, ValueError, KeyError, TypeError) as error:
            log("history could not be read:", error)
            self.songs = []

    def save(self):
        with open(self.path + ".new", "w") as f:
            json.dump(self.songs, f)
        os.replace(self.path + ".new", self.path)

    def add(self, one):
        with self.lock:
            self.songs = (self.songs + [{**checked(one), "at": time.time()}])[-1000:]
            self.save()

    def clear(self):
        with self.lock:
            self.songs, self.cache = [], None
            self.save()

    def recent(self):
        rows, seen = [], set()
        for one in reversed(self.songs):
            if same(one) not in seen:
                seen.add(same(one))
                rows.append({"versions": [{k: v for k, v in one.items() if k != "at"}]})
        return rows

    def suggest(self):
        """Songs like the ones played most and latest: a few favourites, and what YouTube Music puts next to each."""
        with self.lock:
            songs, cache = list(self.songs), self.cache
        if not songs:
            return []
        if cache and cache[0] == len(songs) and time.monotonic() - cache[1] < 1800:
            return cache[2]
        weight, sample = {}, {}
        for age, one in enumerate(reversed(songs)):
            weight[same(one)] = weight.get(same(one), 0) + 0.97 ** age
            sample.setdefault(same(one), one)
        seeds, artists = [], set()
        for key in sorted(weight, key=weight.get, reverse=True):
            if key[1] not in artists:
                artists.add(key[1])
                seeds.append(sample[key])
        lists = []
        for one in seeds[:4]:
            try:
                key = one["id"]
                if one["service"] != "ytmusic":
                    found = search_youtube(f"{one['title']} {one['artist']}")
                    key = found[0]["id"] if found else None
                if key:
                    lists.append([s for s in similar(key) if same(s) not in weight])
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                log("suggestions:", error)
        rows = merge(lists)[:40]
        with self.lock:
            if rows:
                self.cache = (len(songs), time.monotonic(), rows)
        return rows


# ------------------------------------------------------------------ beat levels
class Levels:
    """Loudness of three bands of whatever this PC is playing. Only three numbers leave this class;
    no audio is kept, saved or sent anywhere."""
    RATE = 8000
    FRAME = 200  # 25 ms

    def __init__(self):
        self.wanted, self.process = False, None
        self.wake = threading.Event()
        threading.Thread(target=self.run, daemon=True).start()

    def want(self, on):
        self.wanted = on
        self.wake.set()
        if not on and self.process:
            self.process.terminate()

    @staticmethod
    def coefficient(hz):
        return 1 - math.exp(-2 * math.pi * hz / Levels.RATE)

    def run(self):
        low, high = self.coefficient(140), self.coefficient(1400)
        while True:
            self.wake.wait()
            self.wake.clear()
            while self.wanted:
                try:
                    self.process = subprocess.Popen(
                        ["parec", "--device=@DEFAULT_MONITOR@", "--format=s16le", f"--rate={self.RATE}", "--channels=1",
                         "--latency-msec=30", "--client-name=Nightdeck lights"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                except FileNotFoundError:
                    log("parec not found; the lights won't follow the music")
                    self.wanted = False
                    break
                a = b = 0.0
                peak = [400.0, 400.0, 400.0]
                while self.wanted:
                    raw = self.process.stdout.read(self.FRAME * 2)
                    if len(raw) < self.FRAME * 2:
                        break
                    e = [0.0, 0.0, 0.0]
                    for x in array.array("h", raw):
                        a += low * (x - a)
                        b += high * (x - b)
                        m = b - a
                        h = x - b
                        e[0] += a * a
                        e[1] += m * m
                        e[2] += h * h
                    out = []
                    for i in range(3):
                        rms = math.sqrt(e[i] / self.FRAME)
                        peak[i] = max(rms, peak[i] * 0.997, 60.0)  # follows quiet and loud songs alike
                        out.append(round(rms / peak[i], 3) if rms > 8 else 0)
                    HUB.send("l", out)
                self.process.kill()
                self.process.wait()
                self.process = None
                if self.wanted:
                    time.sleep(1)


class Remover:
    """The optional AI that takes out the voice better than the filter does (see voice.py). It is downloaded only when asked for,
    and only on a computer that can run it. Each file must be exactly the one named here, or nothing is installed."""
    PYPI = "https://files.pythonhosted.org/packages/"
    WHEELS = {
        (3, 12): [("a3/81/55845186c20cba59f614991f4065dea148e48eeb9749893768c85ce64327/onnxruntime-1.32.0-cp312-cp312-manylinux_2_28_x86_64.whl",
                   27780211, "99e1074c4b2197accd5073052a465361be17b89c093b8ffb6e6bd8f986c52df8"),
                  ("5d/fe/d2987a3ed1ea262dd5aeaea3d2cfd3a9901d1abbb77b27ee024ce7135dd6/numpy-2.6.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
                   16399483, "9c1737987e8ec612b39a357447e3a6a4d5dbb385b05aa234ea913b2dacd3ecf4")],
        (3, 13): [("92/74/1f7c51522822e93aa91f633ebcd75688e2deebeca5901b2e6da8a8c5ad7c/onnxruntime-1.32.0-cp313-cp313-manylinux_2_28_x86_64.whl",
                   27780404, "02ea12a28c069ea8510093d95a7f6ff8126bfd9fc5c0d3381c03b80fb2b424ba"),
                  ("d5/7c/4ffcbb7484c0cfb386841ae4d40a63d3ac9dfd07c75f5ca3be5015306bcd/numpy-2.6.0-cp313-cp313-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
                   16393354, "f70aa880e06c55d07ad9b0575a524204309cbe16e19daf37c15e064e397f4e78")],
        (3, 14): [("94/b5/cd55e7f1dfcf2e5fbf3a6915a8c6b4cf81df091e81de2db40e58357ffba4/onnxruntime-1.32.0-cp314-cp314-manylinux_2_28_x86_64.whl",
                   27780528, "48b878f9551d465aa79ee94ecaf49a1f6b5d27f2975efa775ded374db14d0af1"),
                  ("00/45/c3eb639d9725fac8b7c9a3b349e654f3f7929b36e0d224337a8bd3c75373/numpy-2.6.0-cp314-cp314-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
                   16397222, "36bd76d5de4638a9e9557e867de74853b309235e7fb4861a41ad8cc88b8c800a")],
    }
    MODEL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/source-separation-models/sherpa-onnx-spleeter-2stems.tar.bz2",
             74700000, "e26401d9c1801f43c0229731d78d32c2e80085e3aceedeb25f29d2de5fa68ca2")
    # The model only takes 12 seconds of music at a time. This number in the file makes it 1.5, which is as good and far quicker.
    LENGTH_AT, LONG, SHORT = 39318079, b"\x80\x04", b"\xc0\x00"

    def __init__(self):
        self.folder = os.path.join(DATA, "voice-ai")
        self.doing, self.part, self.error, self.stop, self.lock = "", 0, "", False, threading.Lock()

    def settings(self):
        try:
            with open(os.path.join(self.folder, "settings.json"), encoding="utf-8") as f:
                got = json.load(f)
            return {"on": got["on"] is True, "hop": 22 if got["hop"] == 22 else 11, "python": got["python"]}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def save(self, folder, **values):
        with open(os.path.join(folder, "settings.json"), "w", encoding="utf-8") as f:
            json.dump(values, f)

    def installed(self):
        got = self.settings()
        return got if got and got["python"] == list(sys.version_info[:2]) else None  # a new Python needs other files

    def why_not(self):
        """What this computer lacks, in plain words."""
        if platform.machine() != "x86_64" or sys.version_info[:2] not in self.WHEELS:
            return "It needs a 64-bit Intel or AMD computer with Python 3.12, 3.13 or 3.14."
        if len(os.sched_getaffinity(0)) < 4:
            return "It needs a processor with at least 4 cores."
        if os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") < 7e9:
            return "It needs a computer with at least 8 GB of memory."
        if not shutil.which("parec") or not shutil.which("pacat"):
            return "It needs the pulseaudio-utils package."
        if not self.installed() and shutil.disk_usage(DATA).free < 1e9:
            return "It needs 1 GB of free disk space to install."
        return ""

    def public(self):
        got = self.installed()
        return {"installed": bool(got), "use": bool(got and got["on"]), "doing": self.doing, "part": self.part, "error": self.error,
                "no": self.why_not()}

    def tell(self, doing, part=0):
        self.doing, self.part = doing, part
        HUB.send("karaoke", KARAOKE.public())

    def download(self, address, size, digest, done, total):
        got, check = bytearray(), hashlib.sha256()
        with urllib.request.urlopen(urllib.request.Request(address, headers={"User-Agent": "music-player/1.0"}), timeout=30) as answer:
            while block := answer.read(262144):
                if self.stop:
                    raise RuntimeError("")
                got += block
                check.update(block)
                if len(got) > size * 1.05:
                    raise RuntimeError("A downloaded file was not the expected one, so nothing was installed.")
                part = int(100 * (done + len(got)) / total)
                if part > self.part:
                    self.tell("download", min(part, 100))
        if check.hexdigest() != digest:
            raise RuntimeError("A downloaded file was not the expected one, so nothing was installed.")
        return bytes(got)

    def install(self):
        with self.lock:
            if self.doing or self.why_not():
                return
            self.doing, self.part, self.error, self.stop = "download", 0, "", False
        threading.Thread(target=self.work, daemon=True).start()

    def work(self):
        new = self.folder + ".new"
        try:
            self.tell("download")
            shutil.rmtree(new, ignore_errors=True)
            os.makedirs(os.path.join(new, "lib"), 0o700)
            files = [(self.PYPI + name, size, digest) for name, size, digest in self.WHEELS[sys.version_info[:2]]] + [self.MODEL]
            total, done = sum(size for _, size, _ in files), 0
            for address, size, digest in files:
                data = self.download(address, size, digest, done, total)
                done += size
                if address.endswith(".whl"):
                    with zipfile.ZipFile(io.BytesIO(data)) as packed:
                        packed.extractall(os.path.join(new, "lib"))
                    continue
                self.tell("unpack")
                with tarfile.open(fileobj=io.BytesIO(data), mode="r:bz2") as packed:
                    for name in ("vocals", "accompaniment"):
                        model = bytearray(packed.extractfile(f"sherpa-onnx-spleeter-2stems/{name}.onnx").read())
                        at = slice(self.LENGTH_AT, self.LENGTH_AT + 2)
                        if model[at] != self.LONG:
                            raise RuntimeError("A downloaded file was not the expected one, so nothing was installed.")
                        model[at] = self.SHORT
                        with open(os.path.join(new, name + ".onnx"), "wb") as f:
                            f.write(model)
            self.tell("test")
            ran = subprocess.run([sys.executable, "-I", os.path.join(HERE, "voice.py"), new, "test"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
            if ran.returncode:
                log("voice AI:", ran.stderr[-600:])
                raise RuntimeError("It does not run on this computer, so it was removed again. Karaoke works as before.")
            speed = json.loads(ran.stdout)
            busy = speed["took"] / speed["step"]
            log(f"voice AI: a step takes {busy:.0%} of the time there is")
            if busy > 1.1:
                raise RuntimeError("This computer is too slow for it, so it was removed again. Karaoke works as before.")
            if self.stop:
                raise RuntimeError("")
            self.save(new, on=True, hop=11 if busy < 0.55 else 22, python=list(sys.version_info[:2]))  # longer steps: less work, more delay
            shutil.rmtree(self.folder, ignore_errors=True)
            os.rename(new, self.folder)
        except RuntimeError as error:
            self.error = str(error)
        except (OSError, ValueError, KeyError, tarfile.TarError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
            log("voice AI:", repr(error))
            self.error = "The download did not finish. Check the internet connection and try again."
        finally:
            shutil.rmtree(new, ignore_errors=True)
            self.doing = ""
        if not self.error and self.installed():
            KARAOKE.again()
        self.tell("")

    def change(self, what):
        if what == "install":
            self.install()
        elif what == "stop":
            self.stop = True
        elif what in ("on", "off") and (got := self.installed()):
            self.save(self.folder, **{**got, "on": what == "on"})
            KARAOKE.again()
        elif what == "remove" and not self.doing:
            if got := self.settings():
                self.save(self.folder, **{**got, "on": False})
            KARAOKE.again()
            shutil.rmtree(self.folder, ignore_errors=True)
        self.error = self.error if self.doing else ""
        return KARAOKE.public()


class Karaoke:
    """An experiment. Singers are mostly mixed the same into left and right, so what both sides share is taken out, but for
    the deepest and highest notes. A filter of the computer's own sound system does it while the music plays: nothing is
    recorded or saved, and only the sound of Nightdeck's own windows goes through it. With the optional AI, that does the
    work instead; if it stops or cannot keep up, the filter takes over."""
    SINK = "nightdeck_karaoke"
    PARTS = [("l", "copy", ""), ("r", "copy", ""), ("mid", "mixer", '"Gain 1" = 0.5 "Gain 2" = 0.5'), ("side", "mixer", '"Gain 1" = 0.85 "Gain 2" = -0.85'),
             ("lo1", "bq_lowpass", "Freq = 140.0 Q = 0.707"), ("lo2", "bq_lowpass", "Freq = 140.0 Q = 0.707"),
             ("hi1", "bq_highpass", "Freq = 7500.0 Q = 0.707"), ("hi2", "bq_highpass", "Freq = 7500.0 Q = 0.707"), ("outl", "mixer", ""), ("outr", "mixer", "")]
    LINKS = ["l>mid:In 1", "r>mid:In 2", "l>side:In 1", "r>side:In 2", "mid>lo1:In", "lo1>lo2:In", "mid>hi1:In", "hi1>hi2:In",
             "l>outl:In 1", "side>outl:In 2", "lo2>outl:In 3", "hi2>outl:In 4", "r>outr:In 1", "side>outr:In 2", "lo2>outr:In 3", "hi2>outr:In 4"]

    def __init__(self):
        self.on, self.voice, self.process, self.lock = False, 0.0, None, threading.RLock()
        self.worker, self.delay, self.plain = None, 0, False  # the AI, how far it is behind, and whether it failed

    def public(self):
        return {"on": self.on, "voice": round(self.voice * 100), "delay": self.delay if self.worker else 0, "ai": REMOVER.public()}

    def gains(self):
        return {f"{side}:Gain {n}": round(self.voice if n == 1 else 1 - self.voice, 3) for side in ("outl", "outr") for n in (1, 2, 3, 4)}

    def config(self, smart=False):
        first = self.gains()
        nodes = "\n".join('{ type = builtin name = %s label = %s control = { %s } }' % (
            name, label, control or " ".join(f'"{key.split(":")[1]}" = {value}' for key, value in first.items() if key.startswith(name + ":")))
            for name, label, control in self.PARTS)
        links = "\n".join('{ output = "%s:Out" input = "%s" }' % tuple(link.split(">")) for link in self.LINKS)
        ends, hears, plays = ("outl", "outr"), "", ""
        if smart:  # this one plays to nobody: the AI listens to what comes in, and plays the result
            nodes, links, ends = "{ type = builtin name = l label = copy } { type = builtin name = r label = copy }", "", ("l", "r")
            hears, plays = "node.want-driver = true", "node.autoconnect = false"
        return """context.properties = { log.level = 0 }
context.spa-libs = { audio.convert.* = audioconvert/libspa-audioconvert support.* = support/libspa-support }
context.modules = [
  { name = libpipewire-module-rt args = { nice.level = -11 } flags = [ ifexists nofail ] }
  { name = libpipewire-module-protocol-native } { name = libpipewire-module-client-node } { name = libpipewire-module-adapter }
  { name = libpipewire-module-filter-chain args = {
    node.description = "Nightdeck karaoke" media.name = "Nightdeck karaoke"
    filter.graph = { nodes = [ %s ] links = [ %s ] inputs = [ "l:In" "r:In" ] outputs = [ "%s:Out" "%s:Out" ] }
    capture.props = { node.name = "%s" media.class = Audio/Sink audio.channels = 2 audio.position = [ FL FR ] priority.session = 1 priority.driver = 1 %s }
    playback.props = { node.name = "%s_out" audio.channels = 2 audio.position = [ FL FR ] node.passive = true state.restore-target = false state.restore-props = false %s }
  } } ]
""" % (nodes, links, *ends, self.SINK, hears, self.SINK, plays)

    @staticmethod
    def ask(*what):
        done = subprocess.run(["pactl", "-f", "json", "list", *what], capture_output=True, text=True, timeout=5)
        return json.loads(done.stdout or "[]")

    def sink(self):
        return next((one for one in self.ask("sinks") if one["name"] == self.SINK), None)

    def want(self, on, voice):
        with self.lock:
            self.voice = min(1.0, max(0.0, voice))
            if on and not (self.process and self.process.poll() is None):
                self.start()
            elif on:
                self.tune()
            elif self.process:
                self.close()
            self.on = on
        return self.public()

    def start(self):
        if not shutil.which("pipewire") or not shutil.which("pactl"):
            raise RuntimeError("Karaoke needs PipeWire and the pulseaudio-utils package.")
        tried, self.plain = queue.Queue(), False
        threading.Thread(target=self.keep, args=(tried,), daemon=True).start()
        try:
            self.process = tried.get(timeout=30)
        except queue.Empty:
            self.process = None
        if not self.process:
            raise RuntimeError("Karaoke did not start. It needs a computer that plays sound with PipeWire.")

    def launch(self):
        got = REMOVER.installed()
        smart = bool(got and got["on"] and not self.plain)
        path = os.path.join(RUNTIME, "karaoke.conf")
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(self.config(smart))
        process = self.run(path)
        if smart and not (process and self.listen(got["hop"])):
            log("karaoke: the AI did not start, using the filter")
            self.plain = True
            if process:
                process.kill()
                process.wait()
            return self.launch()
        return process

    def listen(self, hop):
        """Starts the AI. It ends by itself when Nightdeck does, as nobody holds its input any more."""
        worker = subprocess.Popen([sys.executable, "-I", os.path.join(HERE, "voice.py"), REMOVER.folder, str(hop), self.SINK],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            worker.stdin.write(f"{self.voice}\n")
            worker.stdin.flush()
            if select.select([worker.stdout], [], [], 15)[0]:
                self.delay = round(json.loads(worker.stdout.readline())["delay"] * 1000)
                self.worker = worker
                return True
        except (OSError, ValueError, KeyError) as error:
            log("karaoke:", repr(error))
        self.hush(worker)
        return False

    def hush(self, worker=None):
        """Ends the AI, and with it at once all sound that is still on its way."""
        if not worker:
            worker, self.worker = self.worker, None
        if worker:
            try:
                worker.stdin.close()  # it takes its two helpers with it
            except OSError:
                pass
            try:
                worker.wait(1)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()
            worker.stdout.close()

    def again(self):
        """Starts over after a change, if it is on."""
        with self.lock:
            if self.on:
                self.close()
                self.want(True, self.voice)

    def run(self, path):
        guard = shutil.which("setpriv")  # ends it even if Nightdeck is killed; the music then goes on without it
        process = subprocess.Popen(([guard, "--pdeathsig", "TERM"] if guard else []) + ["pipewire", "-c", path],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(30):
            time.sleep(0.1)
            if process.poll() is None and self.sink():
                return process
        process.kill()
        process.wait()

    def keep(self, tried):
        """Starts the filter and stays with it. The guard ends the filter together with the thread that started it, so that
        must be this one, and never one that only answers a click."""
        process = self.launch()
        tried.put(process)
        while process:
            time.sleep(0.05)  # until start() has taken it
            began = time.monotonic()
            self.follow(process)
            with self.lock:
                if self.process is not process:
                    return  # switched off
                worker, say = self.worker, ""
                if worker and worker.poll() is not None:
                    log("karaoke: the AI stopped by itself:", worker.returncode)
                    say = "The computer was too busy for the AI voice removal. Karaoke goes on with the simple one." if worker.returncode == 3 \
                        else "The AI voice removal stopped. Karaoke goes on with the simple one."
                    self.plain = True
                    process.kill()
                    process.wait()
                else:
                    log("karaoke: the filter stopped by itself:", process.returncode)
                self.hush()
                self.process = process = self.launch() if say or time.monotonic() - began > 5 else None
                if process:
                    self.tune()
                else:  # the music goes on without it
                    self.on, say = False, "Karaoke stopped. The music goes on as usual."
                HUB.send("karaoke", {**self.public(), "say": say})

    def tune(self):
        if worker := self.worker:
            try:
                worker.stdin.write(f"{self.voice}\n")
                worker.stdin.flush()
            except (OSError, ValueError):
                pass  # it has just stopped, which keep() notices
            return
        sink = self.sink()
        if sink:
            params = " ".join(f'"{key}" {value}' for key, value in self.gains().items())
            subprocess.run(["pw-cli", "set-param", str(sink["properties"]["object.id"]), "Props", "{ params = [ %s ] }" % params],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)

    def ours(self):
        return [one for one in self.ask("sink-inputs") if one["properties"].get("nightdeck.service") in WEB]

    def move(self, one, to):
        subprocess.run(["pactl", "move-sink-input", str(one["index"]), to], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)

    def follow(self, process):
        """Songs and services start new sounds all the time: each is sent through the filter as soon as it is there."""
        news = subprocess.Popen(["pactl", "subscribe"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            while process.poll() is None and self.process is process and not (self.worker and self.worker.poll() is not None):
                try:
                    sink = self.sink()
                    for one in self.ours():
                        if sink and one["sink"] != sink["index"]:
                            with self.lock:
                                if self.process is process:
                                    self.move(one, self.SINK)
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                    log("karaoke:", error)
                end = time.monotonic() + 1  # and once a second in any case
                while (left := end - time.monotonic()) > 0 and self.process is process:
                    if news.poll() is not None or not select.select([news.stdout], [], [], left)[0]:
                        time.sleep(max(0, min(0.3, left)) if news.poll() is not None else 0)
                        continue
                    if b"sink-input" in os.read(news.stdout.fileno(), 65536):
                        break
        finally:
            news.kill()
            news.wait()
            news.stdout.close()

    def close(self):
        with self.lock:
            process, self.process, self.on = self.process, None, False
            if not process:
                return
            self.hush()
            try:
                for one in self.ours():
                    self.move(one, "@DEFAULT_SINK@")
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                log("karaoke:", error)
            process.terminate()
            process.wait()


REMOVER = Remover()
KARAOKE = Karaoke()


# ------------------------------------------------------------------ local web server
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60
    known = None

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", kind="application/json", extra=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data: https://*.mzstatic.com https://imgsrv-sxm-prod-device.streaming.siriusxm.com https://*.googleusercontent.com https://*.ytimg.com https://*.sndcdn.com https://i.scdn.co https://*.spotifycdn.com https://m.media-amazon.com; connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def same_user(self):
        """Whether the program on the other end belongs to this user, from the kernel's own table."""
        ours, theirs = f"0100007F:{self.server.server_port:04X}", f"0100007F:{self.client_address[1]:04X}"
        with open("/proc/net/tcp") as f:
            for line in f:
                part = line.split()
                if part[1] == theirs and part[2] == ours:
                    return int(part[7]) == os.getuid()
        return False

    def ours(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            return False
        if self.known is None:
            self.known = self.same_user()
        return self.known

    def allowed(self):
        """Only our own window: this user, the right address, and the cookie its one-time link set."""
        if not self.ours():
            return False
        origin = self.headers.get("Origin")
        if origin and origin != f"http://127.0.0.1:{self.server.server_port}":
            return False
        found = re.search(r"(?:^|;\s*)nightdeck=([\w-]+)", self.headers.get("Cookie") or "")
        return bool(found) and secrets.compare_digest(found.group(1), self.server.app.secret)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        app = self.server.app
        if not self.ours():
            return self.reply(403)
        if url.path == "/nightdeck":  # the dock knows the window by this address: see StartupWMClass
            if app.redeem(urllib.parse.parse_qs(url.query).get("k", [""])[0]):
                return self.reply(302, extra=[("Location", "/"),
                    ("Set-Cookie", f"nightdeck={app.secret}; HttpOnly; SameSite=Strict; Path=/")])
            return self.reply(403, b"This link was already used. Start Nightdeck from the app menu.", "text/plain")
        if not self.allowed():
            return self.reply(403)
        try:
            if url.path == "/events":
                return self.events()
            if url.path.startswith("/view/"):
                return self.view(url.path[6:], urllib.parse.parse_qs(url.query))
            if url.path.startswith("/webart/"):
                return self.cover(url.path[8:])
            name = {"/": "index.html"}.get(url.path, url.path[1:])
            if name in ("index.html", "app.js", "app.css", "nightdeck.svg"):
                with open(os.path.join(HERE, name), "rb") as f:
                    return self.reply(200, f.read(), TYPES[os.path.splitext(name)[1]], [("Cache-Control", "no-cache")])
            self.reply(404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (RuntimeError, OSError, ValueError) as error:
            self.reply(404, {"error": str(error)[:200]})

    def cover(self, service):
        data = WEBPLAYERS.art(service)
        self.reply(200, data, picture_type(data)) if data else self.reply(404)

    def view(self, service, how):
        number = lambda name, low, high: min(high, max(low, float(how[name][0])))
        pictures = WEBPLAYERS.viewed(service).view(int(number("w", 320, 3840)), int(number("h", 240, 2160)), number("d", 1, 2))
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=nightdeck")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(b"--nightdeck\r\n")
            for picture in pictures:
                if picture:
                    self.wfile.write(b"Content-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(picture) + picture + b"\r\n--nightdeck\r\n")
        except (OSError, RuntimeError):
            pass
        finally:
            pictures.close()

    # what is different for other devices: see remote.py
    def first(self, news):
        return {**news, "devices": REMOTE.public()}

    def passes(self, text):
        return text

    def gone(self):
        return select.select([self.connection], [], [], 0)[0] and not self.connection.recv(1, socket.MSG_PEEK)

    def special(self, path, data):
        return False

    def answer(self, path, found):
        return found

    def events(self):
        far = isinstance(self, remote.Guard)
        q = HUB.join(far)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            first = {"web": WEBPLAYERS.all(), "version": VERSION, "queue": DECK.public(), "saved_queues": SAVED.public(), "karaoke": KARAOKE.public(), "mics": MICS.public(), "sound": LISTEN.public(), **WEBPLAYERS.accounts()}
            self.wfile.write(f"event: hello\ndata: {json.dumps(self.first(first))}\n\n".encode())
            self.wfile.flush()
            quiet, looked = 0, time.monotonic()
            while True:
                if far and time.monotonic() - looked > 0.5:
                    looked = time.monotonic()
                    if q.behind or self.gone():  # it asks again and gets everything afresh
                        break
                try:
                    if text := self.passes(q.get(timeout=0.2)):
                        self.wfile.write(text)
                        quiet = 0
                except queue.Empty:
                    # a closed window is noticed at once, not at the next message
                    if self.gone():
                        break
                    quiet += 1
                    if quiet % 10:
                        continue
                    self.wfile.write(b": still here\n\n")
                self.wfile.flush()
        except OSError:
            pass
        finally:
            HUB.leave(q)
            self.close_connection = True

    def do_POST(self):
        length = self.headers.get("Content-Length") or "0"
        if not re.fullmatch(r"[0-9]{1,6}", length) or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            return self.reply(413)
        body = self.rfile.read(int(length))
        path = self.path
        app = self.server.app
        if path == "/again" and self.ours() and secrets.compare_digest(
                (self.headers.get("X-Nightdeck") or "").encode(), app.secret.encode()):
            if app.leaving or HUB.last_gone and not HUB.subs or self.headers.get("X-Nightdeck-Mark") != MARK:
                app.leaving = True  # its window is closed, or it was updated: the new one takes over
                return self.reply(409)
            app.show()
            return self.reply(200, {})
        if not self.allowed() or self.headers.get("Content-Type") != "application/json":
            return self.reply(403)
        try:
            data = json.loads(body or b"{}")
            if not isinstance(data, dict):
                return self.reply(400, {"error": "bad request"})
            if self.special(path, data):
                return None
            if path == "/devices":
                return self.reply(200, REMOTE.do(data))
            if path == "/web/open":
                return self.reply(200, WEBPLAYERS.open(data["service"], str(data.get("search", ""))[:200], bool(data.get("login"))))
            if path == "/web/do":
                WEBPLAYERS.command(data["service"], data["action"], float(data.get("value", 0)))
                return self.reply(200, {})
            if path == "/sound":
                LISTEN.speakers(bool(data["speakers"]))
                return self.reply(200, LISTEN.public())
            if path == "/look":
                return self.reply(200, {"out": WEBPLAYERS.look(data["service"]), "bar": WEBPLAYERS.viewed(data["service"]).bar})
            if path == "/bar":
                WEBPLAYERS.viewed(data["service"]).show_bar(bool(data["on"]))
                return self.reply(200, {})
            if path == "/touch":
                WEBPLAYERS.touch(data["service"], data["events"])
                return self.reply(200, {})
            if path == "/back":
                return self.reply(200, {"moved": WEBPLAYERS.back(data["service"])})
            if path == "/top":
                WEBPLAYERS.viewed(data["service"]).run(TOP)
                return self.reply(200, {})
            if path == "/look/for":
                return self.reply(200, {"typed": WEBPLAYERS.look_for(data["service"], str(data["text"])[:200])})
            if path == "/search":
                deep = data.get("deep") is True
                return self.reply(200, {"songs": search_one(data["service"], str(data["text"])[:200], deep),
                                        "more": not deep and data["service"] in SLOWER})
            if path == "/channels":
                try:
                    return self.reply(200, {"channels": CHANNELS.search(str(data["text"])[:200])})
                except (OSError, ValueError, KeyError) as error:
                    log("SiriusXM guide:", error)
                    raise RuntimeError("SiriusXM's channel guide did not answer.") from None
            if path == "/channel":
                if not re.fullmatch(r"[0-9a-f-]{36}", str(data["id"])):
                    raise ValueError("Nightdeck can't open that channel.")
                WEBPLAYERS.viewed("siriusxm").go(f"https://www.siriusxm.com/player/channel-linear/entity/{data['id']}")
                return self.reply(200, {})
            if path == "/library":
                return self.reply(200, apple(data["what"], str(data.get("id", "")), int(data.get("offset", 0))))
            if path == "/lyrics":
                state = WEBPLAYERS.states.get(data["service"]) or {}
                try:
                    found = LYRICS.find(data["service"], state)
                except (OSError, ValueError, KeyError, TypeError) as error:
                    log("lyrics:", error)
                    raise RuntimeError("LRCLIB did not answer.") from None
                return self.reply(200, {"title": state.get("title", ""), "artist": state.get("artist", ""), **found})
            if path == "/cover":
                state = {} if data["service"] == "applemusic" else WEBPLAYERS.states.get(data["service"]) or {}
                art = large_cover(data["service"], state) if state else ""
                return self.reply(200, {"title": state.get("title", ""), "artist": state.get("artist", ""), "art": art})
            if path == "/suggest":
                return self.reply(200, {"rows": [], "recent": HISTORY.recent()[:12]})
            if path == "/forget":
                HISTORY.clear()
                return self.reply(200, {})
            if path == "/queue":
                action = data["action"]
                if action == "play":
                    DECK.play(data["items"], int(data.get("at", 0)))
                elif action == "add":
                    DECK.add(data["item"])
                elif action in ("jump", "remove", "step"):
                    {"jump": DECK.start, "remove": DECK.remove, "step": DECK.step}[action](int(data["at"]))
                elif action == "arrange":
                    DECK.arrange([str(key) for key in data["was"]], [int(n) for n in data["order"]])
                elif action == "smooth":
                    SETTINGS.set(bool(data["on"]))
                    DECK.tell()
                elif action == "halt":
                    DECK.halt()
                elif action == "clear":
                    DECK.clear()
                return self.reply(200, {})
            if path == "/saved":
                name, done = str(data.get("name") or "")[:200], True
                if data["action"] == "save":
                    done = SAVED.save(name, DECK.public()["items"], bool(data.get("replace")))
                elif data["action"] == "play":
                    DECK.load(SAVED.queues[name])
                elif data["action"] == "delete":
                    SAVED.delete(name)
                return self.reply(200, {"done": done, "queues": SAVED.public()})
            if path == "/ready":
                if data["service"] not in WEB:
                    return self.reply(400, {"error": "unknown service"})
                if data["service"] in FREE:
                    os.makedirs(WEBPLAYERS.browser.folder(data["service"]), mode=0o700, exist_ok=True)
                WEBPLAYERS.ready(data["service"])
                WEBPLAYERS.hide(data["service"])
                return self.reply(200, WEBPLAYERS.accounts())
            if path == "/signout":
                service = data["service"]
                if service not in WEB:
                    return self.reply(400, {"error": "unknown service"})
                WEBPLAYERS.sign_out(service)
                return self.reply(200, WEBPLAYERS.accounts())
            if path == "/karaoke":
                try:
                    return self.reply(200, KARAOKE.want(bool(data["on"]), float(data.get("voice", 0)) / 100))
                except subprocess.SubprocessError:
                    raise RuntimeError("The sound system did not answer.") from None
            if path == "/mics":
                try:
                    return self.reply(200, self.answer(path, MICS.do(data)))
                except subprocess.SubprocessError:
                    raise RuntimeError("The sound system did not answer.") from None
            if path == "/karaoke/ai":
                return self.reply(200, REMOVER.change(str(data["do"])))
            if path == "/levels":
                LEVELS.want(bool(data.get("on")))
                return self.reply(200, {})
            self.reply(404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (RuntimeError, OSError, KeyError, ValueError, TypeError, OverflowError) as error:
            self.reply(400, {"error": str(error)[:400]})


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError, remote.ssl.SSLError)):
            super().handle_error(request, address)


class App:
    def __init__(self):
        self.browser, self.secret, self.keys, self.ui = Browser(), secrets.token_urlsafe(32), {}, None
        self.leaving = False
        self.server = Server(("127.0.0.1", 0), Handler)
        self.server.app = self

    def link(self):
        key = secrets.token_urlsafe(24)
        self.keys = {key: time.monotonic()}  # a newer link replaces an unused older one
        return f"http://127.0.0.1:{self.server.server_port}/nightdeck?k={key}"

    def redeem(self, key):
        made = self.keys.pop(key, None)
        return made is not None and time.monotonic() - made < 120

    def show(self):
        process = self.browser.open("player", self.link(), "1400,900")
        if not self.ui or self.ui.poll() is not None:
            self.ui = process

    def run(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.show()
        began, was_on = time.monotonic(), []
        while True:
            time.sleep(0.1)
            if self.leaving:
                DECK.held = True
                return WEBPLAYERS.hush()
            gone = HUB.last_gone
            closed = self.ui.poll() is not None
            away = time.monotonic() - (gone or began)
            if HUB.subs:
                if DECK.held:  # it was only a reload, so the music goes on; a new window waits for the user
                    DECK.held = False
                    for service in [] if closed else was_on:
                        try:
                            WEBPLAYERS.command(service, "play")
                        except (RuntimeError, KeyError):
                            pass
            elif gone and away > 0.3:
                if not DECK.held:
                    was_on = [service for service, state in list(WEBPLAYERS.states.items()) if state.get("status") == "Playing"]
                    DECK.held = True
                WEBPLAYERS.hush()  # again and again, for a song that was still loading
            if closed and not HUB.subs and away > (3 if gone else 20):
                self.leaving = True
                return


def already_running(lock_path):
    """Take the lock, or have the running Nightdeck show its window. One that is closing is waited for."""
    os.makedirs(RUNTIME, mode=0o700, exist_ok=True)
    lock = open(lock_path, "a+")
    os.chmod(lock_path, 0o600)
    began = time.monotonic()
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return lock, False
        except BlockingIOError:
            pass
        try:
            lock.seek(0)
            port, secret = lock.read().split()
            request = urllib.request.Request(f"http://127.0.0.1:{int(port)}/again", b"", {"X-Nightdeck": secret, "X-Nightdeck-Mark": MARK})
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5).close()
            return lock, True
        except (ValueError, OSError) as error:  # closing, or only just starting
            if time.monotonic() - began > 40:
                tell("Nightdeck is still closing. Try again in a moment.")
                log("already running, but it didn't answer:", error)
                return lock, True
        time.sleep(0.2)


def tell(message):
    log(message)
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-i", "nightdeck", "Nightdeck", message], check=False)


def main():
    global WEBPLAYERS, LEVELS, DECK, HISTORY, SETTINGS, SAVED, MICS, REMOTE, LISTEN
    if "--version" in sys.argv:
        return print("Nightdeck", VERSION)
    os.umask(0o077)
    os.makedirs(DATA, mode=0o700, exist_ok=True)
    lock, running = already_running(os.path.join(RUNTIME, "running"))
    if running:
        return
    app = App()
    if not app.browser.cmd:
        return tell("Install Microsoft Edge, Google Chrome or Brave first. Nightdeck needs one of them.")
    lock.seek(0)
    lock.truncate()
    lock.write(f"{app.server.server_port} {app.secret}")
    lock.flush()
    WEBPLAYERS = WebPlayers(app.browser)
    SETTINGS = Settings()
    LEVELS, HISTORY, SAVED, DECK = Levels(), History(), Saved(), Deck()
    app.browser.screen = Screen()
    MICS = mics.Mics(DATA, RUNTIME, HUB, log, app.browser, Control, KARAOKE.ours, lambda: bool(KARAOKE.worker))
    LISTEN = listen.Listen(RUNTIME, HUB, log, WEB, WEBPLAYERS.pause_all)
    REMOTE = remote.Remote(DATA, HUB, log, app, Server, Handler, LISTEN)
    threading.Thread(target=REMOTE.again, daemon=True).start()
    if "applemusic" in WEBPLAYERS.accounts()["ready"]:  # have it loaded before the first song is picked
        threading.Thread(target=WEBPLAYERS.hide, args=("applemusic",), daemon=True).start()  # the others when first opened: each takes memory
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    try:
        app.run()
    except KeyboardInterrupt:
        pass
    finally:
        REMOTE.stop()
        LEVELS.want(False)
        KARAOKE.hush()  # what it still has to play would sound on after the window is gone
        WEBPLAYERS.close()
        MICS.close()
        LISTEN.close()
        KARAOKE.close()
        app.browser.close("player", app.ui, 3)
        app.browser.screen.close()


if __name__ == "__main__":
    main()
