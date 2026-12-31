#!/bin/sh
# pinK.vin 0.5, Debian zaklad ako vrstva nad Raspberry Pi OS Lite.
# Bez preinstalovania: nemeni boot, siet, SSH, Tailscale ani Raspberry Pi Connect.
# Pouzitie: sudo sh pinkvin-debian-install.sh [--dry-run]
# Volby cez prostredie:
#   PINKVIN_HOSTNAME=pinkvin PINKVIN_USER=pinkvin
#   PINKVIN_LOCALE=sk_SK.UTF-8 PINKVIN_TZ=Europe/Bratislava
#   PINKVIN_EXTRA_USERS="snowie"  dalsi pouzivatelia, ktorym sa nastavi prompt
set -eu

HOSTNAME_WANT="${PINKVIN_HOSTNAME:-pinkvin}"
USER_WANT="${PINKVIN_USER:-pinkvin}"
LOCALE_WANT="${PINKVIN_LOCALE:-sk_SK.UTF-8}"
TZ_WANT="${PINKVIN_TZ:-Europe/Bratislava}"
EXTRA_USERS="${PINKVIN_EXTRA_USERS:-}"
DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

log() { printf '|> %s\n' "$*"; }
run() {
  if [ "$DRY_RUN" = 1 ]; then printf 'DRY: %s\n' "$*"; else "$@"; fi
}

if [ "$(id -u)" != 0 ] && [ "$DRY_RUN" = 0 ]; then
  echo "Spusti ako root: sudo sh $0" >&2
  exit 1
fi
if [ "$DRY_RUN" = 0 ] && { [ ! -r /etc/os-release ] || ! grep -qs '^ID=debian' /etc/os-release; }; then
  echo "Toto je len pre Debian zaklad, napriklad Raspberry Pi OS Lite." >&2
  exit 1
fi

# Lahky zaklad pre 512 MB RAM a malu kartu. Podruzne appky zatial nie,
# pridu postupne ako pinK.stuff, az ked zaklad zije na realnom hardveri.
PACKAGES="bash bash-completion ca-certificates curl wget less locales tzdata
tmux fzf ripgrep fd-find bat eza zoxide jq git rsync age oathtool
lynx w3m neovim htop ncdu fastfetch openssh-client"

log "pinK.vin 0.5 Debian zaklad, hostname $HOSTNAME_WANT, pouzivatel $USER_WANT"
if [ "$DRY_RUN" = 0 ]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  # shellcheck disable=SC2086
  apt-get install -y --no-install-recommends $PACKAGES
  apt-get clean
fi

# Locale a casove pasmo, diakritika od prveho prihlasenia.
if [ "$DRY_RUN" = 0 ]; then
  if command -v locale-gen >/dev/null 2>&1; then
    sed -i "s/^# *$LOCALE_WANT UTF-8/$LOCALE_WANT UTF-8/" /etc/locale.gen 2>/dev/null || true
    grep -qs "^$LOCALE_WANT UTF-8" /etc/locale.gen || echo "$LOCALE_WANT UTF-8" >> /etc/locale.gen
    locale-gen "$LOCALE_WANT" >/dev/null
    update-locale LANG="$LOCALE_WANT"
  fi
  if [ -e "/usr/share/zoneinfo/$TZ_WANT" ]; then
    ln -sf "/usr/share/zoneinfo/$TZ_WANT" /etc/localtime
    echo "$TZ_WANT" > /etc/timezone
  fi
fi

