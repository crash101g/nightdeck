<p align="center"><img src="docs/player.webp" alt="Nightdeck's big player: album art over slowly floating lights" width="820"></p>

# Nightdeck

**Every music service you pay for, in one window.** Stop hopping between apps. Search Apple Music, Spotify, YouTube Music,
SoundCloud and Amazon Music at once, drag songs from any of them into one queue, and press play. The same search finds
SiriusXM channels too. Free and open source, for Linux.

**New: the music comes with you.** Open Nightdeck in the browser of a phone, a tablet or another computer at home, with nothing to install.
- **It's the remote.** Search every service, queue songs, follow the lyrics and switch on karaoke from the sofa.
- **It's the speaker, too.** One tap plays the music on your phone, on the PC or on both.
- **It's yours to share.** Friends scan a code and add songs to the same queue. [How it works](DEVICES.md)

<img src="docs/devices.webp" alt="Nightdeck on three phones: a search with buttons for each service, the big player, and scrolling lyrics with karaoke. The sound is set to This iPhone">

**And take the mic.**
- **Your phone is the microphone.** Scan a QR code and sing, with nothing to install. Add a friend's phone for a duet. Works with
  iPhone 15 Pro Max and 16 Pro Max; Android and USB microphones are built in and waiting for their first real tests.
- **Scrolling lyrics** for songs from any service, and an **experimental karaoke** mode that turns the singer down.
- **Local AI voice removal** takes most of the vocals out of most songs, on your own computer: no cloud and no graphics card.
- **DJ mode.** Talk over a song and the music steps back. Stop, and it returns.

<img src="docs/lyrics.webp" alt="The big player with scrolling lyrics beside the album art, the line being sung lit, and karaoke with AI voice removal switched on">

