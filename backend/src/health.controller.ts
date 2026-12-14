import { Controller, Get, Logger } from '@nestjs/common';
import { DatabaseService } from './database/database.service.js';
import { ApiError } from './common/api-error.js';

@Controller('health')
export class HealthController {
  private readonly logger = new Logger(HealthController.name);

  constructor(private readonly db: DatabaseService) {}

  @Get()
  async check() {
    try {
      await this.db.query('select 1');
    } catch (e) {
      const detalle = e instanceof Error ? e.stack ?? e.message : String(e);
      this.logger.error(`Health: no se pudo consultar la base de datos: ${detalle}`);
      throw new ApiError(
        503,
        'BD_NO_DISPONIBLE',
        'No se pudo conectar a la base de datos',
      );
    }
    return { estado: 'ok', base_datos: 'ok' };
  }
}
