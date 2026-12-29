# Nightdeck: what happens to the sound of one microphone. Copyright (C) 2026 crash101g. GPL-3.0-or-later.
"""One microphone is one small PipeWire filter-chain: native code in PipeWire's own real-time thread. This file only writes
its description. The order: rumble filter, noise gate, boost, three notches against feedback, tone, compressor, volume, echo and
reverb, limiter, and a hard stop just below full level."""
import array
import math
import os
import random
import wave

RATE = 48000
PHONE_BOOST = 12  # decibels: a phone is quiet once its processing for calls is off
MONO = 0.637  # the mean of a sine compared to its peak: what the level followers see
DEFAULTS = {"volume": 80, "boost": 0, "gate": 20, "bass": 0, "mid": 0, "treble": 0, "compress": 40, "reverb": 25, "echo": 0, "time": 280, "guard": True}
LIMITS = {"volume": (0, 200), "boost": (0, 24), "gate": (0, 100), "bass": (-12, 12), "mid": (-12, 12), "treble": (-12, 12), "compress": (0, 100),
          "reverb": (0, 100), "echo": (0, 100), "time": (60, 800)}


def clean(values):
    """Settings from the page or from the file, with nothing else in them and nothing out of range."""
    out = {name: min(high, max(low, round(float(values.get(name, DEFAULTS[name]))))) for name, (low, high) in LIMITS.items()}
    return {**out, "guard": values.get("guard", True) is not False}


def controls(s, mute=False, notches=()):
    """The knobs of the chain for these settings."""
    opens = 10 ** ((-66 + s["gate"] * 0.36) / 20) * MONO  # -66 to -30 dB
    push, over = s["compress"] / 100, 10 ** (-26 / 20)
    volume = 0 if mute else (s["volume"] / 100) ** 2
    knobs = {"gsub:Add": -math.log(opens), "gmany:Mult": 3 if s["gate"] else 0,
             "low:Gain": s["bass"], "mid:Gain": s["mid"], "high:Gain": s["treble"],
             "csub:Mult": -0.75 * push, "csub:Add": 0.75 * push * math.log(over * MONO), "vol:Gain 1": min(10, volume * 10 ** (push * 9 / 20)),
             "boost:Gain 1": 10 ** (min(20, s["boost"]) / 20), "boost2:Gain 1": 10 ** (max(0, s["boost"] - 20) / 20),
             "echo:Delay (s)": s["time"] / 1000, "echo:Feedback": 0.25 + s["echo"] * 0.003,
             "cmin:Min": over * MONO}
    for side in "lr":
        knobs[f"mix{side}:Gain 2"] = s["echo"] / 100 * 0.7
        knobs[f"mix{side}:Gain 3"] = (s["reverb"] / 100) ** 1.5 * 0.9
    for n in range(3):
        hz = notches[n] if n < len(notches) else 0
        knobs[f"n{n}:Freq"], knobs[f"n{n}:Gain"] = hz or 1000 * (n + 1), -30 if hz else 0
    return {name: round(float(value), 6) for name, value in knobs.items()}


def room(path):
    """A made-up room for the reverb: noise that dies away, a little different on each side."""
    if os.path.exists(path):
        return
    dice, length = random.Random(7), int(RATE * 1.3)
    sides = []
    for _ in range(2):
        soft, side = 0.0, []
        for i in range(length):
            t = i / RATE
            soft += (0.55 - 0.3 * min(1, t)) * (dice.gauss(0, 1) - soft)  # the high notes die first
            side.append(soft * math.exp(-t * 5.2) * min(1, t / 0.012) if t > 0.015 else 0.0)
        loud = math.sqrt(sum(x * x for x in side))
        sides.append([x / loud for x in side])
    top = max(abs(x) for side in sides for x in side)
    data = array.array("h", (int(x * 32000 / top) for pair in zip(*sides) for x in pair))
    with wave.open(path + ".new", "wb") as f:
        f.setparams((2, 2, RATE, 0, "NONE", ""))
        f.writeframes(data.tobytes())
    os.replace(path + ".new", path)
    with open(path + ".gain", "w") as f:
        f.write(str(round(top, 6)))


