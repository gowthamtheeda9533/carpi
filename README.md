# CarPi: sports cluster Version F2

Raspberry Pi 4 dash cluster for a 2000 Toyota Solara V6: the Version F BMW-style sport cluster with the Traffic highway view, driven by OBD-II or by a gas pedal on your phone.

## Install or update (on the Pi, in Terminal)

```
curl -fsSL https://raw.githubusercontent.com/gowthamtheeda9533/carpi/main/install.sh | bash
```

After the first install, `carpi-update` does the same thing.

Optional fast boot (skips the desktop and goes straight to the cluster):

```
bash ~/carpi/fastboot.sh
```

Undo it with `carpi-desktop`.

## Use

- Phone remote: `http://carpi.local:8000` (same WiFi)
- Open the cluster by hand: `carpi-screen` (close it with `carpi-screen stop`)
- Data source: on the phone page, under "Car data & screen info", choose "Phone pedal" (simulator) or "Real car (OBD)".

## How it works

`ECU (simulated car or python-OBD) -> poller (one value at a time, at OBD speed) -> server.py -> websocket -> web/cluster.js (60 fps canvas)`

The simulator and the real car use the same poller, so the cluster responds the same way in both.
