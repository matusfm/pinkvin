#!/bin/sh
# |> pinK.vin alpha ISO build aarch64 / riscv64, UEFI
# Bezi ako root v Alpine x86_64 kontajneri na optiplexe:
#   docker run --rm --privileged -v /srv/data/volumes/pinkvin-iso-arch:/work \
#     -v /srv/data/volumes/pinkvin-iso-arch/src:/src:ro alpine:3.25 \
#     sh /src/iso/build-iso-arch.sh aarch64
# Vstup /src: scripts/, config/, packages.txt, iso/
# Vystup /work/pinkvin-0.4-<arch>.iso + .sha256, UEFI ISO
# Cudzia architektura: apk --no-scripts, konfiguracia bez chrootu,
# rucny initramfs z busyboxu a modulov rootfs (ako arch-tests).
set -eu
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
ARCH=$1
SRC=${SRC:-/src}
WORK=${WORK:-/work}
OUT=$WORK/$ARCH
ROOTFS=$OUT/rootfs
ISOTREE=$OUT/iso-tree
VERSION="${VERSION:-0.4}"
ISO_NAME="pinkvin-$VERSION-$ARCH.iso"
ALPINE=v3.25
MIRROR=https://dl-cdn.alpinelinux.org/alpine
case "$ARCH" in
  aarch64) SERIAL=ttyAMA0; GRUBDIR=arm64-efi; EXTRA="grub grub-efi efibootmgr" ;;
  riscv64) SERIAL=ttyS0; GRUBDIR=riscv64-efi; EXTRA="grub grub-efi efibootmgr quickjs" ;;
  *) echo "neznama architektura $ARCH"; exit 1 ;;
esac
mkdir -p "$OUT"
START=$(date +%s)

echo "== build nastroje v kontajneri"
printf '%s\n%s\n' "$MIRROR/$ALPINE/main" "$MIRROR/$ALPINE/community" > /etc/apk/repositories
apk add --no-cache squashfs-tools xorriso grub grub-efi mtools \
  dosfstools cpio gzip rsync bash e2fsprogs util-linux kmod curl python3 >/dev/null

echo "== rootfs z apk --arch $ARCH --no-scripts"
rm -rf "$ROOTFS" "$ISOTREE" "$OUT/keys"
mkdir -p "$ROOTFS/etc/apk/keys" "$OUT/keys"
KEYVER=$(apk search -e alpine-keys 2>/dev/null | sed 's/alpine-keys-//')
echo "alpine-keys $KEYVER pre $ARCH"
curl -fsSL -o "$OUT/keys.apk" "$MIRROR/$ALPINE/main/$ARCH/alpine-keys-$KEYVER.apk"
tar -xzf "$OUT/keys.apk" -C "$OUT/keys" 2>/dev/null || true
cp "$OUT"/keys/etc/apk/keys/*.rsa.pub "$ROOTFS/etc/apk/keys/"
printf '%s\n%s\n' "$MIRROR/$ALPINE/main" "$MIRROR/$ALPINE/community" > "$ROOTFS/etc/apk/repositories"
PKGS=$(tr '\n' ' ' < "$SRC/packages.txt")
# shellcheck disable=SC2086
apk --arch "$ARCH" --root "$ROOTFS" --initdb --update-cache --no-progress --no-scripts add \
  alpine-base linux-lts $EXTRA \
  e2fsprogs dosfstools util-linux acpid squashfs-tools $PKGS

echo "== konfiguracia rootfs bez chrootu, ziadne hesla, root zamknuty"
echo pinkvin > "$ROOTFS/etc/hostname"
printf '127.0.0.1 localhost pinkvin\n::1 localhost pinkvin\n' > "$ROOTFS/etc/hosts"
printf 'auto lo\niface lo inet loopback\n' > "$ROOTFS/etc/network/interfaces"
cat > "$ROOTFS/etc/fstab" <<'EOF'
LABEL=pinkvin-root / ext4 defaults,noatime,noauto 0 0
LABEL=PINKVIN-EFI /boot/efi vfat defaults,noauto 0 0
EOF
# Live ISO nema ESP ani root disk z fstab, fsck by abortoval OpenRC
# a nenabehli by sietove sluzby. Instalator pise vlastny fstab s passno.
sed -i 's/^fsck_abort_on_errors=.*/fsck_abort_on_errors="NO"/' \
  "$ROOTFS/etc/conf.d/fsck" 2>/dev/null || true