# Hostname. Tailscale meno uzla sa nemeni, existujuce adresy dalej platia.
if [ "$DRY_RUN" = 0 ]; then
  old_host="$(hostname)"
  if [ "$old_host" != "$HOSTNAME_WANT" ]; then
    if command -v hostnamectl >/dev/null 2>&1; then
      hostnamectl set-hostname "$HOSTNAME_WANT" || echo "$HOSTNAME_WANT" > /etc/hostname
    else
      echo "$HOSTNAME_WANT" > /etc/hostname
    fi
    hostname "$HOSTNAME_WANT" 2>/dev/null || true
    if grep -qs '^127\.0\.1\.1' /etc/hosts; then
      sed -i "s/^127\.0\.1\.1.*/127.0.1.1 $HOSTNAME_WANT/" /etc/hosts
    else
      echo "127.0.1.1 $HOSTNAME_WANT" >> /etc/hosts
    fi
  fi
fi

# Pouzivatel pinkvin. Heslo skript nenastavuje, po instalacii: sudo passwd pinkvin
if [ "$DRY_RUN" = 0 ] && ! id "$USER_WANT" >/dev/null 2>&1; then
  useradd -m -s /bin/bash -G sudo "$USER_WANT"
  log "Pouzivatel $USER_WANT vytvoreny bez hesla, nastav ho: sudo passwd $USER_WANT"
fi

# Identita systemu, bez prepisovania /etc/os-release.
if [ "$DRY_RUN" = 0 ]; then
  cat > /etc/pinkvin-release <<'EOF'
NAME="pinK.vin"
VERSION="0.5"
BASE="Debian"
SLOGAN="súčasný internet z príkazového riadku"
EOF
  mkdir -p /usr/local/share/pinkvin
  cat > /usr/local/share/pinkvin/prompt.sh <<'EOF'
# |°> pinK.vin prompt: biele |, blikajuce matove oko, ruzovy zobak.
# Ziadny dolar. Po chybe oko cervene. PINKVIN_PROMPT=plain da |>, NO_COLOR bez farieb.
export EDITOR="${EDITOR:-nvim}"
export PAGER="${PAGER:-less}"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) export PATH="$HOME/.local/bin:$PATH" ;; esac
_pinkvin_prompt() {
  _pv_status=$?
  if [ "${PINKVIN_PROMPT:-}" = "plain" ]; then
    PS1='|> '
  elif [ -n "${NO_COLOR:-}" ]; then
    PS1='|°> '
  else
    _pv_eye='5;38;5;121'
    [ "$_pv_status" -ne 0 ] && _pv_eye='5;38;5;196'
    PS1="\[\033[38;5;255m\]|\[\033[${_pv_eye}m\]°\[\033[0;38;5;211m\]>\[\033[0m\] "
  fi
  export PS1
  return "$_pv_status"
}
if [ -n "${BASH_VERSION:-}" ]; then
  case ";${PROMPT_COMMAND:-};" in
    *";_pinkvin_prompt;"*) ;;
    *) PROMPT_COMMAND="_pinkvin_prompt${PROMPT_COMMAND:+;$PROMPT_COMMAND}" ;;
  esac
  export PROMPT_COMMAND
  _pinkvin_prompt
  command -v zoxide >/dev/null 2>&1 && eval "$(zoxide init bash 2>/dev/null)"
fi
command -v eza >/dev/null 2>&1 && alias ls='eza' && alias ll='eza -la'
command -v batcat >/dev/null 2>&1 && alias cat='batcat'
command -v fdfind >/dev/null 2>&1 && alias fd='fdfind'
alias aktualizuj='sudo apt update && sudo apt upgrade'
EOF

  cat > /usr/local/bin/pinkvin-welcome <<'EOF'
#!/bin/sh
printf '|°> pinK.vin 0.5, súčasný internet z príkazového riadku\n'
printf 'hostname: %s, pouzivatel: %s\n' "$(hostname)" "$(id -un)"
EOF
  cat > /usr/local/bin/pinkvin-update <<'EOF'
#!/bin/sh
set -eu
sudo apt-get update
sudo apt-get upgrade
EOF
  chmod 755 /usr/local/bin/pinkvin-welcome /usr/local/bin/pinkvin-update

  # Fastfetch logo a config, inak by cudzí videl predvolené Debian logo.
  # Logo je pôvodné pinK.vin ANSI logo, v skripte ako base64 kvôli escape znakom.
  mkdir -p /usr/local/share/pinkvin/fastfetch
  base64 -d > /usr/local/share/pinkvin/fastfetch/logo.txt <<'PINKVIN_LOGO_B64'
