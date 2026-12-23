#!/usr/bin/env bash
# Демо SOPS + age: шифруем Secret в git, проверяем, что открытого текста нет,
# расшифровываем и сверяем с исходником. Ключ генерируется во временной папке.
set -euo pipefail

tmp="$(mktemp -d)"
cleanup() { rm -f "$tmp/key.txt" "$tmp/plain.yaml" "$tmp/enc.yaml" "$tmp/dec.yaml"; rmdir "$tmp"; }
trap cleanup EXIT

age-keygen -o "$tmp/key.txt" 2>/dev/null
pub="$(age-keygen -y "$tmp/key.txt")"

cat > "$tmp/plain.yaml" <<'EOF'
apiVersion: v1
kind: Secret
metadata:
  name: demo
  namespace: secrets
stringData:
  password: lab-only-sops
EOF

SOPS_AGE_KEY_FILE="$tmp/key.txt" sops --encrypt --age "$pub" "$tmp/plain.yaml" > "$tmp/enc.yaml"
if grep -q 'lab-only-sops' "$tmp/enc.yaml"; then
  echo "ОШИБКА: открытый текст виден в шифротексте"
  exit 1
fi
SOPS_AGE_KEY_FILE="$tmp/key.txt" sops --decrypt "$tmp/enc.yaml" > "$tmp/dec.yaml"
# sops нормализует отступы YAML, поэтому сверяем содержимое без учёта пробелов
diff -w -u "$tmp/plain.yaml" "$tmp/dec.yaml"
echo "sops+age ok: зашифровано, открытого текста нет, расшифровка совпала"
