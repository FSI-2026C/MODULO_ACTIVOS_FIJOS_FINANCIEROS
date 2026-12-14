import { Injectable } from '@nestjs/common';
import type { PoolClient } from 'pg';
import { DatabaseService } from '../../database/database.service.js';
import { ApiError } from '../../common/api-error.js';

// Columnas que devuelve la API para un activo (JSON en snake_case)
const SELECT_ACTIVO = `
  SELECT a.activo_fijo_id, a.empresa_id, a.codigo_patrimonial, a.descripcion,
         a.clase_activo_id, k.codigo AS clase_codigo, k.nombre AS clase_nombre,
         a.marca, a.modelo, a.serie_placa,
         a.fecha_adquisicion, a.fecha_inicio_uso,
         a.costo_adquisicion, a.valor_residual, a.vida_util_meses, a.tasa_tributaria,
         a.metodo_depreciacion, a.tipo_activo_fijo, a.estado_activo_fijo, a.situacion,
         a.proveedor_id, a.area_id, a.ubicacion_id, a.custodio_id, a.fecha_registro
    FROM ple.activo_fijo a
    JOIN ple.clase_activo k ON k.clase_activo_id = a.clase_activo_id`;

// Datos que se exigen al crear un activo (el código patrimonial lo genera el backend)
const OBLIGATORIOS = [
  'empresa_id',
  'descripcion',
  'clase_activo_id',
  'fecha_adquisicion',
  'costo_adquisicion',
];

// Datos opcionales que se aceptan al crear; si no se envían, la base pone su valor por defecto.
// situacion no se acepta: todo activo nuevo queda 'P' (pendiente de aprobación).
const OPCIONALES = [
  'marca',
  'modelo',
  'serie_placa',
  'fecha_inicio_uso',
  'valor_residual',
  'vida_util_meses',
  'tasa_tributaria',
  'metodo_depreciacion',
  'tipo_activo_fijo',
  'estado_activo_fijo',
  'proveedor_id',
  'area_id',
  'ubicacion_id',
  'custodio_id',
];

const FECHA = /^\d{4}-\d{2}-\d{2}$/;
const ENTERO_POSITIVO = /^[1-9]\d*$/;
const MONTO = /^\d+(\.\d{1,4})?$/;

const CAMPOS_ID = new Set([
  'empresa_id',
  'clase_activo_id',
  'proveedor_id',
  'area_id',
  'ubicacion_id',
  'custodio_id',
]);
const CAMPOS_TEXTO = new Set([
  'descripcion',
  'marca',
  'modelo',
  'serie_placa',
]);
const CAMPOS_FECHA = new Set(['fecha_adquisicion', 'fecha_inicio_uso']);
const CAMPOS_MONTO = new Set([
  'costo_adquisicion',
  'valor_residual',
  'tasa_tributaria',
]);
const CAMPOS_CODIGO = new Set([
  'metodo_depreciacion',
  'tipo_activo_fijo',
  'estado_activo_fijo',
]);
const LONGITUD_MAXIMA: Record<string, number> = {
  descripcion: 200,
  marca: 60,
  modelo: 60,
  serie_placa: 60,
};

interface ClaseActivoValidacion {
  codigo: string;
  depreciable: boolean;
  tasa_tributaria_max: string;
}

/** Resultado mínimo de insertar un activo dentro de una transacción. */
export interface ActivoInsertado {
  activo_fijo_id: number;
  codigo_patrimonial: string;
}

@Injectable()
export class ActivosFijosService {
  constructor(private readonly db: DatabaseService) {}

  async listarClases() {
    const { rows } = await this.db.query(
      `SELECT clase_activo_id, codigo, nombre, cuenta_activo, cuenta_depreciacion, cuenta_gasto,
              depreciable, vida_util_meses, tasa_tributaria_max
         FROM ple.clase_activo
        WHERE activo
        ORDER BY clase_activo_id`,
    );
    return { data: rows };
  }

