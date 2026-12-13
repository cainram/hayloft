#!/usr/bin/env bash
# Installs Hayloft on this server. Run it again to change the port or to finish
# an update: your library and settings are kept.
set -euo pipefail

say() { printf '%s\n' "$*"; }
stop() { printf '\n%s\n' "$*" >&2; exit 1; }
as_root() { if [ "$EUID" -eq 0 ]; then "$@"; else sudo "$@"; fi; }

# Reads one answer from the last run, such as HAYLOFT_PORT.
kept() { [ ! -f .env ] || sed -n "s/^$1=//p" .env | tail -n 1 | sed "s/^'\(.*\)'$/\1/"; }

# Asks a question. Pressing Enter gives the default.
ask() {
  local reply=""
  read -r -p "$1 [$2]: " reply || { [ -n "$reply" ] || ended=yes; }
  answer="${reply:-$2}"
}
# Asking again is pointless when nobody is there to answer.
again() { [ -z "${ended:-}" ] || stop "$1"; say "$1"; }

[ "$(uname -s)" = Linux ] || stop "Hayloft installs on a Linux server, such as Ubuntu or Debian."
[ "$EUID" -eq 0 ] || command -v sudo >/dev/null || stop "Please run this as root: sudo isn't installed here."

# Started straight from the internet, with curl: there is no Hayloft here yet.
# Fetch it, or the newest version of it, and go on with the script in there.
if [ ! -f "${BASH_SOURCE[0]:-}" ]; then
  if ! command -v git >/dev/null; then
    command -v apt-get >/dev/null || stop "Please install git first, and run this again."
    say "Installing Git, which fetches Hayloft."
    { as_root apt-get update -qq && as_root apt-get install -y -qq git; } >/dev/null \
      || stop "Git couldn't be installed. The lines above say why."
  fi
  home="$HOME/hayloft"
  if [ -d "$home/.git" ] && [ -f "$home/install.sh" ]; then
    say "Hayloft is already in $home. Fetching the newest version."
    git -C "$home" pull --quiet --ff-only || stop "The newest version couldn't be fetched. The lines above say why."
  elif [ -e "$home" ]; then
    stop "There is already something else called $home. Move it away, and run this again."
  else
    say "Fetching Hayloft into $home."
    git clone --quiet https://github.com/cainram/hayloft.git "$home" || stop "Hayloft couldn't be fetched. The lines above say why."
  fi
  # The answers come from the keyboard, because the script itself came in by pipe.
  if (: </dev/tty) 2>/dev/null; then exec "$home/install.sh" </dev/tty; fi
  exec "$home/install.sh" </dev/null
fi
cd "$(dirname "$(readlink -f "$0")")"

# --- Docker ----------------------------------------------------------------

if ! command -v docker >/dev/null; then
  say "Installing Docker, which runs Hayloft. This can take a few minutes."
  script="$(mktemp)"
  trap 'rm -f "$script"' EXIT
  if command -v curl >/dev/null; then
    curl -fsSL https://get.docker.com -o "$script" || stop "Docker couldn't be fetched. Check the internet connection and try again."
  elif command -v wget >/dev/null; then
    wget -qO "$script" https://get.docker.com || stop "Docker couldn't be fetched. Check the internet connection and try again."
  else
    stop "Please install curl first, and run this again."
  fi
  as_root sh "$script" || stop "Docker couldn't be installed. The lines above say why."
fi

# Only some accounts may use Docker directly. The others go through sudo.
docker=(docker)
if ! docker info >/dev/null 2>&1; then
  [ "$EUID" -eq 0 ] || docker=(sudo docker)
  "${docker[@]}" info >/dev/null 2>&1 || as_root systemctl enable --now docker >/dev/null 2>&1 || true
  "${docker[@]}" info >/dev/null || stop "Docker is installed but isn't running. Restart the server and run this again."
fi
"${docker[@]}" compose version >/dev/null 2>&1 \
  || stop "This Docker lacks Compose, which Hayloft needs. Install it from https://docs.docker.com/compose/install/linux/ and run this again."

# --- Questions -------------------------------------------------------------

# Whether Hayloft itself is what's using this port.
ours() { [[ "$("${docker[@]}" port hayloft 8080 2>/dev/null)" =~ :$1($|[^0-9]) ]]; }
taken() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null && ! ours "$1"; }

