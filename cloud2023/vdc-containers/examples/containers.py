#!/usr/bin/env python3
# A custom metric for vdc_meter.py (provider/meter): the vCPUs reserved by each running container of
# vdc-containers (its --cpus), using the current Docker state. vdc_meter.py sets VDC_TOKEN (the meter's
# provider login); VDC_CONTAINERS is the add-on's address. One line per value: TENANT NAME VALUE.
#   "command": "python3 /path/to/vdc-containers/examples/containers.py cpus"     vCPU of each container
#   "command": "python3 /path/to/vdc-containers/examples/containers.py mem_gb"   GB of memory of each
#   "command": "python3 /path/to/vdc-containers/examples/containers.py count"    1 per container
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def get(base, path, params):
    url = base.rstrip("/") + path + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + os.environ["VDC_TOKEN"]})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)

what = sys.argv[1] if len(sys.argv) > 1 else "cpus"
base = os.environ.get("VDC_CONTAINERS", "http://127.0.0.1:8091")
if what == "cpu_seconds":
    window = {"since": os.environ["VDC_METER_SINCE"], "until": os.environ["VDC_METER_UNTIL"]}
    for row in get(base, "/addon/containers/usage", window):
        print(row["tenant"], row["resource"], row["seconds"])
    sys.exit(0)

params = {"state": "true"}
if tenant := os.environ.get("VDC_METER_TENANT"):
    params["tenant"] = tenant
containers = get(base, "/addon/containers", params)

unreachable = []
for c in containers:
    if c["status"] not in ("running", "stopped"):
        continue
    if c["state"] == "unknown" and c["status"] == "running":
        unreachable.append((c["tenant"], c.get("host")))
    if c["state"] != "running":
        continue
    value = {"cpus": c["cpus"], "mem_gb": c["mem_mb"] / 1024, "count": 1}[what]
    print(c["tenant"], "ctr:" + c["name"], value)
stopped_hosts = set()
if any(host for _, host in unreachable):
    try:
        vms = get(os.environ.get("VDC_API", "http://127.0.0.1:36100"), "/provider/vms", params)
        stopped_hosts = {(vm["tenant"], vm["name"]) for vm in vms if vm.get("state") == "shut off"}
    except (urllib.error.URLError, OSError):
        pass  # keep the warnings when the host's state could not be confirmed
unknown = sum(host not in stopped_hosts for host in unreachable)
if unknown:
    print(f"Docker state unknown for {unknown} container(s)", file=sys.stderr)