  async listar(
    pageTxt?: string,
    limitTxt?: string,
    searchTxt?: string,
    claseTxt?: string,
  ) {
    const page = this.leerEntero('page', pageTxt, 1);
    const limit = Math.min(this.leerEntero('limit', limitTxt, 50), 100);

    const condiciones: string[] = [];
    const valores: unknown[] = [];
    if (searchTxt && searchTxt.trim() !== '') {
      valores.push(`%${this.escaparLike(searchTxt.trim())}%`);
      condiciones.push(
        `(a.codigo_patrimonial ILIKE $${valores.length} ESCAPE '\\' OR a.descripcion ILIKE $${valores.length} ESCAPE '\\')`,
      );
    }
    if (claseTxt !== undefined && claseTxt !== '') {
      if (!ENTERO_POSITIVO.test(claseTxt)) {
        throw new ApiError(
          400,
          'SOLICITUD_INVALIDA',
          'El parámetro clase_activo_id debe ser un entero mayor que 0',
        );
      }
      valores.push(Number(claseTxt));
      condiciones.push(`a.clase_activo_id = $${valores.length}`);
    }
    const where = condiciones.length > 0 ? ` WHERE ${condiciones.join(' AND ')}` : '';

    const [datos, conteo] = await Promise.all([
      this.db.query(
        `${SELECT_ACTIVO}${where} ORDER BY a.activo_fijo_id LIMIT $${valores.length + 1} OFFSET $${valores.length + 2}`,
        [...valores, limit, (page - 1) * limit],
      ),
      this.db.query<{ total: number }>(
        `SELECT count(*)::int AS total FROM ple.activo_fijo a${where}`,
        valores,
      ),
    ]);
    return { data: datos.rows, page, limit, total: conteo.rows[0].total };
  }

  async obtener(id: number) {
    const { rows } = await this.db.query(
      `${SELECT_ACTIVO} WHERE a.activo_fijo_id = $1`,
      [id],
    );
    if (rows.length === 0) {
      throw new ApiError(
        404,
        'NO_ENCONTRADO',
        `No existe el activo fijo ${id}`,
      );
    }
    return rows[0];
  }

  async crear(body: unknown) {
    const insertado = await this.db.transaction((client) =>
      this.insertar(client, body),
    );
    return this.obtener(insertado.activo_fijo_id);
  }

  /**
   * Valida e inserta un activo usando el client de una transacción existente.
   * Lo usa tanto el alta directa como la integración con Compras, para que
   * todos los activos de un evento se confirmen o se reviertan juntos.
   */
  async insertar(client: PoolClient, body: unknown): Promise<ActivoInsertado> {
    const datos = this.normalizar(body);
    const clase = await this.obtenerClase(
      client,
      Number(datos.clase_activo_id),
    );
    this.validarDepreciacion(datos, clase);
    const columnas = Object.keys(datos);

    // Bloquea la numeración de esta empresa hasta el COMMIT (evita códigos repetidos)
    await client.query(
      `SELECT pg_advisory_xact_lock(hashtext('ple.activo_fijo.codigo'), $1::int)`,
      [datos.empresa_id],
    );
    const { rows } = await client.query<{ ultimo: number | null }>(
      `SELECT max(substring(codigo_patrimonial FROM 4)::int) AS ultimo
         FROM ple.activo_fijo
        WHERE empresa_id = $1 AND codigo_patrimonial ~ '^AF-[0-9]{1,9}$'`,
      [datos.empresa_id],
    );
    const codigo = 'AF-' + String((rows[0].ultimo ?? 0) + 1).padStart(4, '0');

    const nombres = ['codigo_patrimonial', ...columnas];
    const valores = [codigo, ...columnas.map((c) => datos[c])];
    const marcadores = valores.map((_, i) => `$${i + 1}`);
    const insert = await client.query<ActivoInsertado>(
      `INSERT INTO ple.activo_fijo (${nombres.join(', ')}) VALUES (${marcadores.join(', ')})
       RETURNING activo_fijo_id, codigo_patrimonial`,
      valores,
    );
    return insert.rows[0];
  }

