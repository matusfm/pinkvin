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

## Download, 0.3

Released 26 December 2026. **Alpha warning stays: may contain bugs, back up
your data, tested in virtual machines only, real old hardware not yet.**

New since 0.2 alpha: the |°> prompt with a mint eye and krill pink beak in
the profile, tmux status, menu and welcome, red eye after a failed command,
text apK.y catalog of optional packages, optional K. apps fmK.o, podK.ast,
K.al and domceK. in the catalog only, the base is unchanged. Fixed the
fastfetch loop after leaving the menu, version 0.3 consistent in GRUB,
init, installer and welcome.

Minimum 256 MB RAM and 4 GB disk, 512 MB comfortable. Live mode runs in
RAM, the offline installer erases the target disk only after typing
ZMAZAT, no default passwords, the first boot runs the wizard.
Alpine Linux 3.25, linux-lts kernel.

- [pinkvin-0.3-x86_64.iso](https://files.kacmar.online/pinkvin/pinkvin-0.3-x86_64.iso), 625,418,240 bytes, 596 MiB, hybrid BIOS and UEFI, write to USB with dd
  SHA256 `9453b822c28e9945698bed103e9e94a78a4cf9b0e7aacb9a79766c1a7f043200` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.3-x86_64.iso.sha256)), [torrent](https://files.kacmar.online/pinkvin/pinkvin-0.3-x86_64.iso.torrent), magnet `magnet:?xt=urn:btih:ae3e4eae98840364019aaa8c7b677c683ddce535&dn=pinkvin-0.3-x86_64.iso`
- [pinkvin-0.3-i686.iso](https://files.kacmar.online/pinkvin/pinkvin-0.3-i686.iso), 511,940,608 bytes, 488 MiB, BIOS hybrid, for 32-bit computers with SSE2, write to USB with dd
  SHA256 `3c2c5dae186daeddef905d997734e5285873c5cc332723e8fa5e83d2c307cc35` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.3-i686.iso.sha256)), [torrent](https://files.kacmar.online/pinkvin/pinkvin-0.3-i686.iso.torrent), magnet `magnet:?xt=urn:btih:691e9e7d47d4554ca7ef73e96b5c6dbd7a3f607e&dn=pinkvin-0.3-i686.iso`
- [pinkvin-0.3-aarch64.iso](https://files.kacmar.online/pinkvin/pinkvin-0.3-aarch64.iso), 542,740,480 bytes, 518 MiB, UEFI
  SHA256 `1bb4a068c7a63880f4f60adb56e28efad115404d66259f90a118c6964ff299c4` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.3-aarch64.iso.sha256)), [torrent](https://files.kacmar.online/pinkvin/pinkvin-0.3-aarch64.iso.torrent), magnet `magnet:?xt=urn:btih:7ff47d5029065ae195bd69099bf5831a09da6e96&dn=pinkvin-0.3-aarch64.iso`
- [pinkvin-0.3-riscv64.iso](https://files.kacmar.online/pinkvin/pinkvin-0.3-riscv64.iso), 465,520,640 bytes, 444 MiB, UEFI
  SHA256 `59c71ea22a176728c1ff16ef0b7d84c071308c12a3fd02024f1b0aa8164dddb1` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.3-riscv64.iso.sha256)), [torrent](https://files.kacmar.online/pinkvin/pinkvin-0.3-riscv64.iso.torrent), magnet `magnet:?xt=urn:btih:c87966bd5b87e0fae3b33d163d062c72fde58193&dn=pinkvin-0.3-riscv64.iso`
- [pinkvin-0.3-x86_64.qcow2](https://files.kacmar.online/pinkvin/pinkvin-0.3-x86_64.qcow2), 703,856,640 bytes, 671 MiB, VM image, 4 GiB virtual disk, no installer, first boot runs the wizard
  SHA256 `aceeab66459c8645341904a13d8fd6b7e7bc40ee1da2db38a18bf8d9e746663b` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.3-x86_64.qcow2.sha256)), [torrent](https://files.kacmar.online/pinkvin/pinkvin-0.3-x86_64.qcow2.torrent), magnet `magnet:?xt=urn:btih:4cc9621188510222566d68ca916f85d48e699741&dn=pinkvin-0.3-x86_64.qcow2`

- GitHub release: [v0.3](https://github.com/matusfm/pinkvin/releases/tag/v0.3)
- Run the qcow2: `qemu-system-x86_64 -m 512 -smp 2 -drive file=pinkvin-0.3-x86_64.qcow2,format=qcow2,if=virtio -nic user,model=e1000,hostfwd=tcp::2222-:22`
- Finish the first-boot wizard locally before exposing the VM to a network:
  until the wizard finishes, the console autologins with passwordless doas,
  as in the live ISO. After the wizard: `ssh -p 2222 pinkvin@localhost`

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
