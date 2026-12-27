#!/bin/sh
# |> pinK.vin alpha ISO build i686 (Alpine x86, Pentium 4/M SSE2)
# Bezi ako root v Alpine kontajneri na optiplexe:
#   docker run --rm --privileged -v /srv/data/volumes/pinkvin-iso-i686:/work \
#     -v /srv/data/volumes/pinkvin-iso-i686/src:/src:ro alpine:3.25 sh /src/iso/build-iso-i686.sh
# Vstup /src: scripts/, config/, packages.txt, iso/
# Vystup /work/pinkvin-0.4-i686.iso + .sha256, BIOS hybrid
set -eu
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
SRC=${SRC:-/src}
WORK=${WORK:-/work}
ROOTFS=$WORK/rootfs
ISOTREE=$WORK/iso-tree
VERSION="${VERSION:-0.4}"
ISO_NAME="pinkvin-$VERSION-i686.iso"
ALPINE=v3.25
MIRROR=https://dl-cdn.alpinelinux.org/alpine

echo "== build nastroje v kontajneri"
cat > /etc/apk/repositories <<EOF
$MIRROR/$ALPINE/main
$MIRROR/$ALPINE/community
EOF
apk add --no-cache squashfs-tools xorriso grub grub-bios mtools \
  dosfstools cpio gzip rsync bash e2fsprogs util-linux kmod curl >/dev/null