  private normalizar(body: unknown): Record<string, string | number> {
    if (!body || typeof body !== 'object' || Array.isArray(body)) {
      throw new ApiError(
        400,
        'SOLICITUD_INVALIDA',
        'Se esperaba un objeto JSON',
      );
    }
    const datos = body as Record<string, unknown>;

    const faltantes = OBLIGATORIOS.filter(
      (c) => datos[c] === undefined || datos[c] === null || datos[c] === '',
    );
    if (faltantes.length > 0) {
      throw new ApiError(400, 'DATOS_FALTANTES', 'Faltan datos obligatorios', {
        campos: faltantes,
      });
    }

    // Solo columnas conocidas; las opcionales sin valor se omiten para que la base ponga su DEFAULT
    const columnas = [
      ...OBLIGATORIOS,
      ...OPCIONALES.filter(
        (c) => datos[c] !== undefined && datos[c] !== null && datos[c] !== '',
      ),
    ];
    const normalizado: Record<string, string | number> = {};
    for (const c of columnas) {
      const v = datos[c];
      if (typeof v === 'boolean') {
        throw new ApiError(
          400,
          'DATO_INVALIDO',
          `El campo ${c} tiene un valor no válido`,
          { campo: c },
        );
      }

      if (CAMPOS_TEXTO.has(c)) {
        if (typeof v !== 'string') {
          throw new ApiError(
            400,
            'DATO_INVALIDO',
            `El campo ${c} debe ser texto`,
            { campo: c },
          );
        }
        const texto = v.trim();
        if (c === 'descripcion' && texto === '') {
          throw new ApiError(
            400,
            'DATO_INVALIDO',
            'La descripción del activo no puede estar vacía',
            { campo: c },
          );
        }
        if (texto === '') continue;
        const maximo = LONGITUD_MAXIMA[c];
        if (maximo && texto.length > maximo) {
          throw new ApiError(
            400,
            'DATO_INVALIDO',
            `El campo ${c} no puede superar ${maximo} caracteres`,
            { campo: c, maximo },
          );
        }
        normalizado[c] = texto;
        continue;
      }

      if (CAMPOS_ID.has(c)) {
        if (typeof v !== 'string' && typeof v !== 'number') {
          throw new ApiError(
            400,
            'DATO_INVALIDO',
            `El campo ${c} debe ser un número entero`,
            { campo: c },
          );
        }
        const texto = String(v).trim();
        const numero = Number(texto);
        if (!ENTERO_POSITIVO.test(texto) || !Number.isSafeInteger(numero) || numero > 2147483647) {
          throw new ApiError(
            400,
            'DATO_INVALIDO',
            `El campo ${c} debe ser un entero mayor que 0`,
            { campo: c },
          );
        }
        normalizado[c] = numero;
        continue;
      }

      if (CAMPOS_FECHA.has(c)) {
        if (typeof v !== 'string' || !FECHA.test(v)) {
          throw new ApiError(
            400,
            'DATO_INVALIDO',
            `El campo ${c} debe tener el formato AAAA-MM-DD`,
            { campo: c },
          );
        }
        normalizado[c] = v;
        continue;
      }

      if (CAMPOS_MONTO.has(c)) {
        if (typeof v !== 'string' && typeof v !== 'number') {
          throw new ApiError(
            400,
            'DATO_INVALIDO',
            `El campo ${c} debe ser un monto numérico`,
            { campo: c },
          );
        }
        const texto = String(v).trim();
        if (!MONTO.test(texto)) {
          throw new ApiError(
            400,
            'DATO_INVALIDO',
            `El campo ${c} debe ser un monto con hasta 4 decimales`,
            { campo: c },
          );
        }
        normalizado[c] = texto;
        continue;
      }

      if (c === 'vida_util_meses') {
        if (typeof v !== 'string' && typeof v !== 'number') {
          throw new ApiError(
            400,
            'DATO_INVALIDO',
            'El campo vida_util_meses debe ser un entero',
            { campo: c },
          );
        }
        const texto = String(v).trim();
        const numero = Number(texto);
        if (
          !ENTERO_POSITIVO.test(texto) ||
          !Number.isSafeInteger(numero) ||
          numero > 32767
        ) {
          throw new ApiError(
            400,
            'DATO_INVALIDO',
            'La vida útil debe ser un entero entre 1 y 32767 meses',
            { campo: c },
          );
        }
        normalizado[c] = numero;
        continue;
      }

      if (CAMPOS_CODIGO.has(c)) {
        if (typeof v !== 'string' && typeof v !== 'number') {
          throw new ApiError(
            400,
            'DATO_INVALIDO',
            `El campo ${c} debe ser un código de un carácter`,
            { campo: c },
          );
        }
        const texto = String(v).trim();
        if (texto.length !== 1) {
          throw new ApiError(
            400,
            'DATO_INVALIDO',
            `El campo ${c} debe ser un código de un carácter`,
            { campo: c },
          );
        }
        normalizado[c] = texto;
        continue;
      }

      throw new ApiError(
        400,
        'DATO_INVALIDO',
        `El campo ${c} tiene un valor no válido`,
        { campo: c },
      );
    }

    const costo = Number(normalizado.costo_adquisicion);
    if (!Number.isFinite(costo) || costo <= 0) {
      throw new ApiError(
        400,
        'DATO_INVALIDO',
        'El costo de adquisición debe ser mayor que 0',
        { campo: 'costo_adquisicion' },
      );
    }
    const residual =
      normalizado.valor_residual === undefined
        ? 0
        : Number(normalizado.valor_residual);
    if (!Number.isFinite(residual) || residual < 0 || residual >= costo) {
      throw new ApiError(
        400,
        'DATO_INVALIDO',
        'El valor residual debe ser mayor o igual a 0 y menor que el costo de adquisición',
        { campo: 'valor_residual' },
      );
    }

    return normalizado;
  }

