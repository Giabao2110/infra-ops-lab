import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import log_analyzer as la  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def lines(name):
    return (FIX / name).read_text(encoding="utf-8").splitlines()


def test_parse_nginx_line_converts_seconds_to_ms():
    e = la.parse_line(lines("nginx_access.log")[5])
    assert e.fmt == "nginx" and e.status == 502 and e.path == "/upload"
    assert e.latency_ms == pytest.approx(120.0)


def test_parse_apache_line_converts_microseconds_to_ms():
    e = la.parse_line(lines("apache_access.log")[2])
    assert e.fmt == "apache" and e.status == 500
    assert e.latency_ms == pytest.approx(401.2)


def test_parse_haproxy_rfc3339_and_bsd_timestamps():
    hp = lines("haproxy.log")
    first = la.parse_line(hp[0])
    assert first.fmt == "haproxy" and first.server == "web_pool/rocky01"
    assert first.latency_ms == 46.0
    nosrv = la.parse_line(hp[2])
    assert nosrv.status == 503 and nosrv.server == "web_pool/<NOSRV>"


def test_haproxy_event_lines_are_not_requests():
    assert la.parse_line(lines("haproxy.log")[4]) is None


def test_percentile_nearest_rank():
    values = list(range(1, 101))  # 1..100
    assert la.percentile(values, 50) == 50
    assert la.percentile(values, 95) == 95
    assert la.percentile(values, 99) == 99
    assert la.percentile([7.0], 95) == 7.0
    assert la.percentile([], 95) is None


def test_report_counts_status_errors_and_latency():
    d = la.analyse(lines("nginx_access.log")).to_dict()
    assert d["requests"] == 6
    assert d["status_classes"] == {"2xx": 2, "4xx": 3, "5xx": 1}
    assert d["top_errors"][0] == {"status": 404, "path": "/missing", "count": 2}
    assert d["error_rate_5xx"] == pytest.approx(1 / 6, abs=1e-4)
    assert d["latency_ms"]["max"] == 120.0


def test_mixed_files_and_unparsed_lines():
    files = [str(FIX / n) for n in ("nginx_access.log", "apache_access.log", "haproxy.log")]
    report = la.analyse(la.iter_lines(files))
    assert report.formats == {"nginx": 6, "apache": 4, "haproxy": 4}
    assert report.unparsed == 2  # one junk line, one HAProxy event line
    assert report.servers["web_pool/rocky01"] == 2


def test_gzip_input(tmp_path):
    import gzip

    gz = tmp_path / "access.log.gz"
    with gzip.open(gz, "wt", encoding="utf-8") as fh:
        fh.write((FIX / "nginx_access.log").read_text(encoding="utf-8"))
    assert la.analyse(la.iter_lines([str(gz)])).total == 6


def test_cli_json_output(capsys):
    rc = la.main([str(FIX / "apache_access.log"), "--json"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["requests"] == 4
    assert out["latency_ms"]["p95"] == pytest.approx(401.2)


def test_cli_thresholds_exit_2(capsys):
    rc = la.main([str(FIX / "haproxy.log"), "--max-error-rate", "0.10"])
    assert rc == 2
    assert "THRESHOLD" in capsys.readouterr().err


def test_cli_missing_file_exit_1(tmp_path):
    assert la.main([str(tmp_path / "nope.log")]) == 1


def test_scan_suspects_by_4xx_per_client():
    scan = [
        f'10.88.1.10 - - [17/Nov/2026:02:00:{i:02d} +0700] "GET /probe{i} HTTP/1.1" 404 10 "-" "nikto" rt=0.000'
        for i in range(25)
    ]
    normal = ['10.88.1.20 - - [17/Nov/2026:02:01:00 +0700] "GET /nope HTTP/1.1" 404 10 "-" "curl" rt=0.000']
    d = la.analyse(scan + normal).to_dict(scan_min_4xx=20)
    assert d["scan_suspects"] == [{"client": "10.88.1.10", "count_4xx": 25, "distinct_paths": 25}]