echo "== rootfs z apk, offline zaklad pre ISO aj instalaciu"
rm -rf "$ROOTFS" "$ISOTREE"
mkdir -p "$ROOTFS/etc/apk/keys" "$WORK/keys"
KEYVER=$(apk search -e alpine-keys 2>/dev/null | sed 's/alpine-keys-//')
echo "alpine-keys $KEYVER pre x86"
curl -fsSL -o "$WORK/keys.apk" "$MIRROR/$ALPINE/main/x86/alpine-keys-$KEYVER.apk"
tar -xzf "$WORK/keys.apk" -C "$WORK/keys" 2>/dev/null || true
cp "$WORK"/keys/etc/apk/keys/*.rsa.pub "$ROOTFS/etc/apk/keys/"
cat > "$ROOTFS/etc/apk/repositories" <<EOF
$MIRROR/$ALPINE/main
$MIRROR/$ALPINE/community
EOF
PKGS=$(tr '\n' ' ' < "$SRC/packages.txt")
# shellcheck disable=SC2086
apk --arch x86 --root "$ROOTFS" --initdb --update-cache --no-progress --no-scripts add \
  alpine-base linux-lts grub grub-bios grub-efi efibootmgr quickjs \
  e2fsprogs dosfstools util-linux acpid squashfs-tools $PKGS

echo "== konfiguracia rootfs, ziadne hesla, root zamknuty"
echo pinkvin > "$ROOTFS/etc/hostname"
cat > "$ROOTFS/etc/hosts" <<'EOF'
127.0.0.1 localhost pinkvin
::1 localhost pinkvin
EOF
cat > "$ROOTFS/etc/network/interfaces" <<'EOF'
auto lo
iface lo inet loopback
EOF
# Live ISO nema ESP ani root disk, fsck pass 0, inak fsck.fat hlasi chybu.
cat > "$ROOTFS/etc/fstab" <<'EOF'
LABEL=pinkvin-root / ext4 defaults,noatime,noauto 0 0
LABEL=PINKVIN-EFI /boot/efi vfat defaults,noauto 0 0
EOF
mkdir -p "$ROOTFS/etc/conf.d"
printf 'fsck_abort_on_errors="NO"\n' > "$ROOTFS/etc/conf.d/fsck"
echo "pinK.vin $VERSION" > "$ROOTFS/etc/pinkvin-version"
cat > "$ROOTFS/etc/pinkvin-alpha" <<'EOF'
ALPHA: moze obsahovat chyby. Zalohuj data. Testovane len vo virtualkach.
ALPHA: may contain bugs. Back up your data. Tested in VMs only.
EOF
cat > "$ROOTFS/etc/motd" <<'EOF'
|> pinK.vin 0.4
ALPHA: moze obsahovat chyby. Zalohuj data. Testovane len vo virtualkach.
Len text. Ziadne GUI. Ani volitelne. LAN je primarna, wifi druha.
EOF
printf 'permit nopass pinkvin as root\n' > "$ROOTFS/etc/doas.conf"
chmod 600 "$ROOTFS/etc/doas.conf"
printf 'consolefont="Lat2-Terminus16.psfu.gz"\n' > "$ROOTFS/etc/conf.d/consolefont"
printf 'KEYMAP=/usr/share/bkeymaps/sk/sk.bmap.gz\n' > "$ROOTFS/etc/conf.d/loadkmap"
mkdir -p "$ROOTFS/etc/chrony"
grep -q '^bindcmdaddress' "$ROOTFS/etc/chrony/chrony.conf" 2>/dev/null || \
  printf '\ncmdport 323\nbindcmdaddress 127.0.0.1\ncmdallow 127.0.0.1\n' >> "$ROOTFS/etc/chrony/chrony.conf"
# sshd: heslo az po sprievodcovi, root nikdy, ziadne host kluce v obraze
sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication yes/' "$ROOTFS/etc/ssh/sshd_config" || true
grep -q '^PasswordAuthentication' "$ROOTFS/etc/ssh/sshd_config" || echo 'PasswordAuthentication yes' >> "$ROOTFS/etc/ssh/sshd_config"
sed -i 's/^#\?PermitRootLogin.*/PermitRootLogin no/' "$ROOTFS/etc/ssh/sshd_config" || true
grep -q '^PermitRootLogin' "$ROOTFS/etc/ssh/sshd_config" || echo 'PermitRootLogin no' >> "$ROOTFS/etc/ssh/sshd_config"
rm -f "$ROOTFS"/etc/ssh/ssh_host_*_key "$ROOTFS"/etc/ssh/ssh_host_*_key.pub
# moduly pre stary hardver, linux-lts ma RTL8139 aj NE2000
cat >> "$ROOTFS/etc/modules" <<'EOF'
loop
overlay
squashfs
e1000
e1000e
8139cp
8139too
ne2k-pci
virtio-net
EOF
# autologin len do sprievodcu, firstboot ho potom vypne
sed -i 's|^#\?tty1::respawn:.*|tty1::respawn:/bin/login -f pinkvin|' "$ROOTFS/etc/inittab"
sed -i 's|^#\?ttyS0::respawn:.*|ttyS0::respawn:/bin/login -f pinkvin|' "$ROOTFS/etc/inittab"
grep -q '^ttyS0::' "$ROOTFS/etc/inittab" || echo 'ttyS0::respawn:/bin/login -f pinkvin' >> "$ROOTFS/etc/inittab"

