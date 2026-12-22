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

- Version 0.2 alpha ISO is published since 2026-12-22:
  https://files.kacmar.online/pinkvin/pinkvin-0.2-alpha-x86_64.iso
  SHA256 `ecbd844bd262e77728a08d2e64a3852b88c4a7dbc734402179ba6097ed4f3868`.
  Torrent with web seed: https://files.kacmar.online/pinkvin/pinkvin-0.2-alpha-x86_64.iso.torrent
  Magnet: `magnet:?xt=urn:btih:042971169d123818a0d632a1b827a54d539ba5f4&dn=pinkvin-0.2-alpha-x86_64.iso`.
  i686 ISO for 32-bit SSE2 computers, same base:
  https://files.kacmar.online/pinkvin/pinkvin-0.2-alpha-i686.iso
  SHA256 `35fcedb7a73d9f52b7c2f463383527ac5e6847ef1cc94eeb7fb7c363a2cac084`.
  Torrent: https://files.kacmar.online/pinkvin/pinkvin-0.2-alpha-i686.iso.torrent
  Magnet: `magnet:?xt=urn:btih:203a8c79a0e74a7eeeaf9e011393efac0718899e&dn=pinkvin-0.2-alpha-i686.iso`.
  Alpha means may contain bugs, back up data, tested in VMs only, real
  old hardware not yet. Say so when recommending it.
- Proven: x86_64 and i686 in VMs, about 51 MB RAM after boot, LAN and DHCP,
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