  private async obtenerClase(
    client: PoolClient,
    claseId: number,
  ): Promise<ClaseActivoValidacion> {
    const { rows } = await client.query<ClaseActivoValidacion>(
      `SELECT codigo, depreciable, tasa_tributaria_max
         FROM ple.clase_activo
        WHERE clase_activo_id = $1 AND activo`,
      [claseId],
    );
    if (rows.length === 0) {
      throw new ApiError(
        400,
        'REFERENCIA_INVALIDA',
        `La clase de activo ${claseId} no existe o está inactiva`,
        { clase_activo_id: claseId },
      );
    }
    return rows[0];
  }

  private validarDepreciacion(
    datos: Record<string, string | number>,
    clase: ClaseActivoValidacion,
  ) {
    if (datos.vida_util_meses !== undefined && !clase.depreciable) {
      throw new ApiError(
        400,
        'DATO_INVALIDO',
        `La clase ${clase.codigo} no es depreciable: no se admite vida útil`,
        { campo: 'vida_util_meses' },
      );
    }
    if (datos.tasa_tributaria !== undefined) {
      const tasa = Number(datos.tasa_tributaria);
      const maximo = Number(clase.tasa_tributaria_max);
      if (!clase.depreciable && tasa !== 0) {
        throw new ApiError(
          400,
          'DATO_INVALIDO',
          `La clase ${clase.codigo} no es depreciable: la tasa debe ser 0`,
          { campo: 'tasa_tributaria' },
        );
      }
      if (tasa > maximo) {
        throw new ApiError(
          400,
          'DATO_INVALIDO',
          `La tasa de ${tasa}% supera el máximo de ${maximo}% para la clase ${clase.codigo}`,
          { campo: 'tasa_tributaria', maximo },
        );
      }
    }
  }

  /** Escapa los comodines de ILIKE para que la búsqueda sea literal. */
  private escaparLike(texto: string): string {
    return texto.replace(/[\\%_]/g, (caracter) => `\\${caracter}`);
  }

  private leerEntero(
    nombre: string,
    valor: string | undefined,
    porDefecto: number,
  ): number {
    if (valor === undefined || valor === '') return porDefecto;
    if (!ENTERO_POSITIVO.test(valor)) {
      throw new ApiError(
        400,
        'SOLICITUD_INVALIDA',
        `El parámetro ${nombre} debe ser un entero mayor que 0`,
      );
    }
    return Number(valor);
  }
}
