#!/usr/bin/env python3
"""Compares what OctoPrint says the printer is doing with what the witness box sees. Watch-only: it never sends
OctoPrint or the box a command.

  python3 check.py           watch, and keep a record
  python3 check.py learn     work out from the record what "moving" looks like, and save it
"""
import collections, csv, http.client, json, os, sys, threading, time, urllib.error, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
STILL_S = 120        # "not moving": at most STILL_SHARE of the last STILL_S seconds moved while printing
STILL_SHARE = 0.1    # so one knock on the bench doesn't hide a stall
START_S = 300        # but allow this long for the first movement after warming up
STRAY_S = 60         # "stray movement": at least STRAY_SHARE of the last STRAY_S seconds moved with nothing printing
STRAY_SHARE = 0.5    # so one quiet second doesn't hide it
SILENT_S = 5         # the box speaks every second; after this it isn't telling us anything
COLUMNS = ["time", "state", "ready", "shake_low", "shake_mid", "shake_high", "temp", "nozzle", "bed", "verdict"]


class Judge:
    """The rules, with no network or clock in them. Call step() once a second."""

    def __init__(self, moving_mg=None):
        self.moving_mg = moving_mg
        self._forget()

    def _forget(self, state=None):
        self.state, self.since, self.recent, self.started = state, None, collections.deque(), False

    def _share(self, now, seconds):
        """How much of the last so many seconds moved, or None if we haven't watched that long yet."""
        last = [m for t, m in self.recent if now - t < seconds]
        return sum(last) / len(last) if now - self.since >= seconds - 1 else None

    def step(self, now, seen, age, printer):
        """seen: the box's last message or None. age: seconds since it came. printer: see Printer.read."""
        if seen is None or age > SILENT_S:
            return self._lost("blind", "no word from the witness box")
        if seen.get("hot"):
            return "hot", f"{seen['temp']:.0f} C at the sensor"       # true whatever else is going on
        if seen.get("shake") is None:
            return self._lost("blind", f"vibration sensor: {seen.get('sensor')}")
        if printer is None:
            return self._lost("blind", "no answer from OctoPrint")
        if self.moving_mg is None:
            return "learning", f"{seen['shake']:.0f} mg, printer {printer['state']}"
        state = "printing" if printer["state"] == "printing" and printer["ready"] else "idle" if printer["state"] == "idle" else None
        if state != self.state or self.since is None:                  # heating up or paused: neither rule applies
            self._forget(state)
            self.since = now
        moving = seen["shake"] >= self.moving_mg
        self.recent.append((now, moving))
        while now - self.recent[0][0] >= max(STILL_S, STRAY_S): self.recent.popleft()
        if state == "printing":
            if not self.started and sum(m for _, m in self.recent) >= 10:   # first real movement: the two minutes count from
                self.started, self.since = True, now                       # here, or the quiet wait before it looks like a stall
                self.recent.clear(); self.recent.append((now, moving))
            share = self._share(now, STILL_S)
            if share is not None and share <= STILL_SHARE and (self.started or now - self.since >= START_S):
                return "not moving", f"OctoPrint says printing, but almost no movement in the last {STILL_S // 60} min"
        if state == "idle":
            share = self._share(now, STRAY_S)
            if share is not None and share >= STRAY_SHARE:
                return "stray movement", f"moving for {share:.0%} of the last minute with nothing printing"
        return "agrees", printer["state"]

    def _lost(self, *verdict):                                         # a gap is not evidence of stillness
        self._forget()
        return verdict


def understand(body):
    """OctoPrint's /api/printer, boiled down to what the judge needs."""
    f, t = body.get("state", {}).get("flags", {}), body.get("temperature", {})
    if f.get("error") or f.get("closedOrError"): state = "error"
    elif f.get("paused") or f.get("pausing") or f.get("resuming"): state = "paused"
    elif f.get("cancelling"): state = "cancelling"
    elif f.get("finishing"): state = "finishing"
    elif f.get("printing"): state = "printing"
    else: state = "idle"
    heaters = [h for k, h in t.items() if (k == "bed" or k.startswith("tool")) and h.get("actual") is not None]
    set_ = [h for h in heaters if (h.get("target") or 0) > 0]
    ready = bool((t.get("tool0") or {}).get("target")) and all(h["actual"] >= h["target"] - 5 for h in set_)
    return {"state": state, "ready": ready, "nozzle": (t.get("tool0") or {}).get("actual"), "bed": (t.get("bed") or {}).get("actual")}