**[See the project page](https://crash101g.github.io/nightdeck/)** · [Roadmap](ROADMAP.md)

> **Under development.** This is an early test version that changes often and can break when a music service changes its
> website. It is built with Claude Code for personal use, and shared as it is.

## What it does

**Sing it**
- **Scrolling lyrics.** Press Lyrics in the big player, whichever service the song comes from. The line being sung lights up.
  They come from [LRCLIB](https://lrclib.net), a free public library, so rare songs and remixes may have none.
- **Experimental karaoke.** One button turns the singer down while the lyrics roll, and a slider sets how much voice to keep.
- **Local AI voice removal.** Add [Spleeter](https://github.com/deezer/spleeter), a small, free model by Deezer, with one button.
  It takes out more of the singer than the simple version and keeps more of the music. Nothing is recorded or sent anywhere.
  [What it needs](#karaoke-in-detail)
- **Live microphones, an early test.** Sing over the music with a phone or a USB microphone, or with a few at once. Scan a QR
  code and the phone is a microphone. With a mixer, reverb, echo, a guard against feedback, and
  a DJ mode that turns the music down while you talk. [How it works](MICROPHONES.md)

**Find it**
- **One search that digs deep.** Type once and five services answer, with up to 100 songs each and as many as 200 from Apple
  Music. The same song becomes one row, with a button for each service that has it.
- **Radio, too.** Search an artist or a kind of music, and matching SiriusXM channels wait in a tab of their own.
- **Sort the results** by best match, newest, title, artist, album or length. Long lists load as you scroll.
- **Your Apple Music.** Playlists, albums, songs, picks for you, charts and full artist pages.

**Line it up**
- **One queue for everything.** A Spotify song, then one from Apple Music, then one from YouTube Music.
- **Drag and drop.** Put songs in any order, send one to the top, sort or shuffle the rest, and undo it.
- **Choose the source.** Every service that has a song gets its own button: play or stop it there, or press **+** to queue
  that version without playing it.
- **It remembers.** Your queue is still there next time, and you can save queues under a name.

**Play it**
- **One player.** The same controls for every service, and it always says where a song is playing from.
- **A big player for late evenings**, with large album art and slowly floating lights.
- **Smooth transitions.** Apple Music songs can blend into each other. You switch it on in the queue.
- **One window.** Each service's own site opens inside Nightdeck, with Back, Top, Home and Reload where you need them. A
  normal browser window opens only when you sign in.

<img src="docs/search.webp" alt="One search with results from five services. Each service that has a song has a button to play it and one to queue it">

<img src="docs/queue.webp" alt="Dragging a song to a new place in a queue with songs from four services">

<img src="docs/mics.webp" alt="A duet in the big player: a mixer with a volume for each singer and for the music, and DJ mode switched on">

*The songs, artists and lyrics in these pictures are made up.*

**Hand it around**
- **Control from other devices, an early test.** Press **Devices**, then **Turn on**, and scan the code with a phone or type it on
  another computer. Everyone shares one player and one queue. It is off until you turn it on, works only on your home network, and
  lets in only the devices you give a code.
- **Hear it there.** Under the player, choose where the sound plays: the computer, your device, or both. The device is about half a
  second behind, and its page has to stay open.
- Both are confirmed on an iPhone 15 Pro Max with Chrome; Android, Mac and Windows still need their first real tests.
  [What works and how it is protected](DEVICES.md)

## Where things stand

| Service | In Nightdeck's window | In the All search | Playback |
|---|---|---|---|
| Apple Music | Yes | Yes | Works |
| Spotify | Yes | Yes | Works |
| YouTube Music | Yes | Yes | Works, also without an account |
| SoundCloud | Yes | Yes | Works, tested with an account |
| Amazon Music | Yes | Yes | Works; some plans shuffle instead of playing the song you pick |
| SiriusXM | Yes | Yes, its channels | Works, tested with an account |

**What it can't do**
- It doesn't give you music you don't already have access to. You need your own account or subscription for each service.
- It doesn't remove ads or get around a plan's limits.
- It has to stay open on the computer. Your other devices control and play it, but only at home, not on the go.
- There is a short silence when the next song is on another service.

## Karaoke in detail

Karaoke needs PipeWire. How well it works differs from song to song.

- **The simple version** takes out what is in the middle of the sound. Echo and backing singers can stay, some instruments get
  quieter, and mono recordings don't work.
- **The AI version** is off until you press **Better voice removal…** under the Singer slider. That downloads about 120 MB from
  PyPI and GitHub, checks every file, and tests if your computer is fast enough. It needs a 64-bit Intel or AMD processor with 4
  cores, 8 GB of memory and Python 3.12 to 3.14, and takes about 210 MB of disk space. In a test with three songs it took the
  voice down by 13 to 17 dB, against 4 to 11 dB for the simple version, measured against a larger AI. Traces of the voice can
  stay. Pause and skip are heard a little over half a second late. If it can't keep up, the simple version takes over.

## Where this is going

**All you need is a web browser.** The first step is in: phones, tablets and other computers at home can control Nightdeck and play its music. Next could
come the services' own pages on those devices, and starting Nightdeck without a window. After that, a native macOS version is
planned, and possibly one for Windows. There are no dates yet; the [roadmap](ROADMAP.md) has the details.

## Try it

Tested on Pop!_OS 24.04 (COSMIC) with Microsoft Edge from Flathub. Google Chrome and Brave should work too.

    sudo apt install python3-gi xvfb pulseaudio-utils
    git clone https://github.com/crash101g/nightdeck.git
    ./nightdeck/run.sh

Then open **Accounts** and set up the services you use.

To have Nightdeck in your app menu, with its own icon in the dock:

    ./nightdeck/setup.sh

`./nightdeck/setup.sh --remove` takes it out again. The dock icon is tested with Edge on COSMIC; other browsers and desktops
may show the browser's icon instead.

**Keys:** `Space` play or pause, `←` `→` 15 seconds, `/` search, `Esc` close the big player, `Alt`+`←` back on a service's page or in Apple Music.

## Privacy and safety

- You type passwords on each service's own page, in a normal browser window. Nightdeck never reads or stores them.
- Sign-ins are kept by the browser, in a separate folder for each service that only your user account can open. They are
  not in an encrypted folder yet; that is on the [roadmap](ROADMAP.md). **Sign out** deletes them.
- Nightdeck answers only on this computer (127.0.0.1), on a random port, and only to a page opened with a one-time link.
  There are two exceptions, both off until you turn them on, and only for your home network: the microphone page for phones
  ([its security](MICROPHONES.md#security)) and control from other devices ([its security](DEVICES.md#security)).
- There is no Nightdeck account, no analytics and no server of ours.
- What does go out: a search in **All** is sent to every service you set up, except SiriusXM: its public channel guide is
  downloaded and searched on your computer. For songs without a large cover, the title and
  artist are looked up in Apple's public search. While Lyrics is on in the big player, LRCLIB gets the title, artist and
  usually the length of each song. It is off until you press it.
- Your queue, saved queues and list of played songs are plain files on this computer.

## How it works

One Python file with no packages beyond the system's own, plus a small web page. Each service runs in a real browser on a
screen you don't see, so its own player does the playing. Nightdeck shows that page, passes on your clicks, and uses the same
media controls as the keys on your keyboard.

## License

GPL-3.0-or-later. The visuals come from [Homeflix](https://github.com/crash101g/homeflix). The fonts on the project page,
Unbounded and Figtree, are under the SIL Open Font License.

Nightdeck is an independent project. It is not affiliated with or endorsed by Apple, Spotify, Google, SoundCloud, Amazon or
SiriusXM. Their names are trademarks of their owners.