G1swbSAgG1szODsyOzI1NTsxMjM7MTcybeKWhOKWhBtbMG0gICAgICAgICAgICAgICAgICAgICAg
ICAbWzBtChtbMG0gG1szODsyOzI1NTsxMjM7MTcybRtbNDg7MjsyNTU7MTIzOzE3Mm3iloDiloDi
loDiloAbWzBtICAgICAgICAgICAgICAgICAgICAgICAbWzBtChtbMG0gG1szODsyOzI1NTsxMjM7
MTcybRtbNDg7MjsyNTU7MTIzOzE3Mm3iloDiloDiloDiloAbWzBtICAbWzM4OzI7MTI3OzIyNDsx
NzZt4paE4paE4paE4paEG1swbSAgICAgICAgICAgICAgICAgG1swbQobWzBtIBtbMzg7MjsyNTU7
MTIzOzE3Mm0bWzQ4OzI7MjU1OzEyMzsxNzJt4paA4paA4paA4paAG1swbSAgG1szODsyOzEyNzsy
MjQ7MTc2bRtbNDg7MjsxMjc7MjI0OzE3Nm3iloDiloDiloDiloDiloAbWzBtICAbWzM4OzI7MjU1
OzEyMzsxNzJtG1s0ODsyOzI1NTsxMjM7MTcybeKWgOKWgBtbMzg7MjsyNTU7MTIzOzE3Mm3iloTi
loQbWzBtICAgICAgICAgIBtbMG0KG1swbSAbWzM4OzI7MjU1OzEyMzsxNzJtG1s0ODsyOzI1NTsx
MjM7MTcybeKWgOKWgOKWgOKWgBtbMG0gIBtbMzg7MjsxMjc7MjI0OzE3Nm3iloAbWzM4OzI7MTI3
OzIyNDsxNzZtG1s0ODsyOzEyNzsyMjQ7MTc2beKWgOKWgOKWgBtbMzg7MjsxMjc7MjI0OzE3Nm3i
loAbWzBtICAbWzM4OzI7MjU1OzEyMzsxNzJt4paAG1szODsyOzI1NTsxMjM7MTcybRtbNDg7Mjsy
NTU7MTIzOzE3Mm3iloDiloDiloDiloDiloAbWzM4OzI7MjU1OzEyMzsxNzJt4paEG1swbSAgICAg
ICAbWzBtChtbMG0gG1szODsyOzI1NTsxMjM7MTcybRtbNDg7MjsyNTU7MTIzOzE3Mm3iloDiloDi
loDiloAbWzBtICAgICAgICAgICAgG1szODsyOzI1NTsxMjM7MTcybeKWgOKWgBtbMzg7MjsyNTU7
MTIzOzE3Mm0bWzQ4OzI7MjU1OzEyMzsxNzJt4paA4paA4paA4paAG1szODsyOzI1NTsxMjM7MTcy
beKWhOKWhBtbMG0gICAbWzBtChtbMG0gG1szODsyOzI1NTsxMjM7MTcybRtbNDg7MjsyNTU7MTIz
OzE3Mm3iloDiloDiloDiloAbWzBtICAgICAgICAgICAgICAgIBtbMzg7MjsyNTU7MTIzOzE3Mm0b
WzQ4OzI7MjU1OzEyMzsxNzJt4paA4paA4paA4paA4paAG1szODsyOzI1NTsxMjM7MTcybeKWhBtb
MG0gG1swbQobWzBtIBtbMzg7MjsyNTU7MTIzOzE3Mm0bWzQ4OzI7MjU1OzEyMzsxNzJt4paA4paA
4paA4paAG1swbSAgICAgICAgICAgIBtbMzg7MjsyNTU7MTIzOzE3Mm3iloTiloQbWzM4OzI7MjU1
OzEyMzsxNzJtG1s0ODsyOzI1NTsxMjM7MTcybeKWgOKWgOKWgOKWgOKWgBtbMzg7MjsyNTU7MTIz
OzE3Mm3iloDiloAbWzBtICAbWzBtChtbMG0gG1szODsyOzI1NTsxMjM7MTcybRtbNDg7MjsyNTU7
MTIzOzE3Mm3iloDiloDiloDiloAbWzBtICAgICAgICAgG1szODsyOzI1NTsxMjM7MTcybeKWhBtb
Mzg7MjsyNTU7MTIzOzE3Mm0bWzQ4OzI7MjU1OzEyMzsxNzJt4paA4paA4paA4paA4paAG1szODsy
OzI1NTsxMjM7MTcybeKWgOKWgBtbMG0gICAgICAbWzBtChtbMG0gG1szODsyOzI1NTsxMjM7MTcy
bRtbNDg7MjsyNTU7MTIzOzE3Mm3iloDiloDiloDiloAbWzBtICAgICAgICAgG1szODsyOzI1NTsx
MjM7MTcybRtbNDg7MjsyNTU7MTIzOzE3Mm3iloDiloAbWzM4OzI7MjU1OzEyMzsxNzJt4paA4paA
G1swbSAgICAgICAgICAbWzBtChtbMG0gG1szODsyOzI1NTsxMjM7MTcybRtbNDg7MjsyNTU7MTIz
OzE3Mm3iloDiloDiloDiloAbWzBtICAgICAgICAgICAgICAgICAgICAgICAbWzBtChtbMG0gG1sz
ODsyOzI1NTsxMjM7MTcybRtbNDg7MjsyNTU7MTIzOzE3Mm3iloDiloDiloDiloAbWzBtICAgICAg
ICAgICAgICAgICAgICAgICAbWzBtChtbMG0gG1szODsyOzI1NTsxMjM7MTcybRtbNDg7MjsyNTU7
MTIzOzE3Mm3iloDiloDiloDiloAbWzBtICAgICAgICAgICAgICAgICAgICAgICAbWzBtChtbMG0g
G1szODsyOzI1NTsxMjM7MTcybRtbNDg7MjsyNTU7MTIzOzE3Mm3iloDiloDiloDiloAbWzBtICAg
ICAgICAgICAgICAgICAgICAgICAbWzBtChtbMG0gG1szODsyOzI1NTsxMjM7MTcybRtbNDg7Mjsy
NTU7MTIzOzE3Mm3iloDiloDiloDiloAbWzBtICAgICAgICAgICAgICAgICAgICAgICAbWzBtChtb
MG0gIBtbMzg7MjsyNTU7MTIzOzE3Mm3iloDiloAbWzBtICAgICAgICAgICAgICAgICAgICAgICAg
G1swbQobWzBtICAgICAgICAgICAgICAgICAgICAgICAgICAgIBtbMG0KG1swbSAgICAgICAgG1sz
ODsyOzI1NTsxMjM7MTcybXzCsD4bWzBtIBtbMzg7MjsyNTU7MTIzOzE3Mm1waW4bWzM4OzI7MjM4
OzI0NTsyNDdtSxtbMzg7MjsxMjc7MjI0OzE3Nm0uG1szODsyOzI1NTsxMjM7MTcybXZpbhtbMG0g
ICAgICAgICAbWzBtChtbMG0gICAgICAbWzM4OzI7MTUwOzE3MDsxODJtc8O6xI1hc27DvRtbMG0g
G1szODsyOzE1MDsxNzA7MTgybWludGVybmV0G1swbSAgICAgICAbWzBtCg==
PINKVIN_LOGO_B64
  cat > /usr/local/share/pinkvin/fastfetch/config.jsonc <<'PINKVIN_FF_CONFIG'
{
  "$schema": "https://github.com/fastfetch-cli/fastfetch/raw/dev/doc/json_schema.json",
  "logo": {
    "type": "file-raw",
    "source": "~/.config/fastfetch/logo.txt",
    "padding": { "top": 1, "right": 3 }
  },
  "display": {
    "color": { "keys": "38;2;255;123;172" }
  },
  "modules": [
    "title", "separator", "os", "host", "kernel", "uptime", "packages",
    "shell", "terminal", "cpu", "memory", "disk", "locale", "colors"
  ]
}
PINKVIN_FF_CONFIG
fi

