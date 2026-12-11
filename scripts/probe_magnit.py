# scripts/probe_magnit.py v13.0 — биндинг реестра: URL без тела, form, content-type, категории
import gzip
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

print("=== БИНДИНГ РЕЕСТРА v13.0 ===", flush=True)
CODE = "230999"
FIAS_MSK = "0c5b2444-70a0-4932-980c-b4dc0d3f02b5"
DEV = "probe-0001-abcd"


def raw(method, path, body=None, query=None, extra=None, ctype="application/json",
        form=None, nob Body=False):
    pass
