#!/bin/bash
# Fast-boot mode: runs the cluster straight from the console login, no desktop.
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
  "file://$HOME/carpi/pi/boot.html"
