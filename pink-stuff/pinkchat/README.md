# pinK.chat, communicator for pinK.vin

First version 0.1.0, part of pinK.stuff, the optional packages of
pinK.vin. Pure text communicator in an 80x25 screen, no GUI, no
mouse. Python 3 standard library only, plus small Go helpers for
WebRTC calls and the WhatsApp backend.

pinK.chat is a multitool aggregator. One contact list, and the
protocol always stands in brackets after the name: PNKX, Jami,
Signal, WhatsApp, Matrix, XMPP, Mastodon, Bluesky, SimpleX,
Delta Chat and Briar, depending on the accounts and backends set up
on the machine. Where an account or backend is missing, the menu
shows a setup row and Enter starts the setup or prints exact
instructions. Nothing is faked.

## PNKX

PNKX is pinK.chat's own protocol, see pnkx/PNKX.md. Registration on
pnkx.kacmar.online is open directly in the CLI with proof-of-work
spam protection, no email and no phone number. The founder is
reachable as matus@pnkx.kacmar.online.

Honestly: PNKX chat has no end-to-end encryption yet, the server
sees the messages. It is a small readable protocol, not a Signal
replacement, and it does not pretend to be one.

## What it does

- Contacts with online state, last message, unread count, search.
- One-to-one chat, history stored only on your machine.
- Audio calls only, never video, where the backend supports them.
  Mute, volume, call time, hang up with one key.
- Linking other protocols is QR code or exact CLI instructions,
  depending on the protocol.

## Usage

    pinkchat              interactive communicator
    pinkchat --contacts   list contacts and exit
    pinkchat --live-check check which backends answer
    pinkchat --version

Honest limits: first version, expect plenty of bugs. Some backends
need a helper service on the machine, and call support differs per
protocol. Feedback is welcome, see the pinK.vin README.

Jami credit: pinK.chat talks to Jami, https://jami.net, by
Savoir-faire Linux Inc. and the Jami community.