def ask(url, key):
    try:
        with urllib.request.urlopen(urllib.request.Request(url + "/api/printer", headers={"X-Api-Key": key}), timeout=4) as r:
            return understand(json.load(r))
    except urllib.error.HTTPError as e:
        if e.code == 409:                                              # OctoPrint is up, the printer is off
            return {"state": "off", "ready": False, "nozzle": None, "bed": None}
        if e.code in (401, 403): say(f"OctoPrint refused the key ({e.code})")
    except (OSError, ValueError, http.client.HTTPException):           # the last: a garbled answer, as when it is starting
        pass
    return None


class Reporter(threading.Thread):
    """Posts the verdict to an alert service when it changes and once a minute, so silence there means trouble here.
    It has its own thread, so a slow or missing network never holds up the watching."""
    EVERY_S, RETRY_S, STALE_S = 60, 15, 10

    def __init__(self, url, key, send=None):
        super().__init__(daemon=True)
        self.url, self.key, self.send = url, key, send or self._post
        self.latest, self.at, self.changed, self.failing = None, 0.0, threading.Event(), False

    def tell(self, verdict, why):
        new = self.latest is None or verdict != self.latest[0]
        self.latest, self.at = (verdict, why), time.monotonic()
        if new: self.changed.set()

    def once(self):
        """True if it was sent. Says nothing if the watching has stopped, so a stale "all is well" never goes out."""
        self.changed.clear()
        if self.latest is None or time.monotonic() - self.at > self.STALE_S: return False
        try: self.send(*self.latest)
        except Exception as e:                                         # whatever it is, this thread must live to try again
            if not self.failing: say(f"alert service: {type(e).__name__}: {e}")
            self.failing = True
            return False
        if self.failing: say("alert service: working again")
        self.failing = False
        return True

    def _post(self, verdict, why):
        body = json.dumps({"verdict": verdict, "why": why}).encode()
        q = urllib.request.Request(self.url, body, {"Content-Type": "application/json", "x-watch-key": self.key})
        with urllib.request.urlopen(q, timeout=10): pass

    def run(self):
        wait = None                                                    # nothing to say before the first verdict
        while True:
            self.changed.wait(wait)
            wait = self.EVERY_S if self.once() else self.RETRY_S
            if wait == self.RETRY_S: time.sleep(1)


def say(s):
    print(time.strftime("%H:%M:%S"), s, flush=True)


def pick(values, share):
    v = sorted(values)
    return v[min(len(v) - 1, int(share * len(v)))]


def settled(rows):
    """Leaves out the rows on either side of a change of state: part of those ten seconds belonged to the other state."""
    kind = [(r["state"], r["ready"]) for r in rows]
    return [r for i, r in enumerate(rows) if kind[max(i - 1, 0)] == kind[i] == kind[min(i + 1, len(rows) - 1)]]


def learn(rows):
    """Finds the line between still and moving, or says why it can't. Each row is ten seconds."""
    rows = settled(rows)
    still = [float(r["shake_mid"]) for r in rows if r["state"] == "idle" and r["shake_mid"]]
    going = [float(r["shake_mid"]) for r in rows if r["state"] == "printing" and r["ready"] == "1" and r["shake_mid"]]
    if len(still) < 60: return None, f"needs 10 minutes of idle, has {len(still) / 6:.0f}"
    if len(going) < 360: return None, f"needs an hour of printing, has {len(going) / 6:.0f} minutes"
    top, bottom = pick(still, 0.95), pick(going, 0.02)      # 0.95: a bump or two while idle doesn't count
    facts = f"idle mostly stays under {top:.1f} mg, printing mostly stays over {bottom:.1f} mg"
    if bottom < 1.5 * top: return None, facts + ". Too close to tell apart: move the sensor nearer the motors and record again"
    return round((top * bottom) ** 0.5, 1), facts


