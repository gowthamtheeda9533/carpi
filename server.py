#!/usr/bin/env python3
"""CarPi cluster server (Version F2).

  http://carpi.local:8000/         -> phone remote (pedal, brake, modes, settings)
  http://localhost:8000/cluster    -> the dash screen (opened full screen on the Pi)

Data path, identical in sim and obd modes:
  ECU (SimECU or ObdECU) -> Poller (one PID at a time, OBD timing) -> derive()
  -> websocket -> cluster smooths and draws at 60 fps.
"""
import asyncio
import json
import os
import time
from pathlib import Path

from aiohttp import web, WSMsgType

from datasource import Poller, RPM_PER_MPH

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
SETTINGS_FILE = HERE / "settings.json"
# changes whenever any file changes, so open screens reload themselves after an update
BUILD = str(int(max(p.stat().st_mtime for p in [HERE / "server.py", *WEB.glob("*.*"), *(HERE / "native").glob("*.py")])))
DEFAULTS = {
    "source": "sim",          # "sim" = phone pedal, "obd" = real car
    "obd_port": "",           # empty = auto-detect the USB adapter
    "obd_query_ms": 120,      # sim only: time one ISO 9141-2 request takes
    "mode": "sport",          # comfort / sport / auto
    "car": "gt",              # highway view car: gt / roadster / track
    "highway": True,          # allow the highway cruise view
    "volume": 70,
    "sound": True,
    "brightness": 100,
    "speed_limit": 35,
}


def read_uptime():
    try:
        return float(open("/proc/uptime").read().split()[0])
    except Exception:
        return None


def launch_text():
    try:
        p = open("/tmp/carpi-launch-uptime").read().split()
        return f"{float(p[0]):.1f} s (started by {p[1] if len(p) > 1 else 'login'})"
    except Exception:
        return "not yet"


async def run_text(*cmd):
    try:
        p = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(p.communicate(), 20)
        return out.decode(errors="replace").strip()
    except Exception as e:
        return f"({' '.join(cmd)} failed: {e})"


def load_settings():
    s = dict(DEFAULTS)
    try:
        s.update(json.loads(SETTINGS_FILE.read_text()))
    except Exception:
        pass
    return s


def save_settings(s):
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=2))
    os.replace(tmp, SETTINGS_FILE)


