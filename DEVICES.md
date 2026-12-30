# Nightdeck on your other devices

Control Nightdeck from the browser of a phone, tablet or another computer. The sound comes from the Nightdeck computer, from the
device, or from both. Nightdeck has to stay open on the computer. It is off until you turn it on: press **Devices**, then **Turn on**.

> **Early test version.** Control and sound work on an iPhone 15 Pro Max with Chrome. Safari, Android phones, Windows and macOS are still to be
> tried on real devices; so far Chrome on Linux stood in for them.

| On a device | |
|---|---|
| Search all services at once, Apple Music lists and library, SiriusXM channels | Yes |
| Play, pause, skip, seek, the queue and saved queues | Yes |
| Big player, scrolling lyrics, karaoke, volume of the computer | Yes |
| Mixer and DJ mode, while a microphone is on | Yes |
| The services' own pages (Spotify, YouTube Music and so on) | Not yet |
| Accounts and sign-ins, adding microphones, installing the AI, letting in devices | Only on the computer |
| Music from the device's own speakers | Yes |

Everyone shares one player and one queue.

## The music on the device

Under the player, **Sound on** has two buttons: **Computer** and the device itself. Press the device's button and the music plays there
too. Then press **Computer** to switch the computer's speakers off, which silences every program on it. Up to 4 devices can listen.

- **It comes about half a second later** than on the computer, so both in one room sound like an echo.
- **Keep the page open and the screen on.** Whether the music goes on with a locked screen depends on the phone.
- **If the last listener is lost** while the computer's speakers are off, the music pauses and the speakers are switched on again.
- **Only the music goes along,** with karaoke if it is on. Other programs and live microphones are not in it.
- It is plain sound of about 1.5 Mbit/s for each device, sent encrypted over your own network. Nothing is recorded or saved.
- Each service has its own terms. This is meant for you, at home.
- It needs PipeWire with `pw-record`, `pw-link` and `pw-dump` (package `pipewire-bin`).

## Security

- **Home network only.** It listens on the computer's own network address, refuses senders with a public address, and needs no cloud.
- **One code per device.** 8 characters, for one device, within 10 minutes. After 20 wrong tries in a minute no one gets in for a while.
- **A key per device,** in a cookie marked Secure, HttpOnly and SameSite=Strict. The computer keeps only its hash. **Remove** ends it at
  once. A device that isn't used for 60 days has to be let in again. At most 12 devices.
- **A short list of what is allowed.** Everything else is refused, so a device can't reach accounts, sign-ins or the services' pages.
- **Encrypted,** with TLS 1.2 or newer. The certificate is made on this computer, so browsers warn once. To be sure that it is the right
  computer, compare the fingerprint under **Is it really this computer?**
- **It stays on for next time,** but only at the same network address. Otherwise it stays off until you turn it on.

Someone you let in can play music, listen to it, switch the computer's speakers off and on, change the volume and change or delete saved queues. Use this only on networks you trust.

## If a device can't open the page

Both have to be on the same network; guest Wi-Fi often keeps devices apart. A firewall has to let in TCP ports 48450 to 48452 from
the home network.
