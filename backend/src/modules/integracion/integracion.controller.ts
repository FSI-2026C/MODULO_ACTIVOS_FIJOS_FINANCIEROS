import { Body, Controller, Get, Post } from '@nestjs/common';
import { IntegracionService } from './integracion.service.js';

@Controller()
export class IntegracionController {
  constructor(private readonly service: IntegracionService) {}

  /** POST /api/v1/compras/eventos: eventos del módulo de Compras (contrato v1.0). */
  @Post('compras/eventos')
  recibir(@Body() body: unknown) {
    return this.service.recibirEvento(body);
  }

  /** GET /api/v1/integracion/eventos: últimos eventos recibidos (soporte y demo). */
  @Get('integracion/eventos')
  listar() {
    return this.service.listarEventos();
  }
}
