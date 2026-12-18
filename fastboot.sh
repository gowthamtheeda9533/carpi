#!/bin/bash
# CarPi fast boot: boots straight into the cluster (no desktop), turns off slow boot services.
# Run:  bash ~/carpi/fastboot.sh        Undo any time with:  carpi-desktop
set -e
APP="$HOME/carpi"; USER="${USER:-$(whoami)}"
G='\033[1;32m'; R='\033[1;31m'; N='\033[0m'
say(){ echo -e "${G}==> $*${N}"; }
if [ "$(id -u)" = 0 ]; then echo -e "${R}Run this as your normal user (no sudo in front).${N}"; exit 1; fi
if [ ! -f "$APP/server.py" ]; then echo -e "${R}Install CarPi first.${N}"; exit 1; fi
say "1/5 Installing the screen programs"
sudo apt-get install -y cage python3-pygame python3-cairo python3-numpy python3-aiohttp
fc-cache >/dev/null 2>&1 || true

say "2/5 Adding the fast launcher"
chmod +x "$APP/pi/"*.sh "$APP/native/dash.py"
sudo systemctl restart carpi.service || true
touch "$APP/.fastboot"
[ "$(cat "$APP/.browser" 2>/dev/null)" = chromium-fallback ] && echo cog > "$APP/.browser"   # retry cog
rm -f /tmp/carpi-cog-fails /tmp/carpi-dash-fails
MODE=$(cat "$APP/.browser" 2>/dev/null); MODE=${MODE:-native}
echo "   dash screen: $MODE"
# login fallback: only if the dash-screen service isn't running
[ -f "$HOME/.bash_profile" ] && sed -i '/# carpi-fastboot/,/^fi$/d' "$HOME/.bash_profile"
[ -f "$HOME/.bash_profile" ] || echo '[ -f "$HOME/.profile" ] && . "$HOME/.profile"' > "$HOME/.bash_profile"
cat >> "$HOME/.bash_profile" <<'PROF'
# carpi-fastboot: open the cluster on the screen if the dash-screen service didn't
if [ -f "$HOME/carpi/.fastboot" ] && [ -z "$WAYLAND_DISPLAY$DISPLAY" ] && [ "$(tty)" = /dev/tty1 ] && \
   ! systemctl -q is-active carpi-screen.service && ! systemctl -q is-active carpi-dash.service; then
  exec "$HOME/carpi/pi/cage.sh"
fi
PROF

