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
Today it takes out what is in the middle of the sound. To try: a light AI that separates the voice, if an ordinary processor
can keep up, and offering a karaoke version when a service has one.

## An encrypted folder for sign-ins
Keep the browser folders in an encrypted folder (gocryptfs) that is unlocked when Nightdeck starts. This protects them if the
computer or disk is taken while locked. It doesn't protect against malware running as the same user.

## A window of its own
Show Nightdeck with WebKitGTK instead of a browser window, if the lights stay smooth. The services keep using a real browser,
because some need its copy protection.

## Lights that follow the music
The lights float quietly now. Glowing with the bass, middle and treble already works in the code but is switched off. It could
come back as a calmer option.

## Maybe later: native macOS support
Nightdeck is Linux only today: it uses Linux's media controls, sound system and a hidden screen for the services. A Mac version
needs its own replacement for each. The web service comes first, and Macs can use that from a browser.
