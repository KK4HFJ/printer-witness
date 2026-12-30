#!/usr/bin/env python3
"""Bench tests for the witness box on an ESP32-S3.

  python run_bench.py --port COM5            nothing connected but USB, nobody needed, about two minutes
  python run_bench.py --port COM5 sensors    with the GY-521 and DS18B20 wired, and you at the bench

Needs pyserial, esptool and paho-mqtt. The network settings come from BENCH_SSID, BENCH_WIFI_PASS, BENCH_BROKER,
BENCH_MQTT_USER and BENCH_MQTT_PASS, or it asks. They go to the board over USB and are never written to a file.

It ERASES the board, after saving what was on it. It needs a special build of the sketch; the README has the command.
"""
import argparse, getpass, json, os, subprocess, sys, time
from pathlib import Path
import serial
import serial.tools.list_ports

HERE = Path(__file__).resolve().parent
BRIDGES = {(0x10C4, 0xEA60), (0x1A86, 0x7523), (0x1A86, 0x55D3), (0x1A86, 0x55D4), (0x0403, 0x6001)}  # CP210x, CH340, CH343, CH9102, FTDI
KEYS = ("BENCH_SSID", "BENCH_WIFI_PASS", "BENCH_BROKER", "BENCH_MQTT_USER", "BENCH_MQTT_PASS")
BASE = "lab/witness/printer/"                 # the only topics this script reads, writes or clears
log = open(HERE / f"bench_{time.strftime('%Y%m%d-%H%M%S')}.log", "w", encoding="utf-8")
bad, conf = [], {}


def say(s): print(s, flush=True); log.write(s + "\n"); log.flush()


def ok(name, good, detail=""):
    say(f"    {'PASS' if good else 'FAIL'} {name}{': ' + str(detail) if detail != '' else ''}")
    if not good: bad.append(name)


def ask(text): input(f"    >>> {text}, then press Enter. ")


def guard(port):
    """Refuse anything that isn't plainly an ESP32's USB-serial chip."""
    for p in serial.tools.list_ports.comports():
        if p.device.upper() == port.upper() or os.path.realpath(p.device) == os.path.realpath(port):
            if p.vid == 0x2C99 or "prusa" in f"{p.manufacturer} {p.product}".lower(): sys.exit("STOP: that port is the Prusa printer.")
            if p.vid == 0x303A: sys.exit("STOP: that is the socket marked USB. Move the cable to the one marked COM or UART.")
            if (p.vid, p.pid) not in BRIDGES: sys.exit(f"STOP: {port} ({p.vid}:{p.pid} {p.product}) is not a known ESP32 USB chip.")
            return p.device
    sys.exit(f"STOP: {port} not found.")


def esptool(port, *args):
    r = subprocess.run([sys.executable, "-m", "esptool", "--chip", "esp32s3", "--port", port, "--baud", "460800", *args], capture_output=True, text=True)
    if r.returncode: say((r.stdout + r.stderr)[-1500:]); sys.exit("STOP: esptool failed.")


class Board:
    def __init__(self, port):
        self.s = serial.Serial()
        self.s.port, self.s.baudrate, self.s.timeout = port, 115200, 0.2
        self.s.dtr = self.s.rts = False
        self.s.open(); self.reset()

    def reset(self): self.s.rts = True; time.sleep(0.1); self.s.rts = False

    def wait(self, text, seconds):
        end = time.time() + seconds
        while time.time() < end:
            line = self.s.readline().decode(errors="replace").strip()
            if line.startswith("BENCH"):
                say("    " + line)
                if line.startswith("BENCH FAIL"): bad.append(line)
            elif line: log.write("    . " + line + "\n")
            if text in line: return True
        say(f"    TIMEOUT waiting for {text!r}"); bad.append(f"timeout waiting for {text!r}")
        return False

    def send(self, line): self.s.write((line + "\n").encode()); self.s.flush()

    def config(self, wait=10):
        if not self.wait("BENCH WANT CONFIG", wait): sys.exit("STOP: the board isn't talking.")
        for k in KEYS: self.send(conf[k]); time.sleep(0.05)
        self.wait("BENCH READY", 60)


class Mqtt:
    def __init__(self):
        import paho.mqtt.client as M
        self.got, self.nows = {}, []
        self.c = M.Client(M.CallbackAPIVersion.VERSION2, client_id="witness-bench")
        self.c.username_pw_set(conf["BENCH_MQTT_USER"], conf["BENCH_MQTT_PASS"])
        self.c.on_connect = lambda c, *a: c.subscribe([(BASE + t, 0) for t in ("status", "about", "now")])
        self.c.on_message = self._on
        self.c.connect(conf["BENCH_BROKER"], int(os.environ.get("BENCH_PORT", "1883"))); self.c.loop_start(); time.sleep(1)
        self.clear()

    def _on(self, c, u, m):
        t, v = m.topic[len(BASE):], m.payload.decode()
        if t == "now": self.nows.append((time.time(), json.loads(v)))
        elif v: self.got[t] = v

    def clear(self):
        for t in ("status", "about"): self.c.publish(BASE + t, b"", retain=True)
        time.sleep(0.5); self.got.clear()

    def status(self, name, value, seconds):
        t0 = time.time()
        while time.time() - t0 < seconds and self.got.get("status") != value: time.sleep(0.05)
        ok(name, self.got.get("status") == value, f"{time.time() - t0:.1f} s")

    def listen(self, seconds): n = len(self.nows); time.sleep(seconds); return self.nows[n:]

    def until(self, name, test, seconds, show):
        n, t0 = len(self.nows), time.time()
        while time.time() - t0 < seconds:
            for _, d in self.nows[n:]:
                if test(d): ok(name, True, f"{show(d)} after {time.time() - t0:.0f} s"); return d
            time.sleep(0.1)
        ok(name, False, f"last was {self.nows[-1][1] if self.nows else None}")

    def close(self): self.clear(); self.c.loop_stop(); self.c.disconnect()


