-- =============================================================================
-- Parche de integración con el módulo de Compras.
-- Es idempotente y solo agrega una tabla: NO borra ni recarga datos.
-- Aplicar en local:
--   docker compose exec -T db psql -U postgres -d ple_sunat < db/patch_integracion.sql
-- En la nube, aplicarlo solo con autorización del dueño (no recargar db/).
-- =============================================================================
BEGIN;
SET search_path TO ple;

CREATE TABLE IF NOT EXISTS integracion_evento (
    evento_id     TEXT         NOT NULL,
    tipo          VARCHAR(30)  NOT NULL,
    referencia    VARCHAR(64),
    payload       JSONB        NOT NULL,
    estado        CHAR(1)      NOT NULL DEFAULT 'P',
    respuesta     JSONB,
    recibido_en   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    procesado_en  TIMESTAMPTZ,
    CONSTRAINT pk_integracion_evento PRIMARY KEY (evento_id),
    CONSTRAINT ck_integracion_evento_estado CHECK (estado IN ('P', 'E', 'F'))
);

COMMENT ON TABLE  integracion_evento IS 'Eventos recibidos de otros módulos (p. ej., Compras). Idempotencia por evento_id.';
COMMENT ON COLUMN integracion_evento.evento_id IS 'Identificador del evento en el módulo de origen.';
COMMENT ON COLUMN integracion_evento.tipo IS 'Tipo de evento: orden.aprobada, compra.registrada, compra.anulada.';
COMMENT ON COLUMN integracion_evento.referencia IS 'Comprobante u orden que originó el evento.';
COMMENT ON COLUMN integracion_evento.payload IS 'Cuerpo JSON recibido, tal cual.';
COMMENT ON COLUMN integracion_evento.estado IS 'P = procesado, E = entregado, F = fallido.';
COMMENT ON COLUMN integracion_evento.respuesta IS 'Respuesta devuelta al módulo de origen.';

CREATE INDEX IF NOT EXISTS ix_integracion_evento_tipo ON integracion_evento (tipo, recibido_en);

COMMIT;