# Pomalý hardvér a emulácia: služba pri vypínaní nesmie visieť 90 s.
sed -i 's/^#rc_timeout_stopsec=.*/rc_timeout_stopsec="15"/' \
  "$ROOTFS/etc/rc.conf" 2>/dev/null || true
grep -q '^rc_timeout_stopsec=' "$ROOTFS/etc/rc.conf" || \
  echo 'rc_timeout_stopsec="15"' >> "$ROOTFS/etc/rc.conf"
# sshd sa na aarch64 v emulacii nechce zastavit cez start-stop-daemon,
# vlastny stop ho ukonci priamo podla pidfile.
cat >> "$ROOTFS/etc/conf.d/sshd" <<'EOF'

retry="TERM/5/KILL/5"
stop() {
	ebegin "Stopping sshd"
	if [ -f /run/sshd.pid ]; then
		kill "$(cat /run/sshd.pid)" 2>/dev/null
		sleep 1
		kill -9 "$(cat /run/sshd.pid)" 2>/dev/null
	fi
	eend 0
}
EOF
# Dalsi NTP zdroj pre pripad, ze pool DNS pri starte siete zlyha.
grep -q 'time.cloudflare.com' "$ROOTFS/etc/chrony/chrony.conf" || \
  echo 'server time.cloudflare.com iburst' >> "$ROOTFS/etc/chrony/chrony.conf"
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
# Bez RTC moze byt cas 1970 a TLS padne, chrony smie skocit aj po starte siete.
sed -i 's/^makestep .*/makestep 1.0 -1/' "$ROOTFS/etc/chrony/chrony.conf" || true
grep -q '^makestep' "$ROOTFS/etc/chrony/chrony.conf" || \
  echo 'makestep 1.0 -1' >> "$ROOTFS/etc/chrony/chrony.conf"
sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication yes/' "$ROOTFS/etc/ssh/sshd_config" || true
grep -q '^PasswordAuthentication' "$ROOTFS/etc/ssh/sshd_config" || echo 'PasswordAuthentication yes' >> "$ROOTFS/etc/ssh/sshd_config"
sed -i 's/^#\?PermitRootLogin.*/PermitRootLogin no/' "$ROOTFS/etc/ssh/sshd_config" || true
grep -q '^PermitRootLogin' "$ROOTFS/etc/ssh/sshd_config" || echo 'PermitRootLogin no' >> "$ROOTFS/etc/ssh/sshd_config"
rm -f "$ROOTFS"/etc/ssh/ssh_host_*_key "$ROOTFS"/etc/ssh/ssh_host_*_key.pub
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
virtio-blk
EOF
# autologin len do sprievodcu na tty1 aj seriovej konzole, firstboot ho vypne
sed -i 's|^#\?tty1::respawn:.*|tty1::respawn:/bin/login -f pinkvin|' "$ROOTFS/etc/inittab"
grep -q '^tty1::' "$ROOTFS/etc/inittab" || echo 'tty1::respawn:/bin/login -f pinkvin' >> "$ROOTFS/etc/inittab"
sed -i "s|^#\?$SERIAL::respawn:.*|$SERIAL::respawn:/bin/login -f pinkvin|" "$ROOTFS/etc/inittab"
grep -q "^$SERIAL::" "$ROOTFS/etc/inittab" || echo "$SERIAL::respawn:/bin/login -f pinkvin" >> "$ROOTFS/etc/inittab"
grep -E '^(tty1|ttyS0|ttyAMA0)::' "$ROOTFS/etc/inittab"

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

