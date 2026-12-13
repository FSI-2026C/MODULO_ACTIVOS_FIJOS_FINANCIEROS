export interface ClaseActivo {
  clase_activo_id: number;
  codigo: string;
  nombre: string;
  cuenta_activo?: string;
  cuenta_depreciacion?: string;
  cuenta_gasto?: string;
  depreciable?: boolean;
  vida_util_meses: number | null;
  tasa_tributaria_max: string;
}

export interface ActivoFijo {
  activo_fijo_id: number;
  empresa_id: number;
  codigo_patrimonial: string;
  descripcion: string;
  clase_activo_id: number;
  clase_codigo?: string;
  clase_nombre?: string;
  marca?: string;
  modelo?: string;
  serie_placa?: string;
  fecha_adquisicion: string; // AAAA-MM-DD
  fecha_inicio_uso?: string | null;
  costo_adquisicion: string; // "6000.00"
  valor_residual: string; // "0.00"
  vida_util_meses?: number;
  tasa_tributaria?: string;
  metodo_depreciacion: string; // "1" (línea recta)
  tipo_activo_fijo: string; // "1"
  estado_activo_fijo: string; // "9" (resto de activos)
  situacion: string; // "P" (pendiente), "A" (aprobado)
  proveedor_id?: number | null;
  area_id?: number | null;
  ubicacion_id?: number | null;
  custodio_id?: number | null;
  fecha_registro?: string;
}

export interface CreateActivoDto {
  empresa_id?: number;
  descripcion: string;
  clase_activo_id: number;
  fecha_adquisicion: string; // AAAA-MM-DD
  costo_adquisicion: string; // "6000.00"
  valor_residual?: string;
  vida_util_meses?: number;
  tasa_tributaria?: string;
  metodo_depreciacion?: string;
  tipo_activo_fijo?: string;
  estado_activo_fijo?: string;
  marca?: string;
  modelo?: string;
  serie_placa?: string;
}

export interface PaginatedResponse<T> {
  data: T[];
  page: number;
  limit: number;
  total: number;
}

export interface ApiResult<T> {
  data: T;
  isMock: boolean;
  message?: string;
}

export interface ApiError {
  codigo: string;
  mensaje: string;
  detalle?: string;
}

export interface HealthResponse {
  status: string;
  database?: string;
  timestamp?: string;
}
