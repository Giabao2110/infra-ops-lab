#!/usr/bin/env python3
"""Summarise web access logs from Nginx, Apache httpd and HAProxy.

Reports request count, status-code distribution, the most frequent error
paths, latency percentiles (p50/p95/p99), clients with many 4xx answers
(a simple sign of scanning) and, for HAProxy, requests per backend server. Standard library only, so it runs on any lab host.

Supported line formats (auto-detected per line):

  nginx   combined + ' rt=<seconds>'            (log_format "lab" in this repo)
  apache  combined + ' <microseconds>'          (LogFormat "... %D")
  haproxy 'option httplog' syslog lines, timers TR/Tw/Tc/Tr/Ta in ms

Exit codes: 0 OK, 1 usage/input error, 2 a --max-* threshold was exceeded.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Iterator, Optional, TextIO

_REQ = r'"(?P<method>[A-Z]+) (?P<path>\S+)(?: (?P<proto>[^"]*))?"'
_COMBINED = (
    r'(?P<client>\S+) \S+ \S+ \[(?P<time>[^\]]+)\] ' + _REQ +
    r' (?P<status>\d{3}) (?P<bytes>\d+|-) "[^"]*" "[^"]*"'
)
NGINX_RE = re.compile(_COMBINED + r' rt=(?P<rt>\d+(?:\.\d+)?)\s*$')
APACHE_RE = re.compile(_COMBINED + r' (?P<us>\d+)\s*$')
HAPROXY_RE = re.compile(
    r'haproxy\[\d+\]: (?P<client>[\d.:a-fA-F]+):\d+ \[(?P<time>[^\]]+)\] '
    r'(?P<frontend>\S+) (?P<backend>[^/\s]+)/(?P<server>\S+) '
    r'(?P<tr>-?\d+)/(?P<tw>-?\d+)/(?P<tc>-?\d+)/(?P<tresp>-?\d+)/\+?(?P<ta>-?\d+) '
    r'(?P<status>-?\d+) (?P<bytes>\d+) .*?"(?:(?P<method>[A-Z]+) (?P<path>\S+)[^"]*|<BADREQ>)"'
)


@dataclass
class Entry:
    fmt: str
    status: int
    path: str
    latency_ms: Optional[float]
    server: Optional[str] = None
    client: Optional[str] = None


def parse_line(line: str) -> Optional[Entry]:
    """Return an Entry for a recognised line, or None."""
    m = NGINX_RE.search(line)
    if m:
        return Entry("nginx", int(m["status"]), m["path"], float(m["rt"]) * 1000.0, client=m["client"])
    m = APACHE_RE.search(line)
    if m:
        return Entry("apache", int(m["status"]), m["path"], int(m["us"]) / 1000.0, client=m["client"])
    m = HAPROXY_RE.search(line)
    if m:
        ta = int(m["ta"])
        return Entry(
            "haproxy",
            int(m["status"]),
            m["path"] or "<BADREQ>",
            float(ta) if ta >= 0 else None,
            server=f'{m["backend"]}/{m["server"]}',
            client=m["client"],
        )
    return None


def percentile(values: list[float], pct: float) -> Optional[float]:
    """Nearest-rank percentile (the value at rank ceil(pct/100 * n))."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100.0 * len(ordered)))
    return ordered[rank - 1]