echo "== no-scripts doplnky: busybox symlinky, pouzivatelia, sluzby"
for a in $(busybox --list); do
  [ -e "$ROOTFS/bin/$a" ] || [ -L "$ROOTFS/bin/$a" ] || ln -s /bin/busybox "$ROOTFS/bin/$a"
  [ -e "$ROOTFS/sbin/$a" ] || [ -L "$ROOTFS/sbin/$a" ] || ln -s /bin/busybox "$ROOTFS/sbin/$a"
done
ls -la "$ROOTFS/sbin/init" "$ROOTFS/bin/sh"
ls "$ROOTFS/usr/lib/grub/"
for line in \
  'chrony:x:100:101:chrony:/dev/null:/sbin/nologin' \
  'dhcpcd:x:101:102:dhcpcd:/var/lib/dhcpcd:/sbin/nologin' \
  'tailscale:x:102:103:tailscale:/var/lib/tailscale:/sbin/nologin' \
  'wpa_supplicant:x:103:104:wpa_supplicant user:/var/empty:/sbin/nologin' \
  'pinkvin:x:1000:1000:pinkvin:/home/pinkvin:/bin/bash'; do
  u=$(echo "$line" | cut -d: -f1)
  grep -q "^$u:" "$ROOTFS/etc/passwd" || echo "$line" >> "$ROOTFS/etc/passwd"
done
for line in \
  'chrony:!::0:::::' 'dhcpcd:!::0:::::' 'tailscale:!::0:::::' \
  'wpa_supplicant:!::0:::::' 'pinkvin:!::0:::::'; do
  u=$(echo "$line" | cut -d: -f1)
  grep -q "^$u:" "$ROOTFS/etc/shadow" || echo "$line" >> "$ROOTFS/etc/shadow"
done
sed -i 's|^root:[^:]*:|root:!:|' "$ROOTFS/etc/shadow" || true
for line in 'chrony:x:101:chrony' 'dhcpcd:x:102:dhcpcd' 'tailscale:x:103:tailscale' \
  'wpa_supplicant:x:104:wpa_supplicant' 'pinkvin:x:1000:'; do
  g=$(echo "$line" | cut -d: -f1)
  grep -q "^$g:" "$ROOTFS/etc/group" || echo "$line" >> "$ROOTFS/etc/group"
done
for g in wheel audio video input; do
  if grep -q "^$g:" "$ROOTFS/etc/group"; then
    sed -i "s|^$g:\([^:]*\):\([^:]*\):\(.*\)|$g:\1:\2:\3,pinkvin|" "$ROOTFS/etc/group"
    sed -i 's|:\,pinkvin|:pinkvin|' "$ROOTFS/etc/group"
  fi
done
ln -sf /usr/share/zoneinfo/Europe/Bratislava "$ROOTFS/etc/localtime"
echo Europe/Bratislava > "$ROOTFS/etc/timezone"
for s in devfs dmesg mdev hwdrivers; do
  mkdir -p "$ROOTFS/etc/runlevels/sysinit"; ln -sf "/etc/init.d/$s" "$ROOTFS/etc/runlevels/sysinit/$s"
done
for s in modules sysctl hostname bootmisc syslog consolefont loadkmap networking urandom; do
  mkdir -p "$ROOTFS/etc/runlevels/boot"
  [ -e "$ROOTFS/etc/init.d/$s" ] && ln -sf "/etc/init.d/$s" "$ROOTFS/etc/runlevels/boot/$s"
done
for s in dhcpcd sshd chronyd acpid local; do
  mkdir -p "$ROOTFS/etc/runlevels/default"
  [ -e "$ROOTFS/etc/init.d/$s" ] && ln -sf "/etc/init.d/$s" "$ROOTFS/etc/runlevels/default/$s"
done
for s in mount-ro killprocs savecache; do
  mkdir -p "$ROOTFS/etc/runlevels/shutdown"
  [ -e "$ROOTFS/etc/init.d/$s" ] && ln -sf "/etc/init.d/$s" "$ROOTFS/etc/runlevels/shutdown/$s"
