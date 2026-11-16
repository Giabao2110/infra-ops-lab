#!/usr/bin/env python3
"""Check lab services from wherever this runs (control node or edge client).

Checks are read from a JSON file:

  {"checks": [
     {"name": "haproxy", "type": "http", "url": "http://10.88.20.10/", "expect_status": 200,
      "contains": "served-by"},
     {"name": "ssh rocky01", "type": "tcp", "host": "10.88.20.11", "port": 22},
     {"name": "edge cannot ssh to app", "type": "tcp", "host": "10.88.20.11", "port": 22,
      "expect": "closed"},
     {"name": "dns", "type": "dns", "server": "10.88.10.254", "qname": "rocky01.lab.internal",
      "expect_ip": "10.88.20.11"}
  ]}

tcp   connect test; "expect": "open" (default) or "closed" (a firewall test)
http  GET with status and optional substring check ("cafile" for https)
dns   A-record query sent straight to a given server (own tiny DNS client,
      so the result does not depend on /etc/resolv.conf)
tls   TLS handshake with certificate and hostname verification, then days
      until the certificate expires; fails below "min_days" (default 21)

Exit code: 0 when every check matches its expectation, 1 otherwise.
Standard library only.
"""
from __future__ import annotations

import argparse
import http.client
import json
import random
import socket
import ssl
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from typing import Optional
from urllib.parse import urlsplit


@dataclass
class Result:
    name: str
    kind: str
    target: str
    ok: bool
    ms: float
    detail: str


# ---------------------------------------------------------------- tcp
def check_tcp(c: dict, timeout: float) -> tuple[bool, str]:
    expect = c.get("expect", "open")
    try:
        with socket.create_connection((c["host"], int(c["port"])), timeout=timeout):
            state = "open"
    except socket.timeout:
        state = "closed (timeout, likely dropped by a firewall)"
    except ConnectionRefusedError:
        state = "closed (refused/reset)"
    except OSError as exc:
        state = f"closed ({exc.strerror or exc})"
    is_open = state == "open"
    ok = is_open if expect == "open" else not is_open
    return ok, f"{state}; expected {expect}"


# ---------------------------------------------------------------- http
def check_http(c: dict, timeout: float) -> tuple[bool, str]:
    u = urlsplit(c["url"])
    if u.scheme == "https":
        ctx = ssl.create_default_context(cafile=c.get("cafile"))
        conn = http.client.HTTPSConnection(u.hostname, u.port, timeout=timeout, context=ctx)
    else:
        conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    try:
        conn.request("GET", path, headers={"User-Agent": "lab-health-check/1.0"})
        resp = conn.getresponse()
        body = resp.read(65536).decode("utf-8", "replace")
    except OSError as exc:
        return False, f"request failed: {exc}"
    finally:
        conn.close()
    want = int(c.get("expect_status", 200))
    ok = resp.status == want
    detail = f"HTTP {resp.status} (want {want})"
    needle = c.get("contains")
    if needle is not None:
        found = needle in body
        ok = ok and found
        detail += f", '{needle}' {'found' if found else 'missing'}"
        if found and c.get("show_line"):
            line = next((ln.strip() for ln in body.splitlines() if needle in ln), "")
            detail += f": {line[:80]}"
    return ok, detail


# ---------------------------------------------------------------- dns
def build_query(qname: str, qid: int) -> bytes:
    header = struct.pack("!HHHHHH", qid, 0x0100, 1, 0, 0, 0)  # RD=1, one question
    labels = b"".join(bytes([len(p)]) + p.encode("ascii") for p in qname.rstrip(".").split("."))
    return header + labels + b"\x00" + struct.pack("!HH", 1, 1)  # QTYPE=A, QCLASS=IN


def _skip_name(buf: bytes, pos: int) -> int:
    while True:
        length = buf[pos]
        if length == 0:
            return pos + 1
        if length & 0xC0 == 0xC0:  # compression pointer
            return pos + 2
        pos += 1 + length


