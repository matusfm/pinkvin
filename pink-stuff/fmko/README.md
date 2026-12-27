# fmK.o, internet radio for pinK.vin

First version 0.1.0, part of pinK.stuff, the optional packages of
pinK.vin. Pure text radio in an 80x25 screen, no GUI, no mouse.
Python 3 standard library only, playback through mpv or mpg123.

## What it does

- Station list, 18 Slovak streams by default, the same as
  config/radios.txt in the pinK.vin repository. Your own list in
  ~/.config/fmko/stations.txt replaces the default one. Line format:
  Name | genre | bitrate | URL, the older Name | URL also works.
  See stations.example.
- Stations, Favourites and Recent views on Tab or Left and Right.
  Move with j/k and arrows, Enter plays, Esc goes back, ? is help,
  q quits. Favourites toggle with f and live in
  ~/.config/fmko/favorites.txt, one station name per line.
- Search ignores Slovak diacritics.

## Usage

    fmko                  interactive radio
    fmko --list           list stations with numbers
    fmko --search text    list matching stations
    fmko --play 3         play by number from --list or by name
    fmko --version

Honest limits: first version, expect bugs. Streams are third party
and can move or die without notice.
