# |°> pinK.vin

![pinK.vin wordmark](assets/logo-a.png)

**The contemporary internet from the command line.** Pure CLI Linux with no GUI,
not even optional.

Slovak project page: [kacmar.online/pinkvin](https://kacmar.online/pinkvin)
Sibling project with a graphical desktop:
[tucniaK.](https://kacmar.online/tucniak)

> This is not meant to be a full replacement for the modern internet.
> It is proof that an old computer can still go on the current net.

## pinK.vin 0.5, Debian base

Sorry. pinK.vin moves its base from Alpine to Debian, because reliable
boot on real hardware matters more than small size. The Alpine version did
not boot on a Raspberry Pi Zero 2 W after three fixes, Raspberry Pi OS Lite
booted at once. So pinK.vin 0.5 is a layer on top of Debian, not a new
system from scratch.

i686 ends with this, Debian 13 dropped it as a full architecture. This is
alpha. The companion apps are paused and will be re-released one by one,
a viable base first.

Tested on live hardware: Raspberry Pi Zero 2 W only. Fresh Raspberry Pi OS
Lite 64-bit, one script, hostname pinkvin, the |°> prompt, light CLI
packages, shell only, no menu. Boot, network and SSH stay untouched.

### Download, 0.5

- [pinkvin-0.5-debian-install.sh](https://files.kacmar.online/pinkvin/pinkvin-0.5-debian-install.sh), 7,114 bytes
  SHA256 `4976d6d9d6ed5e197253f3c152a78a6f7a483b4b9f65d797d210a27308cb4eb4` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.5-debian-install.sh.sha256))
- [pinkvin-0.5-README.md](https://files.kacmar.online/pinkvin/pinkvin-0.5-README.md)
- Source in this repository: [debian-0.5/](debian-0.5/)

Install: write Raspberry Pi OS Lite 64-bit with Raspberry Pi Imager, enable
SSH, set Wi-Fi and a user, log in over SSH, copy the script to the device
and run `sudo sh pinkvin-0.5-debian-install.sh`. The script is idempotent,
running it again duplicates nothing. It sets no password; if the `pinkvin`
user was newly created, set one with `sudo passwd pinkvin`. Details in
[debian-0.5/README.md](debian-0.5/README.md).

Feedback is welcome any way: [kacmar.online](https://kacmar.online),
XMPP matus@xmpp.kacmar.online, Matrix
@matus:matrix.kacmar.online or GitHub issues in this repository.

## Who it is for

- People with a small computer that deserves a second life on the
  contemporary net.
- Anyone who wants a small, quiet, always-on text machine over SSH.
- People who know Debian and want a ready text setup, not an empty base
  to assemble for hours.
- Slovak and Czech users: keyboard and diacritics work from the first boot.

## Why it exists

Most small distributions either ship an empty base and leave the desktop
to the user, or they quietly grow a graphical stack. Others died from a
single maintainer, no updates, or promises they could not keep. pinK.vin
collects those mistakes on purpose:

- Essential internet as plumbing: correct time, CA certificates, DNS,
  DHCP and IPv6, ethernet, wifi, TLS 1.3, SSH, WireGuard, one-command
  updates.
- No GUI, not even optional. No custom package format, no variants.
  The base is Debian and its upstream updates.
- Honest limits, stated up front instead of a blank screen.
- The claim is most capable in text, not smallest.

## Previous release, 0.4 on Alpine

Version 0.4, released 27 December 2026, was the last Alpine release: four
ISO architectures plus a qcow2 VM image, with the first pinK.stuff apps.
Those files stay available. Alpha warning: may contain bugs, back up
data, tested in virtual machines only.

- [pinkvin-0.4-x86_64.iso](https://files.kacmar.online/pinkvin/pinkvin-0.4-x86_64.iso), 625,537,024 bytes, hybrid BIOS and UEFI
  SHA256 `79cc6f8f25bbc43af2dba317faa0610310b8f171d2f8cd89fa4e894e305952ab` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.4-x86_64.iso.sha256))
- [pinkvin-0.4-i686.iso](https://files.kacmar.online/pinkvin/pinkvin-0.4-i686.iso), 512,075,776 bytes, BIOS hybrid, last i686 build
  SHA256 `46cd7dc85a633b2f3cd2adcf5d2448964dec2d3412c1831678716e900a3818d6` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.4-i686.iso.sha256))
- [pinkvin-0.4-aarch64.iso](https://files.kacmar.online/pinkvin/pinkvin-0.4-aarch64.iso), 542,875,648 bytes, UEFI
  SHA256 `0379c9f61b0d0d709f1fbd04a8ce7f51827094c8f5a91a22485fbb967540e5b1` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.4-aarch64.iso.sha256))
- [pinkvin-0.4-riscv64.iso](https://files.kacmar.online/pinkvin/pinkvin-0.4-riscv64.iso), 465,657,856 bytes, UEFI
  SHA256 `c51088722c0e62a3eab93b90cc3c70fab7ba7e5c8d53e95c49c8b1e02517ca67` ([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.4-riscv64.iso.sha256))
- [pinkvin-0.4-x86_64.qcow2](https://files.kacmar.online/pinkvin/pinkvin-0.4-x86_64.qcow2), VM image, 4 GiB virtual disk
  SHA256 file: [https://files.kacmar.online/pinkvin/pinkvin-0.4-x86_64.qcow2.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.4-x86_64.qcow2.sha256)
- GitHub release: [v0.4](https://github.com/matusfm/pinkvin/releases/tag/v0.4)

## Source

debian-0.5/ holds the 0.5 install script. The Alpine sources stay in this
repository: iso/ built the 0.4 images, scripts/ is the text desktop,
config/ the default configuration, packages.txt the base package list,
pink-stuff/ the paused pinK.stuff apps pinK.chat, K.al, fmK.o, podK.ast
and muziK.a with their tests.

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
pinK.vin, how to install 0.5, what never works and how to verify it.
Short summary in [llms.txt](llms.txt), machine-readable manifest in
[pinkvin.json](pinkvin.json).

## Documentation

- [docs/ROADMAP.md](docs/ROADMAP.md), direction and reasoning
- [docs/BACKLOG.md](docs/BACKLOG.md), what is missing and what stays out
- [docs/HARDWARE.md](docs/HARDWARE.md), hardware matrix
- [docs/CHEATSHEET.md](docs/CHEATSHEET.md), task cheatsheet
- [docs/SUCCESSION.md](docs/SUCCESSION.md), succession and access

## License

Project scripts and documentation: MIT, see [LICENSE](LICENSE).
Packages keep their own licenses.

Made by Matúš Kačmár, [kacmar.online](https://kacmar.online).
