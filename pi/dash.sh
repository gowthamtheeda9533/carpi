#!/bin/bash
# Native dash screen (no browser): started by carpi-dash.service as soon as the disk is ready.
up(){ echo "$(cut -d' ' -f1 /proc/uptime)  $*" >> /tmp/carpi-screen-steps; }
up "dash service started, waiting for the screen"
# wait (up to 10 s) until the graphics driver sees the HDMI screen
for i in $(seq 200); do grep -qs '^connected' /sys/class/drm/card*-HDMI-A-*/status && break; sleep 0.05; done
up "screen found, starting the dash program"
echo "$(cut -d' ' -f1 /proc/uptime) service" > /tmp/carpi-launch-uptime
T0=$SECONDS
export SDL_VIDEODRIVER=kmsdrm
/usr/bin/python3 "$HOME/carpi/native/dash.py"
# it quit within 15 s three times in a row: the native screen doesn't work here, use the cog browser
if [ $((SECONDS - T0)) -lt 15 ]; then
  n=$(( $(cat /tmp/carpi-dash-fails 2>/dev/null || echo 0) + 1 )); echo $n > /tmp/carpi-dash-fails
  if [ "$n" -ge 3 ]; then
    up "dash program failed 3 times: switching to the cog browser"
    echo cog > "$HOME/carpi/.browser"
    sudo -n systemctl enable carpi-screen.service; sudo -n systemctl disable carpi-dash.service
    sudo -n systemctl start --no-block carpi-screen.service
  fi
fi
exit 1
