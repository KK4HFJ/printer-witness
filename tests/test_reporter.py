import http.server, json, os, sys, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import check


def test_reports_changes_at_once_and_repeats():
    got = []
    r = check.Reporter("x", "k", lambda v, w: got.append(v)); r.EVERY_S = 0.3; r.start()
    r.tell("agrees", "printing"); time.sleep(0.1)
    r.tell("agrees", "printing"); time.sleep(0.05); assert got == ["agrees"]
    r.tell("not moving", "stalled"); time.sleep(0.1); assert got == ["agrees", "not moving"]
    time.sleep(0.35); assert got[2:] and set(got[2:]) == {"not moving"}


def test_goes_silent_when_the_watching_stops():
    got = []; r = check.Reporter("x", "k", lambda v, w: got.append(v)); r.STALE_S = 0.1
    r.tell("agrees", "idle"); assert r.once(); time.sleep(0.2)
    assert not r.once() and got == ["agrees"]


def test_a_failure_is_tried_again_and_logged_once(capsys):
    tries = []
    def send(v, w):
        tries.append(v)
        if len(tries) < 3: raise OSError("no network")
    r = check.Reporter("x", "k", send); r.tell("not moving", "stalled")
    assert [r.once(), r.once(), r.once()] == [False, False, True]
    out = capsys.readouterr().out
    assert out.count("no network") == 1 and "working again" in out


def test_the_real_request_and_a_refusal():
    seen = []
    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.headers["x-watch-key"], body)); self.send_response(200 if self.headers["x-watch-key"] == "good" else 401); self.end_headers()
        def log_message(self, *a): pass
    s = http.server.HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{s.server_port}/"
    for key, sent in (("good", True), ("bad", False)):
        r = check.Reporter(url, key); r.tell("hot", "61 C at the sensor"); assert r.once() is sent
    assert seen[0] == ("good", {"verdict": "hot", "why": "61 C at the sensor"})


def test_a_garbled_reply_does_not_end_the_reporting():
    import socket
    s = socket.create_server(("127.0.0.1", 0)); hits = []
    def serve():
        while True:
            c, _ = s.accept(); hits.append(1); c.recv(4096); c.sendall(b"garbage\r\n\r\n"); c.close()
    threading.Thread(target=serve, daemon=True).start()
    r = check.Reporter(f"http://127.0.0.1:{s.getsockname()[1]}/", "k"); r.RETRY_S = 0.1; r.start()
    r.tell("agrees", "idle")
    for _ in range(25): time.sleep(0.1); r.tell("agrees", "idle")
    assert r.is_alive() and len(hits) >= 2
