#!/bin/bash
# Fast-boot mode: runs the cluster straight from the console login, no desktop.
up(){ echo "$(cut -d' ' -f1 /proc/uptime)  $*" >> /tmp/carpi-screen-steps; }
up "screen service started, waiting for graphics driver"
for i in $(seq 50); do ls /dev/dri/card* >/dev/null 2>&1 && break; sleep 0.1; done   # graphics ready
up "graphics driver ready, opening browser"
# if the CarPi server is already up, skip the logo page and open the cluster directly
START="file://$HOME/carpi/pi/boot.html"
curl -s -m 0.3 -o /dev/null http://localhost:8000/boot-ping && START="http://localhost:8000/cluster"
echo "$(cut -d' ' -f1 /proc/uptime) ${CARPI_SERVICE:+service}${CARPI_SERVICE:-login}" > /tmp/carpi-launch-uptime   # for the boot report
if [ "$(cat "$HOME/carpi/.browser" 2>/dev/null)" = cog ] && command -v cog >/dev/null; then
  # light WebKit browser: opens much faster than Chromium on a Pi 4
  T0=$SECONDS
  # WebKit's sandbox (bubblewrap) refuses to start under the boot service; the page is
  # our own local file talking only to this Pi, so run without it
  export WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS=1
  cage -s -- cog -P wl "$START"
  # (3 quick failures in a row = cog doesn't work here: use Chromium from now on)
  if [ $((SECONDS - T0)) -lt 15 ]; then
    n=$(( $(cat /tmp/carpi-cog-fails 2>/dev/null || echo 0) + 1 )); echo $n > /tmp/carpi-cog-fails
    [ "$n" -ge 3 ] && echo chromium-fallback > "$HOME/carpi/.browser"
  fi
  exit 0
fi
B=$(command -v chromium || command -v chromium-browser)
exec cage -s -- "$B" --ozone-platform=wayland --kiosk --noerrdialogs --disable-infobars \
  --no-first-run --disable-session-crashed-bubble \
  --disable-component-update --disable-background-networking --disable-sync \
  --no-default-browser-check --disable-extensions --disable-default-apps \
  --allow-file-access-from-files \
  --disable-features=Translate,LocalNetworkAccessChecks,PrivateNetworkAccessSendPreflights,PrivateNetworkAccessRespectPreflightResults \
  --autoplay-policy=no-user-gesture-required --check-for-update-interval=31536000 \
  --password-store=basic --user-data-dir="$HOME/.config/carpi-chromium" \
  --ignore-gpu-blocklist --enable-gpu-rasterization \
  --overscroll-history-navigation=0 --disable-pinch \
  "$START"
