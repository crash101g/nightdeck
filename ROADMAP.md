# Roadmap

The big one comes first. These are plans, not promises, and none of them has a date.

## The goal: all you need is a web browser
**The first step is in, as an early test:** a phone, tablet or other computer at home controls Nightdeck from its browser. The music
plays on the Nightdeck computer, on the device, or on both. It is off by default. [How it works](DEVICES.md)
- **First:** real tests with Android phones, Macs and Windows PCs. So far it is confirmed on an iPhone 15 Pro Max with Chrome.
- **Then:** the services' own pages on a device. They reach into your signed-in accounts, so that needs a permission of its own.
- **Also:** starting with the computer, without a window.
- **To find out:** whether the music goes on when the phone's screen is locked, and sound with less delay.

## Back in the All search
Every service has Back and Home above its page. All should get a Back to the previous search.

## Better karaoke
The optional AI that takes out the voice is in. Still to try: offering a ready-made karaoke version when a service has one.

## An encrypted folder for sign-ins
Keep the browser folders in an encrypted folder (gocryptfs) that is unlocked when Nightdeck starts. This protects them if the
computer or disk is taken while locked. It doesn't protect against malware running as the same user.

## A window of its own
Show Nightdeck with WebKitGTK instead of a browser window, if the lights stay smooth. The services keep using a real browser,
because some need its copy protection.

## Lights that follow the music
The lights float quietly now. Glowing with the bass, middle and treble already works in the code but is switched off. It could
come back as a calmer option.

## Later: macOS, and possibly Windows
Nightdeck is Linux only today. A Mac or Windows PC can already control it and play its music from a browser, while Nightdeck runs on the Linux computer. A native version
could follow, for macOS first and possibly for Windows. The music player would come first, then karaoke and microphones.
- **Can mostly be kept:** the look, search, queue, lyrics, the AI voice removal itself and the page for phones.
- **Needs new code for each system:** the sound routing behind karaoke, microphones and DJ mode (PipeWire is Linux only), the media
  controls, and a replacement for the hidden screen the services play on.
- **To find out first:** whether all six services play that way on each system. On macOS, capturing and muting one app's sound
  should be possible from version 14.2. On Windows, taking out the original sound may need an extra audio driver.
- **Also needed:** a Mac and a Windows PC to test on, installers, and signing, so that people don't get security warnings.
