#!/usr/bin/env python3
# A custom metric for vdc_meter.py (vdc-portal): the vCPUs reserved by each running container of
# vdc-containers (its --cpus), using the current Docker state. vdc_meter.py sets VDC_TOKEN (the meter's
# provider login); VDC_CONTAINERS is the add-on's address. One line per value: TENANT NAME VALUE.
#   "command": "python3 /path/to/vdc-containers/examples/containers.py cpus"     vCPU of each container
#   "command": "python3 /path/to/vdc-containers/examples/containers.py mem_gb"   GB of memory of each
#   "command": "python3 /path/to/vdc-containers/examples/containers.py count"    1 per container
import json, os, sys, urllib.request

what = sys.argv[1] if len(sys.argv) > 1 else "cpus"
url = os.environ.get("VDC_CONTAINERS", "http://127.0.0.1:8091").rstrip("/") + "/addon/containers?state=true"
req = urllib.request.Request(url, headers={"Authorization": "Bearer " + os.environ["VDC_TOKEN"]})
with urllib.request.urlopen(req, timeout=60) as response:
    containers = json.load(response)

unknown = 0
for c in containers:
    if c["status"] not in ("running", "stopped"):
        continue
    if c["state"] == "unknown":
        unknown += 1
    if c["state"] != "running":
        continue
    value = {"cpus": c["cpus"], "mem_gb": c["mem_mb"] / 1024, "count": 1}[what]
    print(c["tenant"], "ctr:" + c["name"], value)
if unknown:
    print(f"Docker state unknown for {unknown} container(s)", file=sys.stderr)
