"""Car data sources for the CarPi cluster (Version F2).

One poller feeds the cluster in both modes:
  * "sim": a simulated 2000 Solara V6 (driven by the phone pedal) plays the role of
    the car's computer (ECU). The poller asks it for one value at a time and waits
    the same time a real ISO 9141-2 OBD query takes, so values arrive at the same
    slow rate and with the same rounding as the real car.
  * "obd": python-OBD talks to a USB OBD-II adapter. Same poller, same schedule.

Switching is one setting: "source" in settings.json (or the phone page).
"""
import asyncio
import math
import random
import time

# ---------------------------------------------------------------- simulated car
# 2000 Solara SLE V6: 1MZ-FE, ~200 hp, 4-speed automatic (A541E style ratios)
# 205/65R15 tyres. rpm per mph in each gear (gear ratio x final drive x tyre):
RPM_PER_MPH = [0, 133.0, 73.5, 47.5, 35.0]
IDLE = 700.0
REDLINE = 6200.0


def torque_curve(rpm):
    """Normalised torque, peak ~4400 rpm."""
    x = rpm / 1000.0
    return max(0.45, min(1.0, 0.55 + 0.17 * x - 0.0195 * x * x))


class SimCar:
    """Physics of the car. Inputs come from the phone; runs at 100 Hz."""

    def __init__(self):
        self.gas_target = 0.0     # pedal on phone, 0..1
        self.brake_target = 0.0
        self.throttle = 0.0       # what the engine actually gets (smoothed)
        self.brake = 0.0
        self.speed = 0.0          # mph
        self.rpm = IDLE
        self.gear = 1
        self.load = 0.15
        self.coolant = 88.0       # deg C
        self.shift_timer = 0.0
        self.last_shift = 0.0
        self.cruise = False
        self.cruise_speed = 0.0
        self.t = 0.0

    # cruise control, like the car's own stalk
    def set_cruise(self, on):
        if on and self.speed > 25:
            self.cruise, self.cruise_speed = True, self.speed
        else:
            self.cruise = False

    def step(self, dt):
        self.t += dt
        if self.brake_target > 0.05 or self.gas_target > 0.05:
            if self.brake_target > 0.05:
                self.cruise = False
        pedal = self.gas_target
        if self.cruise:
            # simple speed-hold controller, the driver's pedal can still add more
            err = self.cruise_speed - self.speed
            hold = 0.13 + self.speed * 0.0012 + err * 0.06
            pedal = max(pedal, min(0.6, max(0.0, hold)))
        # throttle body / pedal response
        self.throttle += (pedal - self.throttle) * min(1.0, dt * 9)
        self.brake += (self.brake_target - self.brake) * min(1.0, dt * 10)
        th = self.throttle

        g = self.gear
        coupled = self.speed * RPM_PER_MPH[g]
        locked = g == 4 and self.speed > 42 and th < 0.6
        # torque converter: engine can run above road speed when not locked
        conv = IDLE + th * 1600.0 * max(0.0, 1.0 - self.speed / 38.0)
        slip = 0.0 if locked else (0.04 + 0.08 * th) * coupled
        target = max(IDLE, coupled + slip, conv)
        if self.shift_timer > 0:
            self.shift_timer -= dt
        target = min(target, REDLINE + 150)
        k = 6.0 if target > self.rpm else 4.0
        self.rpm += (target - self.rpm) * min(1.0, dt * k)

        # acceleration in mph/s
        tc_mult = 1.0 + 0.9 * max(0.0, 1.0 - coupled / max(conv, 1.0)) if not locked else 1.0
        drive = th ** 0.75 * torque_curve(self.rpm) * 0.078 * RPM_PER_MPH[g] * tc_mult
        if self.rpm > REDLINE:
            drive = 0.0                                   # fuel cut
        if self.shift_timer > 0:
            drive *= 0.45
        creep = 0.45 * max(0.0, 1.0 - self.speed / 6.0) if th < 0.02 and self.brake < 0.05 else 0.0
        drag = 0.18 + 0.000165 * self.speed ** 2 + (0.35 if th < 0.02 else 0.0)
        braking = 15.0 * self.brake
        acc = drive + creep - (drag + braking if self.speed > 0.05 else 0.0)
        self.speed = max(0.0, min(130.0, self.speed + acc * dt))
        if self.speed < 0.05 and self.brake > 0.05:
            self.speed = 0.0

        # automatic gearbox: shift points move with throttle, like the real car
        up_rpm = min(5700.0, 1700 + 4200 * th ** 1.5)
        now = self.t
        if now - self.last_shift > 0.9:
            if g < 4 and max(coupled, self.rpm * 0.97 if th > 0.7 else 0) > up_rpm and self.speed > 8:
                self._shift(g + 1)
            elif g > 1:
                lower = self.speed * RPM_PER_MPH[g - 1]
                kick = th > 0.85 and lower < 4600
                coast = coupled < 1050
                part = th > 0.55 and coupled < 1500 + 1500 * th and lower < 5200
                if kick or coast or part:
                    self._shift(g - 1)
        if self.speed < 3:
            self.gear = 1

        self.load = min(1.0, max(0.12, 0.15 + 0.85 * th * torque_curve(self.rpm)))
        # warm-up is skipped; the engine sits at normal temp with a small wobble
        self.coolant = 88 + 2.0 * math.sin(self.t / 40.0)

    def _shift(self, g):
        self.gear = g
        self.last_shift = self.t
        self.shift_timer = 0.3


