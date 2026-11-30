# Guía de despliegue — componente C

Se reutiliza el mecanismo del equipo: `scripts/deploy.sh` empaqueta las Lambdas,
sube artefactos a S3, hace `cloudformation package` + `deploy` y sincroniza las
páginas web. No se reemplazó el script: solo se añadió el build de
`generar_reporte`.

## Requisitos

- AWS CLI configurado con credenciales del Learner Lab (variables
  `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`).
- Python 3.12 y `cfn-lint`.
- Región `us-east-1`.

## 1. Validar la plantilla

```bash
cfn-lint iac/*.yaml
```

(El `.cfnlintrc` ignora `W3002` —`Code` se resuelve con `package`— y `E3006`
—`AWS::Budgets::Budget` es global y cfn-lint solo lo reconoce en us-east-1.)

## 2. Desplegar

Comando exacto (sin presupuesto, por defecto, apto para AWS Academy):

```bash
./scripts/deploy.sh <nombre-equipo> \
  ScanBaseUrl=https://<bucket-web>/estudiante/Index.html
```

Para habilitar el presupuesto (solo si la cuenta permite AWS Budgets):

```bash
./scripts/deploy.sh <nombre-equipo> \
  HabilitarPresupuesto=true EmailResponsable=coordinacion@ejemplo.edu
```

El script imprime los outputs, incluidos los de C:
`BucketReportesNombre`, `GenerarReporteNombre`, `ReportesUrl`,
`ReglaReporteDiarioNombre`, `WebUrlReportes`.

## 3. Configurar la página de coordinación

Igual que las páginas de A/B, `app/web/reportes/config.js` trae `API_URL: ""`.
Tras el primer deploy, poner ahí la URL de la API (output `ApiUrl`) y volver a
sincronizar:

```bash
aws s3 sync app/web s3://<BucketWebNombre> --delete --cache-control no-cache
```

La página queda en `<WebUrlReportes>`.

## 4. Limpieza segura (evitar BucketNotEmpty)

El bucket de reportes se vacía solo al borrar el stack mediante el custom
resource `VaciarBucketReportes` (mismo patrón que el bucket web de A). Para
destruir:

```bash
./scripts/destroy.sh <nombre-equipo>    # script del equipo
# o
aws cloudformation delete-stack --stack-name gtn-asistencia-qr
```

No se borra nada automáticamente fuera de una operación de CloudFormation.

## 5. Notas de AWS Academy (LabRole)

- Todas las Lambdas usan `LabRole` (`NombreRolLambda`). No se crean roles nuevos.
- Permisos que la función necesita funcionalmente: `dynamodb:Query` (tabla +
  GSI), `dynamodb:Scan` (solo descubrimiento nocturno), `s3:PutObject`,
  `s3:GetObject`/`HeadObject` sobre el bucket de reportes, y escritura de logs.
  `LabRole` suele traer permisos amplios; si aparece un `AccessDenied` real,
  documentarlo y pedir ajuste autorizado (no modificar `LabRole` sin permiso).
- `AWS::Budgets::Budget` suele estar restringido: por eso está desactivado por
  defecto y su fallo no afecta al resto del stack.

## Estado de validación

- `cfn-lint`: **ejecutado, sin errores** (solo avisos informativos I-level).
- Pruebas unitarias: **26/26 ejecutadas y aprobadas** (ver
  `docs/pruebas-integrante-c.md`).
- Despliegue real en AWS: **pendiente** (requiere credenciales del Learner Lab).
  `cfn-lint` valida sintaxis, no garantiza que el `deploy` termine sin ajustes
  del entorno.
