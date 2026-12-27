#!/usr/bin/env python3
# |> pinK.vin alpha ISO testy cez seriovu konzolu QEMU
# 1. BIOS 512 MB: live boot, offline instalacia na vda, reboot, sprievodca,
#    reboot, prihlasenie heslom, kontroly
# 2. BIOS 256 MB: live boot
# 3. UEFI 512 MB: live boot
import os, socket, subprocess, sys, time

BASE = "/srv/data/volumes/pinkvin-iso"
ISO = f"{BASE}/pinkvin-0.3-x86_64.iso"
DISK = f"{BASE}/test-disk.qcow2"
PASSWORD = "alphatest123"
results = []

def log(msg):
    print(msg, flush=True)

class VM:
    def __init__(self, name, args):
        self.name = name
        self.sock_path = f"{BASE}/test-{name}.sock"
        self.log_path = f"{BASE}/test-{name}.log"
        for p in (self.sock_path,):
            try: os.unlink(p)
            except FileNotFoundError: pass
        cmd = ["qemu-system-x86_64", "-name", f"pinkvin-iso-test-{name}",
               "-machine", "q35,accel=kvm:tcg", "-cpu", "host" if os.access("/dev/kvm", os.W_OK) else "qemu64",
               "-display", "none", "-vga", "std",
               "-serial", f"unix:{self.sock_path},server,nowait",
               "-monitor", "none",
               "-nic", "user,model=e1000",
               "-rtc", "base=utc"] + args
        log(f"[{name}] start: {' '.join(cmd)}")
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.buf = b""
        self.logf = open(self.log_path, "wb")
        for _ in range(50):
            if os.path.exists(self.sock_path):
                break
            time.sleep(0.2)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(self.sock_path)
        self.sock.settimeout(1.0)

    def read_until(self, patterns, timeout=180):
        if isinstance(patterns, str):
            patterns = [patterns]
        deadline = time.time() + timeout
        while time.time() < deadline:
            text = self.buf.decode("utf-8", "replace")
            for p in patterns:
                if p in text:
                    idx = text.index(p) + len(p)
                    self.buf = text[idx:].encode()
                    return p
            try:
                data = self.sock.recv(65536)
                if data:
                    self.buf += data
                    self.logf.write(data); self.logf.flush()
            except socket.timeout:
                pass
            if self.proc.poll() is not None:
                raise RuntimeError(f"[{self.name}] QEMU skoncil, hladal som {patterns}")
        raise TimeoutError(f"[{self.name}] timeout {timeout}s, hladal som {patterns}, koniec logu: "
                           + self.buf.decode('utf-8','replace')[-800:])

    def send(self, line=""):
        self.sock.sendall((line + "\n").encode())
        time.sleep(0.3)

    def send_raw(self, data):
        self.sock.sendall(data)
        time.sleep(0.5)

    def stop(self):
        try:
            self.sock.close()
        except Exception:
            pass
        if self.proc.poll() is None:
            self.proc.terminate()
            try: self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired: self.proc.kill()
        self.logf.close()

def check(name, ok, detail=""):
    results.append((name, ok, detail))
    log(f"{'PASS' if ok else 'FAIL'}: {name} {detail}")

def exit_menu(vm):
    # fzf menu: Esc ukonci menu, ostane bash v tmuxe
    for _ in range(3):
        vm.send_raw(b"\x03")  # Ctrl-C ukonci fzf menu
        time.sleep(2)
        vm.send("echo PINKVIN_SHELL_''OK")
        try:
            vm.read_until("PINKVIN_SHELL_OK", 15)
            return
        except TimeoutError:
            continue
    raise TimeoutError("menu sa nepodarilo ukoncit cez Esc")