# Prompt a fastfetch pre pouzivatela pinkvin a volitelne dalsich.
# Existujuci login-status.sh sa neprepisuje.
setup_user() {
  u="$1"
  id "$u" >/dev/null 2>&1 || return 0
  home_dir="$(getent passwd "$u" | cut -d: -f6)"
  [ -n "$home_dir" ] && [ -d "$home_dir" ] || return 0
  if [ "$DRY_RUN" = 1 ]; then
    log "DRY: prompt a fastfetch pre $u v $home_dir"
    return 0
  fi
  touch "$home_dir/.bashrc"
  if ! grep -qs 'pinkvin/prompt.sh' "$home_dir/.bashrc"; then
    printf '\n# pinK.vin prompt\n[ -r /usr/local/share/pinkvin/prompt.sh ] && . /usr/local/share/pinkvin/prompt.sh\n' >> "$home_dir/.bashrc"
  fi
  mkdir -p "$home_dir/.config"
  mkdir -p "$home_dir/.config/fastfetch"
  [ -e "$home_dir/.config/fastfetch/logo.txt" ] || cp /usr/local/share/pinkvin/fastfetch/logo.txt "$home_dir/.config/fastfetch/logo.txt"
  [ -e "$home_dir/.config/fastfetch/config.jsonc" ] || cp /usr/local/share/pinkvin/fastfetch/config.jsonc "$home_dir/.config/fastfetch/config.jsonc"
  if [ ! -e "$home_dir/.config/login-status.sh" ]; then
    cat > "$home_dir/.config/login-status.sh" <<'EOF'
#!/bin/sh
command -v fastfetch >/dev/null 2>&1 && fastfetch
pocet=$(apt list --upgradable 2>/dev/null | tail -n +2 | wc -l | tr -d ' ')
printf 'Čakajúce apt aktualizácie: %s\n' "$pocet"
EOF
    chmod 755 "$home_dir/.config/login-status.sh"
  fi
  if ! grep -qs 'login-status.sh' "$home_dir/.bashrc"; then
    cat >> "$home_dir/.bashrc" <<'EOF'

# fastfetch a pocet aktualizacii po spusteni terminalu
case $- in
  *i*) [ -x "$HOME/.config/login-status.sh" ] && "$HOME/.config/login-status.sh" ;;
esac
EOF
  fi
  chown -R "$u" "$home_dir/.config" 2>/dev/null || true
  chown "$u" "$home_dir/.bashrc" 2>/dev/null || true
}
setup_user "$USER_WANT"
for u in $EXTRA_USERS; do setup_user "$u"; done

# Wi-Fi power save na Pi Zero sposoboval vypadky, vypnut ak bezi NetworkManager.
if [ "$DRY_RUN" = 0 ] && command -v nmcli >/dev/null 2>&1; then
  nmcli -t -f NAME,TYPE connection show --active 2>/dev/null | while IFS=: read -r name type; do
    case "$type" in *wireless*|*wifi*)
      nmcli connection modify "$name" wifi.powersave 2 >/dev/null 2>&1 || true ;;
    esac
  done
fi

log "Hotovo. Over: hostname, pinkvin-welcome, nove SSH prihlasenie s promptom |°>"
log "Tailscale a Raspberry Pi Connect zostali nedotknute, ich mena a adresy platia dalej."
