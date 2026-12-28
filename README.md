<p align="center"><img src="docs/player.webp" alt="Nightdeck's big player: album art over slowly floating lights" width="820"></p>

# Nightdeck

**Every music service you pay for, in one window.** Nightdeck brings Apple Music, Spotify, YouTube Music, SoundCloud,
Amazon Music and SiriusXM together on your Linux PC, with one search, one queue and one player.

**[See the project page](https://crash101g.github.io/nightdeck/)** · [Roadmap](ROADMAP.md)

> **Under development.** This is an early test version that changes often and can break when a music service changes its
> website. It is built with Claude Code for personal use, and shared as it is.

## What it does

- **One search.** Type once and search Apple Music, Spotify, YouTube Music and SoundCloud. The same song becomes one row,
  with a button for each service that has it.
- **One queue.** Line up a Spotify song, then one from Apple Music, then one from YouTube Music. Your queue is still there
  next time, and you can save queues under a name.
- **One player.** The same controls and large album art for every service, and it always says where a song is playing from.
- **One window.** Each service's own site opens inside Nightdeck. A normal browser window opens only when you sign in.
- **Your Apple Music library.** Playlists, albums, songs and what's popular.

<img src="docs/search.webp" alt="One search with results from four services">

*The songs and artists in these pictures are made up.*

## Where things stand

| Service | In Nightdeck's window | In the All search | Playback |
|---|---|---|---|
| Apple Music | Yes | Yes | Works |
| Spotify | Yes | Yes | Works; from All it is newer and less tested |
| YouTube Music | Yes | Yes | Works, also without an account |
| SoundCloud | Yes | Yes | Not tested yet with an account |
| Amazon Music | Yes | Not yet | Works; some plans shuffle instead of playing the song you pick |
| SiriusXM | Yes | Not yet | Works |

**What it can't do**
- It doesn't give you music you don't already have access to. You need your own account or subscription for each service.
- It doesn't remove ads or get around a plan's limits.
- There is a short silence when the next song is on another service.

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
- There is no Nightdeck account, no analytics and no server of ours.
- What does go out: a search in **All** is sent to every service you set up. For songs without a large cover, the title and
  artist are looked up in Apple's public search.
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