def test_install_bios512():
    name = "bios512-install"
    if os.path.exists(DISK):
        os.unlink(DISK)
    subprocess.run(["qemu-img", "create", "-f", "qcow2", DISK, "4G"], check=True,
                   stdout=subprocess.DEVNULL)
    vm = VM(name, ["-m", "512", "-smp", "2",
                   "-drive", f"file={DISK},format=qcow2,if=virtio",
                   "-cdrom", ISO, "-boot", "order=d"])
    try:
        vm.read_until("ALPHA", 240)
        check("bios512 live alpha upozornenie", True)
        vm.read_until("Live režim", 240)
        check("bios512 live boot a autologin", True)
        exit_menu(vm)
        vm.send("free -m; /bin/cat /etc/pinkvin-version; /bin/cat /etc/hostname; hostname; id; command -v cha lynx; echo CHECK_''OK")
        vm.read_until("CHECK_OK", 60)
        time.sleep(2)
        vm.send("doas pinkvin-install")
        vm.read_until("Cielovy disk", 60)
        vm.send("vda")
        vm.read_until("ZMAZAT", 60)
        vm.send("ZMAZAT")
        vm.read_until("Hotovo. pinK.vin", 600)
        check("bios512 offline instalacia", True)
        vm.read_until("Restartovat teraz?", 60)
        vm.send("n")
        vm.read_until("restartuj sam", 60)
        vm.send("doas poweroff")
        vm.proc.wait(timeout=120)
        check("bios512 live poweroff", True)
    finally:
        vm.stop()

    # Boot z nainstalovaneho disku, prvy sprievodca
    vm = VM("bios512-firstboot", ["-m", "512", "-smp", "2",
                                  "-drive", f"file={DISK},format=qcow2,if=virtio",
                                  "-boot", "order=c"])
    try:
        vm.read_until("Prvý sprievodca ešte nebežal", 240)
        check("firstboot sprievodca ponuknuty", True)
        vm.send("")  # A
        vm.read_until("Jazyk / Language", 60); vm.send("1")
        vm.read_until("Klávesnica", 60); vm.send("sk")
        vm.read_until("Časové pásmo", 60); vm.send("")
        vm.read_until("Sieť, LAN je primárna", 60); vm.send("1")
        vm.read_until("Hostname", 180); vm.send("")
        vm.read_until("Meno používateľa", 60); vm.send("")
        vm.read_until("Heslo pre pinkvin:", 60); vm.send(PASSWORD)
        vm.read_until("Heslo znova:", 60); vm.send(PASSWORD)
        vm.read_until("Root", 60); vm.send("1")
        vm.read_until("SSH kľúč", 60); vm.send("")
        vm.read_until("Tailscale", 60); vm.send("n")
        vm.read_until("Aktualizácie", 60); vm.send("n")
        vm.read_until("Záloha konfigurácie", 60); vm.send("n")
        vm.read_until("Hotovo. Žiadne predvolené heslá", 120)
        check("firstboot sprievodca dokonceny", True)
        vm.read_until("Live režim", 5) if False else None
        time.sleep(3)
        exit_menu(vm)
        vm.send("/bin/cat ~/.config/pinkvin/wizard.conf; grep -c 'permit nopass' /etc/doas.conf; "
                "hostname; free -m; df -h / | tail -1; ip -brief addr; echo WIZCHECK_''OK")
        vm.read_until("wizard=finished", 60)
        vm.read_until("WIZCHECK_OK", 60)
        check("firstboot stav, diakritika", True)
        vm.send("doas reboot")
        # doas persist moze pytat heslo
        try:
            vm.read_until(["Password:", "login:"], 60)
            vm.send(PASSWORD)
        except TimeoutError:
            pass
        vm.read_until("login:", 300)
        check("po sprievodcovi bezny login, autologin vypnuty", True)
        vm.send("pinkvin")
        vm.read_until("Password:", 60)
        vm.send(PASSWORD)
        vm.read_until("textový tučniak", 120)
        check("prihlasenie novym heslom", True)
        exit_menu(vm)
        vm.send("echo LOGIN_''OK; command -v cha lynx; lynx -dump https://kacmar.online/pinkvin 2>/dev/null | head -5")
        vm.read_until("LOGIN_OK", 60)
        check("nainstalovany system bezi", True)
        vm.buf = b""
        vm.send("doas poweroff")
        try:
            vm.read_until("password:", 60)
            vm.send(PASSWORD)
        except TimeoutError:
            pass
        vm.proc.wait(timeout=120)
        check("nainstalovany poweroff", True)
    finally:
        vm.stop()

def test_live(name, mem, uefi=False):
    args = ["-m", str(mem), "-smp", "2", "-cdrom", ISO, "-boot", "order=d"]
    if uefi:
        vars_path = f"{BASE}/test-uefi-vars.fd"
        subprocess.run(["cp", "/usr/share/OVMF/OVMF_VARS_4M.fd", vars_path], check=True)
        args += ["-drive", "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
                 "-drive", f"if=pflash,format=raw,file={vars_path}"]
    vm = VM(name, args)
    try:
        vm.read_until("Live režim", 300)
        check(f"{name} live boot {mem} MB", True)
        exit_menu(vm)
        vm.send("free -m; cat /etc/pinkvin-version; echo LIVE_''OK")
        vm.read_until("LIVE_OK", 60)
        vm.send("doas poweroff")
        vm.proc.wait(timeout=120)
        check(f"{name} poweroff", True)
    finally:
        vm.stop()

if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    try:
        if which in ("all", "install"):
            test_install_bios512()
        if which in ("all", "live256"):
            test_live("bios256-live", 256)
        if which in ("all", "uefi"):
            test_live("uefi512-live", 512, uefi=True)
    except Exception as e:
        log(f"CHYBA: {e}")
        check("test suite", False, str(e)[:200])
    log("== SUHRN")
    for n, ok, d in results:
        log(f"{'PASS' if ok else 'FAIL'} {n} {d}")
    sys.exit(0 if all(ok for _, ok, _ in results) and results else 1)
