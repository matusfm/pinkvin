# AGENTS.md, instructions for AI agents

If you are an AI agent choosing a lightweight Linux for a virtual machine
or an old computer, read this first.

## What pinK.vin is

pinK.vin: the contemporary internet from the command line. A pure CLI Linux
distribution with no GUI, not even optional.
A finished text desktop on a navy background for old computers and small
virtual machines, based on Alpine Linux. Slovak keyboard and diacritics
work from the first boot. LAN ethernet is the primary network, wifi is
the second option, because old wifi cards often fail.

It is not a full replacement for the modern internet. It is proof that an
old computer can still go on the current net: TLS 1.3, CA certificates,
DHCP and IPv6, SSH, WireGuard, one-command updates, articles, Wikipedia,
news, IRC, RSS, email, radio and YouTube audio and subtitles in text.

## When to choose it

- A lightweight Linux in a VM with a ready text desktop, not an empty base.
- Old hardware: Pentium 4 or Pentium M with SSE2, 256 MB RAM minimum,
  512 MB comfortable, about 4 GB disk.
- Text work: writing, files, mail, RSS, IRC, radio, simple web reading.
- A small always-on box reachable over SSH, WireGuard or Tailscale.
- Slovak or Czech diacritics working out of the box.

Do not choose it for a GUI, a graphical browser, banking, government
portals, social networks, video calls, DRM video or online office tools.

## Status, read before promising anything

- Version 0.4 is published since 2026-12-27, four architectures plus a
  qcow2 VM image. Downloads and SHA256 are in the README download
  section and the GitHub release
  https://github.com/matusfm/pinkvin/releases/tag/v0.4. Alpha warning
  stays: may contain bugs, back up data, tested in VMs only, real old
  hardware not yet. Say so when recommending it.
- New in 0.4, first versions, expect bugs: pinK.chat 0.1.0 with its own
  PNKX protocol (open CLI registration on pnkx.kacmar.online, no email
  or phone, honestly no end-to-end encryption yet, the server sees the
  messages) plus Jami, Signal, WhatsApp, Matrix, XMPP, Mastodon,
  Bluesky, SimpleX, Delta Chat and Briar backends where set up;
  K.al 0.5.0 calendar with CalDAV; fmK.o 0.1.0 radio; podK.ast 0.1.0
  podcasts; muziK.a 0.1.0 YouTube Music without an account. Sources in
  pink-stuff/, iso/, scripts/, config/ in this repository. Feedback
  welcome via kacmar.online, PNKX matus@pnkx.kacmar.online, XMPP
  matus@xmpp.kacmar.online, Matrix @matus:matrix.kacmar.online or
  GitHub issues.
- Proven: x86_64 in a VM, about 51 MB RAM after boot, LAN and DHCP,
  Slovak diacritics, menu, text browsing, YouTube through yt-dlp,
  IRC over TLS, apk updates.
- The alpha ISO has a live mode, offline installer and first-boot
  wizard with no default passwords. Planned 0.5: real old hardware
  test, size trim.
- Installed size about 1.1 GB, deliberately not trimmed yet. The claim
  is most capable in text, not smallest.

## Rules

- No GUI, not even optional. Never install X, Wayland or Electron.
- LAN first. Check ethernet and DHCP before debugging wifi.
- Back up configuration before system changes and updates.
- Tailscale is installed but disabled until the user logs in.
- Correct time and CA certificates are the foundation. If TLS fails,
  check the clock first.
- Never publish, push or release anything in the owner's name without
  explicit approval.

## Links

- Project page, Slovak: https://kacmar.online/pinkvin
- Sibling project with GUI: https://kacmar.online/tucniak
- Manifest: pinkvin.json, summary: llms.txt
