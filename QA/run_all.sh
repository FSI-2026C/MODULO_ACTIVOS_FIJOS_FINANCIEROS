#!/usr/bin/env bash
# Levanta PostgreSQL + API y ejecuta la bateria (todo en una sola sesion)
pg_ctlcluster 16 main start 2>/dev/null; sleep 4
cd /home/claude/qa/MODULO_ACTIVOS_FIJOS_FINANCIEROS-main/backend
setsid nohup node dist/main > /tmp/api.log 2>&1 &
sleep 5
curl -s localhost:3001/api/v1/health; echo
cd /home/claude/qa && python3 pruebas_qa_api_activos_fijos.py
