#!/usr/bin/env python3
"""Настройка Vault: database engine с динамическими кредами Postgres + AppRole."""
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

ADDR = os.environ.get("VAULT_ADDR", "http://127.0.0.1:8200").rstrip("/")
TOKEN = os.environ.get("VAULT_TOKEN", "root")


def call(method, path, payload=None, token=None, allow_errors=()):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(ADDR + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Vault-Token", token)
    try:
        with urllib.request.urlopen(req) as resp:
            body = resp.read().decode()
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode()
        if exc.code in allow_errors:
            return {}
        raise SystemExit("Vault %s %s -> %s: %s" % (method, path, exc.code, body))


def wait_vault():
    for _ in range(60):
        try:
            with urllib.request.urlopen(ADDR + "/v1/sys/health?standbyok=true", timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(1)
    raise SystemExit("Vault не поднялся")


def main():
    wait_vault()

    call("POST", "/v1/sys/mounts/database", {"type": "database"}, TOKEN, allow_errors=(400,))
    call("POST", "/v1/database/config/postgres", {
        "plugin_name": "postgresql-database-plugin",
        "allowed_roles": "app",
        "connection_url": "postgresql://postgres:adminpass@postgres.secrets.svc.cluster.local:5432/postgres?sslmode=disable",
    }, TOKEN)
    call("POST", "/v1/database/roles/app", {
        "db_name": "postgres",
        "creation_statements": [
            "CREATE ROLE \"{{name}}\" WITH LOGIN PASSWORD '{{password}}' VALID UNTIL '{{expiration}}';",
            "GRANT SELECT ON ALL TABLES IN SCHEMA public TO \"{{name}}\";",
        ],
        "default_ttl": "60s",
        "max_ttl": "120s",
    }, TOKEN)

    call("POST", "/v1/sys/auth/approle", {"type": "approle"}, TOKEN, allow_errors=(400,))
    call("POST", "/v1/sys/policies/acl/db-read", {
        "policy": 'path "database/creds/app" { capabilities = ["read"] }',
    }, TOKEN)
    call("POST", "/v1/auth/approle/role/app", {
        "token_policies": "db-read",
        "token_ttl": "60s",
        "token_max_ttl": "120s",
        "secret_id_ttl": "1h",
    }, TOKEN)

    role_id = call("GET", "/v1/auth/approle/role/app/role-id", token=TOKEN)["data"]["role_id"]
    secret_id = call("POST", "/v1/auth/approle/role/app/secret-id", {}, token=TOKEN)["data"]["secret_id"]

    env_file = os.environ.get("VAULT_ENV_FILE", "/tmp/vault-approle.env")
    with open(env_file, "w") as f:
        f.write('export ROLE_ID="%s"\nexport SECRET_ID="%s"\n' % (role_id, secret_id))
    print("AppRole role_id/secret_id -> %s" % env_file)

    if os.environ.get("VAULT_K8S_SECRET", "1") == "1":
        yaml = subprocess.run(
            ["kubectl", "-n", "secrets", "create", "secret", "generic", "vault-approle",
             "--from-literal=role_id=" + role_id, "--from-literal=secret_id=" + secret_id,
             "--dry-run=client", "-o", "yaml"],
            check=True, capture_output=True, text=True,
        ).stdout
        subprocess.run(["kubectl", "apply", "-f", "-"], input=yaml, check=True, capture_output=True, text=True)
        print("k8s secret secrets/vault-approle обновлён")


if __name__ == "__main__":
    main()
