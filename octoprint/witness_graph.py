# coding=utf-8
"""Puts the witness box's readings on OctoPrint's temperature graph.

Needs two other plugins: "MQTT", connected to the same broker as the box, and "Plotly Temp Graph", which draws the lines.
Optional: the witness works the same without this. It only shows numbers, and never talks to the printer.
https://github.com/KK4HFJ/printer-witness
"""
import json
import math
import threading
import time
from collections import deque

import octoprint.plugin

# names on the wire (the first one with a number wins), line's name in OctoPrint, label on the graph, color,
# and how to write a number (Plotly Temp Graph puts degrees C on everything unless told otherwise)
# "air" is the SHTC3, for boxes that have one. "temp" is the DS18B20. Once an SHTC3 has been seen, "temp" is never used.
LINES = ((("air", "temp"), "Enclosure", "Enclosure \u00b0C", "#c2255c", ""),
         (("humidity",), "Humidity", "Humidity %", "#0b7285", "<b>%{y:.1f}%</b> "),
         (("shake",), "Vibration", "Vibration mg", "#868e96", "<b>%{y:.1f} mg</b> "))
STALE_S = 10        # no message for this long: the lines stop
SMOOTH = 5          # draw the average of this many messages


class WitnessGraph(octoprint.plugin.StartupPlugin, octoprint.plugin.SettingsPlugin):

    def __init__(self):
        self._lock, self._recent, self._at, self._told = threading.Lock(), deque(maxlen=SMOOTH), None, False
        self._shtc3 = False                             # has this box ever sent an SHTC3 temperature?

    def get_settings_defaults(self):
        return {"topic": "lab/witness/printer/now", "lines_added": False, "shtc3_seen": False}

    # ---------- starting ----------
    def on_after_startup(self):
        self._shtc3 = self._settings.get_boolean(["shtc3_seen"])
        helpers = self._plugin_manager.get_helpers("mqtt", "mqtt_subscribe")
        if not helpers or "mqtt_subscribe" not in helpers:
            self._logger.error("The MQTT plugin is missing or turned off, so there is nothing to draw")
        else:
            topic = self._settings.get(["topic"])
            helpers["mqtt_subscribe"](topic, self.on_message)
            self._logger.info(f"Listening to {topic}")
        self.add_lines()

    def add_lines(self):
        """Once only: name the lines and put them on the second graph, which has its own scale. After that, change
        them in Plotly Temp Graph's settings, and they stay changed."""
        graph = self._plugin_manager.get_plugin_info("plotlytempgraph")
        if graph is None or not graph.enabled:
            self._logger.error("Plotly Temp Graph is missing or turned off, so nothing will draw the lines")
            return
        if self._settings.get_boolean(["lines_added"]):
            return
        try:
            theirs = graph.implementation._settings
            lines = [dict(x) for x in theirs.get(["name_map"], merged=True)]
            have = {x.get("identifier") for x in lines}
            for _, name, label, color, number in LINES:
                if f"{name} actual" not in have:
                    lines.append({"identifier": f"{name} actual", "label": label, "color": color, "hover_color": "",
                                  "hover_template": number, "hidden": False, "use_fahrenheit": False, "use_sub_plot": True})
            theirs.set(["name_map"], lines)
            theirs.save()
            self._settings.set_boolean(["lines_added"], True)
            self._settings.save()
        except Exception:
            self._logger.exception("Couldn't set up the lines. Do it by hand in Plotly Temp Graph's settings")

    # ---------- the box speaks, about once a second ----------
    def on_message(self, topic, payload, retained=None, **kwargs):
        if retained:
            return                                      # an old message kept by the broker, not a reading from now
        try:
            said = json.loads(payload)
            reading = {}
            first = not self._shtc3 and type(said.get("air")) in (int, float) and math.isfinite(said["air"])
            for wires, name, *_ in LINES:
                if "air" in wires and (first or self._shtc3):
                    wires = ("air",)                    # a dead SHTC3 leaves a gap, not the other sensor's temperature
                good = [float(said[w]) for w in wires if type(said.get(w)) in (int, float) and math.isfinite(said[w])]
                if good:
                    reading[name] = good[0]
        except (ValueError, TypeError, AttributeError, OverflowError):
            return
        with self._lock:
            if first:
                self._shtc3 = True
                self._recent.clear()                    # don't average the two sensors together
            self._recent.append(reading)
            self._at = time.monotonic()
        if first:
            self.remember_shtc3()

    def remember_shtc3(self):
        """A box says the same thing for a dead SHTC3 as for none at all, so keep this through restarts."""
        try:
            self._settings.set_boolean(["shtc3_seen"], True)
            self._settings.save()
        except Exception:
            self._logger.exception("Couldn't save that this box has an SHTC3")

    def now(self):
        """{line's name: number, or None when the box is silent or that sensor is dead}"""
        with self._lock:
            fresh = self._at is not None and time.monotonic() - self._at <= STALE_S
            if not fresh:
                self._recent.clear()
            recent = list(self._recent)
        out = {}
        for _, name, *_ in LINES:
            alive = recent and name in recent[-1]       # judged by the newest message: a dead sensor sends null
            numbers = [r[name] for r in recent if name in r]
            out[name] = round(sum(numbers) / len(numbers), 1) if alive else None
        return out

    # ---------- OctoPrint reads the printer's temperatures ----------
    def on_temperatures(self, comm, temps):
        if not temps:
            return temps
        for name, number in self.now().items():
            if number is not None:
                temps[name] = (number, None)
            else:
                self.forget(comm, name)
        return temps

    def forget(self, comm, name):
        """OctoPrint keeps repeating the last number it was given, and has no way to say "no reading". A dead sensor would
        look like a steady one, so blank it at the source. If OctoPrint ever changes inside, say so once and carry on."""
        try:
            comm.last_temperature._custom[name] = (None, None)
        except Exception:
            if not self._told:
                self._told = True
                self._logger.warning("Can't blank old readings in this version of OctoPrint: a silent box shows as a flat line")


__plugin_name__ = "Witness Graph"
__plugin_version__ = "0.1.2"
__plugin_description__ = "Shows the printer witness's temperature, humidity and vibration on the temperature graph"
__plugin_author__ = "Steve Spence, KK4HFJ"
__plugin_license__ = "MIT"
__plugin_url__ = "https://github.com/KK4HFJ/printer-witness"
__plugin_pythoncompat__ = ">=3.7,<4"
__plugin_implementation__ = WitnessGraph()
__plugin_hooks__ = {"octoprint.comm.protocol.temperatures.received": __plugin_implementation__.on_temperatures}
