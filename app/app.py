#!/usr/bin/env python3
"""Приложение: логин в Vault через AppRole, динамические креды БД, подключение к Postgres."""
import json
import os
import urllib.request


def vault_request(path, payload=None, token=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        os.environ.get("VAULT_ADDR", "http://127.0.0.1:8200").rstrip("/") + path,
        data=data,
        method="POST" if payload is not None else "GET",
    )
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Vault-Token", token)
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)


def main():
    role_id = os.environ["ROLE_ID"]
    secret_id = os.environ["SECRET_ID"]

    login = vault_request("/v1/auth/approle/login", {"role_id": role_id, "secret_id": secret_id})
    token = login["auth"]["client_token"]
    print("approle login ok, policies=%s" % ",".join(login["auth"]["policies"]))

    creds = vault_request("/v1/database/creds/app", token=token)
    user = creds["data"]["username"]
    password = creds["data"]["password"]
    print("vault выдал %s, lease=%ss" % (user, creds.get("lease_duration")))

    import psycopg

    with psycopg.connect(
        host=os.environ.get("DB_HOST", "127.0.0.1"),
        port=int(os.environ.get("DB_PORT", "15432")),
        user=user,
        password=password,
        dbname="postgres",
        connect_timeout=5,
    ) as conn:
        row = conn.execute("select current_user").fetchone()
    print("postgres: current_user=%s" % row[0])
    print("lease_id=%s" % creds["lease_id"])


if __name__ == "__main__":
    main()
