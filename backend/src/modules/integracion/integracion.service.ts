import { Logger } from '@nestjs/common';
import { Injectable } from '@nestjs/common';
import type { PoolClient } from 'pg';
import { ApiError } from '../../common/api-error.js';
import { DatabaseService } from '../../database/database.service.js';
import {
  ActivosFijosService,
  type ActivoInsertado,
} from '../activos-fijos/activos-fijos.service.js';

const TIPOS = new Set(['orden.aprobada', 'compra.registrada', 'compra.anulada']);
const VERSION_CONTRATO = '1.0';
const FECHA = /^\d{4}-\d{2}-\d{2}$/;
const MONTO = /^\d+(\.\d{1,4})?$/;
const REFERENCIA_MAX = 64;
const EVENTO_ID_MAX = 128;

interface LineaActivo {
  descripcion: string;
  costo: string;
}

interface EventoValidado {
  eventoId: string;
  tipo: string;
  referencia: string | null;
  requiereAlta: boolean;
  empresaId?: number;
  fecha?: string;
  claseId?: number;
  lineas?: LineaActivo[];
}

interface ConfirmacionAlta {
  eventoId: string;
  comprobanteId: unknown;
  codigos: string[];
  fecha: string;
  tablaEventos: boolean;
}

interface ResultadoEvento {
  respuesta: Record<string, unknown>;
  confirmacion: ConfirmacionAlta | null;
}

/** Eventos que el módulo de Compras envía a Activos Fijos (contrato v1.0). */
@Injectable()
export class IntegracionService {
  private readonly logger = new Logger(IntegracionService.name);

  constructor(
    private readonly db: DatabaseService,
    private readonly activos: ActivosFijosService,
  ) {}

  async recibirEvento(body: unknown) {
    const datos = this.leerObjeto(body);
    const evento = await this.validarEvento(datos);
    const tablaEventos = await this.tablaEventosExiste();

    // Una sola transacción: o se crean todos los activos y se registra el evento,
    // o no se crea nada. El advisory lock serializa los reintentos del mismo evento.
    const resultado = await this.db.transaction(async (client) => {
      await client.query(
        `SELECT pg_advisory_xact_lock(
           hashtext('ple.integracion_evento'), hashtext($1::text)
         )`,
        [evento.eventoId],
      );

      if (tablaEventos) {
        const previo = await this.buscarEvento(client, datos, evento.eventoId);
        if (previo) return { respuesta: previo, confirmacion: null };
      }

      const procesado = await this.procesarEvento(
        client,
        datos,
        evento,
        tablaEventos,
      );
      // JSONB normaliza el orden de las claves: así el primer envío y los
      // reenvíos devuelven exactamente el mismo JSON.
      const respuesta = await this.canonizarRespuesta(
        client,
        procesado.respuesta,
      );

      if (tablaEventos) {
        await client.query(
          `INSERT INTO ple.integracion_evento
             (evento_id, tipo, referencia, payload, estado, respuesta, procesado_en)
           VALUES ($1, $2, $3, $4::jsonb, 'P', $5::jsonb, now())
           ON CONFLICT (evento_id) DO NOTHING`,
          [
            evento.eventoId,
            evento.tipo,
            evento.referencia,
            JSON.stringify(datos),
            JSON.stringify(respuesta),
          ],
        );
      }

      return { respuesta, confirmacion: procesado.confirmacion };
    });

    if (resultado.confirmacion) {
      // Responder primero: Compras espera máximo 10 s y, al recibir la
      // respuesta, su propio flujo deja el activo en ALTA_PENDIENTE. La
      // confirmación se envía después, en segundo plano.
      const confirmacion = resultado.confirmacion;
      setImmediate(() => {
        this.confirmarAlta(confirmacion).catch((e: unknown) => {
          const detalle = e instanceof Error ? e.stack ?? e.message : String(e);
          this.logger.error(
            `Error inesperado al enviar alta-confirmada: ${detalle}`,
          );
        });
      });
    }
    return resultado.respuesta;
  }

