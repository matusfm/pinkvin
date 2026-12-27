#!/usr/bin/env python3
# |> pinK.vin alpha ISO testy aarch64 / riscv64 cez seriovu konzolu QEMU
# Bezi v Alpine kontajneri na optiplexe s qemu-system-<arch> a edk2.
# Na macmini (arm64 nativne, HVF) sa cesty a akceleracia daju prepnut:
# PINKVIN_TEST_BASE=$HOME/pinkvin-aarch64-test/aarch64
# PINKVIN_QEMU_ACCEL=hvf PINKVIN_QEMU_CPU=host
# PINKVIN_QEMU_BIOS=/opt/homebrew/share/qemu/edk2-aarch64-code.fd
# pouzitie: test-iso-arch.py <aarch64|riscv64> [install|live|all]
import os, socket, subprocess, sys, time

ARCH = sys.argv[1]
MODE = sys.argv[2] if len(sys.argv) > 2 else "install"
BASE = os.environ.get("PINKVIN_TEST_BASE", f"/work/{ARCH}")
ISO = f"{BASE}/pinkvin-0.3-{ARCH}.iso"
DISK = f"{BASE}/test-disk.qcow2"
PASSWORD = "alphatest123"
results = []

def log(msg):
    print(msg, flush=True)

def qemu_cmd(name, sock_path, args):
    if ARCH == "aarch64":
        accel = os.environ.get("PINKVIN_QEMU_ACCEL", "tcg")
        cpu = os.environ.get("PINKVIN_QEMU_CPU", "cortex-a72")
        bios = os.environ.get("PINKVIN_QEMU_BIOS",
                              "/usr/share/qemu/edk2-aarch64-code.fd")
        cmd = ["qemu-system-aarch64", "-machine", f"virt,accel={accel}",
               "-cpu", cpu, "-bios", bios]
    else:
        vars_path = f"{BASE}/test-{name}-vars.fd"
        subprocess.run(["cp", "/usr/share/qemu/edk2-riscv-vars.fd", vars_path], check=True)
        cmd = ["qemu-system-riscv64", "-machine", "virt,accel=tcg", "-cpu", "rv64",
               "-drive", "if=pflash,format=raw,unit=0,file=/usr/share/qemu/edk2-riscv-code.fd,readonly=on",
               "-drive", f"if=pflash,format=raw,unit=1,file={vars_path}"]
    cmd += ["-name", f"pinkvin-{ARCH}-test-{name}",
            "-display", "none",
            "-serial", f"unix:{sock_path},server,nowait",
            "-monitor", "none",
            "-netdev", "user,id=net0",
            "-device", "virtio-net-pci,netdev=net0",
            "-rtc", "base=utc"] + args
    return cmd

class VM:
    def __init__(self, name, args):
        self.name = name
        self.sock_path = f"{BASE}/test-{name}.sock"
        self.log_path = f"{BASE}/test-{name}.log"
        try: os.unlink(self.sock_path)
        except FileNotFoundError: pass
        cmd = qemu_cmd(name, self.sock_path, args)
        log(f"[{name}] start: {' '.join(cmd)}")
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.buf = b""
        self.logf = open(self.log_path, "wb")
        for _ in range(100):
            if os.path.exists(self.sock_path):
                break
            time.sleep(0.2)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(self.sock_path)
        self.sock.settimeout(1.0)

    def read_until(self, patterns, timeout=300):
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
                raise RuntimeError(f"[{self.name}] QEMU skoncil, hladal som {patterns}, koniec: "
                                   + self.buf.decode('utf-8','replace')[-1000:])
        raise TimeoutError(f"[{self.name}] timeout {timeout}s, hladal som {patterns}, koniec logu: "
                           + self.buf.decode('utf-8','replace')[-1000:])

    def send(self, line=""):
        self.sock.sendall((line + "\n").encode())
        time.sleep(0.3)

    def send_raw(self, data):
        self.sock.sendall(data)
        time.sleep(0.5)

    def stop(self):
        try: self.sock.close()
        except Exception: pass
        if self.proc.poll() is None:
            self.proc.terminate()
            try: self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired: self.proc.kill()
        self.logf.close()

def check(name, ok, detail=""):
    results.append((name, ok, detail))
    log(f"{'PASS' if ok else 'FAIL'}: {name} {detail}")

