# Live microphones

Sing over the music with a phone or a USB microphone, alone or as a duet. Open the big player and press **Mic**.

> **Early test version.** It works with an iPhone 15 Pro Max and an iPhone 16 Pro Max. The measurements below used Chrome on a PC standing in for a phone.
> A real Android phone and a real USB microphone are still to be tried.

## How the sound travels

```
phone microphone ─ AudioWorklet ─ WebRTC data channel (encrypted) ─ hidden browser ─ phones.py ─┐
                                                                                                ├─ effects ─┐
USB microphone ──────────────────────────── PipeWire ───────────────────────────────────────────┘           ├─ speakers
                                                                                                            │
music ─ karaoke output ─ AI voice removal (optional, about 0.7 s behind) ───────────────────────────────────┘
```

A microphone never meets the voice removal. The AI listens only to Nightdeck's own karaoke output, and only the music is sent
there. The two are mixed by PipeWire at the speakers. Lyrics are already held back to match the AI's delay.

| File | What it does |
|---|---|
| `src/mics.py` | Finds microphones, starts and stops them, level meters, feedback guard, delay test |
| `src/strip.py` | Describes the effects of one microphone as a PipeWire filter-chain |
| `src/phones.py` | A process of its own: the https page, pairing, and the buffer for each phone |
| `src/relay.js` | The computer's end of WebRTC, in a hidden browser window |
| `src/phone.html`, `phone.js`, `phone-sound.js` | The page on the phone |
| `src/qr.py` | Draws the QR code |

**Effects**, in this order: rumble filter (90 Hz), noise gate, boost (12 dB to begin with for phones), three notches against feedback, bass, middle and treble,
compressor, volume, echo and reverb, limiter, and a hard stop at 95% of full level. PipeWire runs them in native code.

**Why a data channel and not a WebRTC call?** A call uses codecs, echo cancelling and a buffer made for talking. Here raw 16-bit
sound goes out in packets of about 5 ms, and a late packet is skipped instead of holding up the rest.

**The buffer for phones** follows how the Wi-Fi usually behaves: enough packets for nearly all of the last 4 seconds to be in time,
and at most about 40 ms on Normal and Automatic, 20 ms on Fastest. A rare hiccup is heard as a very short gap instead of making the
singer late from then on. Whatever is not needed is left out within a fraction of a second.

**Feedback guard:** a loud, pure tone that holds its pitch within 0.4% for half a second is taken for feedback, and a narrow
notch is put on it for 25 seconds. A steady electronic tone or whistle can set it off too. It can be switched off.

## Mixer and DJ mode

While a microphone is on, a small mixer shows in the big player and above the player bar: a volume, level and mute button for each
voice, and the volume of the music.

**DJ mode** is for talking over songs or between them. The music goes down within about 0.3 seconds of someone talking, and comes
back about 1.5 seconds after they stop. **Hold music down** (or the T key) keeps it down until pressed again. How far it goes down
and how easily it is triggered can be set. With the AI voice removal on, the music is turned down after the AI, so the dip is not
heard late. The sound **Radio DJ** gives a fuller, more even voice.

## What it needs

Nothing beyond what Nightdeck and Pop!_OS already have: PipeWire, `pulseaudio-utils`, `openssl`, Python 3 and the browser that
Nightdeck uses. `pipewire-alsa` is used when it is there; without it, phones are about 10 ms slower. On the phone: an up-to-date
Safari (iPhone) or Chrome (Android). A firewall has to let TCP ports 48443 to 48445 in from the home network.

## Security

- **Closed by default.** The page for phones exists only after **Add a phone**, and until **Close to phones** or closing Nightdeck.
- **Only the home network.** It listens on this computer's own network address, not on all of them, and refuses senders with a
  public address. There is no cloud, and no STUN or TURN server.
- **Pairing.** The QR code holds a random 144-bit code that lets in one phone, once, within 10 minutes. It sits behind the `#`,
  which browsers never send as part of a request. After 20 wrong tries in a minute no one gets in for a while. At most 4 phones.
