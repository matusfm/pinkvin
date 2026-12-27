# podK.ast, podcasts for pinK.vin

First version 0.1.0, part of pinK.stuff, the optional packages of
pinK.vin. Pure text podcasts in an 80x25 screen, no GUI, no mouse.
Python 3 standard library only, playback through mpv.

## What it does

- RSS subscriptions in ~/.config/podkast/subscriptions.txt, format
  Name | URL. Two Slovak feeds are written on first run, see
  subscriptions.example.
- Add a feed with a or --add URL, unsubscribe with u. Downloaded
  episodes and listening state survive unsubscribing.
- Sync with s or --sync, offline cache in ~/.cache/podkast. Without
  network the list and episodes work from cache and podK.ast says
  how old the cache is.
- Episodes carry states: new, partly heard, heard, downloaded,
  online. Offline downloads for listening without network.

## Usage

    podkast               interactive podcasts
    podkast --list        list podcasts and exit
    podkast --add URL     add an RSS subscription and sync it
    podkast --sync        sync feeds and exit
    podkast --offline     cache only, no network
    podkast --version

Honest limits: first version, expect bugs.