@dataclass
class Report:
    total: int = 0
    unparsed: int = 0
    formats: Counter = field(default_factory=Counter)
    status: Counter = field(default_factory=Counter)
    errors: Counter = field(default_factory=Counter)
    servers: Counter = field(default_factory=Counter)
    clients_4xx: Counter = field(default_factory=Counter)
    paths_4xx: dict = field(default_factory=dict)
    latencies: list = field(default_factory=list)

    def add(self, e: Entry) -> None:
        self.total += 1
        self.formats[e.fmt] += 1
        self.status[e.status] += 1
        if e.status >= 400 or e.status < 0:
            self.errors[(e.status, e.path)] += 1
        if 400 <= e.status < 500 and e.client:
            self.clients_4xx[e.client] += 1
            self.paths_4xx.setdefault(e.client, set()).add(e.path)
        if e.server:
            self.servers[e.server] += 1
        if e.latency_ms is not None:
            self.latencies.append(e.latency_ms)

    @property
    def error_rate(self) -> float:
        bad = sum(n for code, n in self.status.items() if code >= 500 or code < 0)
        return bad / self.total if self.total else 0.0

    def status_classes(self) -> dict[str, int]:
        classes: Counter = Counter()
        for code, n in self.status.items():
            classes[f"{code // 100}xx" if code > 0 else "aborted"] += n
        return dict(sorted(classes.items()))

    def scan_suspects(self, min_4xx: int) -> list[dict]:
        return [
            {"client": c, "count_4xx": n, "distinct_paths": len(self.paths_4xx[c])}
            for c, n in self.clients_4xx.most_common()
            if n >= min_4xx
        ]

    def to_dict(self, top: int = 5, scan_min_4xx: int = 20) -> dict:
        lat = self.latencies

        def r(v):
            return None if v is None else round(v, 1)

        return {
            "requests": self.total,
            "unparsed_lines": self.unparsed,
            "formats": dict(self.formats),
            "status_classes": self.status_classes(),
            "status_codes": {str(k): v for k, v in sorted(self.status.items())},
            "error_rate_5xx": round(self.error_rate, 4),
            "top_errors": [
                {"status": s, "path": p, "count": n}
                for (s, p), n in self.errors.most_common(top)
            ],
            "latency_ms": {
                "samples": len(lat),
                "p50": r(percentile(lat, 50)),
                "p95": r(percentile(lat, 95)),
                "p99": r(percentile(lat, 99)),
                "max": r(max(lat) if lat else None),
            },
            "per_server": dict(self.servers.most_common()),
            "scan_suspects": self.scan_suspects(scan_min_4xx),
        }


def iter_lines(paths: Iterable[str]) -> Iterator[str]:
    for path in paths:
        if path == "-":
            yield from sys.stdin
            continue
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8", errors="replace") as fh:
            yield from fh


def analyse(lines: Iterable[str]) -> Report:
    report = Report()
    for line in lines:
        if not line.strip():
            continue
        entry = parse_line(line)
        if entry is None:
            report.unparsed += 1
        else:
            report.add(entry)
    return report


def print_text(d: dict, out: TextIO) -> None:
    out.write(f"requests: {d['requests']}  (unparsed lines: {d['unparsed_lines']})\n")
    out.write(f"formats:  {d['formats']}\n")
    out.write("status:   " + "  ".join(f"{k}={v}" for k, v in d["status_classes"].items()) + "\n")
    out.write("codes:    " + "  ".join(f"{k}={v}" for k, v in d["status_codes"].items()) + "\n")
    out.write(f"5xx rate: {d['error_rate_5xx'] * 100:.2f}%\n")
    lat = d["latency_ms"]
    out.write(
        f"latency:  p50={lat['p50']} ms  p95={lat['p95']} ms  p99={lat['p99']} ms"
        f"  max={lat['max']} ms  (samples={lat['samples']})\n"
    )
    if d["top_errors"]:
        out.write("top errors:\n")
        for e in d["top_errors"]:
            out.write(f"  {e['count']:>5}  {e['status']}  {e['path']}\n")
    if d["scan_suspects"]:
        out.write("clients with many 4xx (possible scan):\n")
        for c in d["scan_suspects"]:
            out.write(f"  {c['count_4xx']:>5}  {c['client']}  ({c['distinct_paths']} distinct paths)\n")
    if d["per_server"]:
        out.write("per server:\n")
        for name, n in d["per_server"].items():
            out.write(f"  {n:>5}  {name}\n")


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("files", nargs="+", help="log files (.gz ok), '-' for stdin")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    ap.add_argument("--top", type=int, default=5, help="number of error paths to list")
    ap.add_argument("--scan-min-4xx", type=int, default=20,
                    help="report clients with at least this many 4xx answers")
    ap.add_argument("--max-error-rate", type=float, help="exit 2 if 5xx share is above this (0-1)")
    ap.add_argument("--max-p95-ms", type=float, help="exit 2 if p95 latency is above this")
    args = ap.parse_args(argv)

    try:
        report = analyse(iter_lines(args.files))
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    d = report.to_dict(top=args.top, scan_min_4xx=args.scan_min_4xx)
    if args.json:
        json.dump(d, sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        print_text(d, sys.stdout)

    breached = []
    if args.max_error_rate is not None and report.error_rate > args.max_error_rate:
        breached.append(f"5xx rate {report.error_rate:.4f} > {args.max_error_rate}")
    p95 = d["latency_ms"]["p95"]
    if args.max_p95_ms is not None and p95 is not None and p95 > args.max_p95_ms:
        breached.append(f"p95 {p95} ms > {args.max_p95_ms} ms")
    for b in breached:
        print(f"THRESHOLD: {b}", file=sys.stderr)
    return 2 if breached else 0


if __name__ == "__main__":
    sys.exit(main())