def basics(q):
    q.status("online", "online", 10)
    about = json.loads(q.got.get("about", "{}"))
    ok("says what it is", about.get("kind") == "witness" and about.get("controls") == [] and [m["name"] for m in about.get("measures", [])] == ["shake", "temp", "air", "humidity"], about.get("chip"))
    got = q.listen(20); gaps = [b[0] - a[0] for a, b in zip(got, got[1:])]
    ok("speaks once a second", 18 <= len(got) <= 22 and max(gaps, default=9) < 1.6, f"{len(got)} in 20 s, longest gap {max(gaps, default=0):.2f} s")
    ns = [d["n"] for _, d in got]; ok("none missed", ns == list(range(ns[0], ns[0] + len(ns))) if ns else False)
    return [d for _, d in got]


def t_bare(b, q):
    got = basics(q)
    ok("no vibration sensor reads null, not zero", got and all(d["shake"] is None and d["sensor"] == "no answer" for d in got))
    ok("no temperature sensor reads null", got and all(d["temp"] is None and d["hot"] is False for d in got))
    ok("no humidity sensor reads null", got and all(d["air"] is None and d["humidity"] is None for d in got))
    b.send("HANG"); b.wait("BENCH HANGING", 3); t = time.time(); b.config(20); ok("stuck program restarts by itself", True, f"{time.time() - t:.0f} s with reconnecting")
    q.got.pop("status", None); time.sleep(1); b.send("DIE"); b.wait("BENCH DYING", 3); q.status("dead board reported offline", "offline", 45)


def t_sensors(b, q):
    say("    >>> Hands off the bench for 20 seconds"); got = basics(q)
    shake = [d["shake"] for d in got if d["shake"] is not None]; temp = [d["temp"] for d in got if d["temp"] is not None]
    ok("vibration sensor answers", len(shake) == len(got) > 0, set(d["sensor"] for d in got)); ok("about 200 readings a second", got and all(190 <= d["samples"] <= 200 for d in got), sorted({d["samples"] for d in got}))
    if not shake: return
    floor = sorted(shake)[len(shake) // 2]; say(f"    STILL middle {floor} mg, lowest {min(shake)}, highest {max(shake)}")
    ok("quiet when still", floor < 15, f"{floor} mg")
    ok("temperature sensible", len(temp) >= len(got) - 1 and all(5 < t < 50 for t in temp), temp[-1:] )
    say("    >>> Drum your fingers on the bench by the sensor"); q.until("feels the bench", lambda d: (d["shake"] or 0) > max(3 * floor, 15), 30, lambda d: f"{d['shake']} mg")
    if temp: say("    >>> Hold the temperature sensor between your fingers"); q.until("feels warm fingers", lambda d: (d["temp"] or 0) > temp[-1] + 1.5, 60, lambda d: f"{d['temp']} C")
    say("    >>> Pull the SDA wire off the sensor"); q.until("a lost sensor reads null, not zero", lambda d: d["shake"] is None, 30, lambda d: d["sensor"])
    say("    >>> Put it back"); q.until("and comes back by itself", lambda d: d["shake"] is not None, 30, lambda d: f"{d['shake']} mg")


def main():
    a = argparse.ArgumentParser(); a.add_argument("--port", required=True); a.add_argument("--no-backup", action="store_true")
    a.add_argument("tests", nargs="*", default="bare", choices=["bare", "sensors"]); o = a.parse_args()
    tests = [o.tests] if isinstance(o.tests, str) else o.tests
    port = guard(o.port)
    for k in KEYS: conf[k] = os.environ.get(k) or (getpass.getpass if "PASS" in k else input)(f"{k}: ")
    image = HERE / "witness-bench.bin"
    if not image.exists(): sys.exit("STOP: no witness-bench.bin here. Build it first; the README has the command.")
    f = HERE / "board_backup.bin"
    if not o.no_backup and not f.exists():
        say("Saving what is on the board now. Up to eight minutes for a 16 MB board. Keep the file here: it may hold a Wi-Fi password.")
        esptool(port, "read_flash", "0", "ALL", str(f))
    if "sensors" in tests: ask("Wire up both sensors with the USB cable unplugged, then plug it back in")
    esptool(port, "erase_flash"); esptool(port, "write_flash", "0x0", str(image))
    for t in tests:
        say(f"\n=== {t}"); b, q = Board(port), Mqtt()
        try: b.config(); {"bare": t_bare, "sensors": t_sensors}[t](b, q)
        finally: q.close(); b.s.close()
    say("\nALL OK" if not bad else "\nPROBLEMS:\n  " + "\n  ".join(bad))
    sys.exit(bool(bad))


if __name__ == "__main__": main()
