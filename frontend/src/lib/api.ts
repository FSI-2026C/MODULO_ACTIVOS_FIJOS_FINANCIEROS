import {
  ActivoFijo,
  ClaseActivo,
  PaginatedResponse,
  CreateActivoDto,
  ApiResult,
} from "./types";
import {
  MOCK_CLASES_ACTIVO,
  getMockActivosPaginados,
  getMockActivoById,
} from "./mock-data";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:3001/api/v1";

/**
 * Función auxiliar para realizar peticiones HTTP con timeout y control de errores.
 */
async function fetchWithTimeout(url: string, options: RequestInit = {}, timeoutMs = 90000): Promise<Response> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const res = await fetch(url, {
      ...options,
      signal: controller.signal,
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        ...(options.headers || {}),
      },
    });
    return res;
  } finally {
    clearTimeout(timeoutId);
  }
}

/**
 * 1. Health Check
 */
export async function checkBackendHealth(): Promise<{ online: boolean; message: string }> {
  try {
    const res = await fetchWithTimeout(`${API_BASE_URL}/health`, { method: "GET", cache: "no-store" }, 60000);
    if (res.ok) {
      return { online: true, message: "API Backend Conectada" };
    }
    return { online: false, message: `API respondió con estado HTTP ${res.status}` };
  } catch {
    return { online: false, message: "API Backend no disponible (Offline)" };
  }
}

/**
 * 2. Obtener Clases de Activo SUNAT
 * Endpoint: GET /activos-fijos/clases
 */
export async function getClasesActivos(): Promise<ApiResult<ClaseActivo[]>> {
  try {
    const res = await fetchWithTimeout(`${API_BASE_URL}/activos-fijos/clases`, { method: "GET" });
    if (res.ok) {
      const data = await res.json();
      // Tolerancia: si viene { data: [...] } o [...] directamente
      const list = Array.isArray(data) ? data : Array.isArray(data.data) ? data.data : MOCK_CLASES_ACTIVO;
      return { data: list, isMock: false };
    }
  } catch {
    // Fallback silencioso a mock
  }
  return { data: MOCK_CLASES_ACTIVO, isMock: true, message: "Cargado desde catálogo local SUNAT" };
}

/**
 * 3. Obtener Lista Paginada de Activos
 * Endpoint: GET /activos-fijos?page=1&limit=50
 */
export async function getActivos(
  page = 1,
  limit = 50,
  search = "",
  claseId?: number
): Promise<ApiResult<PaginatedResponse<ActivoFijo>>> {
  try {
    const params = new URLSearchParams({
      page: String(page),
      limit: String(limit),
    });
    if (search.trim()) params.append("search", search.trim());
    if (claseId) params.append("clase_activo_id", String(claseId));

    const res = await fetchWithTimeout(`${API_BASE_URL}/activos-fijos?${params.toString()}`, {
      method: "GET",
      cache: "no-store",
    });

    if (res.ok) {
      const json = await res.json();
      // Tolerancia: si el backend envía { data, total, page, limit }
      if (json && Array.isArray(json.data)) {
        return {
          data: {
            data: json.data,
            page: json.page || page,
            limit: json.limit || limit,
            total: json.total ?? json.data.length,
          },
          isMock: false,
        };
      }
      // Tolerancia si devuelve el arreglo directo [...]
      if (Array.isArray(json)) {
        return {
          data: {
            data: json,
            page: page,
            limit: limit,
            total: json.length,
          },
          isMock: false,
        };
      }
    }
  } catch {
    // Error de conexión o backend apagado
  }

  // Fallback a mock local
  const mockResult = getMockActivosPaginados(page, limit, search, claseId);
  return {
    data: mockResult,
    isMock: true,
    message: "Modo simulación local (Backend offline)",
  };
}

/**
 * 4. Obtener Detalle de un Activo
 * Endpoint: GET /activos-fijos/:id
 */
export async function getActivoById(id: number): Promise<ApiResult<ActivoFijo | null>> {
  try {
    const res = await fetchWithTimeout(`${API_BASE_URL}/activos-fijos/${id}`, { method: "GET" });
    if (res.ok) {
      const json = await res.json();
      const item = json.data || json;
      if (item && item.activo_fijo_id) {
        return { data: item, isMock: false };
      }
    }
  } catch {
    // Fallback a mock
  }

  const mockItem = getMockActivoById(id);
  return {
    data: mockItem || null,
    isMock: true,
    message: "Detalle obtenido de catálogo local",
  };
}

/**
 * 5. Registrar un Nuevo Activo (Alta mínima)
 * Endpoint: POST /activos-fijos
 */
