import socket, sys, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check import Judge, ask, learn, understand

P = {"state": "printing", "ready": True}
HEAT, IDLE = {"state": "printing", "ready": False}, {"state": "idle", "ready": False}
B = lambda mg, **k: {"shake": mg, "sensor": "ok", "temp": 25.0, "hot": False, **k}


def go(j, t, n, box, printer, age=0.5):
    v = None
    for i in range(n): v = j.step(t + i, box, age, printer)[0]
    return v, t + n


def test_a_normal_print():
    j = Judge(15); t = 0
    for n, b, p in ((300, B(4), IDLE), (400, B(4), HEAT), (3000, B(40), P), (100, B(4), P), (900, B(40), P), (300, B(4), IDLE)):
        v, t = go(j, t, n, b, p); assert v == "agrees"

def test_printing_but_not_moving():
    j = Judge(15); v, t = go(j, 0, 200, B(40), P); v, t = go(j, t, 100, B(4), P); assert v == "agrees"
    v, t = go(j, t, 20, B(4), P); assert v == "not moving"
    v, t = go(j, t, 15, B(40), P); assert v == "agrees"

def test_a_knock_does_not_hide_a_stall():
    j = Judge(15); _, t = go(j, 0, 200, B(40), P)
    for i in range(4): v, t = go(j, t, 39, B(4), P); v, t = go(j, t, 1, B(90), P)
    assert v == "not moving"

def test_a_slow_start_is_allowed_but_not_forever():
    v, t = go(j := Judge(15), 0, 290, B(4), P); assert v == "agrees"
    assert go(j, t, 15, B(4), P)[0] == "not moving"

def test_a_quiet_wait_before_the_first_move_is_not_a_stall():
    """The first stop test on a real printer: warm and still for two minutes, then it moved, and got a 3-second false alarm."""
    for wait in range(100, 290, 5):               # at 5 minutes the "never started" limit takes over
        j, t = Judge(12.3), 0
        for n, b in ((wait, 2), (74, 34)):
            for _ in range(n): v, t = go(j, t, 1, B(b), P); assert v == "agrees", (wait, t)
        for held in range(1, 200):
            v, t = go(j, t, 1, B(2), P)
            if v == "not moving": break
        assert 100 <= held <= 125, (wait, held)                        # and the real stall is still caught on time

def test_the_stop_test_as_recorded():
    """The same print from history.csv: the end of homing, 110 s cooling to 40 C, 80 s of moves, then the hold."""
    j, t, said = Judge(12.3), 0, []
    for n, mg in ((5, 39), (110, 7.4), (80, 41), (300, 7)):
        for _ in range(n):
            v, t = go(j, t, 1, B(mg), P)
            if not said or said[-1][1] != v: said.append((t, v))
    assert [v for _, v in said] == ["agrees", "not moving"] and 295 <= said[1][0] <= 320

def test_a_stall_right_after_the_first_moves():
    j = Judge(12.3); _, t = go(j, 0, 150, B(2), P); _, t = go(j, t, 11, B(34), P)
    v, t = go(j, t, 100, B(2), P); assert v == "agrees"
    assert go(j, t, 25, B(2), P)[0] == "not moving"

def test_uneven_movement_with_nothing_printing():
    """The first tap test: three quiet seconds in every ten, and the old rule missed it."""
    j, t = Judge(12.3), 0
    for i in range(9): v, t = go(j, t, 7, B(24), IDLE); v, t = go(j, t, 3, B(8), IDLE)
    assert v == "stray movement"
    assert go(j, t, 40, B(7), IDLE)[0] == "agrees"

def test_handling_a_finished_part_is_fine():
    j = Judge(12.3); _, t = go(j, 0, 90, B(7), IDLE); v, t = go(j, t, 25, B(60), IDLE); assert v == "agrees"

