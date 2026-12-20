#!/usr/bin/env python3
"""The fixture API client, written once.

Three faults cost an hour each while building the first scenario, and all three live here so the
next scenario does not pay for them again:

 - The CSRF token is the pharmaos_csrf COOKIE echoed in X-CSRF-Token. Reading only the login JSON
   passes on some routes and returns E-AUTH-004 on others, which looks like a permission bug in the
   product and is a bug in the fixture.
 - Logging in per capture trips a 429 rate limiter within a handful of shoots. Reuse the session the
   shoot already opened (/tmp/real-cookies.txt + REAL_ACCESS_TOKEN), and only log in if there is none.
 - The envelope has changed shape more than once, so rows_of() looks in every place a list has lived.
"""
import http.cookiejar
import json
import os
import urllib.error
import urllib.request

BASE = os.environ.get("PHARMAOS_API", "http://127.0.0.1:8000/api/v1")
COOKIES = "/tmp/real-cookies.txt"


def rows_of(payload):
    if isinstance(payload, list):
        return payload
    for key in ("data", "items", "rows"):
        value = payload.get(key) if isinstance(payload, dict) else None
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            for inner in ("items", "rows", "branches", "medications", "packaging"):
                if isinstance(value.get(inner), list):
                    return value[inner]
    return []


class Client:
    def __init__(self):
        self.token = os.environ.get("REAL_ACCESS_TOKEN", "")
        self.csrf = os.environ.get("REAL_CSRF", "")
        self.cookie = ""
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self._read_cookie_file()

    @property
    def ok(self):
        return bool(self.token and self.csrf)

    def _read_cookie_file(self):
        if not os.path.exists(COOKIES):
            return
        parts = []
        for line in open(COOKIES, encoding="utf-8"):
            if line.startswith("#") and not line.startswith("#HttpOnly_"):
                continue
            fields = line.replace("#HttpOnly_", "").split("\t")
            if len(fields) < 7:
                continue
            parts.append(f"{fields[5]}={fields[6].strip()}")
            if fields[5] == "pharmaos_csrf":
                self.csrf = fields[6].strip()
        self.cookie = "; ".join(parts)

    def login(self):
        body = json.dumps(
            {
                "username": os.environ["PHARMAOS_ADMIN_USER"],
                "password": os.environ["PHARMAOS_ADMIN_PASSWORD"],
            }
        ).encode()
        req = urllib.request.Request(BASE + "/auth/login", data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        with self.opener.open(req, timeout=30) as r:
            data = json.loads(r.read())
        payload = data.get("data") or data
        self.token = payload["access_token"]
        self.csrf = payload.get("csrf_token") or self.csrf

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(BASE + path, data=data, method=method)
        req.add_header("Authorization", "Bearer " + self.token)
        req.add_header("Content-Type", "application/json")
        if self.cookie:
            req.add_header("Cookie", self.cookie)
        if self.csrf:
            req.add_header("X-CSRF-Token", self.csrf)
        try:
            with self.opener.open(req, timeout=30) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")


def client():
    api = Client()
    if not api.ok:
        api.login()
    return api