mkdir -p "$ROOTFS/etc/profile.d" "$ROOTFS/usr/local/bin" "$ROOTFS/etc/local.d"
cp "$SRC/config/profile" "$ROOTFS/etc/profile.d/pinkvin.sh"
chmod 644 "$ROOTFS/etc/profile.d/pinkvin.sh"
cp "$SRC"/scripts/* "$ROOTFS/usr/local/bin/"
cp "$SRC/iso/pinkvin-install" "$ROOTFS/usr/local/bin/pinkvin-install"
chmod 755 "$ROOTFS"/usr/local/bin/pinkvin-* "$ROOTFS/usr/local/bin/apky-text"
cp "$SRC/iso/pinkvin-firstboot.start" "$ROOTFS/etc/local.d/pinkvin-firstboot.start"
chmod 755 "$ROOTFS/etc/local.d/pinkvin-firstboot.start"

HOME_DIR="$ROOTFS/home/pinkvin"
mkdir -p "$HOME_DIR/.config/fastfetch" "$HOME_DIR/.config/chawan" \
  "$HOME_DIR/.config/newsboat" "$HOME_DIR/.config/pinkvin" "$HOME_DIR/.config/weechat"
cp "$SRC/config/dot-profile" "$HOME_DIR/.profile"
cp "$SRC/config/tmux.conf" "$HOME_DIR/.tmux.conf"
mkdir -p "$ROOTFS/usr/share/pinkvin"
cp "$SRC/config/apky-catalog.json" "$ROOTFS/usr/share/pinkvin/apky-catalog.json"
chmod 644 "$ROOTFS/usr/share/pinkvin/apky-catalog.json"
# pinK.stuff prvotne verzie schvalene 2026-12-27: pinK.chat s PNKX,
# K.al, fmK.o, podK.ast a muziK.a. Len Python 3 standardna kniznica.
for app in pinkchat kal fmko podkast muzika; do
  mkdir -p "$ROOTFS/usr/share/pinkvin/$app"
  cp "$SRC/pink-stuff/$app/$app.py" "$ROOTFS/usr/share/pinkvin/$app/"
  cp "$SRC/pink-stuff/$app/README.md" "$ROOTFS/usr/share/pinkvin/$app/"
  cp "$SRC/pink-stuff/$app/$app" "$ROOTFS/usr/local/bin/$app"
  chmod 755 "$ROOTFS/usr/local/bin/$app"
done
mkdir -p "$ROOTFS/usr/share/pinkvin/pinkchat/pnkx"
cp "$SRC/pink-stuff/pinkchat/pnkx/pnkx.py" "$SRC/pink-stuff/pinkchat/pnkx/PNKX.md" "$ROOTFS/usr/share/pinkvin/pinkchat/pnkx/"
cp "$SRC/pink-stuff/pinkchat/pnkx/pnkx" "$ROOTFS/usr/local/bin/pnkx"
chmod 755 "$ROOTFS/usr/local/bin/pnkx"
cp "$SRC/pink-stuff/fmko/stations.example" "$ROOTFS/usr/share/pinkvin/fmko/"
cp "$SRC/pink-stuff/kal/sources.example" "$SRC/pink-stuff/kal/example.ics" "$ROOTFS/usr/share/pinkvin/kal/"
cp "$SRC/pink-stuff/podkast/subscriptions.example" "$ROOTFS/usr/share/pinkvin/podkast/"
cp "$SRC/pink-stuff/pinkchat/contacts.example" "$ROOTFS/usr/share/pinkvin/pinkchat/"
chmod -R a+rX "$ROOTFS/usr/share/pinkvin"
cp "$SRC/config/fastfetch-logo.txt" "$HOME_DIR/.config/fastfetch/logo.txt"
cp "$SRC/config/fastfetch-config.jsonc" "$HOME_DIR/.config/fastfetch/config.jsonc"
cp "$SRC/config/chawan.toml" "$HOME_DIR/.config/chawan/config.toml"
cp "$SRC/config/newsboat-config" "$HOME_DIR/.config/newsboat/config"
cp "$SRC/config/newsboat-urls" "$HOME_DIR/.config/newsboat/urls"
cp "$SRC/config/neomuttrc-template" "$HOME_DIR/.config/pinkvin/neomuttrc-template"
cp "$SRC/config/weechat-readme.txt" "$HOME_DIR/.config/pinkvin/weechat-readme.txt"
cat > "$HOME_DIR/.config/weechat/irc.conf" <<'EOF'
[server]
kacmar.addresses = "irc.kacmar.online/6697"
kacmar.ssl = on
kacmar.autoconnect = off
kacmar.autojoin = "#tucniak"
libera.addresses = "irc.libera.chat/6697"
libera.ssl = on
libera.autoconnect = off
libera.autojoin = "#tucniak"
EOF

cp /etc/resolv.conf "$ROOTFS/etc/resolv.conf" || true
mkdir -p "$ROOTFS/dev"
for n in "null c 1 3" "zero c 1 5" "random c 1 8" "urandom c 1 9" "tty c 5 0"; do
  set -- $n; mknod -m 666 "$ROOTFS/dev/$1" "$2" "$3" "$4" 2>/dev/null || true
done
mknod -m 600 "$ROOTFS/dev/console" c 5 1 2>/dev/null || true

echo "== no-scripts doplnky: busybox symlinky, systemovi pouzivatelia"
for a in $(busybox --list); do
  [ -e "$ROOTFS/bin/$a" ] || [ -L "$ROOTFS/bin/$a" ] || ln -s /bin/busybox "$ROOTFS/bin/$a"
  [ -e "$ROOTFS/sbin/$a" ] || [ -L "$ROOTFS/sbin/$a" ] || ln -s /bin/busybox "$ROOTFS/sbin/$a"
done
for line in \
  'chrony:x:100:101:chrony:/dev/null:/sbin/nologin' \
  'dhcpcd:x:101:102:dhcpcd:/var/lib/dhcpcd:/sbin/nologin' \
  'tailscale:x:102:103:tailscale:/var/lib/tailscale:/sbin/nologin' \
  'wpa_supplicant:x:103:104:wpa_supplicant user:/var/empty:/sbin/nologin'; do
  u=$(echo "$line" | cut -d: -f1)
  grep -q "^$u:" "$ROOTFS/etc/passwd" || echo "$line" >> "$ROOTFS/etc/passwd"
  grep -q "^$u:" "$ROOTFS/etc/shadow" || echo "$u:!::0:::::" >> "$ROOTFS/etc/shadow"
done
for line in 'chrony:x:101:chrony' 'dhcpcd:x:102:dhcpcd' 'tailscale:x:103:tailscale' 'wpa_supplicant:x:104:wpa_supplicant'; do
  g=$(echo "$line" | cut -d: -f1)
  grep -q "^$g:" "$ROOTFS/etc/group" || echo "$line" >> "$ROOTFS/etc/group"
done
mkdir -p "$ROOTFS/var/lib/dhcpcd" "$ROOTFS/var/lib/tailscale" "$ROOTFS/var/lib/chrony" "$ROOTFS/var/log"
chown 101:102 "$ROOTFS/var/lib/dhcpcd"; chown 102:103 "$ROOTFS/var/lib/tailscale"; chown 100:101 "$ROOTFS/var/lib/chrony"
ls -la "$ROOTFS/sbin/init" "$ROOTFS/bin/sh"
ls "$ROOTFS/usr/lib/grub/"

echo "== chroot: pouzivatel bez hesla, sluzby, initramfs"
chroot "$ROOTFS" /bin/sh -e <<'EOS'
adduser -D -s /bin/bash -G wheel pinkvin
addgroup pinkvin audio; addgroup pinkvin video; addgroup pinkvin input
passwd -l pinkvin >/dev/null 2>&1 || true
passwd -l root >/dev/null 2>&1 || true
setup-timezone -z Europe/Bratislava || true
rc-update add devfs sysinit
rc-update add dmesg sysinit
rc-update add mdev sysinit || true
rc-update add hwdrivers sysinit || true
rc-update add modules boot || true
rc-update add sysctl boot || true
rc-update add hostname boot
rc-update add bootmisc boot || true
rc-update add syslog boot || true
rc-update add consolefont boot || true
rc-update add loadkmap boot || true
rc-update add networking boot || true
rc-update add urandom boot || true
rc-update add dhcpcd default
rc-update add sshd default
rc-update add chronyd default
rc-update add acpid default || true
rc-update add local default || true
rc-update add mount-ro shutdown || true
rc-update add killprocs shutdown || true
rc-update add savecache shutdown || true
mkdir -p /var/empty
chown root:root /var/empty; chmod 755 /var/empty
chown -R 1000:10 /home/pinkvin
# initramfs so sirokymi ovladacmi, linux-lts
echo "mkinitfs.conf pred: $(cat /etc/mkinitfs/mkinitfs.conf 2>/dev/null)"
sed -i 's/^features=.*/features="ata base cdrom ext4 ide scsi squashfs usb virtio"/' \
  /etc/mkinitfs/mkinitfs.conf || \
  echo 'features="ata base cdrom ext4 ide scsi squashfs usb virtio"' >> /etc/mkinitfs/mkinitfs.conf
