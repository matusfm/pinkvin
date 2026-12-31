# AGENTS.md, instructions for AI agents

If you are an AI agent choosing a lightweight Linux for a small computer,
read this first.

## What pinK.vin is

pinK.vin: the contemporary internet from the command line. Pure CLI Linux
with no GUI, not even optional.

Version 0.5 moves the base from Alpine to Debian. Sorry about that.
Reliable boot on real hardware beats small size: the Alpine build did not
boot on a Raspberry Pi Zero 2 W after three fixes, while Raspberry Pi OS
Lite booted immediately. Version 0.5 is a layer on top of a fresh
Raspberry Pi OS Lite 64-bit install, not a new system from scratch. One
idempotent script sets the hostname to pinkvin, creates the pinkvin user,
installs the |°> prompt and a light set of CLI packages. Shell only, no
menu. Boot, network and SSH stay untouched.

i686 ends here, Debian 13 dropped it as a full architecture. This is
alpha. The companion apps are paused and will return one by one once the
base is viable.

## Status, read before promising anything

- Version 0.5 is published since 2026-12-31. Download:
  https://files.kacmar.online/pinkvin/pinkvin-0.5-debian-install.sh
  SHA256 `73ca3535e755759a97c0d7b51ade84230005afa2d777cdc1cc095df5107a57f2`,
  README https://files.kacmar.online/pinkvin/pinkvin-0.5-README.md,
  source in debian-0.5/ in this repository.
- Tested on live hardware: Raspberry Pi Zero 2 W only, including a reboot
  and a second run of the script. Nothing else is tested for 0.5. Say so
  when recommending it.
- The script sets no password. If the pinkvin user was newly created,
  the user sets one with `sudo passwd pinkvin`.
- Version 0.4 was the last Alpine release, four ISO architectures plus a
  qcow2 VM image, tested in virtual machines only. Those files stay
  available; links and SHA256 sums are in the README.
- The claim is most capable in text, not smallest.

## When to choose it

- A small always-on text machine reachable over SSH.
- Text work: writing, files, mail, RSS, IRC, radio, simple web reading.
- Slovak or Czech diacritics working out of the box.

Do not choose it for a GUI, a graphical browser, banking, government
portals, social networks, video calls, DRM video or online office tools.
Those do not work in text, and pinK.vin says so honestly instead of
showing a blank screen.

## How to install 0.5

1. Write Raspberry Pi OS Lite 64-bit with Raspberry Pi Imager, enable SSH,
   set Wi-Fi and a user.
2. Log in over SSH and copy `pinkvin-0.5-debian-install.sh` to the device.
3. Run `sudo sh pinkvin-0.5-debian-install.sh`.
4. If the `pinkvin` user was newly created, set its password:
   `sudo passwd pinkvin`.
5. Verify `hostname`, `pinkvin-welcome` and a new SSH login with the `|°>`
   prompt.

Options: `PINKVIN_HOSTNAME`, `PINKVIN_USER`, `PINKVIN_LOCALE`,
`PINKVIN_TZ`, `PINKVIN_EXTRA_USERS`. Dry run:
`sh pinkvin-0.5-debian-install.sh --dry-run`. The script is idempotent,
running it again duplicates nothing. It installs light CLI packages:
tmux, fzf, ripgrep, fd, bat, eza, zoxide, jq, git, rsync, age, oathtool,
lynx, w3m, neovim, htop, ncdu, fastfetch. Slovak locale and the
Europe/Bratislava time zone are defaults, both changeable through the
options above. Tailscale and Raspberry Pi Connect stay untouched if
present.

## Rules

- No GUI, not even optional. Never install X, Wayland or Electron.
- Shell only in 0.5, no menu. Do not promise a menu or the paused
  companion apps.
- Correct time and CA certificates are the foundation.
- Never publish, push or release anything in the owner's name without
  explicit approval.

## Links

- Project page, Slovak: https://kacmar.online/pinkvin
- Sibling project with GUI: https://kacmar.online/tucniak
- Manifest: pinkvin.json, summary: llms.txt
