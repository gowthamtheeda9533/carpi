#!/bin/bash
# Fast-boot mode: runs the cluster straight from the console login, no desktop.
for i in $(seq 150); do                      # wait for the CarPi server (max 30 s)
  curl -s -o /dev/null http://localhost:8000/cluster && break
  sleep 0.2
done
B=$(command -v chromium || command -v chromium-browser)
exec cage -s -- "$B" --ozone-platform=wayland --kiosk --noerrdialogs --disable-infobars \
  --no-first-run --disable-session-crashed-bubble --disable-features=Translate \
  --autoplay-policy=no-user-gesture-required --check-for-update-interval=31536000 \
  --password-store=basic --user-data-dir="$HOME/.config/carpi-chromium" \
  --ignore-gpu-blocklist --enable-gpu-rasterization \
  --overscroll-history-navigation=0 --disable-pinch \
  http://localhost:8000/cluster
