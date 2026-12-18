#!/bin/bash
# Opens the CarPi cluster full screen on the dash display (started at login).
exec 9>/tmp/carpi-kiosk.lock
flock -n 9 || exit 0                      # already running
for i in $(seq 300); do                    # wait for the CarPi server
  curl -s -o /dev/null http://localhost:8000/cluster && break
  sleep 0.3
done
B=$(command -v chromium || command -v chromium-browser)
exec "$B" --kiosk --noerrdialogs --disable-infobars --no-first-run \
  --disable-session-crashed-bubble --disable-features=Translate \
  --autoplay-policy=no-user-gesture-required --check-for-update-interval=31536000 \
  --password-store=basic --user-data-dir="$HOME/.config/carpi-chromium" \
  --ignore-gpu-blocklist --enable-gpu-rasterization \
  --overscroll-history-navigation=0 --disable-pinch \
  http://localhost:8000/cluster
