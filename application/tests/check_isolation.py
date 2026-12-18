#!/usr/bin/env python3
"""Verify two new customers through the deployed Notes HTTP API."""
import argparse
from http.cookiejar import CookieJar
import json
import secrets
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener


def request(client, url, path, status, method="GET", data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = Request(url + path, data=body, method=method, headers={"Content-Type": "application/json"})
    try:
        response = client.open(req, timeout=15)
    except HTTPError as error:
        response = error
    with response:
        if response.status != status:
            raise RuntimeError(f"{method} {path}: expected HTTP {status}, got {response.status}")
        return json.load(response) if response.headers.get_content_type() == "application/json" else None


def verify(url):
    guest = build_opener()
    request(guest, url, "/health", 200)
    request(guest, url, "/api/notes", 401)
    customers = []
    run_id = secrets.token_hex(8)
    for label in ("a", "b"):
        client = build_opener(HTTPCookieProcessor(CookieJar()))
        request(client, url, "/api/auth/signup", 201, "POST", {
            "email": f"phase7-{label}-{run_id}@example.test",
            "password": secrets.token_hex(16),
        })
        note = request(client, url, "/api/notes", 201, "POST", {
            "title": f"Catatan {label.upper()}", "body": f"Isi {label.upper()} {run_id}",
        })["note"]
        customers.append((client, note))

    for (client, own), (_, other) in (customers, customers[::-1]):
        listed = request(client, url, "/api/notes", 200)["notes"]
        if listed != [own]:
            raise RuntimeError("The notes list did not contain exactly the customer's own note")
        foreign_path = f"/api/notes/{other['id']}"
        request(client, url, foreign_path, 404)
        request(client, url, foreign_path, 404, "PATCH", {"title": "Cross-customer write"})
        request(client, url, foreign_path, 404, "DELETE")

    for client, own in customers:
        path = f"/api/notes/{own['id']}"
        if request(client, url, path, 200)["note"] != own:
            raise RuntimeError("The owner's note changed during a cross-customer request")
        request(client, url, path, 200, "DELETE")
    print("PASS: PostgreSQL health 200; both lists contain only their own note; "
          "cross-customer GET/PATCH/DELETE return 404 in both directions.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    verify(parser.parse_args().url.rstrip("/"))