class SimECU:
    """Answers OBD requests from the simulated car, with OBD's own rounding."""

    def __init__(self, car):
        self.car = car

    def read(self, pid):
        c = self.car
        if pid == "RPM":
            return round(c.rpm * 4) / 4.0                  # 0.25 rpm steps
        if pid == "SPEED":
            return round(c.speed * 1.609344) / 1.609344    # whole km/h, as mph
        if pid == "THROTTLE_POS":
            return round((0.16 + 0.70 * c.throttle) * 255) * 100 / 255.0
        if pid == "ENGINE_LOAD":
            return round(c.load * 255) * 100 / 255.0
        if pid == "COOLANT_TEMP":
            return float(round(c.coolant))
        return None


# --------------------------------------------------------------- real car (OBD)
class ObdECU:
    """python-OBD wrapper. Blocking calls run in a worker thread."""

    def __init__(self, port=None):
        self.port = port or None
        self.conn = None
        self.cmds = {}
        self.status = "not connected"

    def connect(self):
        try:
            import obd  # installed by the installer into ~/carpi/venv
        except Exception:
            self.status = "python-OBD not installed"
            return False
        try:
            self.conn = obd.OBD(self.port, fast=False, timeout=1.0)
        except Exception as e:  # noqa
            self.status = f"adapter error: {e}"
            return False
        if not self.conn.is_connected():
            self.status = "no adapter / ignition off"
            return False
        self.cmds = {n: getattr(obd.commands, n) for n in
                     ("RPM", "SPEED", "THROTTLE_POS", "ENGINE_LOAD", "COOLANT_TEMP")}
        self.status = f"connected ({self.conn.protocol_name()})"
        return True

    def read(self, pid):
        if not self.conn:
            return None
        r = self.conn.query(self.cmds[pid])
        if r.is_null():
            return None
        v = r.value
        try:
            if pid == "SPEED":
                return float(v.to("mph").magnitude)
            return float(v.magnitude)
        except Exception:
            return None

    def close(self):
        try:
            if self.conn:
                self.conn.close()
        except Exception:
            pass
        self.conn = None


# --------------------------------------------------------------------- poller
# RPM most often (it drives the tach and the sound), speed next, the rest slowly.
SCHEDULE = ["RPM", "SPEED", "RPM", "THROTTLE_POS", "RPM", "SPEED", "RPM", "ENGINE_LOAD"]


class Poller:
    """Asks the ECU (sim or real) for one value at a time, forever.

    publish(pid, value, query_seconds) is called after each answer.
    """

    def __init__(self, source, settings, publish):
        self.source = source            # "sim" or "obd"
        self.settings = settings
        self.publish = publish
        self.car = SimCar()
        self.ecu = None
        self.task = None
        self.physics_task = None
        self.status = ""
        self.running = False

    async def start(self):
        self.running = True
        self.physics_task = asyncio.create_task(self._physics())
        self.task = asyncio.create_task(self._run())

    async def stop(self):
        self.running = False
        for t in (self.task, self.physics_task):
            if t:
                t.cancel()
        if isinstance(self.ecu, ObdECU):
            await asyncio.get_running_loop().run_in_executor(None, self.ecu.close)

    async def _physics(self):
        last = time.monotonic()
        while self.running:
            await asyncio.sleep(0.01)
            now = time.monotonic()
            if self.source == "sim":
                self.car.step(min(0.05, now - last))
            last = now

    async def _run(self):
        loop = asyncio.get_running_loop()
        i = 0
        last_slow = 0.0
        while self.running:
            if self.source == "sim":
                if not isinstance(self.ecu, SimECU):
                    self.ecu = SimECU(self.car)
                    self.status = "simulator (phone pedal)"
            else:
                if not isinstance(self.ecu, ObdECU) or not self.ecu.conn:
                    self.ecu = ObdECU(self.settings.get("obd_port") or None)
                    self.status = "connecting to OBD adapter..."
                    ok = await loop.run_in_executor(None, self.ecu.connect)
                    self.status = self.ecu.status
                    if not ok:
                        await asyncio.sleep(5)
                        continue

            pid = SCHEDULE[i % len(SCHEDULE)]
            i += 1
            now = time.monotonic()
            if now - last_slow > 5:
                pid, last_slow = "COOLANT_TEMP", now

            t0 = time.monotonic()
            if self.source == "sim":
                # wait like a real ISO 9141-2 request/answer, then read the value
                q = self.settings.get("obd_query_ms", 120) / 1000.0
                await asyncio.sleep(max(0.01, random.gauss(q, q * 0.15)))
                value = self.ecu.read(pid)
            else:
                try:
                    value = await loop.run_in_executor(None, self.ecu.read, pid)
                except Exception as e:  # adapter unplugged etc.
                    self.status = f"OBD error: {e}"
                    self.ecu.close()
                    await asyncio.sleep(2)
                    continue
            dt = time.monotonic() - t0
            if value is not None:
                self.publish(pid, value, dt)
