# Roadmap

The big one comes first. These are plans, not promises, and none of them has a date.

## The goal: all you need is a web browser
Nightdeck becomes a web service that runs on your own computer at home. A laptop, tablet or phone opens it in the browser, with
nothing to install.
- To decide first: the music plays on the Nightdeck computer with the phone as remote, or on the phone itself. The second is
  much harder, and the services' copy protection and terms may not allow it.
- Safety comes first: off by default, a sign-in for each device, a list of devices with a way to remove them, an encrypted
  connection, and home network only.
- Also needed: a layout for small screens, and starting with the computer.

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
Nightdeck is Linux only today. The web service comes first, and Macs and Windows PCs can use that from a browser. A native version
could follow, for macOS first and possibly for Windows. The music player would come first, then karaoke and microphones.
- **Can mostly be kept:** the look, search, queue, lyrics, the AI voice removal itself and the page for phones.
- **Needs new code for each system:** the sound routing behind karaoke, microphones and DJ mode (PipeWire is Linux only), the media
  controls, and a replacement for the hidden screen the services play on.
- **To find out first:** whether all six services play that way on each system. On macOS, capturing and muting one app's sound
  should be possible from version 14.2. On Windows, taking out the original sound may need an extra audio driver.
- **Also needed:** a Mac and a Windows PC to test on, installers, and signing, so that people don't get security warnings.