- **Sessions.** Each phone gets a random 256-bit key in a cookie marked Secure, HttpOnly and SameSite=Strict. Only its hash is
  kept, in memory. **Remove** ends it at once. After Nightdeck restarts, phones scan again.
- **Encrypted.** TLS 1.2 or newer for the page, DTLS for the sound.
- **Little to reach.** The door offers the microphone page, pairing, connecting and leaving. The player, your services and your
  sign-ins are in another process that phones cannot reach. Host and Origin are checked, and sizes are limited.
- **Nothing is recorded.** The level meter, feedback guard and delay test listen on this computer and keep nothing.

**The warning on the phone** comes from a certificate made on this computer, which no authority vouches for. Someone who already
controls your home network could put their own page in between. To rule that out, compare the fingerprint under **Is it really
this computer?** with the one the phone shows. Use this only on networks you trust.

## Delay

The goal is under 20 ms from microphone to speaker. **A USB microphone may reach that. A phone will most likely not.**

Measured on an i5-8500T with PipeWire 1.6.8, in a sound system without real hardware:

| What | Measured |
|---|---|
| Effects chain, at 64, 128, 256 and 512 samples | 0 ms added |
| Nightdeck's part for a phone: from the page having the sound to the speaker output | about 25 to 29 ms on Normal, 40 ms at worst |
| The stand-in phone (Chrome on a PC) recording the sound | 22 to 30 ms more, longer after a change of buffers |
| Total with the stand-in phone, over the PC's own network address | about 60 ms on Normal |
| A steady tone from a phone for 25 seconds, on a busy PC | 1 gap |

Not in these numbers: the sound card and USB (usually some milliseconds), real Wi-Fi, a real phone, TVs and Bluetooth. A
**TV on HDMI or a Bluetooth speaker can add 50 to 200 ms**, which no setting here can take away.

**Measure your own:** **Measure the delay** plays short chirps on your speakers and times how long they take to come back through
the microphone. That covers everything between microphone and speaker, plus 3 ms for each metre of air. Pause the music first.

It also says how much of that is Nightdeck and the Wi-Fi, and how much is the phone and the speakers.

**One real measurement:** an iPhone over Wi-Fi gave 174 ms from microphone to speaker. About 47 ms were Nightdeck and the Wi-Fi, and
127 ms the phone and the speakers. Which of those two takes more is not known yet.

**After Wi-Fi hiccups** (simulated: 70 ms, every 3 seconds): about 16 ms waiting in the buffer and output. Up to 1.9.0-test49 this
climbed to about 63 ms and stayed there. On a busy PC, Nightdeck's part for a phone was 28 to 39 ms instead of 37 to 58 ms.

**Buffer:** Fastest 1.3 ms, Normal 2.7 ms, Safe 5.3 ms, Safest 10.7 ms at a time. Automatic starts at Normal and grows when sound
keeps coming too late.

**Cost with two phones:** about 30% of one processor core and 200 MB of memory, most of it the hidden browser. A wired microphone
takes about 10% of a core.

## What was tested

In a separate, silent sound system: two pretend USB microphones and two pretend phones at once, each volume, mute, every effect
against its expected level, unplugging and plugging in (back in 0.3 s), a killed effects chain, a lost connection, a reloaded
phone page, clipping (never above 95%), feedback against sung notes, the delay test, DJ mode, and the AI running at the same time. Used
and guessed codes, other origins, other hosts and other files are refused.

## If it doesn't work

- **The phone can't open the page:** both must be on the same network. Guest Wi-Fi often keeps devices apart. Check the firewall.
- **It whistles:** move the microphone away from the speakers, or turn it down.
- **The voice is too quiet:** turn up Boost, then Volume, and turn Music down. Keep the phone close to your mouth.
- **It crackles:** choose a larger buffer. For a phone, move closer to the router.
- **The phone stops when its screen locks:** phones do that. The page keeps the screen on while it is open.
