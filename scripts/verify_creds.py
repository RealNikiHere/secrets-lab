#!/usr/bin/env python3
"""Проверка динамических кредов: до revoke подключение есть, после revoke - нет."""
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
        body = resp.read().decode()
        return json.loads(body) if body else {}


def try_connect(user, password):
    import psycopg

    try:
        with psycopg.connect(
            host=os.environ.get("DB_HOST", "127.0.0.1"),
            port=int(os.environ.get("DB_PORT", "15432")),
            user=user,
            password=password,
            dbname="postgres",
            connect_timeout=5,
        ) as conn:
            return str(conn.execute("select current_user").fetchone()[0])
    except Exception as exc:
        return "error: %s: %s" % (type(exc).__name__, str(exc).splitlines()[0])


def main():
    login = vault_request("/v1/auth/approle/login", {
        "role_id": os.environ["ROLE_ID"], "secret_id": os.environ["SECRET_ID"],
    })
    token = login["auth"]["client_token"]
    creds = vault_request("/v1/database/creds/app", token=token)
    user, password, lease = creds["data"]["username"], creds["data"]["password"], creds["lease_id"]

    before = try_connect(user, password)
    print("до revoke: %s -> %s" % (user, before))
    if before.startswith("error"):
        raise SystemExit("подключение с выданными кредами не удалось")

    root_token = os.environ.get("VAULT_TOKEN", "root")
    vault_request("/v1/sys/leases/revoke", {"lease_id": lease}, token=root_token)
    print("lease отозван: %s" % lease)

    after = try_connect(user, password)
    print("после revoke: %s -> %s" % (user, after))
    if not after.startswith("error"):
        raise SystemExit("старые креды всё ещё работают после revoke")
    print("revoke работает: старый пароль отклонён")


if __name__ == "__main__":
    main()
