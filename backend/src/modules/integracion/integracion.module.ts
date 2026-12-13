import { Module } from '@nestjs/common';
import { ActivosFijosModule } from '../activos-fijos/activos-fijos.module.js';
import { IntegracionController } from './integracion.controller.js';
import { IntegracionService } from './integracion.service.js';

@Module({
  imports: [ActivosFijosModule],
  controllers: [IntegracionController],
  providers: [IntegracionService],
})
export class IntegracionModule {}
