# pinK.vin 0.5 Debian base

pinK.vin 0.5 moves the base from Alpine to Debian for reliable boot on real
hardware. Sorry, i686 ends with this, Debian 13 dropped it as a full
architecture. This is alpha. The companion apps are paused and will be
re-released one by one, a viable base first.

Tested on live hardware: Raspberry Pi Zero 2 W only, including a reboot
and a second run of the script.

Download: [pinkvin-0.5-debian-install.sh](https://files.kacmar.online/pinkvin/pinkvin-0.5-debian-install.sh),
SHA256 `73ca3535e755759a97c0d7b51ade84230005afa2d777cdc1cc095df5107a57f2`
([.sha256](https://files.kacmar.online/pinkvin/pinkvin-0.5-debian-install.sh.sha256)).
The script in this directory, `pinkvin-debian-install.sh`, is the same file.

On a Raspberry Pi Zero 2 W nothing is reinstalled. Fresh Raspberry Pi OS Lite
64-bit boots reliably and pinK.vin is a layer on top:

1. Write Raspberry Pi OS Lite 64-bit with Raspberry Pi Imager, enable SSH,
   set Wi-Fi and a user.
2. Log in over SSH and copy `pinkvin-0.5-debian-install.sh` to the device.
3. Run `sudo sh pinkvin-0.5-debian-install.sh`.
4. If the `pinkvin` user was newly created, set its password:
   `sudo passwd pinkvin`.
5. Verify `hostname`, `pinkvin-welcome` and a new SSH login with the `|°>`
   prompt.

The script sets hostname `pinkvin`, user `pinkvin`, the `|°>` prompt, Slovak
locale, Europe/Bratislava time zone, fastfetch with the pending update count
and light CLI packages: tmux, fzf, ripgrep, fd, bat, eza, zoxide, jq, git,
rsync, age, oathtool, lynx, w3m, neovim, htop, ncdu, fastfetch. Boot,
network, SSH, Tailscale and Raspberry Pi Connect stay untouched. There is
no menu, shell only.

Options: `PINKVIN_HOSTNAME`, `PINKVIN_USER`, `PINKVIN_LOCALE`, `PINKVIN_TZ`,
`PINKVIN_EXTRA_USERS`. Dry run: `sh pinkvin-0.5-debian-install.sh --dry-run`.
The script is idempotent, running it again duplicates nothing.
