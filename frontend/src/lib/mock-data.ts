import { ActivoFijo, ClaseActivo, PaginatedResponse, CreateActivoDto } from "./types";

export const MOCK_CLASES_ACTIVO: ClaseActivo[] = [
  { clase_activo_id: 1, codigo: "TER", nombre: "Terrenos", vida_util_meses: null, tasa_tributaria_max: "0.00" },
  { clase_activo_id: 2, codigo: "EDI", nombre: "Edificios y construcciones", vida_util_meses: 240, tasa_tributaria_max: "5.00" },
  { clase_activo_id: 3, codigo: "MAQ", nombre: "Maquinaria y equipo", vida_util_meses: 120, tasa_tributaria_max: "10.00" },
  { clase_activo_id: 4, codigo: "VEH", nombre: "Vehículos de transporte", vida_util_meses: 60, tasa_tributaria_max: "20.00" },
  { clase_activo_id: 5, codigo: "MUE", nombre: "Muebles y enseres", vida_util_meses: 120, tasa_tributaria_max: "10.00" },
  { clase_activo_id: 6, codigo: "CMP", nombre: "Equipos de procesamiento de datos", vida_util_meses: 48, tasa_tributaria_max: "25.00" },
  { clase_activo_id: 7, codigo: "OTR", nombre: "Otros activos fijos", vida_util_meses: 120, tasa_tributaria_max: "10.00" },
];

let inMemoryActivos: ActivoFijo[] = [
  {
    activo_fijo_id: 1,
    empresa_id: 1,
    codigo_patrimonial: "AF-2026-0001",
    descripcion: "Servidor Rack Dell PowerEdge R750 32GB RAM",
    clase_activo_id: 6,
    clase_codigo: "CMP",
    clase_nombre: "Equipos de procesamiento de datos",
    fecha_adquisicion: "2026-01-15",
    costo_adquisicion: "12500.00",
    valor_residual: "0.00",
    vida_util_meses: 48,
    tasa_tributaria: "25.00",
    metodo_depreciacion: "1",
    tipo_activo_fijo: "1",
    estado_activo_fijo: "9",
    situacion: "A",
    marca: "Dell",
    modelo: "PowerEdge R750",
    serie_placa: "SN-DELL-88219",
  },
  {
    activo_fijo_id: 2,
    empresa_id: 1,
    codigo_patrimonial: "AF-2026-0002",
    descripcion: "Camioneta Hilux 4x4 Doble Cabina",
    clase_activo_id: 4,
    clase_codigo: "VEH",
    clase_nombre: "Vehículos de transporte",
    fecha_adquisicion: "2026-02-10",
    costo_adquisicion: "115000.00",
    valor_residual: "15000.00",
    vida_util_meses: 60,
    tasa_tributaria: "20.00",
    metodo_depreciacion: "1",
    tipo_activo_fijo: "1",
    estado_activo_fijo: "9",
    situacion: "A",
    marca: "Toyota",
    modelo: "Hilux 4x4",
    serie_placa: "TOY-HLX-49102",
  },
  {
    activo_fijo_id: 3,
    empresa_id: 1,
    codigo_patrimonial: "AF-2026-0003",
    descripcion: "Laptop Lenovo ThinkPad T14 Gen 4 Core i7 16GB",
    clase_activo_id: 6,
    clase_codigo: "CMP",
    clase_nombre: "Equipos de procesamiento de datos",
    fecha_adquisicion: "2026-03-01",
    costo_adquisicion: "5400.00",
    valor_residual: "0.00",
    vida_util_meses: 48,
    tasa_tributaria: "25.00",
    metodo_depreciacion: "1",
    tipo_activo_fijo: "1",
    estado_activo_fijo: "9",
    situacion: "P",
    marca: "Lenovo",
    modelo: "ThinkPad T14 Gen 4",
    serie_placa: "LNV-TP-9921",
  },
  {
    activo_fijo_id: 4,
    empresa_id: 1,
    codigo_patrimonial: "AF-2026-0004",
    descripcion: "Mesa de Reuniones Ejecutiva en Madera Caoba 10 personas",
    clase_activo_id: 5,
    clase_codigo: "MUE",
    clase_nombre: "Muebles y enseres",
    fecha_adquisicion: "2026-03-12",
    costo_adquisicion: "3800.00",
    valor_residual: "0.00",
    vida_util_meses: 120,
    tasa_tributaria: "10.00",
    metodo_depreciacion: "1",
    tipo_activo_fijo: "1",
    estado_activo_fijo: "9",
    situacion: "A",
    marca: "Mueblería San José",
    modelo: "Ejecutivo 10P",
  },
  {
    activo_fijo_id: 5,
    empresa_id: 1,
    codigo_patrimonial: "AF-2026-0005",
    descripcion: "Torno Industrial CNC de Precisión",
    clase_activo_id: 3,
    clase_codigo: "MAQ",
    clase_nombre: "Maquinaria y equipo",
    fecha_adquisicion: "2026-03-20",
    costo_adquisicion: "82000.00",
    valor_residual: "5000.00",
    vida_util_meses: 120,
    tasa_tributaria: "10.00",
    metodo_depreciacion: "1",
    tipo_activo_fijo: "1",
    estado_activo_fijo: "9",
    situacion: "P",
    marca: "Haas",
    modelo: "ST-20",
    serie_placa: "HAAS-ST20-773",
  },
];

