"""The OctoPrint plugin, without OctoPrint: only its readings and what it hands over."""
import importlib.util, json, sys, types
from pathlib import Path

plugin = types.ModuleType("octoprint.plugin"); plugin.StartupPlugin, plugin.SettingsPlugin = (type(n, (), {}) for n in ("A", "B"))
sys.modules.setdefault("octoprint", types.ModuleType("octoprint")); sys.modules["octoprint"].plugin = plugin
sys.modules["octoprint.plugin"] = plugin
spec = importlib.util.spec_from_file_location("witness_graph", Path(__file__).resolve().parents[1] / "octoprint" / "witness_graph.py")
wg = importlib.util.module_from_spec(spec); spec.loader.exec_module(wg)

GOOD = {"temp": 27.4, "humidity": 18.0, "shake": 32}
NOZZLE = {"T0": (215.0, 215.0), "B": (60.0, 60.0)}


class Comm:
    def __init__(self): self.last_temperature = types.SimpleNamespace(_custom={"Humidity": (18.0, None)})


class Settings(dict):
    saves = 0
    def get(self, path, merged=False): return dict.get(self, path[0])
    def set(self, path, value): self[path[0]] = value
    def save(self): self.saves += 1
    get_boolean = get
    set_boolean = set


def fed(*messages, settings=None):
    g = wg.WitnessGraph(); g._settings = Settings() if settings is None else settings
    for m in messages: g.on_message("t", m if isinstance(m, (str, bytes)) else json.dumps(m).encode(), retained=False)
    return g

def test_readings_are_averaged_and_the_heaters_left_alone():
    got = fed({**GOOD, "shake": 30}, {**GOOD, "shake": 34}).on_temperatures(Comm(), dict(NOZZLE))
    assert got == {**NOZZLE, "Enclosure": (27.4, None), "Humidity": (18.0, None), "Vibration": (32.0, None)}

def test_a_box_without_humidity():
    assert fed({"temp": 27.4, "shake": 6}).now() == {"Enclosure": 27.4, "Humidity": None, "Vibration": 6.0}

def test_a_box_with_an_shtc3_uses_its_temperature():
    assert fed({"temp": 31.0, "air": 26.5, "humidity": 18, "shake": 6}).now()["Enclosure"] == 26.5
    assert fed({"temp": 31.0, "air": None, "humidity": None, "shake": 6}).now() == {"Enclosure": 31.0, "Humidity": None, "Vibration": 6.0}

def test_a_dead_shtc3_leaves_a_gap_and_not_the_other_temperature():
    alive, dead = {"temp": 31.0, "air": 26.5, "humidity": 18, "shake": 6}, {"temp": 31.0, "air": None, "humidity": None, "shake": 6}
    kept = Settings(); g = fed(alive, alive, dead, settings=kept)
    assert g.now() == {"Enclosure": None, "Humidity": None, "Vibration": 6.0}
    assert kept == {"shtc3_seen": True} and kept.saves == 1            # saved once, not every second
    g.on_message("t", json.dumps(alive)); assert g.now()["Enclosure"] == 26.5

def test_an_shtc3_that_is_dead_after_a_restart_is_still_a_gap():
    g = wg.WitnessGraph(); g._settings = Settings(shtc3_seen=True, topic="t")
    g._logger = types.SimpleNamespace(error=lambda *a: None, info=lambda *a: None)
    g._plugin_manager = types.SimpleNamespace(get_helpers=lambda *a: None, get_plugin_info=lambda key: None)
    g.on_after_startup(); g.on_message("t", json.dumps({"temp": 31.0, "air": None, "shake": 6}))
    assert g.now()["Enclosure"] is None

def test_the_two_temperatures_are_never_averaged_together():
    assert fed({"temp": 31.0, "air": None}, {"temp": 31.0, "air": 26.5}).now()["Enclosure"] == 26.5

def test_a_dead_sensor_is_never_a_steady_line():
    c = Comm(); got = fed(GOOD, GOOD, {**GOOD, "humidity": None}).on_temperatures(c, dict(NOZZLE))
    assert "Humidity" not in got and c.last_temperature._custom["Humidity"] == (None, None)

def test_a_silent_box_goes_blank(monkeypatch):
    g = fed(GOOD); assert g.now()["Humidity"] == 18.0
    then = wg.time.monotonic(); monkeypatch.setattr(wg.time, "monotonic", lambda: then + wg.STALE_S + 1)
    assert set(g.now().values()) == {None}

def test_nonsense_is_never_drawn():
    for bad in ("not json", "[1,2]", '"hi"', "null", '{"temp":"hot","shake":true}', '{"temp":NaN,"shake":Infinity}', b"\xff\xfe"):
        assert set(fed(bad).now().values()) == {None}, bad

def test_an_old_message_kept_by_the_broker_is_ignored():
    g = wg.WitnessGraph(); g.on_message("t", json.dumps(GOOD), retained=True); assert set(g.now().values()) == {None}

def test_no_printer_temperatures_means_nothing_to_add_to():
    assert fed(GOOD).on_temperatures(Comm(), {}) == {}

def test_the_lines_are_set_up_once_with_their_own_units():
    mine = {"identifier": "Humidity actual", "label": "mine"}
    for before in ([], [mine]):
        graph = Settings(name_map=list(before))
        info = types.SimpleNamespace(enabled=True, implementation=types.SimpleNamespace(_settings=graph))
        w = wg.WitnessGraph()
        w._settings, w._plugin_manager = Settings(), types.SimpleNamespace(get_plugin_info=lambda key: info)
        w.add_lines(); w.add_lines()
        lines = {x["identifier"]: x for x in graph["name_map"]}
        assert len(graph["name_map"]) == 3 and lines["Vibration actual"]["hover_template"] == "<b>%{y:.1f} mg</b> "
        assert lines["Enclosure actual"]["hover_template"] == ""           # degrees C is the default
        if before: assert lines["Humidity actual"] == mine                 # yours to change
        else: assert lines["Humidity actual"]["hover_template"] == "<b>%{y:.1f}%</b> "
