# secrets-lab: Vault с динамическими кредами + SOPS/age

Лаборатория под вакансии, где спрашивают управление секретами (Vault 8/34 в
выборке СПб, см. `../other/job-market/spb-2026-12/report.md`). Закрывает три
вещи: динамические креды PostgreSQL из Vault, получение секрета приложением
через AppRole и шифрование секретов в git через SOPS + age.

Всё проверено в CI на одноразовом k3d (GitHub Actions run `51343139323`):
Vault в dev-режиме, Postgres в StatefulSet, приложение подключается к базе
динамическим пользователем, после `lease revoke` старый пользователь
отклоняется, SOPS-файл шифруется и расшифровывается.

## Как устроено

```
app/app.py            логин в Vault через AppRole -> database/creds/app -> psycopg -> Postgres
scripts/setup_vault.py  включает database engine, настраивает Postgres, создаёт AppRole и политику
scripts/verify_creds.py проверяет: до revoke подключение есть, после revoke нет
scripts/sops_age_demo.sh шифрует YAML ключом age, проверяет отсутствие plaintext, расшифровывает
manifests/postgres.yaml StatefulSet postgres + PVC + админский Secret (только для лаборатории)
manifests/vault.yaml    Vault 1.20.4 в dev-режиме (root-токен "root", память, без TLS)
```

Жизненный цикл динамического пароля:

1. Приложение логинится в `auth/approle/login` по `role_id` + `secret_id`.
2. Vault выдаёт токен с политикой `db-read` - только чтение `database/creds/app`.
3. На `GET /v1/database/creds/app` Vault создаёт в PostgreSQL роль
   `v-approle-app-<...>` с паролем и TTL 60 секунд (максимум 120) и отдаёт
   логин/пароль.
4. Через 60 секунд или по `sys/leases/revoke` Vault удаляет роль в базе -
   старый пароль перестаёт работать.

## Проверка в CI

Workflow `.github/workflows/ci.yml` поднимает k3d, применяет манифесты,
пробрасывает порты (`postgres` 15432, `vault` 8200) и гоняет шаги:

```bash
python3 scripts/setup_vault.py
source /tmp/vault-approle.env
VAULT_ADDR=http://127.0.0.1:8200 DB_HOST=127.0.0.1 DB_PORT=15432 python3 app/app.py
VAULT_ADDR=http://127.0.0.1:8200 VAULT_TOKEN=root DB_HOST=127.0.0.1 DB_PORT=15432 \
  python3 scripts/verify_creds.py
bash scripts/sops_age_demo.sh
```

Что получилось в прогоне `51343139323`:

- `approle login ok, policies=db-read,default`;
- `vault выдал v-approle-app-iMqeU4kt8rvdlKrbHaAQ-1798032345, lease=60s`;
- `postgres: current_user=v-approle-app-iMqeU4kt8rvdlKrbHaAQ-1798032345`;
- после `lease отозван`: `FATAL: role "..." does not exist` - старые креды не работают;
- `sops+age ok: зашифровано, открытого текста нет, расшифровка совпала`.

## Запуск у себя

```bash
k3d cluster create lab --servers 1 --agents 1 --wait
kubectl apply -f manifests/namespace.yaml
kubectl apply -f manifests/postgres.yaml
kubectl apply -f manifests/vault.yaml
kubectl -n secrets rollout status statefulset/postgres --timeout=180s
kubectl -n secrets rollout status deploy/vault --timeout=180s
kubectl -n secrets port-forward svc/postgres 15432:5432 &
kubectl -n secrets port-forward svc/vault 8200:8200 &
pip install -r app/requirements.txt
python3 scripts/setup_vault.py
source /tmp/vault-approle.env
VAULT_ADDR=http://127.0.0.1:8200 DB_HOST=127.0.0.1 DB_PORT=15432 python3 app/app.py
VAULT_ADDR=http://127.0.0.1:8200 VAULT_TOKEN=root DB_HOST=127.0.0.1 DB_PORT=15432 \
  python3 scripts/verify_creds.py
```

`role_id`/`secret_id` лабораторный скрипт кладёт и в k8s Secret
`secrets/vault-approle` - так их читает под или CI в кластере, а не `.env`.

## SOPS + age и когда что выбирать

`scripts/sops_age_demo.sh` генерирует ключ age во временной папке, шифрует
`Secret` в YAML (`sops --encrypt --age <public>`), проверяет, что открытого
текста в файле нет, и расшифровывает тем же ключом. В реальном репозитории
приватный ключ age не коммитят (он лежит в `~/.config/sops/age/keys.txt` или
в секрете CI), а в `sops.yaml` записывают публичный ключ и правило для
`secrets/*.yaml`.

- **Vault + database engine** - когда секреты должны быть живыми и короткими:
  пароли баз, токены, выдача на время и отзыв.
- **SOPS + age** - когда секреты лежат рядом с кодом в git (Helm values,
  конфиги) и нужен шифрованный файл без сервера. На малых командах дешевле
  Vault; с age нужен только публичный ключ.
- **Sealed Secrets / External Secrets Operator** - мост между git и k8s:
  SealedSecret расшифровывается контроллером в кластере, ExternalSecret тянет
  из Vault/облака. Второй вариант - то, что обычно просят в вакансиях вместе
  с Vault.
- **git-crypt** - шифрование в git по GPG-ключам разработчиков; знать стоит,
  но в вакансиях встречается реже и хуже подходит для CI.

Ограничения лаборатории: Vault dev-режим (память, root-токен `root`, без TLS)
и пароли `adminpass`/`lab-only-secret` - это только учебный контур, в прод
идут HA-Vault, TLS, реальный `root` вне git и AppRole secret_id с коротким TTL.
