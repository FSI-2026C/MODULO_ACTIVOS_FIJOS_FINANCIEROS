# Modulo de Control de Activos Fijos (ERP)

![CI](https://github.com/FSI-2026C/MODULO_ACTIVOS_FIJOS_FINANCIEROS/actions/workflows/ci.yml/badge.svg)

Stack: PostgreSQL (`ple_sunat`, esquema `ple`) · Supabase + NestJS · API REST · Next.js · Docker · monolito modular

## Estructura
```
db/        ple_sunat.sql (base) y ple_activos_fijos.sql (modulo); patch_integracion.sql (parche)
scripts/   utilidades de DevOps
backend/   API del modulo (NestJS + pg)
frontend/  Next.js 16 (fusionado en feature/integracion-compras, campos alineados con la API)
docs/      INTEGRACION_COMPRAS.md (contrato y prueba end-to-end)
```

## BD local
```bash
cp .env.example .env     # editar POSTGRES_PASSWORD
docker compose up -d
docker compose exec db psql -U postgres -d ple_sunat -c "\dt ple.*"
```
Reiniciar desde cero (borra datos): `docker compose down -v && docker compose up -d`

## API (backend)

```bash
cd backend
cp .env.example .env      # completar DATABASE_URL
npm ci && npm run start:dev
```

| Metodo | Ruta | Descripcion |
|---|---|---|
| GET | `/api/v1/health` | Estado de la API y la BD |
| GET | `/api/v1/activos-fijos` | Lista paginada |
| POST | `/api/v1/activos-fijos` | Alta de activo |
| POST | `/api/v1/compras/eventos` | Eventos del modulo de Compras (contrato v1.0) |
| GET | `/api/v1/integracion/eventos` | Ultimos eventos recibidos |

Integracion con Compras: ver `docs/INTEGRACION_COMPRAS.md`.

## Despliegue en Render

`render.yaml` define el servicio (runtime Node, `rootDir: backend`). En Render:
1. New > Blueprint > seleccionar este repositorio.
2. Definir el secreto `DATABASE_URL` (Session pooler de Supabase).
3. Verificar `GET https://<url>/api/v1/health`.
Las tablas de la nube se cargan solo con autorizacion del dueno (ver AGENTS.md).

## BD en la nube (Supabase)
```bash
export DATABASE_URL='postgresql://...'
bash scripts/cargar_bd_nube.sh
```

## Ramas
`main` (estable, por Pull Request) · `feature/<tarea>`