export async function createActivo(dto: CreateActivoDto): Promise<ApiResult<ActivoFijo>> {
  const payload = {
    empresa_id: dto.empresa_id || 1,
    descripcion: dto.descripcion.trim(),
    clase_activo_id: Number(dto.clase_activo_id),
    fecha_adquisicion: dto.fecha_adquisicion,
    costo_adquisicion: parseFloat(dto.costo_adquisicion).toFixed(2),
    valor_residual: dto.valor_residual ? parseFloat(dto.valor_residual).toFixed(2) : "0.00",
    metodo_depreciacion: dto.metodo_depreciacion || "1",
    tipo_activo_fijo: dto.tipo_activo_fijo || "1",
    estado_activo_fijo: dto.estado_activo_fijo || "9",
    marca: dto.marca?.trim() || undefined,
    modelo: dto.modelo?.trim() || undefined,
    serie_placa: dto.serie_placa?.trim() || undefined,
  };

  let res: Response;
  try {
    res = await fetchWithTimeout(`${API_BASE_URL}/activos-fijos`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  } catch {
    throw new Error(
      "No se pudo conectar con la API. Verifique que el backend este encendido e intente de nuevo."
    );
  }

  if (!res.ok) {
    const errJson = await res.json().catch(() => null);
    const errorMsg = errJson?.mensaje || `Error del servidor (${res.status})`;
    throw new Error(errorMsg);
  }

  const json = await res.json();
  return {
    data: json.data || json,
    isMock: false,
    message: "Activo registrado exitosamente en la base de datos.",
  };
}

/**
 * 6. Demostración de integración: emula un evento "compra.registrada"
 * enviado por el módulo de Compras (POST /compras/eventos).
 * Genera un evento nuevo (UUID) para que cada clic cree un activo distinto.
 */
export interface ResultadoEventoDemo {
  aceptado: boolean;
  activos?: string[];
  alta_pendiente_id?: string | null;
  reserva_alta_id?: string;
}

export async function simularCompraCompras(): Promise<{ ok: boolean; mensaje: string }> {
  const items = [
    { descripcion: "Laptop Lenovo ThinkPad E14 Gen 5", precio: 3999 },
    { descripcion: "Monitor Dell 24\" P2422H", precio: 899 },
    { descripcion: "Impresora multifuncional HP LaserJet M428", precio: 1899 },
    { descripcion: "Silla ergonómica de oficina", precio: 650 },
  ];
  const item = items[Math.floor(Math.random() * items.length)];
  const hoy = new Date().toISOString().slice(0, 10);
  const total = item.precio.toFixed(2);

  const payload = {
    version: "1.0",
    tipo: "compra.registrada",
    evento_id: crypto.randomUUID(),
    emitido_en: new Date().toISOString(),
    empresa: {
      id: "emp-prueba",
      razon_social: "Empresa de Prueba UNSA S.A.C.",
      ruc: "20123456789",
      es_prueba: true,
    },
    comprobante: {
      id: crypto.randomUUID(),
      numero: String(Math.floor(10000000 + Math.random() * 89999999)),
      tipo_comprobante: "01",
      serie: "FDEM",
      clave_documental: "01-FDEM-DEMO",
      periodo: hoy.slice(0, 7).replace("-", ""),
      fecha_emision: hoy,
      moneda: "PEN",
      total,
      clasificacion: { descripcion: "Activos fijos", codigo: "2" },
      estado: "R",
      registrado_por: "T-001",
    },
    proveedor: {
      id: crypto.randomUUID(),
      tipo_documento: "6",
      numero_documento: "20512345678",
      nombre: "Tecnología y Equipos del Sur S.A.C.",
    },
    orden_compra: { id: crypto.randomUUID(), numero: "OC-DEMO" },
    activo: {
      moneda: "PEN",
      requiere_alta: true,
      costo_adquisicion: total,
      lineas: [
        {
          item: 1,
          descripcion: item.descripcion,
          unidad: "NIU",
          cantidad: "1.000",
          precio_unitario: total,
          valor_linea: total,
        },
      ],
    },
  };

  try {
    const res = await fetchWithTimeout(`${API_BASE_URL}/compras/eventos`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    const json = (await res.json().catch(() => null)) as
      | (ResultadoEventoDemo & { mensaje?: string })
      | null;
    if (!res.ok) {
      return { ok: false, mensaje: json?.mensaje || `Error del servidor (${res.status})` };
    }
    const codigos =
      json?.activos && json.activos.length > 0
        ? json.activos.join(", ")
        : json?.alta_pendiente_id || "";
    return {
      ok: true,
      mensaje: `Evento compra.registrada procesado: ${item.descripcion} registrado como ${codigos || "nuevo activo"}.`,
    };
  } catch {
    return {
      ok: false,
      mensaje:
        "No se pudo conectar con la API (si estaba dormida, espera ~1 minuto e intenta de nuevo).",
    };
  }
}