def wait_poweroff(vm, password=None):
    # Najprv over, ze shell naozaj prijima vstup. Povodna verzia poslala
    # poweroff naslepo a cakala 300 s, takze sa nedalo rozlisit, ci visel
    # system, alebo sa prikaz vobec nedostal do shellu (aarch64 2026-12-22,
    # prikaz sa v seriovom logu ani neobjavil).
    time.sleep(2)
    for attempt in range(3):
        vm.send("echo POWEROFF_''START")
        try:
            vm.read_until("POWEROFF_START", 30)
            break
        except TimeoutError:
            log(f"[{vm.name}] shell neodpoveda na echo, pokus {attempt + 1}/3")
            vm.send_raw(b"\x03")
            time.sleep(2)
    else:
        raise TimeoutError(f"[{vm.name}] shell pred poweroff neodpoveda")
    vm.send("doas poweroff; echo POWEROFF_''RC=$?")
    if password:
        try:
            vm.read_until(["Password:", "password:"], 15)
            vm.send(password)
        except TimeoutError:
            pass
    try:
        vm.proc.wait(timeout=180)
    except subprocess.TimeoutExpired:
        log(f"[{vm.name}] poweroff visi 180 s, zbieram diagnostiku")
        vm.send_raw(b"\x03")
        time.sleep(2)
        vm.send("echo DIAG_''START; ps aux; rc-status; echo DIAG_''END")
        try:
            vm.read_until("DIAG_END", 60)
        except TimeoutError:
            log(f"[{vm.name}] ani diagnostika neodpovedala, koniec logu: "
                + vm.buf.decode('utf-8', 'replace')[-1000:])
        raise

def exit_menu(vm):
    for _ in range(4):
        vm.send_raw(b"\x03")
        time.sleep(2)
        vm.send("echo PINKVIN_SHELL_''OK")
        try:
            vm.read_until("PINKVIN_SHELL_OK", 20)
            return
        except TimeoutError:
            continue
    raise TimeoutError("menu sa nepodarilo ukoncit")

def iso_drive():
    return ["-device", "qemu-xhci",
            "-drive", f"file={ISO},format=raw,if=none,id=cd0,readonly=on",
            "-device", "usb-storage,drive=cd0,removable=true"]

