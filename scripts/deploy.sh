#!/usr/bin/env bash
# Despliegue completo: empaqueta las Lambdas, las sube a S3 y despliega el stack.
# Uso: ./scripts/deploy.sh <nombre-equipo> [ParametroCF=valor ...]
# Ej.: ./scripts/deploy.sh qr-serverless ScanBaseUrl=https://mi-sitio/estudiante/index.html
set -euo pipefail

NOMBRE_EQUIPO="${1:?Uso: ./scripts/deploy.sh <nombre-equipo> [Param=valor ...]}"
shift || true

STACK="gtn-asistencia-qr"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
BUCKET="gtn-${NOMBRE_EQUIPO}-artifacts-${ACCOUNT}"
PY="${PYTHON:-python}"

cd "$(dirname "$0")/.."

echo ">> Bucket de artefactos: s3://${BUCKET}"
if ! aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  aws s3 mb "s3://${BUCKET}" --region "$REGION"
fi

echo ">> Construyendo crear_sesion (dependencias para Lambda arm64, Python 3.12)"
rm -rf build
mkdir -p build/crear_sesion
"$PY" -m pip install -q --upgrade \
  --target build/crear_sesion \
  --platform manylinux2014_aarch64 --python-version 3.12 --only-binary=:all: \
  -r app/crear_sesion/requirements.txt
rm -rf build/crear_sesion/bin build/crear_sesion/share
cp app/crear_sesion/handler.py build/crear_sesion/

echo ">> Construyendo generar_reporte (Integrante C: handler + tzdata)"
mkdir -p build/generar_reporte
"$PY" -m pip install -q --upgrade \
  --target build/generar_reporte \
  --platform manylinux2014_aarch64 --python-version 3.12 --only-binary=:all: \
  -r app/generar_reporte/requirements.txt
rm -rf build/generar_reporte/bin build/generar_reporte/share
cp app/generar_reporte/handler.py build/generar_reporte/

echo ">> Empaquetando plantilla"
aws cloudformation package \
  --template-file iac/main.yaml \
  --s3-bucket "$BUCKET" \
  --output-template-file build/packaged.yaml

echo ">> Desplegando stack ${STACK}"
aws cloudformation deploy \
  --template-file build/packaged.yaml \
  --stack-name "$STACK" \
  --parameter-overrides "NombreEquipo=${NOMBRE_EQUIPO}" "$@" \
  --capabilities CAPABILITY_NAMED_IAM \
  --region "$REGION"

echo ">> Preparando paginas web (config.js con la URL de la API)"
API_URL="$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue" --output text)"
# El secreto del docente es NoEcho (no se puede leer del stack): se toma del
# parametro SecretoDocente=... que se haya pasado a este script, si existe.
SECRETO_DOCENTE=""
for arg in "$@"; do
  case "$arg" in SecretoDocente=*) SECRETO_DOCENTE="${arg#SecretoDocente=}" ;; esac
done

# Se trabaja sobre una copia en build/ para NO ensuciar los config.js del repo
# (que viven con API_URL vacio). build/ esta en .gitignore.
rm -rf build/web
cp -r app/web build/web
if [ -n "$API_URL" ] && [ "$API_URL" != "None" ]; then
  for pagina in estudiante reportes; do
    if [ -d "build/web/${pagina}" ]; then
      printf 'window.APP_CONFIG = { API_URL: "%s" };\n' "$API_URL" > "build/web/${pagina}/config.js"
    fi
  done
  printf 'window.APP_CONFIG = { API_URL: "%s", API_SECRET: "%s" };\n' \
    "$API_URL" "$SECRETO_DOCENTE" > "build/web/docente/config.js"
  echo "   config.js generado (API_URL=${API_URL})"
else
  echo "   (aviso: no se encontro el output ApiUrl; los config.js quedan vacios)"
fi

echo ">> Subiendo paginas web al bucket de hosting"
BUCKET_WEB="$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='BucketWebNombre'].OutputValue" --output text)"
if [ -n "$BUCKET_WEB" ] && [ "$BUCKET_WEB" != "None" ]; then
  # --delete mantiene el bucket en sincronia con build/web (borra lo que ya no exista).
  aws s3 sync build/web "s3://${BUCKET_WEB}" --delete \
    --cache-control "no-cache" --region "$REGION"
else
  echo "   (aviso: no se encontro el output BucketWebNombre; se omite la subida)"
fi

echo ">> Outputs:"
aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query "Stacks[0].Outputs" --output table
