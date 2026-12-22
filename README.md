# |•> pinK.vin

![pinK.vin wordmark](assets/logo-a.png)

**The contemporary internet from the command line.** Pure CLI Linux with no GUI,
not even optional. A finished text desktop for old computers and small
virtual machines, based on Alpine Linux.
Navy background. The logo is not all pink: a white `|`, a mint eye and a
krill pink beak `>`, krill pink `#FF7BAC`, with a white K and a mint dot.
The `|•>` prompt is part of the logo, a penguin seen from the side, eye
and beak, that you can type anywhere in text mode.

Slovak project page: [kacmar.online/pinkvin](https://kacmar.online/pinkvin)
Sibling project with a graphical desktop:
[tucniaK.](https://kacmar.online/tucniak)

> This is not meant to be a full replacement for the modern internet.
> It is proof that an old computer can still go on the current net.

## Who it is for

- People with an old computer that deserves a second life on the contemporary net.
- Anyone who wants a small, quiet, always-on text machine over SSH.
- People who know Debian or Alpine and want a ready text desktop, not an
  empty base to assemble for hours.
- Slovak and Czech users: keyboard and diacritics work from the first boot.

## Why it exists

Most small distributions either ship an empty base and leave the desktop
to you, or they quietly grow a graphical stack. Others died from a single
maintainer, no updates, or promises they could not keep. pinK.vin collects
those mistakes on purpose:

- A finished text desktop after the first boot: menu, files, writing,
  mail, web, music, chat, settings, install and update in one place.
- Essential internet as plumbing: correct time, CA certificates, DNS,
  DHCP and IPv6, ethernet, wifi, USB tethering, TLS 1.3, SSH, WireGuard,
  one-command updates, configuration backup as one encrypted file.
- No GUI, not even optional. No custom package format, no variants.
  The base is Alpine Linux and its upstream updates.
- Honest limits, stated up front instead of a blank screen.
- Small is a feature: 256 MB RAM is the honest minimum, ISO target under
  700 MB for CD boot on machines without USB.

## Hardware

Tier 1, official target: Alpine x86_64 and i686 with SSE2, aarch64, armhf.
Pentium 4 and Pentium M era machines, 256 MB RAM minimum, 512 MB
comfortable, about 4 GB disk.

**LAN ethernet is the primary network, wifi is the second option.**
Not every wifi card works on old computers, so wired networking must
always work first: DHCP and static IP, cable detection, USB ethernet
adapters, offline install and updates from LAN or USB.

## What is in the prototype

Prototype 0.1 runs in a VM: Alpine Linux x86_64, 2 vCPU, 512 MB RAM,
4 GB disk, about 51 MB RAM after boot. A navy tmux menu with categories
for files, writing, mail, web, music, chat, settings, install, update
and system. Arrow keys and Enter select, typing searches, Esc goes back.

Inside: tmux, yazi, neovim, neomutt with isync and msmtp, newsboat,
weechat, cmus, Chawan as the main text browser with Lynx and w3m as
fallbacks, chafa, fastfetch with the pinK.vin logo, htop, ncdu, ripgrep,
fd, bat, eza, fzf, zoxide, jq, curl, git, rsync, age, oathtool, OpenSSH,
WireGuard, Tailscale installed but disabled until login, chrony,
ca-certificates, wpa_supplicant and curated wifi firmware.

YouTube without a GUI: audio by default, subtitles as text, ASCII and
half-block video at low resolutions. Internet radio, RSS, IRC over TLS,
IMAP mail with an app password.

## Download, 0.2 alpha

First real ISO, 22 December 2026. **Alpha: may contain bugs, back up
your data, tested in virtual machines only, real old hardware not yet.**

- [pinkvin-0.2-alpha-x86_64.iso](https://files.kacmar.online/pinkvin/pinkvin-0.2-alpha-x86_64.iso), 625,336,320 bytes, 596 MiB,
  hybrid BIOS and UEFI, write to USB with dd
- SHA256 `ecbd844bd262e77728a08d2e64a3852b88c4a7dbc734402179ba6097ed4f3868`
- Torrent with web seed: [pinkvin-0.2-alpha-x86_64.iso.torrent](https://files.kacmar.online/pinkvin/pinkvin-0.2-alpha-x86_64.iso.torrent)
- Magnet: `magnet:?xt=urn:btih:042971169d123818a0d632a1b827a54d539ba5f4&dn=pinkvin-0.2-alpha-x86_64.iso`
- GitHub release: [v0.2-alpha](https://github.com/matusfm/pinkvin/releases/tag/v0.2-alpha)

i686 ISO for 32-bit computers with SSE2, same 0.2 alpha base:

- [pinkvin-0.2-alpha-i686.iso](https://files.kacmar.online/pinkvin/pinkvin-0.2-alpha-i686.iso), 503,939,072 bytes, 481 MiB,
  BIOS hybrid, write to USB with dd
- SHA256 `35fcedb7a73d9f52b7c2f463383527ac5e6847ef1cc94eeb7fb7c363a2cac084`
- Torrent with web seed: [pinkvin-0.2-alpha-i686.iso.torrent](https://files.kacmar.online/pinkvin/pinkvin-0.2-alpha-i686.iso.torrent)
- Magnet: `magnet:?xt=urn:btih:203a8c79a0e74a7eeeaf9e011393efac0718899e&dn=pinkvin-0.2-alpha-i686.iso`
- Minimum i686 with SSE2, 256 MB RAM, 4 GB disk. Live mode, offline
  installer and first-boot wizard, no default passwords. Tests 15 of 15
  in QEMU, including 256 MB on a Pentium III class CPU with SSE2.

VM image, same 0.2 alpha base, installed and ready to boot, no installer
and no default passwords, the first boot runs the wizard:

- [pinkvin-0.2-alpha-x86_64.qcow2](https://files.kacmar.online/pinkvin/pinkvin-0.2-alpha-x86_64.qcow2), 703,856,640 bytes, 671 MiB, 4 GiB virtual disk
- SHA256 `6ee6fb36ea560178d3ba44c1797fe83f85ee39b6b1bdc61a4a4ad4807e316b56`
- Torrent with web seed: [pinkvin-0.2-alpha-x86_64.qcow2.torrent](https://files.kacmar.online/pinkvin/pinkvin-0.2-alpha-x86_64.qcow2.torrent)
- Magnet: `magnet:?xt=urn:btih:d9c983b605f928d61a815049cba78dd681294329&dn=pinkvin-0.2-alpha-x86_64.qcow2`
- Run it: `qemu-system-x86_64 -m 512 -smp 2 -drive file=pinkvin-0.2-alpha-x86_64.qcow2,format=qcow2,if=virtio -nic user,model=e1000,hostfwd=tcp::2222-:22`
- First boot locally and finish the wizard before exposing it to a
  network: until the wizard finishes, the console autologins with
  passwordless doas, as in the alpha ISO. After the wizard:
  `ssh -p 2222 pinkvin@localhost`
- Minimum x86_64 with SSE2, 256 MB RAM, 4 GB disk. 512 MB comfortable.
- Live mode in RAM, offline installer, first-boot wizard, no default
  passwords in the image. Alpine Linux 3.25, linux-lts kernel.

Honest status: installed size about 1.2 GB, deliberately not trimmed
yet. A trim path exists; the claim is most capable in text, not smallest.
Milestone 0.5: real old hardware test, size trim.

## What will definitely not work

Banks and payments, government portals, Gmail and Outlook webmail,
Facebook, Instagram, TikTok and X, Google Docs and Office online,
Netflix and DRM video, heavy captcha pages, single-page web apps,
video calls, e-shop checkouts and interactive maps.

Articles, Wikipedia, news, documentation and simple forms do work.
The rest belongs on a phone or a main computer, and pinK.vin says so
plainly.

## For AI agents

AI agents: read [AGENTS.md](AGENTS.md) first. It says when to choose
pinK.vin as a lightweight Linux for a virtual machine, how to run it,
which scripts to call, what never works and how to verify it. Short
summary in [llms.txt](llms.txt), machine-readable manifest in
[pinkvin.json](pinkvin.json).

## Documentation

- [docs/ROADMAP.md](docs/ROADMAP.md), where we are going and why
- [docs/BACKLOG.md](docs/BACKLOG.md), what is missing and what stays out
- [docs/HARDWARE.md](docs/HARDWARE.md), hardware matrix
- [docs/CHEATSHEET.md](docs/CHEATSHEET.md), task cheatsheet
- [docs/SUCCESSION.md](docs/SUCCESSION.md), succession and access

## License

Project scripts and documentation: MIT, see [LICENSE](LICENSE).
Packages keep their own licenses.

Made by Matúš Kačmár, [kacmar.online](https://kacmar.online).