class App:
    def __init__(self):
        self.settings = load_settings()
        self.clusters = set()
        self.phones = set()
        self.data = {"rpm": 0.0, "speed": 0.0, "throttle": 0.0, "load": 0.0,
                     "coolant": 0.0, "gear": 1, "sport": self.settings["mode"] == "sport",
                     "cruise_view": False}
        self.rates = {}          # pid -> list of arrival times (for Hz display)
        self.query_ms = 0.0
        self.cluster_info = {}
        self.last_pedal = 0.0
        self.speed_hist = []
        self.poller = None
        self.first_cluster_uptime = None
        self.server_start_uptime = read_uptime()
        self.marks = {}

    def mark(self, name):
        if name not in self.marks and len(self.marks) < 20:
            self.marks[name] = read_uptime()

    # ---------------------------------------------------------------- derive
    def publish(self, pid, value, dt):
        """Called by the poller for every OBD answer (sim or real)."""
        d = self.data
        key = {"RPM": "rpm", "SPEED": "speed", "THROTTLE_POS": "throttle",
               "ENGINE_LOAD": "load", "COOLANT_TEMP": "coolant"}[pid]
        d[key] = value
        now = time.monotonic()
        self.rates.setdefault(pid, []).append(now)
        self.rates[pid] = [t for t in self.rates[pid] if now - t < 3]
        self.query_ms = self.query_ms * 0.9 + dt * 1000 * 0.1

        # gear: not on OBD for this car, so work it out from rpm / speed
        if d["speed"] > 6 and d["rpm"] > 0:
            ratio = d["rpm"] / d["speed"]
            best = min(range(1, 5), key=lambda g: abs(RPM_PER_MPH[g] - ratio))
            if abs(RPM_PER_MPH[best] - ratio) / RPM_PER_MPH[best] < 0.18:
                d["gear"] = best
        elif d["speed"] <= 6:
            d["gear"] = 1

        # Auto mode: Sport above 4000 rpm, back below 3500
        m = self.settings["mode"]
        if m == "sport":
            d["sport"] = True
        elif m == "comfort":
            d["sport"] = False
        else:
            d["sport"] = d["rpm"] > 4000 or (d["sport"] and d["rpm"] > 3500)

        # Highway view: holding a steady speed above 45 mph for 1.5 s (cruising),
        # whether by foot or cruise control. Pressing hard or slowing down leaves it.
        if pid == "SPEED":
            self.speed_hist.append((now, d["speed"]))
        self.speed_hist = [(t, v) for t, v in self.speed_hist if now - t < 1.6]
        vals = [v for _, v in self.speed_hist]
        steady = (len(vals) >= 3 and now - self.speed_hist[0][0] > 1.2
                  and max(vals) - min(vals) < 2.5)
        if d["cruise_view"]:
            leave = d["speed"] < 40 or d["throttle"] > 50 or (len(vals) >= 2 and abs(vals[-1] - vals[0]) > 4)
            d["cruise_view"] = not leave and bool(self.settings.get("highway", True))
        else:
            d["cruise_view"] = steady and d["speed"] > 45 and d["throttle"] < 45 and bool(self.settings.get("highway", True))

        msg = json.dumps({"t": "data", "pid": key, **d})
        for ws in list(self.clusters):
            asyncio.ensure_future(self._send(ws, msg))

    async def _send(self, ws, msg):
        try:
            await ws.send_str(msg)
        except Exception:
            self.clusters.discard(ws)
            self.phones.discard(ws)

    def settings_msg(self):
        return json.dumps({"t": "settings", "build": BUILD, **self.settings})

    async def broadcast_settings(self):
        msg = self.settings_msg()
        for ws in list(self.clusters | self.phones):
            await self._send(ws, msg)

    # ---------------------------------------------------------------- poller
    async def start_poller(self):
        if self.poller:
            await self.poller.stop()
        self.poller = Poller(self.settings["source"], self.settings, self.publish)
        await self.poller.start()

    async def status_loop(self):
        while True:
            await asyncio.sleep(0.2)
            # deadman: if the phone stops sending, let go of the pedal
            if self.poller and time.monotonic() - self.last_pedal > 0.6:
                self.poller.car.gas_target = 0.0
                self.poller.car.brake_target = 0.0
            if not self.phones:
                continue
            car = self.poller.car if self.poller else None
            hz = {k: round(len(v) / 3, 1) for k, v in self.rates.items()}
            msg = json.dumps({
                "t": "status", **self.data,
                "source": self.settings["source"],
                "status": self.poller.status if self.poller else "",
                "hz": hz, "query_ms": round(self.query_ms),
                "cruise_on": bool(car and car.cruise),
                "cluster": self.cluster_info, "clusters": len(self.clusters),
            })
            for ws in list(self.phones):
                await self._send(ws, msg)

    # ---------------------------------------------------------------- web
    async def ws_handler(self, request):
        ws = web.WebSocketResponse(heartbeat=10)
        await ws.prepare(request)
        role = request.query.get("role", "phone")
        self.mark(role + " connected")
        if role == "cluster" and not self.first_cluster_uptime:
            self.first_cluster_uptime = read_uptime()
        (self.clusters if role == "cluster" else self.phones).add(ws)
        await ws.send_str(self.settings_msg())
        try:
            async for m in ws:
                if m.type != WSMsgType.TEXT:
                    continue
                try:
                    msg = json.loads(m.data)
                except ValueError:
                    continue
                await self.on_message(msg, role)
        finally:
            self.clusters.discard(ws)
            self.phones.discard(ws)
        return ws

    async def on_message(self, msg, role):
        t = msg.get("t")
        car = self.poller.car if self.poller else None
        if t == "pedal" and car:
            self.last_pedal = time.monotonic()
            car.gas_target = max(0.0, min(1.0, float(msg.get("gas", 0))))
            car.brake_target = max(0.0, min(1.0, float(msg.get("brake", 0))))
        elif t == "cruise" and car:
            car.set_cruise(bool(msg.get("on")))
        elif t == "set":
            changed_source = False
            for k, v in msg.items():
                if k in DEFAULTS and k != "t":
                    if k == "source" and v not in ("sim", "obd"):
                        continue
                    if k == "source" and v != self.settings["source"]:
                        changed_source = True
                    self.settings[k] = v
            save_settings(self.settings)
            if changed_source:
                await self.start_poller()
            await self.broadcast_settings()
        elif t == "power" and role == "phone":
            # safe power-off / restart from the phone (Pi OS lets the main user sudo)
            cmd = ["sudo", "-n", "/sbin/shutdown", "-r" if msg.get("restart") else "-h", "now"]
            await asyncio.create_subprocess_exec(*cmd)
        elif t == "mark" and role == "cluster":
            self.mark(str(msg.get("m", ""))[:60])
        elif t == "fps" and role == "cluster":
            self.cluster_info = {k: msg.get(k) for k in ("fps", "drawn", "w", "h")}

    async def on_startup(self, app):
        await self.start_poller()
        app["status"] = asyncio.create_task(self.status_loop())


