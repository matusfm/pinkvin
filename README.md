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

## Download, 0.4

Released 27 December 2026. **Alpha warning stays: may contain bugs, back up
your data, tested in virtual machines only, real old hardware not yet.**

New in 0.4: the first versions of the pinK.stuff apps are in the system.
pinK.chat 0.1.0 (command pinkchat), one contact list with the protocol in
brackets after the name: PNKX, Jami, Signal, WhatsApp, Matrix, XMPP,
Mastodon, Bluesky, SimpleX, Delta Chat and Briar, depending on the accounts
and backends set up on the machine. PNKX is pinK.chat's own protocol,
registration on pnkx.kacmar.online is open directly in the CLI with
proof-of-work spam protection, no email and no phone number. Honestly:
PNKX chat has no end-to-end encryption yet, the server sees the messages.
K.al 0.5.0 (kal), calendar with iCal, CalDAV read and write, offline cache,
reminders and invitations. fmK.o 0.1.0 (fmko), internet radio with Slovak
stations. podK.ast 0.1.0 (podkast), podcasts from RSS with offline
downloads. muziK.a 0.1.0 (muzika), YouTube Music without an account or ads
through yt-dlp and mpv, an unofficial interface Google can break. All apps
are Python 3 standard library only, python3 joined the base, and they sit
in the menu under Chat, Calendar and Music. They are first versions and
will certainly have plenty of bugs.

Feedback is welcome any way you like: [kacmar.online](https://kacmar.online),
PNKX matus@pnkx.kacmar.online, XMPP matus@xmpp.kacmar.online, Matrix
@matus:matrix.kacmar.online or GitHub issues in this repository.

Minimum 256 MB RAM and 4 GB disk, 512 MB comfortable. Live mode runs in
RAM, the offline installer erases the target disk only after typing
ZMAZAT, no default passwords, the first boot runs the wizard.
Alpine Linux 3.25, linux-lts kernel.

- [pinkvin-0.4-x86_64.iso](https://files.kacmar.online/pinkvin/pinkvin-0.4-x86_64.iso), 625,537,024 bytes, 597 MiB, hybrid BIOS and UEFI, write to USB with dd
  SHA256 `79cc6f8f25bbc43af2dba317faa0610310b8f171d2f8cd89fa4e894e305952ab` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.4-x86_64.iso.sha256))
- [pinkvin-0.4-i686.iso](https://files.kacmar.online/pinkvin/pinkvin-0.4-i686.iso), 512,075,776 bytes, 488 MiB, BIOS hybrid, for 32-bit computers with SSE2, write to USB with dd
  SHA256 `46cd7dc85a633b2f3cd2adcf5d2448964dec2d3412c1831678716e900a3818d6` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.4-i686.iso.sha256))
- [pinkvin-0.4-aarch64.iso](https://files.kacmar.online/pinkvin/pinkvin-0.4-aarch64.iso), 542,875,648 bytes, 518 MiB, UEFI
  SHA256 `0379c9f61b0d0d709f1fbd04a8ce7f51827094c8f5a91a22485fbb967540e5b1` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.4-aarch64.iso.sha256))
- [pinkvin-0.4-riscv64.iso](https://files.kacmar.online/pinkvin/pinkvin-0.4-riscv64.iso), 465,657,856 bytes, 444 MiB, UEFI
  SHA256 `c51088722c0e62a3eab93b90cc3c70fab7ba7e5c8d53e95c49c8b1e02517ca67` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.4-riscv64.iso.sha256))
- [pinkvin-0.4-x86_64.qcow2](https://files.kacmar.online/pinkvin/pinkvin-0.4-x86_64.qcow2), VM image, 4 GiB virtual disk, no installer, first boot runs the wizard
  SHA256 file: [https://files.kacmar.online/pinkvin/pinkvin-0.4-x86_64.qcow2.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.4-x86_64.qcow2.sha256)

- GitHub release: [v0.4](https://github.com/matusfm/pinkvin/releases/tag/v0.4)
- Run the qcow2: `qemu-system-x86_64 -m 512 -smp 2 -drive file=pinkvin-0.4-x86_64.qcow2,format=qcow2,if=virtio -nic user,model=e1000,hostfwd=tcp::2222-:22`
- Finish the first-boot wizard locally before exposing the VM to a network:
  until the wizard finishes, the console autologins with passwordless doas,
  as in the live ISO. After the wizard: `ssh -p 2222 pinkvin@localhost`

Honest status: installed size about 1.2 GB, deliberately not trimmed
yet. A trim path exists; the claim is most capable in text, not smallest.
Milestone 0.5: real old hardware test, size trim.

## Source

The sources are in this repository since 0.4: iso/ builds the images,
scripts/ is the text desktop, config/ the default configuration,
packages.txt the base package list, pink-stuff/ the pinK.stuff apps
pinK.chat, K.al, fmK.o, podK.ast and muziK.a with their tests.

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