  async listarEventos() {
    try {
      const { rows } = await this.db.query(
        `SELECT evento_id, tipo, referencia, estado, respuesta, recibido_en
           FROM ple.integracion_evento
          ORDER BY recibido_en DESC
          LIMIT 20`,
      );
      return { data: rows };
    } catch (e) {
      if ((e as any)?.code === '42P01') return { data: [] };
      throw e;
    }
  }

  private leerObjeto(body: unknown): Record<string, any> {
    if (!body || typeof body !== 'object' || Array.isArray(body)) {
      throw new ApiError(400, 'SOLICITUD_INVALIDA', 'Se esperaba un objeto JSON');
    }
    return body as Record<string, any>;
  }

  private async validarEvento(
    datos: Record<string, any>,
  ): Promise<EventoValidado> {
    if (datos.version !== VERSION_CONTRATO) {
      throw new ApiError(
        400,
        'CONTRATO_INVALIDO',
        `Se esperaba version "${VERSION_CONTRATO}" y llegó "${datos.version}"`,
      );
    }
    if (!TIPOS.has(datos.tipo)) {
      throw new ApiError(
        400,
        'CONTRATO_INVALIDO',
        `Tipo de evento no soportado: ${String(datos.tipo)}`,
        { tipos_soportados: [...TIPOS] },
      );
    }
    if (typeof datos.evento_id !== 'string' || datos.evento_id.trim() === '') {
      throw new ApiError(400, 'DATOS_FALTANTES', 'Falta evento_id', {
        campos: ['evento_id'],
      });
    }
    const eventoId = datos.evento_id.trim();
    if (eventoId.length > EVENTO_ID_MAX) {
      throw new ApiError(
        400,
        'CONTRATO_INVALIDO',
        `evento_id no puede superar ${EVENTO_ID_MAX} caracteres`,
        { campo: 'evento_id', maximo: EVENTO_ID_MAX },
      );
    }

    const referencia = this.leerReferencia(datos);
    const evento: EventoValidado = {
      eventoId,
      tipo: datos.tipo,
      referencia,
      requiereAlta: false,
    };

    if (datos.tipo === 'compra.registrada') {
      const activo = datos.activo;
      if (!activo || typeof activo !== 'object' || Array.isArray(activo)) {
        return evento;
      }
      if (activo.requiere_alta !== true) return evento;

      evento.requiereAlta = true;
      evento.empresaId = await this.empresaPorRuc(datos.empresa?.ruc);
      evento.fecha = this.leerFecha(datos.comprobante?.fecha_emision);
      evento.claseId = await this.clasePorDefecto();
      evento.lineas = this.leerLineas(activo, datos.comprobante ?? {});
    }

    return evento;
  }

  private leerReferencia(datos: Record<string, any>): string | null {
    const referencia =
      datos.tipo === 'orden.aprobada' ? datos.orden?.id : datos.comprobante?.id;
    if (referencia === undefined || referencia === null) return null;
    if (typeof referencia !== 'string' && typeof referencia !== 'number') {
      throw new ApiError(
        400,
        'CONTRATO_INVALIDO',
        'La referencia del evento debe ser texto o número',
        { campo: datos.tipo === 'orden.aprobada' ? 'orden.id' : 'comprobante.id' },
      );
    }
    const texto = String(referencia);
    if (texto.length > REFERENCIA_MAX) {
      throw new ApiError(
        400,
        'CONTRATO_INVALIDO',
        `La referencia no puede superar ${REFERENCIA_MAX} caracteres`,
        {
          campo: datos.tipo === 'orden.aprobada' ? 'orden.id' : 'comprobante.id',
          maximo: REFERENCIA_MAX,
        },
      );
    }
    return texto;
  }

  private async procesarEvento(
    client: PoolClient,
    datos: Record<string, any>,
    evento: EventoValidado,
    tablaEventos: boolean,
  ): Promise<ResultadoEvento> {
    if (evento.tipo === 'compra.registrada') {
      return this.compraRegistrada(client, datos, evento, tablaEventos);
    }
    if (evento.tipo === 'orden.aprobada') {
      return { respuesta: this.ordenAprobada(datos), confirmacion: null };
    }
    return {
      respuesta: { aceptado: true, simulado: false },
      confirmacion: null,
    };
  }