say "3/5 Booting to the cluster instead of the desktop"
sudo raspi-config nonint do_boot_behaviour B2     # console mode
# start the dash screen straight from systemd, ~5 s earlier than waiting for a login
sudo tee /etc/systemd/system/carpi-screen.service >/dev/null <<UNIT
[Unit]
Description=CarPi dash screen (cluster, full screen)
Wants=systemd-logind.service
After=systemd-logind.service dbus.service
Conflicts=getty@tty1.service autovt@tty1.service carpi-dash.service
After=getty@tty1.service autovt@tty1.service
ConditionPathExists=$APP/.fastboot
[Service]
User=$USER
PAMName=login
TTYPath=/dev/tty1
TTYReset=yes
TTYVHangup=yes
TTYVTDisallocate=yes
StandardInput=tty-fail
StandardOutput=journal
StandardError=journal
UtmpIdentifier=tty1
UtmpMode=user
Environment=XDG_SESSION_TYPE=wayland CARPI_SERVICE=1
ExecStart=$APP/pi/cage.sh
Restart=always
RestartSec=1
[Install]
WantedBy=multi-user.target
UNIT
# native dash screen (no browser, no login): starts as soon as the disk is ready
sudo tee /etc/systemd/system/carpi-dash.service >/dev/null <<UNIT
[Unit]
Description=CarPi dash screen (native, no browser)
DefaultDependencies=no
After=local-fs.target systemd-udevd.service
Wants=systemd-udevd.service
Conflicts=shutdown.target getty@tty1.service carpi-screen.service
Before=shutdown.target
ConditionPathExists=$APP/.fastboot
[Service]
User=$USER
SupplementaryGroups=video render audio
Environment=CARPI_SERVICE=1 HOME=$HOME
ExecStart=$APP/pi/dash.sh
Restart=always
RestartSec=1
StandardOutput=journal
StandardError=journal
[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl disable getty@tty1.service >/dev/null 2>&1 || true
if [ "$MODE" = native ]; then
  sudo systemctl disable carpi-screen.service >/dev/null 2>&1 || true
  sudo systemctl enable carpi-dash.service >/dev/null
else
  sudo systemctl disable carpi-dash.service >/dev/null 2>&1 || true
  sudo systemctl enable carpi-screen.service >/dev/null
fi

say "4/5 Turning off services the car doesn't need at startup"
for s in NetworkManager-wait-online.service ModemManager.service cups.service cups-browsed.service \
         rpi-eeprom-update.service triggerhappy.service apt-daily.timer apt-daily-upgrade.timer \
         man-db.timer e2scrub_reap.service e2scrub_all.timer \
         cloud-init-main.service cloud-init-local.service cloud-init-network.service cloud-init.service \
         cloud-config.service cloud-final.service; do
  sudo systemctl disable "$s" >/dev/null 2>&1 && echo "   off: $s" || true
done
[ -d /etc/cloud ] && sudo touch /etc/cloud/cloud-init.disabled || true

say "5/5 Quieter, quicker start-up screen"
CFG=/boot/firmware/config.txt; [ -f $CFG ] || CFG=/boot/config.txt
CMD=/boot/firmware/cmdline.txt; [ -f $CMD ] || CMD=/boot/cmdline.txt
if ! grep -q "carpi-fastboot" $CFG; then
  sudo cp $CFG $CFG.carpi-backup
  printf '\n[all]\n# carpi-fastboot\ndisable_splash=1\nboot_delay=0\n' | sudo tee -a $CFG >/dev/null
fi
if ! grep -q "loglevel=3" $CMD; then
  sudo cp $CMD $CMD.carpi-backup
  sudo sed -i '1 s/$/ quiet loglevel=3 logo.nologo/' $CMD
fi

# round 2: skip hardware probes and use full CPU speed while starting
if ! grep -q "carpi-fastboot2" $CFG; then
  printf '\n[all]\n# carpi-fastboot2\ncamera_auto_detect=0\ninitial_turbo=30\n' | sudo tee -a $CFG >/dev/null
fi
sudo sed -i '1 s/ splash plymouth.ignore-serial-consoles//; 1 s/ console=ttyS0,115200//' $CMD
# no scrolling start-up text or blinking cursor on the dash screen
grep -q "systemd.show_status=false" $CMD || sudo sed -i '1 s/$/ systemd.show_status=false vt.global_cursor_default=0/' $CMD
# Pi's own start-up chip (EEPROM): don't wait for the network-install key or show its screen
if command -v rpi-eeprom-config >/dev/null; then
  E=$(mktemp); sudo rpi-eeprom-config > "$E"
  if ! grep -q "^NET_INSTALL_AT_POWER_ON=0" "$E" || ! grep -q "^DISABLE_HDMI=1" "$E"; then
    sed -i '/^NET_INSTALL_AT_POWER_ON=/d; /^DISABLE_HDMI=/d' "$E"
    printf 'NET_INSTALL_AT_POWER_ON=0\nDISABLE_HDMI=1\n' >> "$E"
    sudo rpi-eeprom-config --apply "$E" >/dev/null 2>&1 && echo "   start-up chip settings updated (applies on restart)" || echo "   (start-up chip unchanged)"
  fi
  rm -f "$E"
fi
sudo systemctl disable rpi-resize-swap-file.service rp1-test.service >/dev/null 2>&1 || true

sudo tee /usr/local/bin/carpi-desktop >/dev/null <<CMDS
#!/bin/bash
# carpi-desktop: go back to the normal Pi desktop on boot (undo fast boot)
rm -f $APP/.fastboot
sudo systemctl disable carpi-screen.service carpi-dash.service
sudo systemctl enable getty@tty1.service
sudo raspi-config nonint do_boot_behaviour B4
echo "Desktop mode is back. Restarting..."; sleep 2; sudo reboot
CMDS
sudo tee /usr/local/bin/carpi-fastboot-on >/dev/null <<CMDS
#!/bin/bash
# carpi-fastboot-on: boot straight into the cluster again
exec bash $APP/fastboot.sh
CMDS
sudo chmod +x /usr/local/bin/carpi-desktop /usr/local/bin/carpi-fastboot-on

echo
echo -e "${G}Fast boot is set up. Restarting in 5 seconds...${N}"
echo "  To get the desktop back later: press Ctrl+Alt+F2, log in, type:  carpi-desktop"
sleep 5
sudo reboot
exit 0