def test_pause_is_not_a_stall(): assert go(Judge(15), 0, 900, B(4), {"state": "paused", "ready": True})[0] == "agrees"
def test_moving_with_nothing_printing(): assert go(Judge(15), 0, 90, B(40), IDLE)[0] == "stray movement"
def test_one_bump_is_nothing(): assert go(Judge(15), 0, 10, B(400), IDLE)[0] == "agrees"
def test_dead_box_is_not_a_stall(): assert go(Judge(15), 0, 900, B(4), P, age=60)[0] == "blind"
def test_dead_sensor_is_not_a_stall(): assert go(Judge(15), 0, 900, B(None), P)[0] == "blind"
def test_no_octoprint(): assert go(Judge(15), 0, 900, B(4), None)[0] == "blind"
def test_gap_restarts_the_count():
    j = Judge(15); _, t = go(j, 0, 100, B(4), P); _, t = go(j, t, 10, None, P); assert go(j, t, 100, B(4), P)[0] == "agrees"
def test_hot_even_without_octoprint_or_limits(): assert go(Judge(), 0, 1, B(None, hot=True, temp=71), None)[0] == "hot"
def test_learning_flags_nothing(): assert go(Judge(), 0, 900, B(4), P)[0] == "learning"

def test_understand():
    T = lambda n, nt, b, bt: {"tool0": {"actual": n, "target": nt}, "bed": {"actual": b, "target": bt}}
    pr = {"state": {"flags": {"printing": True, "operational": True}}}
    assert understand({**pr, "temperature": T(170, 170, 40, 60)})["ready"] is False      # nozzle there, bed still warming
    assert understand({**pr, "temperature": T(214, 215, 60, 60)})["ready"] is True
    assert understand({**pr, "temperature": T(25, 0, 25, 0)})["ready"] is False
    assert understand({"state": {"flags": {"printing": True, "pausing": True}}})["state"] == "paused"
    assert understand({"state": {"flags": {"printing": True, "cancelling": True}}})["state"] == "cancelling"
    assert understand({"state": {"flags": {"operational": True}}})["state"] == "idle"
    assert understand({"state": {"flags": {"closedOrError": True}}})["state"] == "error"

def rows(idle, printing):
    r = lambda s, mg: {"state": s, "ready": str(int(s == "printing")), "shake_mid": str(mg)}
    return [r("idle", x) for x in idle] + [r("printing", x) for x in printing]

def test_learn():
    line, _ = learn(rows([4 + i % 3 for i in range(100)], [30 + i % 40 for i in range(400)])); assert 6 < line < 30
    line, why = learn(rows([4 + i % 3 for i in range(100)], [7 + i % 40 for i in range(400)])); assert line is None and "move the sensor" in why
    assert learn(rows([4] * 5, [40] * 400))[0] is None and learn(rows([4] * 100, [40] * 50))[0] is None

def test_learn_ignores_the_edges_of_a_print_and_a_bump():
    """Like the first real recording: the last row of a print was written down as idle, at 50 mg."""
    idle, print_ = rows([7.1] * 38, []), rows([], [7.3] + [19 + i % 30 for i in range(362)])
    after = rows([50.0] + [7.0] * 40, [])
    line, why = learn(idle + print_ + after); assert line and 7.1 < line < 20, why
    line, why = learn(idle + print_ + after[:20] + rows([40], []) + after[20:]); assert line and line < 20, why

def test_learn_still_refuses_when_idle_is_often_noisy():
    assert learn(rows([7, 7, 7, 40] * 30, []) + rows([], [30] * 400))[0] is None


def answer(reply):
    """What ask() makes of a server that sends exactly these bytes."""
    with socket.create_server(("127.0.0.1", 0)) as s:
        def serve():
            c, _ = s.accept()
            with c: c.recv(4096); c.sendall(reply)
        t = threading.Thread(target=serve, daemon=True); t.start()
        got = ask(f"http://127.0.0.1:{s.getsockname()[1]}", "key"); t.join(5)
        return got

def test_a_proper_answer_is_understood():
    body = b'{"state": {"flags": {"printing": true}}, "temperature": {}}'
    assert answer(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body))["state"] == "printing"

def test_octoprint_starting_up_does_not_stop_the_checker():
    assert answer(b"Not found\r\n") is None                             # seen for real while OctoPrint restarted
    assert answer(b"HTTP/1.1 200 OK\r\nContent-Length: 500\r\n\r\n{") is None      # cut off part way
    assert answer(b"") is None
