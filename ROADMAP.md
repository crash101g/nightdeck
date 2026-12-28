# Roadmap

Ideas, not promises. None of these has a date.

## Use it from your phone and other computers
Run Nightdeck as a small web server at home, so any phone or computer only needs a browser.
- To decide first: the music plays on the Nightdeck computer with the phone as remote, or on the phone itself. The second is
  much harder, and the services' copy protection and terms may not allow it.
- Safety comes first: off by default, a sign-in for each device, a list of devices with a way to remove them, an encrypted
  connection, and home network only.
- Also needed: a layout for small screens, and starting with the computer.

## Amazon Music and SiriusXM in the All search
Amazon Music songs in the same list, and SiriusXM channels in a part of their own.

## Back and Home everywhere
Five services have Back, Top and Home above their page. Apple Music and All should get them too.

## An encrypted folder for sign-ins
Keep the browser folders in an encrypted folder (gocryptfs) that is unlocked when Nightdeck starts. This protects them if the
computer or disk is taken while locked. It doesn't protect against malware running as the same user.

## A window of its own
Show Nightdeck with WebKitGTK instead of a browser window, if the lights stay smooth. The services keep using a real browser,
because some need its copy protection.

## Lights that follow the music
The lights float quietly now. Glowing with the bass, middle and treble already works in the code but is switched off. It could
come back as a calmer option.