  private async compraRegistrada(
    client: PoolClient,
    datos: Record<string, any>,
    evento: EventoValidado,
    tablaEventos: boolean,
  ): Promise<ResultadoEvento> {
    if (!evento.requiereAlta) {
      return {
        respuesta: { aceptado: true, simulado: false, requiere_alta: false },
        confirmacion: null,
      };
    }

    const lineas = evento.lineas ?? [];
    const creados: ActivoInsertado[] = [];
    for (const linea of lineas) {
      creados.push(
        await this.activos.insertar(client, {
          empresa_id: evento.empresaId,
          descripcion: linea.descripcion,
          clase_activo_id: evento.claseId,
          fecha_adquisicion: evento.fecha,
          costo_adquisicion: linea.costo,
        }),
      );
    }

    const codigos = creados.map((a) => a.codigo_patrimonial);
    return {
      respuesta: {
        costo_adquisicion: String(
          datos.activo?.costo_adquisicion ?? lineas[0]?.costo ?? '0.00',
        ),
        aceptado: true,
        alta_pendiente_id: codigos[0] ?? null,
        activos: codigos,
        simulado: false,
      },
      confirmacion: {
        eventoId: evento.eventoId,
        comprobanteId: datos.comprobante?.id ?? null,
        codigos,
        fecha: evento.fecha ?? '',
        tablaEventos,
      },
    };
  }

  private ordenAprobada(datos: Record<string, any>) {
    const id = String(datos.orden?.id ?? '');
    const sufijo = id.replace(/[^a-zA-Z0-9]/g, '').slice(0, 8).toUpperCase();
    return {
      aceptado: true,
      reserva_alta_id: 'AFR-' + (sufijo || '00000000'),
      simulado: false,
    };
  }

  /** Busca un evento previo y valida que el payload sea exactamente el mismo (T4). */
  private async canonizarRespuesta(
    client: PoolClient,
    respuesta: Record<string, unknown>,
  ): Promise<Record<string, unknown>> {
    const { rows } = await client.query<{ respuesta: Record<string, unknown> }>(
      'SELECT $1::jsonb AS respuesta',
      [JSON.stringify(respuesta)],
    );
    return rows[0].respuesta;
  }

  private async buscarEvento(
    client: PoolClient,
    datos: Record<string, any>,
    eventoId: string,
  ): Promise<Record<string, unknown> | null> {
    const { rows } = await client.query<{
      respuesta: Record<string, unknown>;
      mismo_payload: boolean;
    }>(
      `SELECT respuesta, payload = $2::jsonb AS mismo_payload
         FROM ple.integracion_evento
        WHERE evento_id = $1`,
      [eventoId, JSON.stringify(datos)],
    );
    if (rows.length === 0) return null;
    if (!rows[0].mismo_payload) {
      throw new ApiError(
        409,
        'CONFLICTO',
        `El evento_id "${eventoId}" ya fue procesado con un payload distinto`,
        { evento_id: eventoId },
      );
    }
    return rows[0].respuesta;
  }

