# muziK.a, music for pinK.vin

First version 0.1.0, part of pinK.stuff, the optional packages of
pinK.vin. YouTube Music in text, 80x25, no GUI, no mouse, no account
and no ads. Python 3 standard library only, playback through yt-dlp
and mpv.

## What it does

- Search songs, albums, artists and playlists through the InnerTube
  interface of music.youtube.com, without an account. Slash opens
  search, Enter on a song plays it, Enter on an album, playlist or
  artist fills the queue.
- Queue: a adds a song, x removes, n and p move, s shuffle,
  r repeat. Space pauses, Left and Right seek 15 seconds, plus and
  minus change volume.
- No album covers. Nothing is downloaded for artwork, the album,
  year and artist from the metadata are shown as text instead.

## Usage

    muzika                interactive player
    muzika --search query search and print results
    muzika --play query   search a song and play it, Ctrl+C stops
    muzika --favorites    list favourites
    muzika --version

Honest limits: this is an unofficial interface. Google can break it
at any time, and then muziK.a stops working until it is fixed.
First version, expect bugs.