# The port of a Hayloft that was started without this script.
current() {
  "${docker[@]}" inspect --format '{{(index (index .HostConfig.PortBindings "8080/tcp") 0).HostPort}}' hayloft 2>/dev/null || true
}

# Browsers use port 80 when an address doesn't name one, so it's the easiest.
old_port="$(kept HAYLOFT_PORT)"
old_port="${old_port:-$(current)}"
suggested="${old_port:-80}"
if [ "$suggested" = 80 ] && taken 80; then suggested=8080; fi
while taken "$suggested"; do suggested=$((suggested + 1)); done

say
say "Press Enter to keep the answer in [brackets]."
while true; do
  ask "Port for Hayloft's address" "$suggested"
  port="$answer"
  if ! [[ "$port" =~ ^[1-9][0-9]{0,4}$ ]] || [ "$port" -gt 65535 ]; then
    again "A port is a number from 1 to 65535."
  elif taken "$port"; then
    again "Another program is using port $port. Please choose a different one."
  else
    break
  fi
done

# Asked only once, because Hayloft wouldn't find its files in a different folder.
downloads="$(kept HAYLOFT_DOWNLOADS)"
while [ -z "$downloads" ]; do
  ask "Folder for finished downloads" "$PWD/downloads"
  folder="${answer/#\~/$HOME}"
  if [[ "$folder" != /* ]]; then
    again "Please give the whole path, starting with /."
  elif [[ "$folder" == / || "$folder" == *[\'\"\\:\$]* ]]; then
    again "That folder can't be used. Please choose another."
  elif [ -e "$folder" ] && [ ! -d "$folder" ]; then
    again "That's a file, not a folder."
  else
    downloads="$folder"
  fi
done

# --- Setting up ------------------------------------------------------------

# Files belong to whoever runs this. Hayloft itself never runs as root.
uid="$(kept HAYLOFT_UID)"; gid="$(kept HAYLOFT_GID)"
uid="${uid:-${SUDO_UID:-$EUID}}"; gid="${gid:-${SUDO_GID:-$(id -g)}}"
if [ "$uid" -eq 0 ]; then uid=1000 gid=1000; fi

if [ ! -d "$downloads" ]; then
  as_root mkdir -p "$downloads"
  as_root chown "$uid:$gid" "$downloads"
fi
for folder in data downloads; do
  [ "$(stat -c %u "$folder")" = "$uid" ] || as_root chown -R "$uid:$gid" "$folder"
done

cat > .env <<END
# Written by install.sh. Run it again to change the port.
HAYLOFT_PORT=$port
HAYLOFT_DOWNLOADS='$downloads'
HAYLOFT_UID=$uid
HAYLOFT_GID=$gid
END
[ "$EUID" -ne 0 ] || chown --reference=install.sh .env

say
say "Building Hayloft. The first time can take 10 minutes."
"${docker[@]}" compose build || stop "Hayloft couldn't be built. The lines above say why."

"${docker[@]}" compose run --rm --no-deps -T hayloft \
  sh -c 'touch /downloads/.hayloft && rm /downloads/.hayloft' </dev/null >/dev/null 2>&1 \
  || stop "Hayloft isn't allowed to save files in $downloads. Allow it with this command, then run ./install.sh again:

sudo chown $uid:$gid '$downloads'"

output="$("${docker[@]}" compose up --detach 2>&1)" || stop "$output

Hayloft couldn't be started. The lines above say why."

# Not the front page: opening that counts as the first visit, which gets Welcome.
started() {
  "${docker[@]}" compose exec -T hayloft python -c \
    "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/library', timeout=5)" </dev/null >/dev/null 2>&1
}
for _ in $(seq 30); do
  if started; then ready=yes; break; fi
  sleep 1
done
if [ -z "${ready:-}" ]; then
  "${docker[@]}" compose logs --tail 20 >&2 || true
  stop "Hayloft didn't start. The lines above say why."
fi

# Updates leave the previous build behind. This removes only Hayloft's own.
"${docker[@]}" image prune --force --filter label=com.docker.compose.project=hayloft >/dev/null || true

address="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' || true)"
say
say "Hayloft is running. Open this address in your browser:"
say
if [ "$port" = 80 ]; then shown=""; else shown=":$port"; fi
say "  http://${address:-this-server}$shown"
if [ -n "$old_port" ] && [ "$old_port" != "$port" ]; then
  say
  say "The port changed, so enter the new address in the Chrome extension's options too."
fi