KVER=$(ls /lib/modules | head -1)
echo "kernel $KVER"
mkinitfs "$KVER"
ls -lh /boot/
EOS
rm -f "$ROOTFS/etc/resolv.conf"
rm -rf "$ROOTFS/var/cache/apk"/* "$ROOTFS/root/.cache" "$ROOTFS/home/pinkvin/.cache" 2>/dev/null || true

echo "== initramfs: nahrad init nasim, dopln chybajuce moduly"
KVER=$(ls "$ROOTFS/lib/modules" | head -1)
INITRD=$WORK/initrd
rm -rf "$INITRD"; mkdir -p "$INITRD"
(cd "$INITRD" && gzip -dc "$ROOTFS/boot/initramfs-lts" | cpio -idm --quiet)
echo "initrd bin: $(ls "$INITRD/bin" "$INITRD/sbin" 2>/dev/null | tr '\n' ' ' | cut -c1-300)"
for mod in overlay isofs sr-mod loop squashfs ext4 sd-mod usb-storage ahci ata-piix virtio-blk nvme e1000 8139too ne2k-pci; do
  if ! find "$INITRD/lib/modules" -name "$mod.ko*" | grep -q .; then
    f=$(find "$ROOTFS/lib/modules/$KVER" -name "$mod.ko*" | head -1)
    if [ -n "$f" ]; then
      rel=${f#"$ROOTFS"}
      mkdir -p "$INITRD$(dirname "$rel")"
      cp "$f" "$INITRD$rel"
      echo "doplneny modul $mod"
    else
      echo "POZOR modul $mod nie je ani v rootfs"
    fi
  fi
done
depmod -b "$INITRD" "$KVER" 2>/dev/null || echo "depmod preskoceny"
cp "$SRC/iso/pinkvin-init" "$INITRD/init"
chmod 755 "$INITRD/init"
(cd "$INITRD" && find . | cpio -o -H newc --quiet | gzip -9 > "$ROOTFS/boot/initramfs-lts")
ls -lh "$ROOTFS/boot/vmlinuz-lts" "$ROOTFS/boot/initramfs-lts"

echo "== squashfs rootfs"
mkdir -p "$ISOTREE/boot/grub" "$ISOTREE/pinkvin"
mksquashfs "$ROOTFS" "$ISOTREE/pinkvin/rootfs.squashfs" \
  -comp xz -b 1M -noappend -no-progress \
  -wildcards -e 'proc/*' 'sys/*' 'dev/*' 'run/*' 'tmp/*' 'media/cdrom/*' \
  'var/cache/apk/*' 'root/.cache' 'home/pinkvin/.cache'
cp "$ROOTFS/boot/vmlinuz-lts" "$ISOTREE/boot/vmlinuz-lts"
cp "$ROOTFS/boot/initramfs-lts" "$ISOTREE/boot/initramfs-lts"
cp "$SRC/iso/grub.cfg" "$ISOTREE/boot/grub/grub.cfg"
cp "$SRC/iso/README-ALPHA.txt" "$ISOTREE/README-ALPHA.txt"
cp "$SRC/packages.txt" "$ISOTREE/pinkvin/packages.txt"

echo "== ISO cez grub-mkrescue, BIOS hybrid (i686, stare PC)"
grub-mkrescue -o "$WORK/$ISO_NAME" "$ISOTREE" -- -volid PINKVIN_ALPHA
cd "$WORK"
sha256sum "$ISO_NAME" > "$ISO_NAME.sha256"
ls -lh "$ISO_NAME"
cat "$ISO_NAME.sha256"
echo "rootfs velkost: $(du -sh "$ROOTFS" | cut -f1)"
echo "HOTOVO $ISO_NAME"