def config(name, title, source, settings, quantum, folder, mute=False):
    """The whole description. Without a source the chain is an output of its own, which a phone's sound is played into."""
    path = os.path.join(folder, "room.wav")
    room(path)
    with open(path + ".gain") as f:
        level = float(f.read())
    knobs = controls(settings, mute)
    nodes, links = [], []

    def node(name, label, fixed="", config=""):
        mine = " ".join(f'"{key.split(":", 1)[1]}" = {value}' for key, value in knobs.items() if key.startswith(name + ":"))
        nodes.append(f"{{ type = builtin name = {name} label = {label} {config} control = {{ {fixed} {mine} }} }}")

    def link(*steps):
        for a, b in zip(steps, steps[1:]):
            links.append('{ output = "%s:Out" input = "%s" }' % (a.split(":")[0], b if ":" in b else b + ":In"))

    node("in", "copy")
    node("rumble", "bq_highpass", "Freq = 90.0 Q = 0.707")
    for n in range(3):
        node(f"n{n}", "bq_peaking", "Q = 14.0")
    node("low", "bq_lowshelf", "Freq = 220.0 Q = 0.707")
    node("mid", "bq_peaking", "Freq = 2200.0 Q = 0.8")
    node("high", "bq_highshelf", "Freq = 6500.0 Q = 0.707")
    link("in", "rumble", "gmul:In 1")
    # noise gate: loudness below the threshold, as a gain that falls away quickly. PipeWire keeps most knobs within 10 of zero
    node("gabs", "abs")
    node("glp", "bq_lowpass", "Freq = 16.0 Q = 0.6")
    node("gmin", "clamp", "Min = 0.00001 Max = 100.0")
    node("glog", "log")
    node("gsub", "linear", "Mult = 1.0")
    node("gmany", "linear", "Add = 0.0")
    node("gtop", "clamp", "Min = -50.0 Max = 0.0")
    node("gexp", "exp")
    node("gmul", "mult")
    link("rumble", "gabs", "glp", "gmin", "glog", "gsub", "gmany", "gtop", "gexp", "gmul:In 2")
    node("boost", "mixer")  # after the gate, so that the noise of the room is not lifted over it
    node("boost2", "mixer")
    link("gmul", "boost:In 1")
    link("boost", "boost2:In 1")
    link("boost2", "n0", "n1", "n2", "low", "mid", "high")
    # compressor: loudness above the threshold, as a gain below 1
    node("cabs", "abs")
    node("clp", "bq_lowpass", "Freq = 14.0 Q = 0.6")
    node("cmin", "clamp", "Max = 100.0")
    node("clog", "log")
    node("csub", "linear")
    node("cexp", "exp")
    node("cmul", "mult")
    link("high", "cabs", "clp", "cmin", "clog", "csub", "cexp", "cmul:In 2")
    link("high", "cmul:In 1")
    node("vol", "mixer")
    link("cmul", "vol:In 1")
    node("echo", "delay", config='config = { "max-delay" = 1.0 }')
    link("vol", "echo")
    for n, side in enumerate("lr"):
        node(f"room{side}", "convolver", config='config = { filename = "%s" channel = %d gain = %f resample_quality = 4 }' % (path, n, level))
        node(f"mix{side}", "mixer", '"Gain 1" = 1.0')
        link("vol", f"room{side}", f"mix{side}:In 3")
        link("vol", f"mix{side}:In 1")
        link("echo", f"mix{side}:In 2")
    # limiter: the same again, quicker, and nothing gets past its threshold for long; the clamp stops the rest
    top = 0.6
    node("lsum", "mixer", '"Gain 1" = 0.5 "Gain 2" = 0.5')
    link("mixl", "lsum:In 1")
    link("mixr", "lsum:In 2")
    node("labs", "abs")
    node("llp", "bq_lowpass", "Freq = 45.0 Q = 0.6")
    node("lmin", "clamp", f"Min = {top * MONO} Max = 100.0")
    node("llog", "log", f"M1 = {1 / (top * MONO)} M2 = -1.0")
    node("lexp", "exp")
    link("lsum", "labs", "llp", "lmin", "llog", "lexp")
    for side in "lr":
        node(f"lmul{side}", "mult")
        node(f"out{side}", "clamp", "Min = -0.95 Max = 0.95")
        link(f"mix{side}", f"lmul{side}:In 1")
        link("lexp", f"lmul{side}:In 2")
        link(f"lmul{side}", f"out{side}")
    own = "media.class = Audio/Sink priority.session = 1 priority.driver = 1" if not source else \
        'target.object = "%s" node.dont-reconnect = true node.dont-fallback = true stream.capture.sink = false' % source
    latency = f"node.latency = {quantum}/{RATE}"
    return """context.properties = { log.level = 0 }
context.spa-libs = { audio.convert.* = audioconvert/libspa-audioconvert support.* = support/libspa-support }
context.modules = [
  { name = libpipewire-module-rt args = { nice.level = -11 } flags = [ ifexists nofail ] }
  { name = libpipewire-module-protocol-native } { name = libpipewire-module-client-node } { name = libpipewire-module-adapter }
  { name = libpipewire-module-filter-chain args = {
    node.description = "%s" media.name = "%s"
    filter.graph = { nodes = [
%s ] links = [
%s ] inputs = [ "in:In" ] outputs = [ "outl:Out" "outr:Out" ] }
    capture.props = { node.name = "%s" audio.channels = 1 audio.position = [ MONO ] %s %s state.restore-target = false state.restore-props = false }
    playback.props = { node.name = "%s_out" audio.channels = 2 audio.position = [ FL FR ] %s media.role = Production state.restore-target = false state.restore-props = false }
  } } ]
""" % (title, title, "\n".join(nodes), "\n".join(links), name, own, latency, name, latency)
