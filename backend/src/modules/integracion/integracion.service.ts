import { Logger } from '@nestjs/common';
import { Injectable } from '@nestjs/common';
import { ApiError } from '../../common/api-error.js';
import { DatabaseService } from '../../database/database.service.js';
import { ActivosFijosService } from '../activos-fijos/activos-fijos.service.js';

const TIPOS = new Set(['orden.aprobada', 'compra.registrada', 'compra.anulada']);
const VERSION_CONTRATO = '1.0';
const FECHA = /^\d{4}-\d{2}-\d{2}$/;
const MONTO = /^\d+(\.\d{1,4})?$/;

/** Eventos que el módulo de Compras envía a Activos Fijos (contrato v1.0). */
@Injectable()
export class IntegracionService {
  private readonly logger = new Logger(IntegracionService.name);

  constructor(
    private readonly db: DatabaseService,
    private readonly activos: ActivosFijosService,
  ) {}

  async recibirEvento(body: unknown) {
    if (!body || typeof body !== 'object' || Array.isArray(body)) {
      throw new ApiError(400, 'SOLICITUD_INVALIDA', 'Se esperaba un objeto JSON');
    }
    const datos = body as Record<string, any>;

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
    if (typeof datos.evento_id !== 'string' || datos.evento_id === '') {
      throw new ApiError(400, 'DATOS_FALTANTES', 'Falta evento_id', {
        campos: ['evento_id'],
      });
    }

    // Idempotencia: si el evento ya se procesó, se devuelve la misma respuesta.
    const previo = await this.buscarRespuesta(datos.evento_id);
    if (previo) return previo;

    let respuesta: Record<string, unknown>;
    if (datos.tipo === 'compra.registrada') {
      respuesta = await this.compraRegistrada(datos);
    } else if (datos.tipo === 'orden.aprobada') {
      respuesta = this.ordenAprobada(datos);
    } else {
      respuesta = { aceptado: true, simulado: false };
    }

    await this.guardarEvento(datos, respuesta);
    return respuesta;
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

  private async compraRegistrada(datos: Record<string, any>) {
    const comprobante = datos.comprobante ?? {};
    const activo = datos.activo;

    if (!activo || activo.requiere_alta !== true) {
      return { aceptado: true, simulado: false, requiere_alta: false };
    }

    const empresaId = await this.empresaPorRuc(datos.empresa?.ruc);
    const fecha = this.leerFecha(comprobante.fecha_emision);
    const claseId = await this.clasePorDefecto();

    const lineas = this.leerLineas(activo, comprobante);
    const creados = [];
    for (const linea of lineas) {
      const activoCreado = await this.activos.crear({
        empresa_id: empresaId,
        descripcion: linea.descripcion,
        clase_activo_id: claseId,
        fecha_adquisicion: fecha,
        costo_adquisicion: linea.costo,
      });
      creados.push(activoCreado);
    }

    const codigos = creados.map((a: any) => a.codigo_patrimonial);
    await this.confirmarAlta(comprobante.id, codigos, fecha);

    return {
      costo_adquisicion: String(activo.costo_adquisicion ?? lineas[0]?.costo ?? '0.00'),
      aceptado: true,
      alta_pendiente_id: codigos[0] ?? null,
      activos: codigos,
      simulado: false,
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

  private async confirmarAlta(
    comprobanteId: unknown,
    codigos: string[],
    fecha: string,
  ) {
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
        this.logger.log(`alta-confirmada enviada: ${codigos.join(', ')}`);
      }
    } catch (e) {
      this.logger.warn(`No se pudo enviar alta-confirmada: ${(e as Error).message}`);
    }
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

  private leerLineas(activo: Record<string, any>, comprobante: Record<string, any>) {
    const lineas = Array.isArray(activo.lineas) ? activo.lineas : [];
    if (lineas.length === 0) {
      const costo = String(activo.costo_adquisicion ?? '0.00');
      return [
        {
          descripcion: `Activo fijo comprobante ${String(
            comprobante.clave_documental ?? '',
          )}`.trim(),
          costo,
        },
      ];
    }
    return lineas.map((l: any) => {
      const costo = String(l.valor_linea ?? activo.costo_adquisicion ?? '0.00');
      if (!MONTO.test(costo)) {
        throw new ApiError(
          400,
          'CONTRATO_INVALIDO',
          `valor_linea no es un monto válido: ${costo}`,
          { item: l.item ?? null },
        );
      }
      return {
        descripcion: String(l.descripcion ?? 'Activo fijo').slice(0, 200),
        costo,
      };
    });
  }

  private aTexto(valor: unknown): string {
    return typeof valor === 'string' || typeof valor === 'number'
      ? String(valor)
      : '';
  }

  private async buscarRespuesta(eventoId: string) {
    try {
      const { rows } = await this.db.query<{ respuesta: unknown }>(
        'SELECT respuesta FROM ple.integracion_evento WHERE evento_id = $1',
        [eventoId],
      );
      return rows.length > 0 ? rows[0].respuesta : null;
    } catch (e) {
      // La tabla del parche puede no estar aplicada todavía (p. ej., Supabase):
      // no se bloquea la integración, solo se pierde la idempotencia.
      if ((e as any)?.code === '42P01') return null;
      throw e;
    }
  }

  private async guardarEvento(
    datos: Record<string, any>,
    respuesta: Record<string, unknown>,
  ) {
    const referencia =
      datos.tipo === 'orden.aprobada'
        ? datos.orden?.id
        : datos.comprobante?.id;
    try {
      await this.db.query(
        `INSERT INTO ple.integracion_evento
           (evento_id, tipo, referencia, payload, estado, respuesta, procesado_en)
         VALUES ($1, $2, $3, $4, 'P', $5, now())
         ON CONFLICT (evento_id) DO UPDATE
           SET estado = 'P', respuesta = EXCLUDED.respuesta, procesado_en = now()`,
        [
          datos.evento_id,
          datos.tipo,
          referencia ?? null,
          JSON.stringify(datos),
          JSON.stringify(respuesta),
        ],
      );
    } catch (e) {
      if ((e as any)?.code === '42P01') {
        this.logger.warn(
          'Falta la tabla ple.integracion_evento (aplicar db/patch_integracion.sql)',
        );
        return;
      }
      throw e;
    }
  }
}
