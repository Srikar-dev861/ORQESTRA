"""Send a signed trigger request.

  python scripts/trigger.py URL SECRET '{"priority":"high"}' [--key IDEMPOTENCY_KEY] [--sync]
"""
import argparse
import hashlib
import hmac
import json
import time
import urllib.request

p = argparse.ArgumentParser()
p.add_argument("url")
p.add_argument("secret")
p.add_argument("payload")
p.add_argument("--key")
p.add_argument("--sync", action="store_true")
a = p.parse_args()
body = json.dumps(json.loads(a.payload)).encode()
ts = int(time.time())
sig = hmac.new(a.secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
headers = {"Content-Type": "application/json", "X-Signature": f"t={ts},v1={sig}"}
if a.key:
    headers["Idempotency-Key"] = a.key
if a.sync:
    headers["X-Mode"] = "sync"
req = urllib.request.Request(a.url, data=body, headers=headers, method="POST")
try:
    with urllib.request.urlopen(req, timeout=40) as r:
        print(r.status, r.read().decode())
except urllib.error.HTTPError as e:
    print(e.code, e.read().decode())