def settings():
    f = HERE / ".env"
    for line in f.read_text().splitlines() if f.exists() else []:
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1); os.environ.setdefault(k.strip(), v.strip())
    need = ["OCTOPRINT_URL", "OCTOPRINT_READ_KEY", "BROKER", "BROKER_USER", "BROKER_PASSWORD"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing: raise SystemExit("Set these in .env: " + ", ".join(missing))
    return {k: os.environ[k] for k in need}


def watch():
    import paho.mqtt.client as M
    s, box = settings(), {"seen": None, "at": 0.0}
    base = "lab/witness/" + os.environ.get("WITNESS", "printer")

    def on(c, u, m):
        if m.retain: return                                            # old news
        try: d = json.loads(m.payload)
        except ValueError: return
        if isinstance(d, dict) and isinstance(d.get("shake"), (int, float, type(None))): box.update(seen=d, at=time.monotonic())

    c = M.Client(M.CallbackAPIVersion.VERSION2, client_id="witness-check")
    c.username_pw_set(s["BROKER_USER"], s["BROKER_PASSWORD"])
    c.on_connect = lambda c, *a: c.subscribe(base + "/now")
    c.on_message = on
    c.connect_async(s["BROKER"], int(os.environ.get("BROKER_PORT", "1883"))); c.loop_start()

    url, key = os.environ.get("ALERT_URL"), os.environ.get("ALERT_KEY")
    if url and not (url.startswith("https://") and key): raise SystemExit("ALERT_URL must start with https:// and needs ALERT_KEY")
    reporter = Reporter(url, key) if url else None
    if reporter: reporter.start()

    limits = HERE / "limits.json"
    judge = Judge(json.loads(limits.read_text())["moving_mg"] if limits.exists() else None)
    say("learning: recording only" if judge.moving_mg is None else f"moving means {judge.moving_mg} mg or more")
    log, new = HERE / "history.csv", not (HERE / "history.csv").exists()
    last, printer, asked, shakes, states, count = None, None, 0.0, [], set(), 0
    with open(log, "a", newline="") as fh:
        w = csv.writer(fh)
        if new: w.writerow(COLUMNS)
        while True:
            now = time.monotonic()
            if now - asked >= 5 or asked == 0: printer, asked = ask(s["OCTOPRINT_URL"].rstrip("/"), s["OCTOPRINT_READ_KEY"]), now
            seen, age = box["seen"], now - box["at"]
            verdict, why = judge.step(now, seen, age, printer)
            if age <= SILENT_S and seen and seen["shake"] is not None: shakes.append(seen["shake"])
            states.add((printer or {}).get("state", ""))
            if reporter: reporter.tell(verdict, why)
            if verdict != last:
                say(f"{verdict}: {why}")
                with open(HERE / "events.jsonl", "a") as e: e.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "verdict": verdict, "why": why}) + "\n")
                last = verdict
            c.publish(base + "/verdict", json.dumps({"verdict": verdict, "why": why, "at": int(time.time())}), retain=True)
            count += 1
            if count % 10 == 0:
                p, v = printer or {}, sorted(shakes)
                w.writerow([time.strftime("%Y-%m-%dT%H:%M:%S%z"), p.get("state", "") if len(states) == 1 else "changing", int(p.get("ready", False)),
                            *([v[0], v[len(v) // 2], v[-1]] if v else ["", "", ""]),
                            (seen or {}).get("temp") if age <= SILENT_S else "", p.get("nozzle"), p.get("bed"), verdict])
                fh.flush(); shakes, states = [], set()
            time.sleep(max(0, 1 - (time.monotonic() - now)))


def main():
    if sys.argv[1:] == ["learn"]:
        with open(HERE / "history.csv", newline="") as fh: line, facts = learn(list(csv.DictReader(fh)))
        if line is None: raise SystemExit("Not yet: " + facts)
        (HERE / "limits.json").write_text(json.dumps({"moving_mg": line, "learned": time.strftime("%Y-%m-%d")}) + "\n")
        print(f"{facts}. Anything from {line} mg up now counts as moving. Restart check.py to use it.")
    elif sys.argv[1:]: raise SystemExit(__doc__)
    else:
        try: watch()
        except KeyboardInterrupt: pass


if __name__ == "__main__": main()
