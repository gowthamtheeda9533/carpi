#!/bin/bash
# CarPi installer / updater.  On the Pi run:
#   curl -fsSL https://raw.githubusercontent.com/gowthamtheeda9533/carpi/main/install.sh | bash
set -e
REPO=https://github.com/gowthamtheeda9533/carpi
APP="$HOME/carpi"
echo -e "\033[1;32m==> Getting CarPi from GitHub\033[0m"
command -v git >/dev/null || { sudo apt-get update -qq; sudo apt-get install -y git; }
mkdir -p "$APP"
cd "$APP"
if [ ! -d .git ]; then
  git init -q
  git remote add origin "$REPO"
fi
git fetch -q --depth 1 origin main
git reset -q --hard origin/main      # keeps your settings.json, venv and fast-boot choice
echo "   version: $(git log -1 --format='%h %s')"
bash "$APP/setup.sh" </dev/tty
[ -f "$APP/.fastboot" ] && [ -f "$HOME/.bash_profile" ] && grep -q carpi-fastboot "$HOME/.bash_profile" && \
  echo "   Fast boot is on: the new version shows after a restart (sudo reboot)."
exit 0
