#!/usr/bin/env python3
"""Command metrics for PaaS applications and VDC Notes customers."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


APP = r"[a-z][a-z0-9-]{0,11}"
ROUTER = re.compile(rf"paas-({APP})-router")
REPLICA = re.compile(rf"paas-({APP})-r[0-9]{{2}}-[a-f0-9]{{9}}")
SAAS_VALUES = {"saas-requests": "api_requests", "saas-notes": "notes", "saas-storage": "storage_bytes"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get(url, token):
    req = Request(url, headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
    with build_opener(NoRedirect()).open(req, timeout=50) as response:
        return json.load(response)


def nonnegative(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected a nonnegative integer usage value")
    return value


def paas_usage(metric):
    origin = os.environ.get("VDC_CONTAINERS", "http://127.0.0.1:8091").rstrip("/")
    base = origin + "/addon/containers"
    token = os.environ["VDC_TOKEN"]
    running = [c for c in get(base + "?state=true", token)
               if c["state"] == "running" and c["status"] == "running"]
    replicas = {(c["tenant"], match[1]) for c in running if (match := REPLICA.fullmatch(c["name"]))}
    for c in running:
        match = ROUTER.fullmatch(c["name"])
        if not match or c.get("image") != "nginx:alpine" or c.get("expose") != "ports":
            continue
        tenant, app = c["tenant"], match[1]
        if metric == "app-hours":
            if (tenant, app) in replicas:
                print(tenant, "paas:" + app, 1)
            continue
        try:
            query = urlencode({"tenant": tenant})
            snapshot = get(f"{base}/{c['name']}/paas-requests?{query}", token)
            epoch = snapshot["epoch"]
            if not isinstance(epoch, str) or len(epoch.split()) != 1:
                raise ValueError("invalid router counter epoch")
            print(tenant, "paas:" + app, nonnegative(snapshot["requests"]), epoch)
        except (URLError, TimeoutError, ValueError, KeyError) as exc:
            print(f"{tenant}/{app}: router counter unavailable ({exc})", file=sys.stderr)


def saas_sources(path):
    sources = json.loads(path.read_text())
    if not isinstance(sources, list):
        raise ValueError("VDC_SAAS_METER_CONFIG must contain an array of deployments")
    seen = set()
    for source in sources:
        tenant, app = source["tenant"], source["app"]
        origin = source["url"].rstrip("/")
        url = urlsplit(origin)
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", tenant) or not re.fullmatch(APP, app):
            raise ValueError("invalid tenant or PaaS app in SaaS meter configuration")
        if (url.scheme not in ("http", "https") or not url.hostname
                or url.username is not None or url.path or url.query or url.fragment):
            raise ValueError(f"{tenant}/{app}: url must be the SaaS origin")
        if (tenant, app) in seen:
            raise ValueError(f"{tenant}/{app}: duplicate SaaS deployment")
        seen.add((tenant, app))
        yield tenant, app, origin, path.parent / source["token_file"]


def saas_usage(metric):
    config = os.environ.get("VDC_SAAS_METER_CONFIG")
    if not config:
        return
    for tenant, app, url, token_file in list(saas_sources(Path(config))):
        try:
            token = token_file.read_text().strip()
            if not token or any(char.isspace() for char in token):
                raise ValueError("invalid SaaS token file")
            usage = get(url + "/api/metrics/usage", token)
            customers = {}
            for customer in usage["customers"]:
                identity = nonnegative(customer["customer_id"])
                if identity in customers:
                    raise ValueError("duplicate customer ID")
                customers[identity] = nonnegative(customer[SAAS_VALUES[metric]])
            for identity, value in customers.items():
                print(tenant, f"saas:{app}/customer:{identity}", value)
        except (OSError, TypeError, ValueError, KeyError) as exc:
            print(f"{tenant}/{app}: SaaS usage unavailable ({exc})", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metric", choices=("app-hours", "app-requests", *SAAS_VALUES))
    metric = parser.parse_args().metric
    if metric in SAAS_VALUES:
        saas_usage(metric)
    else:
        paas_usage(metric)
