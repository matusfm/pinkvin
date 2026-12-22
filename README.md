# |> pinK.vin

![pinK.vin wordmark](assets/logo-a.png)

**Today's internet from the command line.** Pure CLI Linux with no GUI,
not even optional. A finished text desktop for old computers and small
virtual machines, based on Alpine Linux.
Navy background, krill pink, a mint dot and a white K. The `|>` prompt is
part of the logo: a text penguin you can type anywhere.

Slovak project page: [kacmar.online/pinkvin](https://kacmar.online/pinkvin)
Sibling project with a graphical desktop:
[tucniaK.](https://kacmar.online/tucniak)

> This is not meant to be a full replacement for the modern internet.
> It is proof that an old computer can still go on the current net.

## Who it is for

- People with an old computer that deserves a second life on today's net.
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

![Prototype 0.1](assets/prototype-0.1.png)

## What is not there yet

Honest status, December 2026:

- No downloadable ISO and no installer yet. Do not expect a download.
- i686 image and a test on real old hardware are in progress.
- First-boot wizard instead of prototype passwords is in progress.
- Installed size is about 1.1 GB and deliberately not trimmed yet.
  A trim path exists; the claim is most capable in text, not smallest.

Milestone 0.5: own ISO under 700 MB, offline installer, i686 image,
real old hardware test, first-boot wizard, verified Slovak radio streams.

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