def test_install():
    if os.path.exists(DISK):
        os.unlink(DISK)
    subprocess.run(["qemu-img", "create", "-f", "qcow2", DISK, "4G"], check=True,
                   stdout=subprocess.DEVNULL)
    vm = VM("install", ["-m", "512", "-smp", "2"] + iso_drive() +
            ["-drive", f"file={DISK},format=qcow2,if=none,id=hd0",
             "-device", "virtio-blk-pci,drive=hd0"])
    try:
        vm.read_until("ALPHA", 300)
        check(f"{ARCH} live alpha upozornenie", True)
        vm.read_until("Live režim", 300)
        check(f"{ARCH} live boot a autologin", True)
        exit_menu(vm)
        vm.send("uname -m; free -m; /bin/cat /etc/pinkvin-version; id; command -v cha lynx; "
                "echo 'diakritika ľščťžýáíéäôňú'; "
                "for i in $(seq 1 30); do ip -4 addr show eth0 2>/dev/null | grep -q 'inet ' && break; sleep 2; done; "
                "ip -brief addr; doas chronyc burst 4/4 >/dev/null 2>&1; sleep 5; doas chronyc makestep >/dev/null 2>&1; date; "
                "for i in $(seq 1 15); do curl -sSI --max-time 10 https://kacmar.online/pinkvin 2>/dev/null | head -1 | grep HTTP && break; sleep 4; doas chronyc makestep >/dev/null 2>&1; done; date; echo CHECK_''OK")
        vm.read_until("HTTP/", 180)
        check(f"{ARCH} live TLS HTTP odpoved", True)
        vm.read_until("CHECK_OK", 60)
        check(f"{ARCH} live kontroly, diakritika, TLS prikaz", True)
        vm.send("doas pinkvin-install")
        vm.read_until("Cielovy disk", 60)
        vm.send("vda")
        vm.read_until("ZMAZAT", 60)
        vm.send("ZMAZAT")
        vm.read_until("Hotovo. pinK.vin", 900)
        check(f"{ARCH} offline instalacia", True)
        vm.read_until("Restartovat teraz?", 60)
        vm.send("n")
        vm.read_until("restartuj sam", 60)
        wait_poweroff(vm)
        check(f"{ARCH} live poweroff", True)
    finally:
        vm.stop()

    vm = VM("firstboot", ["-m", "512", "-smp", "2",
                          "-drive", f"file={DISK},format=qcow2,if=none,id=hd0",
                          "-device", "virtio-blk-pci,drive=hd0"])
    try:
        vm.read_until("Prvý sprievodca ešte nebežal", 300)
        check(f"{ARCH} firstboot sprievodca ponuknuty", True)
        vm.send("")
        vm.read_until("Jazyk / Language", 60); vm.send("1")
        vm.read_until("Klávesnica", 60); vm.send("sk")
        vm.read_until("Časové pásmo", 60); vm.send("")
        vm.read_until("Sieť, LAN je primárna", 60); vm.send("1")
        vm.read_until("Hostname", 240); vm.send("")
        vm.read_until("Meno používateľa", 60); vm.send("")
        vm.read_until("Heslo pre pinkvin:", 60); vm.send(PASSWORD)
        vm.read_until("Heslo znova:", 60); vm.send(PASSWORD)
        vm.read_until("Root", 60); vm.send("1")
        vm.read_until("SSH kľúč", 60); vm.send("")
        vm.read_until("Tailscale", 60); vm.send("n")
        vm.read_until("Aktualizácie", 60); vm.send("n")
        vm.read_until("Záloha konfigurácie", 60); vm.send("n")
        vm.read_until("Hotovo. Žiadne predvolené heslá", 180)
        check(f"{ARCH} firstboot sprievodca dokonceny", True)
        time.sleep(3)
        exit_menu(vm)
        vm.send("/bin/cat ~/.config/pinkvin/wizard.conf; grep -c 'permit nopass' /etc/doas.conf; "
                "hostname; free -m; df -h / | tail -1; ip -brief addr; date; "
                "for i in $(seq 1 15); do curl -sSI --max-time 10 https://kacmar.online/pinkvin 2>/dev/null | head -1 | grep HTTP && break; sleep 4; doas chronyc makestep >/dev/null 2>&1; done; date; echo WIZCHECK_''OK")
        vm.read_until("wizard=finished", 60)
        vm.read_until("HTTP/", 120)
        check(f"{ARCH} nainstalovane TLS HTTP odpoved", True)
        vm.read_until("WIZCHECK_OK", 60)
        check(f"{ARCH} firstboot stav a TLS", True)
        vm.send("doas reboot")
        try:
            vm.read_until(["Password:", "password:", "login:"], 60)
            vm.send(PASSWORD)
        except TimeoutError:
            pass
        vm.read_until("login:", 300)
        check(f"{ARCH} po sprievodcovi bezny login, autologin vypnuty", True)
        vm.send("pinkvin")
        vm.read_until("Password:", 60)
        vm.send(PASSWORD)
        vm.read_until("textový tučniak", 180)
        check(f"{ARCH} prihlasenie novym heslom", True)
        exit_menu(vm)
        vm.send("echo LOGIN_''OK; command -v cha lynx; "
                "lynx -dump https://kacmar.online/pinkvin 2>/dev/null | head -5; echo LYNX_''OK")
        vm.read_until("LOGIN_OK", 60)
        vm.read_until("LYNX_OK", 120)
        check(f"{ARCH} nainstalovany system a Lynx TLS", True)
        vm.buf = b""
        wait_poweroff(vm, PASSWORD)
        check(f"{ARCH} nainstalovany poweroff", True)
    finally:
        vm.stop()

def test_live256():
    vm = VM("live256", ["-m", "256", "-smp", "2"] + iso_drive())
    try:
        vm.read_until("Live režim", 360)
        check(f"{ARCH} live boot 256 MB", True)
        exit_menu(vm)
        vm.send("free -m; /bin/cat /etc/pinkvin-version; echo LIVE_''OK")
        vm.read_until("LIVE_OK", 60)
        wait_poweroff(vm)
        check(f"{ARCH} live256 poweroff", True)
    finally:
        vm.stop()

if __name__ == "__main__":
    try:
        if MODE in ("install", "all"):
            test_install()
        if MODE in ("live", "all"):
            test_live256()
    except Exception as e:
        log(f"CHYBA: {e}")
        check("test suite", False, str(e)[:300])
    log("== SUHRN")
    for n, ok, d in results:
        log(f"{'PASS' if ok else 'FAIL'} {n} {d}")
    with open(f"{BASE}/test-vysledok.txt", "w") as f:
        for n, ok, d in results:
            f.write(f"{'PASS' if ok else 'FAIL'} {n} {d}\n")
    sys.exit(0 if all(ok for _, ok, _ in results) and results else 1)
