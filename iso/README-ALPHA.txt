|> pinK.vin 0.4
=====================

ALPHA: moze obsahovat chyby. Zalohuj data. Testovane len vo virtualkach.
ALPHA: may contain bugs. Back up your data. Tested in VMs only.

Pure CLI Linux with no GUI, not even optional. A finished text desktop
for old computers and small virtual machines, based on Alpine Linux.
Slovak keyboard and diacritics from the first boot. LAN ethernet is the
primary network, wifi is the second option.

It is not a full replacement for the modern internet. It is proof that
an old computer can still go on the current net.

What this ISO does
------------------
- Live mode: boots to the text desktop in RAM, disk unchanged.
- Install mode: offline installer, no network needed. The target disk
  is erased completely. GRUB for BIOS and UEFI.
- First boot of the installed system: first-boot wizard, language,
  keyboard, time zone, LAN first, user and your own password.
  No default passwords anywhere in this image. Root is locked.
- Minimum: x86_64 with SSE2, 256 MB RAM, 4 GB disk. 512 MB comfortable.
- Real old hardware is not tested yet. VMs only. That is why alpha.

Write to USB: dd if=pinkvin-0.4-x86_64.iso of=/dev/sdX bs=4M status=progress
Verify the SHA256 from the release notes before writing.

Project page, Slovak: https://kacmar.online/pinkvin
GitHub: https://github.com/matusfm/pinkvin
