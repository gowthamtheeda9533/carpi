#!/bin/bash
# Opens the CarPi cluster full screen on the dash display (started at login).
exec 9>/tmp/carpi-kiosk.lock
flock -n 9 || exit 0                      # already running
B=$(command -v chromium || command -v chromium-browser)
exec "$B" --kiosk --noerrdialogs --disable-infobars --no-first-run \
  --disable-session-crashed-bubble \
  --disable-component-update --disable-background-networking --disable-sync \
  --no-default-browser-check --disable-extensions --disable-default-apps \
  --allow-file-access-from-files \
  --disable-features=Translate,LocalNetworkAccessChecks,PrivateNetworkAccessSendPreflights,PrivateNetworkAccessRespectPreflightResults \
  --autoplay-policy=no-user-gesture-required --check-for-update-interval=31536000 \
  --password-store=basic --user-data-dir="$HOME/.config/carpi-chromium" \
  --ignore-gpu-blocklist --enable-gpu-rasterization \
  --overscroll-history-navigation=0 --disable-pinch \
  "file://$HOME/carpi/pi/boot.html"