def main():
    a = App()
    app = web.Application()
    app.router.add_get("/ws", a.ws_handler)

    def page(name):
        async def handler(request):
            a.mark("page " + name + " requested")
            resp = web.FileResponse(WEB / name)
            resp.headers["Cache-Control"] = "no-store"
            return resp
        return handler

    async def boot_report(request):
        f = lambda v: f"{v:.1f} s" if v else "not yet"
        parts = [
            "CarPi boot report",
            f"Linux running -> CarPi server started: {f(a.server_start_uptime)}",
            f"Linux running -> screen program launched: {launch_text()}",
            f"Linux running -> dash screen showing cluster: {f(a.first_cluster_uptime)}",
            f"Dash screen: {(HERE / '.browser').read_text().strip() if (HERE / '.browser').exists() else 'native (no browser)'}",
            f"Dash screen speed: {a.cluster_info.get('fps', '?')} fps possible, {a.cluster_info.get('drawn', '?')} fps drawn (measure while pressing the gas; when idle it only redraws when something moves)",
            "(add about 5-8 s for the Pi's own start before Linux)",
            "", "== screen start steps (seconds after Linux started) ==",
            (open("/tmp/carpi-screen-steps").read().strip() if os.path.exists("/tmp/carpi-screen-steps") else ""),
            "\n".join(f"{v:5.1f}  {k}" for k, v in sorted(a.marks.items(), key=lambda kv: kv[1])),
            "", "== systemd-analyze ==", await run_text("systemd-analyze"),
            "", "== slowest services ==", "\n".join((await run_text("systemd-analyze", "blame")).splitlines()[:20]),
            "", "== critical chain ==", await run_text("systemd-analyze", "critical-chain"),
            "", "== boot device ==", await run_text("findmnt", "-n", "-o", "SOURCE", "/"),
            await run_text("cat", "/proc/cmdline"),
            "", "== EEPROM boot settings ==", await run_text("rpi-eeprom-config"),
            "", "== dash screen service ==",
            "native: " + await run_text("systemctl", "is-active", "carpi-dash.service") + "   browser: " + await run_text("systemctl", "is-active", "carpi-screen.service"),
            await run_text("journalctl", "-b", "-u", "carpi-dash", "-u", "carpi-screen", "-n", "25", "--no-pager", "-o", "short-monotonic"),
            "", "== screen service wait chain ==", await run_text("systemd-analyze", "critical-chain", "carpi-dash.service"),
            await run_text("journalctl", "-b", "-u", "user@1000", "-n", "12", "--no-pager", "-o", "short-monotonic"),
            "", "== Pi firmware log (before Linux) ==",
            "\n".join((await run_text("sudo", "-n", "vclog", "--msg")).splitlines()[:60]),
            "", "== config.txt ==", await run_text("grep", "-v", "^#", "/boot/firmware/config.txt"),
            "", "== fast boot ==", "on" if (HERE / ".fastboot").exists() else "off",
        ]
        return web.Response(text="\n".join(parts), headers={"Cache-Control": "no-store"})

    app.router.add_get("/boot", boot_report)
    async def ping(request):
        return web.Response(text="ok")
    app.router.add_get("/boot-ping", ping)
    app.router.add_get("/", page("phone.html"))
    app.router.add_get("/cluster", page("cluster.html"))
    app.router.add_static("/static", WEB)
    app.on_startup.append(a.on_startup)
    port = int(os.environ.get("CARPI_PORT", "8000"))
    print(f"CarPi F2 running: phone http://carpi.local:{port}  cluster http://localhost:{port}/cluster")
    web.run_app(app, host="0.0.0.0", port=port, print=None)


if __name__ == "__main__":
    main()