done
mkdir -p "$ROOTFS/var/empty" "$ROOTFS/var/lib/dhcpcd" "$ROOTFS/var/lib/tailscale" \
  "$ROOTFS/var/lib/chrony" "$ROOTFS/var/log" "$ROOTFS/proc" "$ROOTFS/sys" \
  "$ROOTFS/run" "$ROOTFS/tmp" "$ROOTFS/dev" "$ROOTFS/media/cdrom"
chown root:root "$ROOTFS/var/empty"; chmod 755 "$ROOTFS/var/empty"
chown 101:102 "$ROOTFS/var/lib/dhcpcd"
chown 102:103 "$ROOTFS/var/lib/tailscale"
chown 100:101 "$ROOTFS/var/lib/chrony"
chmod 1777 "$ROOTFS/tmp"
chown -R 1000:1000 "$HOME_DIR"
for n in "null c 1 3" "zero c 1 5" "random c 1 8" "urandom c 1 9" "tty c 5 0"; do
  set -- $n; mknod -m 666 "$ROOTFS/dev/$1" "$2" "$3" "$4" 2>/dev/null || true
done
mknod -m 600 "$ROOTFS/dev/console" c 5 1 2>/dev/null || true
rm -rf "$ROOTFS/var/cache/apk"/* "$ROOTFS/root/.cache" "$HOME_DIR/.cache" 2>/dev/null || true

echo "== initramfs rucne: busybox, musl, moduly, pinkvin-init"
KVER=$(ls "$ROOTFS/lib/modules" | head -1); echo "kernel $KVER"
INITRD=$OUT/initrd; rm -rf "$INITRD"
mkdir -p "$INITRD/bin" "$INITRD/sbin" "$INITRD/lib" "$INITRD/proc" "$INITRD/sys" \
  "$INITRD/dev" "$INITRD/media" "$INITRD/lower" "$INITRD/overlay" "$INITRD/newroot"
cp "$ROOTFS/bin/busybox" "$INITRD/bin/busybox"
ln -s busybox "$INITRD/bin/sh"
ln -s ../bin/busybox "$INITRD/sbin/init"
for l in "$ROOTFS"/lib/ld-musl-*.so.1 "$ROOTFS"/lib/libc.musl-*.so.1; do
  [ -e "$l" ] && cp -a "$l" "$INITRD/lib/"
done
ls "$INITRD/lib"
python3 - "$ROOTFS" "$INITRD" "$KVER" <<'PYEOF'
import os, shutil, sys
rootfs, initrd, kver = sys.argv[1], sys.argv[2], sys.argv[3]
moddir = os.path.join(rootfs, "lib/modules", kver)
dep = {}
with open(os.path.join(moddir, "modules.dep")) as f:
    for line in f:
        if ":" not in line: continue
        mod, deps = line.split(":", 1)
        dep[mod.strip()] = deps.split()
want = ["virtio","virtio_ring","virtio_pci","virtio_mmio","virtio_blk","virtio_scsi","virtio_net",
 "net_failover","failover","ext4","jbd2","mbcache","crc16","libcrc32c","sd_mod","sr_mod","cdrom",
 "scsi_mod","scsi_common","e1000","e1000e","8139too","8139cp","mii","ne2k_pci","overlay","squashfs",
 "loop","isofs","usb_storage","uas","xhci_pci","xhci_hcd","ehci_pci","ehci_hcd","uhci_hcd","ohci_pci",
 "ohci_hcd","usbcore","usb_common","hid","hid_generic","usbhid","nvme","nvme_core","t10_pi",
 "mmc_core","mmc_block","sdhci","sdhci_pci","vfat","fat","nls_cp437","nls_ascii","nls_iso8859_1",
 "rtc_efi","rtc_pl031","efivarfs","ahci","libata","libahci","ata_piix","ata_generic","pata_acpi"]
by_name = {}
for p in dep:
    base = os.path.basename(p)
    for suf in (".ko.gz",".ko.xz",".ko.zst",".ko"):
        if base.endswith(suf): base = base[:-len(suf)]
    by_name[base.replace("-","_")] = p
    by_name[base] = p
todo, missing = [], []
for n in want:
    p = by_name.get(n) or by_name.get(n.replace("_","-"))
    if p: todo.append(p)
    else: missing.append(n)
print("moduly chybajuce v jadre (mozu byt builtin):", " ".join(missing))
seen = set()
while todo:
    p = todo.pop()
    if p in seen: continue
    seen.add(p)
    todo.extend(dep.get(p, []))
for p in seen:
    src = os.path.join(moddir, p)
    dst = os.path.join(initrd, "lib/modules", kver, p)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
for meta in ("modules.dep","modules.alias","modules.symbols","modules.builtin",
             "modules.builtin.modinfo","modules.order","modules.devname","modules.softdep"):
    src = os.path.join(moddir, meta)
    if os.path.exists(src):
        dst = os.path.join(initrd, "lib/modules", kver, meta)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
print("modulov v initramfs:", len(seen))
PYEOF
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
cat > "$ISOTREE/boot/grub/grub.cfg" <<EOF
set timeout=10
set default=0

echo "|> pinK.vin 0.4 $ARCH"
echo "ALPHA: moze obsahovat chyby. Zalohuj data. Testovane len vo virtualkach."
echo "ALPHA: may contain bugs. Back up your data. Tested in VMs only."
echo "Len text. Ziadne GUI. Ani volitelne. LAN je primarna, wifi druha."

menuentry "pinK.vin 0.4 live, vyskusat bez instalacie" {
  linux /boot/vmlinuz-lts pinkvin.live=1 console=tty0 console=$SERIAL,115200 loglevel=3
  initrd /boot/initramfs-lts
}

menuentry "pinK.vin 0.4 instalovat na disk, offline, ciel sa zmaze" {
  linux /boot/vmlinuz-lts pinkvin.live=1 pinkvin.install=1 console=tty0 console=$SERIAL,115200 loglevel=3
  initrd /boot/initramfs-lts
}

menuentry "pinK.vin 0.4 live, podrobny boot log" {
  linux /boot/vmlinuz-lts pinkvin.live=1 console=tty0 console=$SERIAL,115200 loglevel=7
  initrd /boot/initramfs-lts
}
EOF
cp "$SRC/iso/README-ALPHA.txt" "$ISOTREE/README-ALPHA.txt"
cp "$SRC/packages.txt" "$ISOTREE/pinkvin/packages.txt"

echo "== ISO cez grub-mkrescue, UEFI $GRUBDIR"
grub-mkrescue --directory="$ROOTFS/usr/lib/grub/$GRUBDIR" \
  -o "$OUT/$ISO_NAME" "$ISOTREE" -- -volid PINKVIN_ALPHA
cd "$OUT"
sha256sum "$ISO_NAME" > "$ISO_NAME.sha256"
ls -lh "$ISO_NAME"
cat "$ISO_NAME.sha256"
END=$(date +%s)
{
  echo "arch=$ARCH kernel=$KVER"
  echo "build_sekund=$((END-START))"
  echo "iso_bajtov=$(stat -c %s "$ISO_NAME")"
  echo "rootfs_bajtov=$(du -sb "$ROOTFS" | cut -f1)"
  echo "squashfs_bajtov=$(stat -c %s "$ISOTREE/pinkvin/rootfs.squashfs")"
  echo "initramfs_bajtov=$(stat -c %s "$ROOTFS/boot/initramfs-lts")"
  echo "balickov=$(grep -c '^P:' "$ROOTFS/lib/apk/db/installed" 2>/dev/null || echo ?)"
  sha256sum "$ISO_NAME"
} | tee "$OUT/build-vysledok.txt"
echo "HOTOVO $ISO_NAME"