export function getMockActivosPaginados(page = 1, limit = 50, search = "", claseId?: number): PaginatedResponse<ActivoFijo> {
  let filtered = [...inMemoryActivos];

  if (search.trim()) {
    const s = search.toLowerCase();
    filtered = filtered.filter(
      (a) => a.codigo_patrimonial.toLowerCase().includes(s) || a.descripcion.toLowerCase().includes(s)
    );
  }

  if (claseId) {
    filtered = filtered.filter((a) => a.clase_activo_id === claseId);
  }

  const total = filtered.length;
  const start = (page - 1) * limit;
  const paginated = filtered.slice(start, start + limit);

  return {
    data: paginated,
    page,
    limit,
    total,
  };
}

export const MOCK_ACTIVOS = inMemoryActivos;

export function getMockActivoById(id: number): ActivoFijo | undefined {
  return inMemoryActivos.find((a) => a.activo_fijo_id === id);
}

export function addMockActivo(dto: CreateActivoDto): ActivoFijo {
  const newId = inMemoryActivos.length > 0 ? Math.max(...inMemoryActivos.map((a) => a.activo_fijo_id)) + 1 : 1;
  const clase = MOCK_CLASES_ACTIVO.find((c) => c.clase_activo_id === dto.clase_activo_id);
  const correlativo = String(newId).padStart(4, "0");
  const codigoPatrimonial = `AF-2026-${correlativo}`;

  const nuevoActivo: ActivoFijo = {
    activo_fijo_id: newId,
    empresa_id: dto.empresa_id || 1,
    codigo_patrimonial: codigoPatrimonial,
    descripcion: dto.descripcion,
    clase_activo_id: dto.clase_activo_id,
    clase_codigo: clase?.codigo,
    clase_nombre: clase?.nombre || `Clase ${dto.clase_activo_id}`,
    fecha_adquisicion: dto.fecha_adquisicion,
    costo_adquisicion: parseFloat(dto.costo_adquisicion).toFixed(2),
    valor_residual: dto.valor_residual ? parseFloat(dto.valor_residual).toFixed(2) : "0.00",
    vida_util_meses: clase?.vida_util_meses ?? undefined,
    tasa_tributaria: clase?.tasa_tributaria_max,
    metodo_depreciacion: dto.metodo_depreciacion || "1",
    tipo_activo_fijo: dto.tipo_activo_fijo || "1",
    estado_activo_fijo: dto.estado_activo_fijo || "9",
    situacion: "P",
    marca: dto.marca,
    modelo: dto.modelo,
    serie_placa: dto.serie_placa,
  };

  inMemoryActivos = [nuevoActivo, ...inMemoryActivos];
  return nuevoActivo;
}
