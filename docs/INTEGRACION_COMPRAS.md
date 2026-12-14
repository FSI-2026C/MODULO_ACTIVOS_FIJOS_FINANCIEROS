# Integración con el módulo de Compras

Referencia congelada: repo `FSI-2026C/ERP_Mostrito_Modulo_Compras`, rama `main`, commit `2776516`. Contrato `version: "1.0"` (`contratos-integracion/`).

## Flujo implementado

1. Compras entrega eventos por push (`POST {ACTIVOS_URL}/compras/eventos`) o por pull con su outbox.
2. `POST /api/v1/compras/eventos` (nuestro backend) procesa:
   - `orden.aprobada` → responde `{ aceptado, reserva_alta_id, simulado: false }`. No crea activos.
   - `compra.registrada` con `activo.requiere_alta: true` → crea un activo en situación `P` por cada línea del comprobante (`valor_linea` como costo, `fecha_emision` como fecha de adquisición) y responde `{ costo_adquisicion, aceptado, alta_pendiente_id, activos, simulado: false }`.
   - `compra.anulada` → solo se registra y se responde `{ aceptado: true }`.
3. Después de responder (commit y respuesta al push), el backend envía en segundo plano `POST {COMPRAS_URL}/api/v1/integracion/activos-fijos/alta-confirmada` con `{ comprobante_id, activos: [códigos], estado: "ALTA_CONTABILIZADA", fecha_alta }` (1 intento, 10 s de espera). Así la respuesta a Compras no espera esa llamada y su `_aplicar_respuesta` ya no pisa el estado posteriormente. Si `COMPRAS_URL` está vacía, solo se registra el aviso de “modo local”. El resultado se guarda en `ple.integracion_evento.estado`: `E` si Compras respondió 2xx, `F` si falló (queda disponible para un reintento manual futuro); `P` si no se intentó.
4. Idempotencia atómica: `ple.integracion_evento` (ver `db/patch_integracion.sql`). Todo el evento se procesa en una sola transacción, serializada con `pg_advisory_xact_lock` por `evento_id`; el evento se inserta con `ON CONFLICT DO NOTHING`. Si llega el mismo `evento_id` con un payload distinto, se responde `409 CONFLICTO`. Si la tabla no existe, el endpoint sigue funcionando (sin idempotencia) y se avisa en el log.
5. Validación previa a escribir: versión, tipo, `evento_id`, RUC de la empresa, `fecha_emision`, referencia (`comprobante.id`/`orden.id`, máximo 64 caracteres) y todas las líneas (`valor_linea` numérico y mayor que 0; si no hay líneas, `activo.costo_adquisicion`). Un evento multilínea con una línea inválida no crea ninguna.

## Variables de entorno (backend)

| Variable | Uso |
|---|---|
| `COMPRAS_URL` | URL base de Compras, ej. `http://localhost:8000`. Vacía = no se envía alta-confirmada |
| `CLASE_ACTIVO_DEFAULT` | Clase para activos recibidos (código o id; por defecto `OTR`) |
| `EMPRESA_CODIGO` / `USUARIO_CODIGO` | Cabeceras `X-Empresa` / `X-Usuario` que exige Compras |

La empresa se mapea por RUC: `20123456789` → `empresa_id = 1` (empresa de prueba). El comprobante no se replica en `ple.comprobante`: la referencia queda en el payload del evento.

## Parche de base de datos

`db/patch_integracion.sql` es idempotente (solo `CREATE TABLE IF NOT EXISTS`). En local se aplica solo si la BD ya existía (las BD nuevas lo cargan por `docker-compose.yml`):

```bash
docker compose exec -T db psql -U postgres -d ple_sunat < db/patch_integracion.sql
```

En la nube debe aplicarse solo con autorización del dueño.

## Prueba end-to-end (13/12/2026, local)

Compras en Docker (`localhost:8000`) con `ACTIVOS_URL=http://host.docker.internal:3001/api/v1`; backend propio en `localhost:3001` con `COMPRAS_URL=http://localhost:8000`.

1. `POST /api/v1/integracion/entregar?destino=activos-fijos` (Compras) → evento `orden.aprobada` respondido `reserva_alta_id: "AFR-B6A5A817"`.
2. Comprobante F002-00001234 (clasificación 2) registrado en Compras → evento `compra.registrada` entregado → activo `AF-0002` creado en situación `P` por S/ 10 350.00.
3. Nuestra API envió `alta-confirmada` (`log: "alta-confirmada enviada: AF-0002"`); Compras guardó `activo.referencias: ["AF-0002"]`.

Observación corregida: `ALTA_PENDIENTE` se debía a que enviábamos `alta-confirmada` **antes** de responder, y luego `_aplicar_respuesta` de Compras (que corre después de recibir la respuesta) sobrescribía el estado. Ahora la confirmación se envía después de responder, en segundo plano.

## Límites conocidos (MVP)

- Un activo por línea de comprobante; no se crean activos por unidad de `cantidad`.
- Sin `comprobante_id` en `activo_fijo` (la FK de la BD exige replicar `ple.comprobante`, fuera del MVP).
- Sin Swagger propio todavía; el contrato de Compras se consulta en su `/docs`.
