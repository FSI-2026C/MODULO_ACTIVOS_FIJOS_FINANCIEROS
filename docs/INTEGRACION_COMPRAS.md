# Integración con el módulo de Compras

Referencia congelada: repo `FSI-2026C/ERP_Mostrito_Modulo_Compras`, rama `main`, commit `2776516`. Contrato `version: "1.0"` (`contratos-integracion/`).

## Flujo implementado

1. Compras entrega eventos por push (`POST {ACTIVOS_URL}/compras/eventos`) o por pull con su outbox.
2. `POST /api/v1/compras/eventos` (nuestro backend) procesa:
   - `orden.aprobada` → responde `{ aceptado, reserva_alta_id, simulado: false }`. No crea activos.
   - `compra.registrada` con `activo.requiere_alta: true` → crea un activo en situación `P` por cada línea del comprobante (`valor_linea` como costo, `fecha_emision` como fecha de adquisición) y responde `{ costo_adquisicion, aceptado, alta_pendiente_id, activos, simulado: false }`.
   - `compra.anulada` → solo se registra y se responde `{ aceptado: true }`.
3. Tras crear el activo, el backend envía `POST {COMPRAS_URL}/api/v1/integracion/activos-fijos/alta-confirmada` con `{ comprobante_id, activos: [códigos], estado: "ALTA_CONTABILIZADA", fecha_alta }` (1 intento, 10 s de espera; si falla, solo se registra en el log).
4. Idempotencia: `ple.integracion_evento` (ver `db/patch_integracion.sql`). Si la tabla no existe, el endpoint sigue funcionando y solo pierde la idempotencia.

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

Observación: la propia `_aplicar_respuesta` de Compras reescribe `activo_estado` a `ALTA_PENDIENTE` después de nuestra confirmación (su código, no el nuestro). Las referencias quedan correctas.

## Límites conocidos (MVP)

- Un activo por línea de comprobante; no se crean activos por unidad de `cantidad`.
- Sin `comprobante_id` en `activo_fijo` (la FK de la BD exige replicar `ple.comprobante`, fuera del MVP).
- Sin Swagger propio todavía; el contrato de Compras se consulta en su `/docs`.