  private async confirmarAlta(confirmacion: ConfirmacionAlta) {
    const { comprobanteId, codigos, fecha, eventoId, tablaEventos } = confirmacion;
    if (codigos.length === 0) return;
    const base = process.env.COMPRAS_URL;
    if (!base) {
      this.logger.log(
        'COMPRAS_URL no definida: alta-confirmada no se envía (modo local)',
      );
      return;
    }
    const cuerpo = {
      comprobante_id: comprobanteId ?? null,
      activos: codigos,
      estado: 'ALTA_CONTABILIZADA',
      fecha_alta: fecha,
    };
    const url = `${base.replace(/\/+$/, '')}/api/v1/integracion/activos-fijos/alta-confirmada`;
    let estado: 'E' | 'F' = 'F';
    try {
      const r = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Empresa': String(process.env.EMPRESA_CODIGO ?? 'emp-prueba'),
          'X-Usuario': String(process.env.USUARIO_CODIGO ?? 'T-001'),
        },
        body: JSON.stringify(cuerpo),
        signal: AbortSignal.timeout(10000),
      });
      if (!r.ok) {
        this.logger.warn(
          `alta-confirmada respondió ${r.status}: ${await r.text()}`,
        );
      } else {
        estado = 'E';
        this.logger.log(`alta-confirmada enviada: ${codigos.join(', ')}`);
      }
    } catch (e) {
      this.logger.warn(`No se pudo enviar alta-confirmada: ${(e as Error).message}`);
    }

    if (tablaEventos) {
      try {
        await this.db.query(
          `UPDATE ple.integracion_evento SET estado = $2 WHERE evento_id = $1`,
          [eventoId, estado],
        );
      } catch (e) {
        this.logger.warn(
          `No se pudo actualizar el estado del evento ${eventoId}: ${(e as Error).message}`,
        );
      }
    }
  }

  private async tablaEventosExiste(client?: PoolClient): Promise<boolean> {
    const sql = `SELECT to_regclass('ple.integracion_evento')::text AS tabla`;
    const { rows } = client
      ? await client.query<{ tabla: string | null }>(sql)
      : await this.db.query<{ tabla: string | null }>(sql);
    return rows[0].tabla !== null;
  }

  private async empresaPorRuc(ruc: unknown): Promise<number> {
    const rucTexto = this.aTexto(ruc);
    const { rows } = await this.db.query<{ empresa_id: number }>(
      'SELECT empresa_id FROM ple.empresa WHERE ruc = $1',
      [rucTexto],
    );
    if (rows.length === 0) {
      throw new ApiError(
        400,
        'EMPRESA_DESCONOCIDA',
        `No existe en Activos Fijos la empresa con RUC ${rucTexto}`,
      );
    }
    return rows[0].empresa_id;
  }

  private async clasePorDefecto(): Promise<number> {
    const valor = process.env.CLASE_ACTIVO_DEFAULT ?? 'OTR';
    const porId = /^\d+$/.test(valor);
    const { rows } = await this.db.query<{ clase_activo_id: number }>(
      porId
        ? 'SELECT clase_activo_id FROM ple.clase_activo WHERE clase_activo_id = $1 AND activo'
        : 'SELECT clase_activo_id FROM ple.clase_activo WHERE codigo = $1 AND activo',
      [porId ? Number(valor) : valor],
    );
    if (rows.length === 0) {
      throw new ApiError(
        500,
        'CONFIGURACION_INVALIDA',
        `CLASE_ACTIVO_DEFAULT "${valor}" no existe o está inactiva`,
      );
    }
    return rows[0].clase_activo_id;
  }

  private leerFecha(valor: unknown): string {
    const fecha = this.aTexto(valor);
    if (!FECHA.test(fecha)) {
      throw new ApiError(
        400,
        'CONTRATO_INVALIDO',
        'El comprobante debe traer fecha_emision en formato AAAA-MM-DD',
        { fecha_emision: valor ?? null },
      );
    }
    return fecha;
  }

  private leerLineas(
    activo: Record<string, any>,
    comprobante: Record<string, any>,
  ): LineaActivo[] {
    const lineas = Array.isArray(activo.lineas) ? activo.lineas : [];
    if (lineas.length === 0) {
      return [
        this.normalizarLinea(
          activo.costo_adquisicion,
          `Activo fijo comprobante ${String(
            comprobante.clave_documental ?? '',
          )}`,
          null,
        ),
      ];
    }
    return lineas.map((l: any) =>
      this.normalizarLinea(
        l.valor_linea ?? activo.costo_adquisicion,
        l.descripcion,
        l.item ?? null,
      ),
    );
  }

  private normalizarLinea(
    valor: unknown,
    descripcion: unknown,
    item: unknown,
  ): LineaActivo {
    const costo =
      valor === undefined || valor === null ? '0.00' : this.aTexto(valor).trim();
    if (!MONTO.test(costo) || Number(costo) <= 0) {
      throw new ApiError(
        400,
        'CONTRATO_INVALIDO',
        `valor_linea debe ser un monto mayor que 0: ${costo || '(vacío)'}`,
        { item: item ?? null },
      );
    }
    const texto = (this.aTexto(descripcion) || 'Activo fijo').trim() || 'Activo fijo';
    return { descripcion: texto.slice(0, 200), costo };
  }

  private aTexto(valor: unknown): string {
    return typeof valor === 'string' || typeof valor === 'number'
      ? String(valor)
      : '';
  }
}
