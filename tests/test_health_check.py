import json
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import health_check as hc  # noqa: E402


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == "/healthz":
            body, code = b"ok\n", 200
        elif self.path == "/":
            body, code = b"<p>served-by: test01</p>", 200
        else:
            body, code = b"not found", 404
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def http_port():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_tcp_open(http_port):
    r = hc.run_check({"type": "tcp", "host": "127.0.0.1", "port": http_port}, 1)
    assert r.ok and r.detail.startswith("open")


def test_tcp_expected_closed_passes_when_nothing_listens():
    r = hc.run_check({"type": "tcp", "host": "127.0.0.1", "port": _free_port(), "expect": "closed"}, 1)
    assert r.ok and "closed" in r.detail


def test_tcp_open_expected_but_closed_fails():
    assert not hc.run_check({"type": "tcp", "host": "127.0.0.1", "port": _free_port()}, 1).ok


def test_http_status_and_contains(http_port):
    base = f"http://127.0.0.1:{http_port}"
    assert hc.run_check({"type": "http", "url": base + "/", "contains": "served-by"}, 1).ok
    missing = hc.run_check({"type": "http", "url": base + "/", "contains": "nope"}, 1)
    assert not missing.ok and "missing" in missing.detail
    assert not hc.run_check({"type": "http", "url": base + "/x"}, 1).ok
    assert hc.run_check({"type": "http", "url": base + "/x", "expect_status": 404}, 1).ok


def test_http_connection_refused_is_a_failure_not_a_crash():
    r = hc.run_check({"type": "http", "url": f"http://127.0.0.1:{_free_port()}/"}, 1)
    assert not r.ok and "request failed" in r.detail


def test_dns_query_layout():
    q = hc.build_query("rocky01.lab.internal", 0x1234)
    assert q[:2] == b"\x12\x34"
    assert b"\x07rocky01\x03lab\x08internal\x00" in q
    assert q.endswith(b"\x00\x01\x00\x01")


def _response(qid, qname, ips, rcode=0):
    q = hc.build_query(qname, qid)
    header = bytearray(q[:12])
    header[2:4] = (0x8180 | rcode).to_bytes(2, "big")
    header[6:8] = len(ips).to_bytes(2, "big")
    answers = b""
    for ip in ips:  # owner name as a compression pointer to offset 12
        answers += b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04" + socket.inet_aton(ip)
    return bytes(header) + q[12:] + answers


def test_dns_parse_answers_and_rcode():
    assert hc.parse_response(_response(7, "a.lab", ["10.0.0.1", "10.0.0.2"]), 7) == (0, ["10.0.0.1", "10.0.0.2"])
    assert hc.parse_response(_response(8, "x.lab", [], rcode=3), 8) == (3, [])
    with pytest.raises(ValueError):
        hc.parse_response(_response(9, "a.lab", []), 10)


def test_dns_check_against_a_fake_server():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]

    def serve():
        data, addr = sock.recvfrom(512)
        qid = int.from_bytes(data[:2], "big")
        sock.sendto(_response(qid, "rocky01.lab.internal", ["10.88.20.11"]), addr)

    threading.Thread(target=serve, daemon=True).start()
    r = hc.run_check({"type": "dns", "server": "127.0.0.1", "port": port,
                      "qname": "rocky01.lab.internal", "expect_ip": "10.88.20.11"}, 2)
    sock.close()
    assert r.ok, r.detail


def test_cli_exit_code_and_json(tmp_path, http_port, capsys):
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({"checks": [
        {"name": "web", "type": "http", "url": f"http://127.0.0.1:{http_port}/healthz"},
        {"name": "closed", "type": "tcp", "host": "127.0.0.1", "port": _free_port()},
    ]}))
    assert hc.main([str(cfg), "--json", "--timeout", "1"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert [r["ok"] for r in out] == [True, False]


def test_repo_target_files_are_valid():
    for name in ("targets-mgmt.json", "targets-edge.json"):
        checks = json.loads((ROOT / "health" / name).read_text(encoding="utf-8"))["checks"]
        assert checks and all(c["type"] in hc.CHECKS for c in checks)


def test_days_left_from_cert_notafter():
    now = 1_800_000_000.0  # 2027-01-15
    assert hc.days_left("Jan 25 08:00:00 2027 GMT", now=now) == pytest.approx(10.0, abs=0.5)
    assert hc.days_left("Jan  5 08:00:00 2027 GMT", now=now) < 0


def test_tls_check_reports_handshake_failure():
    r = hc.run_check({"type": "tls", "host": "127.0.0.1", "port": _free_port()}, 1)
    assert not r.ok and "handshake failed" in r.detail
