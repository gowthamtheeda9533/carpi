#!/bin/bash
# CarPi setup: installs what CarPi needs and starts it on boot. Run by install.sh / carpi-update.
set -e
APP="$HOME/carpi"
USER="${USER:-$(whoami)}"
G='\033[1;32m'; R='\033[1;31m'; N='\033[0m'
say(){ echo -e "${G}==> $*${N}"; }
if [ "$(id -u)" = 0 ]; then echo -e "${R}Run this as your normal user (no sudo in front).${N}"; exit 1; fi
chmod +x "$APP/pi/"*.sh "$APP/native/dash.py"
say "1/5 Installing what it needs (asks for your password once)"
sudo apt-get update -qq
sudo apt-get install -y python3-aiohttp python3-venv curl git python3-pygame python3-cairo python3-numpy
mkdir -p "$HOME/.local/share/fonts" && ln -sfn "$APP/web/fonts" "$HOME/.local/share/fonts/carpi" && fc-cache >/dev/null 2>&1 || true
command -v chromium >/dev/null || command -v chromium-browser >/dev/null || sudo apt-get install -y chromium

say "2/5 Adding the OBD library for later (ok if this step warns)"
if [ ! -x "$APP/venv/bin/python" ]; then python3 -m venv --system-site-packages "$APP/venv" || true; fi
"$APP/venv/bin/pip" install -q obd || echo "   (python-OBD not installed yet: simulator still works)"
PY="$APP/venv/bin/python"; [ -x "$PY" ] || PY=$(command -v python3)

say "3/5 Starting the CarPi server on every boot"
sudo tee /etc/systemd/system/carpi.service >/dev/null <<SVC
[Unit]
Description=CarPi cluster server (F2)
# start as soon as the disk is ready; it does not need WiFi to show the cluster
After=local-fs.target
[Service]
User=$USER
WorkingDirectory=$APP
ExecStart=$PY $APP/server.py
Restart=always
RestartSec=2
[Install]
WantedBy=multi-user.target
SVC
sudo usermod -aG dialout "$USER" || true   # lets it use the USB OBD adapter
sudo systemctl daemon-reload
sudo systemctl enable carpi.service >/dev/null
sudo systemctl restart carpi.service

say "4/5 Opening the cluster full screen when the desktop starts"
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/carpi-kiosk.desktop" <<DSK
[Desktop Entry]
Type=Application
Name=CarPi cluster
Exec=$APP/pi/kiosk.sh
X-GNOME-Autostart-enabled=true
DSK
if [ -f "$HOME/.config/labwc/autostart" ] && ! grep -q carpi "$HOME/.config/labwc/autostart"; then
  echo "$APP/pi/kiosk.sh &" >> "$HOME/.config/labwc/autostart"
fi
sudo tee /usr/local/bin/carpi-screen >/dev/null <<CMD
#!/bin/bash
# carpi-screen        open the cluster full screen
# carpi-screen stop   close it
if [ "\$1" = stop ]; then pkill -f carpi-chromium; else nohup $APP/pi/kiosk.sh >/dev/null 2>&1 & fi
CMD
sudo chmod +x /usr/local/bin/carpi-screen
sudo tee /usr/local/bin/carpi-update >/dev/null <<'UPD'
#!/bin/bash
# carpi-update: get the newest CarPi from GitHub and restart it
curl -fsSL https://raw.githubusercontent.com/gowthamtheeda9533/carpi/main/install.sh | bash
UPD
sudo chmod +x /usr/local/bin/carpi-update
sudo ln -sf "$APP/pi/carpi-browser" /usr/local/bin/carpi-browser
# stop the "Unlock Keyring" password popup in Chromium (the desktop logs in by itself)
[ -d /etc/chromium.d ] && echo 'export CHROMIUM_FLAGS="$CHROMIUM_FLAGS --password-store=basic"' | sudo tee /etc/chromium.d/90-carpi-no-keyring >/dev/null || true
command -v raspi-config >/dev/null && sudo raspi-config nonint do_blanking 1 || true   # screen never goes to sleep

say "5/5 Checking"
for i in $(seq 20); do curl -s -o /dev/null http://localhost:8000/ && break; sleep 1; done
if curl -s -o /dev/null http://localhost:8000/; then
  IP=$(hostname -I | awk '{print $1}')
  echo
  echo -e "${G}CarPi F2 is installed and running.${N}"
  echo "  On your iPhone (same WiFi), open Safari and go to:"
  echo "     http://$(hostname).local:8000      (or http://$IP:8000)"
  echo "  The dash screen opens by itself after a reboot.  To open it now type:  carpi-screen"
  echo "  To get the newest version later type:  carpi-update"
  echo "  To leave full screen: press Alt+F4 on a keyboard, or type:  carpi-screen stop"
else
  echo -e "${R}The server did not start. Send Claude the output of:  journalctl -u carpi -n 40${N}"
fi
exit 0
