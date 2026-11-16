#!/usr/bin/python3
"""Simulated application endpoint for the lab.

Sleeps 20-400 ms and fails about 5% of the time, so the access logs have
realistic latency and some 5xx lines for log_analyzer.py to report on.
"""
import random
import time

delay = random.choice([0.02, 0.03, 0.05, 0.08, 0.12, 0.2, 0.4])
time.sleep(delay)
if random.random() < 0.05:
    print("Status: 500 Internal Server Error")
    print("Content-Type: text/plain")
    print()
    print("simulated failure")
else:
    print("Content-Type: application/json")
    print()
    print('{"report": "ok", "delay_ms": %d}' % (delay * 1000))