def parse_response(buf: bytes, qid: int) -> tuple[int, list[str]]:
    """Return (rcode, [IPv4 addresses]) from a DNS response."""
    rid, flags, qd, an, _, _ = struct.unpack("!HHHHHH", buf[:12])
    if rid != qid:
        raise ValueError("DNS response id mismatch")
    rcode = flags & 0x000F
    pos = 12
    for _ in range(qd):
        pos = _skip_name(buf, pos) + 4
    ips = []
    for _ in range(an):
        pos = _skip_name(buf, pos)
        rtype, _rclass, _ttl, rdlen = struct.unpack("!HHIH", buf[pos:pos + 10])
        pos += 10
        if rtype == 1 and rdlen == 4:
            ips.append(socket.inet_ntoa(buf[pos:pos + 4]))
        pos += rdlen
    return rcode, ips


def check_dns(c: dict, timeout: float) -> tuple[bool, str]:
    qid = random.randint(0, 0xFFFF)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        try:
            s.sendto(build_query(c["qname"], qid), (c["server"], int(c.get("port", 53))))
            data, _ = s.recvfrom(4096)
        except OSError as exc:
            return False, f"no answer from {c['server']}: {exc}"
    rcode, ips = parse_response(data, qid)
    if rcode != 0:
        return False, f"rcode={rcode} (3 = NXDOMAIN)"
    want = c.get("expect_ip")
    ok = bool(ips) and (want is None or want in ips)
    return ok, f"A {','.join(ips) or '-'}" + (f" (want {want})" if want else "")


# ---------------------------------------------------------------- tls
def days_left(not_after: str, now: Optional[float] = None) -> float:
    """Days from now until a certificate's notAfter ('Nov 17 01:02:03 2027 GMT')."""
    expires = ssl.cert_time_to_seconds(not_after)
    return (expires - (time.time() if now is None else now)) / 86400.0


def check_tls(c: dict, timeout: float) -> tuple[bool, str]:
    server_name = c.get("server_name", c["host"])
    ctx = ssl.create_default_context(cafile=c.get("cafile"))
    try:
        with socket.create_connection((c["host"], int(c.get("port", 443))), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=server_name) as tls:
                cert = tls.getpeercert()
                version = tls.version()
    except ssl.SSLCertVerificationError as exc:
        return False, f"certificate rejected: {exc.verify_message}"
    except OSError as exc:
        return False, f"handshake failed: {exc}"
    left = days_left(cert["notAfter"])
    min_days = float(c.get("min_days", 21))
    ok = left >= min_days
    return ok, (f"{version}, name ok for {server_name}, expires {cert['notAfter']}"
                f" ({left:.0f} days left, min {min_days:.0f})")


CHECKS = {"tcp": check_tcp, "http": check_http, "dns": check_dns, "tls": check_tls}


def target_of(c: dict) -> str:
    if c["type"] == "http":
        return c["url"]
    if c["type"] == "dns":
        return f"{c['qname']} @{c['server']}"
    if c["type"] == "tls":
        return f"{c['host']}:{c.get('port', 443)}"
    return f"{c['host']}:{c['port']}"


def run_check(c: dict, default_timeout: float) -> Result:
    timeout = float(c.get("timeout", default_timeout))
    start = time.monotonic()
    try:
        ok, detail = CHECKS[c["type"]](c, timeout)
    except Exception as exc:  # a broken check must not hide the others
        ok, detail = False, f"error: {exc}"
    ms = (time.monotonic() - start) * 1000
    return Result(c.get("name", target_of(c)), c["type"], target_of(c), ok, round(ms, 1), detail)


def run_all(checks: list[dict], timeout: float = 3.0, workers: int = 8) -> list[Result]:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda c: run_check(c, timeout), checks))


def print_table(results: list[Result]) -> None:
    w = max(len(r.name) for r in results)
    for r in results:
        mark = "PASS" if r.ok else "FAIL"
        print(f"{mark}  {r.name:<{w}}  {r.kind:<4}  {r.ms:>7.1f} ms  {r.detail}")
    failed = sum(not r.ok for r in results)
    print(f"\n{len(results) - failed}/{len(results)} checks passed")


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Check lab services (tcp/http/dns).")
    ap.add_argument("config", help="JSON file with a 'checks' list")
    ap.add_argument("--timeout", type=float, default=3.0)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    with open(args.config, encoding="utf-8") as fh:
        checks = json.load(fh)["checks"]
    unknown = [c for c in checks if c.get("type") not in CHECKS]
    if unknown:
        print(f"unknown check type in: {unknown}", file=sys.stderr)
        return 1

    results = run_all(checks, args.timeout)
    if args.json:
        json.dump([asdict(r) for r in results], sys.stdout, indent=2)
        print()
    else:
        print_table(results)
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
