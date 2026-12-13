#!/usr/bin/env python3
"""
Bateria de pruebas QA - API Modulo Activos Fijos (NestJS + PostgreSQL)

Uso:  python3 pruebas_qa_api_activos_fijos.py
Requisitos: API en http://localhost:3001/api/v1, PostgreSQL local con ple_sunat.sql,
            ple_activos_fijos.sql y backend/sql/datos_prueba.sql cargados, y `psql` en PATH.

ATENCION: al inicio hace TRUNCATE de ple.activo_fijo (CASCADE) y auditoria_activo para que el
          correlativo AF-0001 sea reproducible. NO ejecutar contra una base con datos reales.

Estados: PASA | FALLA (defecto frente al contrato/regla) | OBSERVACION (comportamiento
         aceptado pero riesgoso o no definido en el contrato) | ERROR_PRUEBA
"""
import concurrent.futures as cf
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("API_BASE", "http://localhost:3001/api/v1")
PGENV = dict(os.environ, PGPASSWORD=os.environ.get("PGPASSWORD", "qa_pass"), PGHOST="localhost",
             PGOPTIONS="-c search_path=ple,public")  # igual que la API: los triggers usan tablas sin prefijo

R = []          # resultados
ALL = []        # todas las respuestas HTTP (para chequeos globales)
CUR = {"id": ""}


# ----------------------------------------------------------------------------- utilidades
def http(method, path, body=None, raw=None, headers=None, timeout=30):
    h = {"Accept": "application/json"}
    data = None
    if raw is not None:
        data = raw if isinstance(raw, bytes) else raw.encode()
        h["Content-Type"] = "application/json"
    elif body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    if headers:
        h.update(headers)
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            st, txt, hd = r.status, r.read().decode("utf8", "replace"), dict(r.headers)
    except urllib.error.HTTPError as e:
        st, txt, hd = e.code, e.read().decode("utf8", "replace"), dict(e.headers)
    except Exception as e:  # conexion rechazada, timeout...
        st, txt, hd = 0, repr(e), {}
    ms = (time.time() - t0) * 1000
    try:
        js = json.loads(txt)
    except Exception:
        js = None
    resp = dict(status=st, text=txt, json=js, headers=hd, ms=ms, method=method, path=path,
                body=body if body is not None else raw, tid=CUR["id"])
    ALL.append(resp)
    return resp


def sql(q, db="ple_sunat"):
    p = subprocess.run(["psql", "-U", "postgres", "-d", db, "-At", "-F", "|", "-c", q],
                       env=PGENV, capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def val(q):
    rc, out, err = sql(q)
    if rc != 0:
        raise RuntimeError(err)
    return out


def snip(r, n=220):
    t = r["text"].replace("\n", " ")
    return t if len(t) <= n else t[:n] + "..."


def ev(r, extra=""):
    b = r["body"]
    if isinstance(b, (dict, list)):
        b = json.dumps(b, ensure_ascii=False)
    b = (b or "")
    b = b if len(str(b)) <= 160 else str(b)[:160] + "..."
    return f"{r['method']} {r['path']} {('<- ' + str(b)) if b else ''} => {r['status']} {snip(r)} {extra}".strip()


def contrato(js):
    return isinstance(js, dict) and all(k in js for k in ("codigo", "mensaje", "detalle"))


def test(id_, cat, titulo, esperado, fn, sev=""):
    CUR["id"] = id_
    try:
        estado, obt, evid = fn()
    except Exception as e:
        estado, obt, evid = "ERROR_PRUEBA", repr(e), ""
    R.append(dict(id=id_, cat=cat, titulo=titulo, esperado=esperado, estado=estado, obtenido=obt,
                  evidencia=evid, sev=sev if estado in ("FALLA", "OBSERVACION") else ""))
    print(f"[{estado:11}] {id_:7} {titulo[:80]}")


def P(**over):
    """Payload base valido; usar k=None con DEL para quitar un campo."""
    d = dict(empresa_id=1, descripcion="Laptop QA", clase_activo_id=6,
             fecha_adquisicion="2026-11-01", costo_adquisicion="4500.00")
    for k, v in over.items():
        if v == "__DEL__":
            d.pop(k, None)
        else:
            d[k] = v
    return d


def crear(**over):
    return http("POST", "/activos-fijos", body=P(**over))


# ----------------------------------------------------------------------------- preparacion
def preparar():
    print("== Preparando datos (TRUNCATE activo_fijo + fixtures de empresas 2 y 3) ==")
    val("TRUNCATE ple.activo_fijo RESTART IDENTITY CASCADE")
    val("TRUNCATE ple.auditoria_activo RESTART IDENTITY")
    val("""INSERT INTO ple.empresa(ruc,razon_social,direccion) VALUES
           ('20555555551','EMPRESA QA 2 S.A.C.','Av QA 2'),('20555555552','EMPRESA QA 3 S.A.C.','Av QA 3')
           ON CONFLICT (ruc) DO NOTHING""")
    for n, ruc in ((2, '20555555551'), (3, '20555555552')):
        val(f"""INSERT INTO ple.area(empresa_id,codigo,nombre,cuenta_destino)
                SELECT empresa_id,'QA{n}','Area QA{n}','96' FROM ple.empresa WHERE ruc='{ruc}'
                ON CONFLICT (empresa_id,codigo) DO NOTHING""")
        val(f"""INSERT INTO ple.ubicacion(empresa_id,codigo,nombre,direccion)
                SELECT empresa_id,'QA{n}','Ubic QA{n}','Dir' FROM ple.empresa WHERE ruc='{ruc}'
                ON CONFLICT (empresa_id,codigo) DO NOTHING""")
        val(f"""INSERT INTO ple.trabajador(empresa_id,tipo_documento,numero_documento,nombre,area_id)
                SELECT e.empresa_id,'1','4999999{n}','TRABAJADOR QA{n}',a.area_id
                FROM ple.empresa e JOIN ple.area a ON a.empresa_id=e.empresa_id AND a.codigo='QA{n}'
                WHERE e.ruc='{ruc}' ON CONFLICT (empresa_id,tipo_documento,numero_documento) DO NOTHING""")
    val("""INSERT INTO ple.tercero(tipo_documento,numero_documento,nombre,es_proveedor)
           VALUES ('6','20111111111','CLIENTE QA (NO PROVEEDOR)',false)
           ON CONFLICT (tipo_documento,numero_documento) DO NOTHING""")
    ids = {}
    ids["emp2"] = int(val("SELECT empresa_id FROM ple.empresa WHERE ruc='20555555551'"))
    ids["emp3"] = int(val("SELECT empresa_id FROM ple.empresa WHERE ruc='20555555552'"))
    ids["area2"] = int(val(f"SELECT area_id FROM ple.area WHERE empresa_id={ids['emp2']} AND codigo='QA2'"))
    ids["ubic2"] = int(val(f"SELECT ubicacion_id FROM ple.ubicacion WHERE empresa_id={ids['emp2']} AND codigo='QA2'"))
    ids["trab2"] = int(val(f"SELECT trabajador_id FROM ple.trabajador WHERE empresa_id={ids['emp2']}"))
    ids["noprov"] = int(val("SELECT tercero_id FROM ple.tercero WHERE numero_documento='20111111111'"))
    ids["prov"] = int(val("SELECT tercero_id FROM ple.tercero WHERE es_proveedor ORDER BY 1 LIMIT 1"))
    print("   ids:", ids)
    return ids


# ----------------------------------------------------------------------------- pruebas
def main():
    ids = preparar()
    st = {}  # estado compartido entre pruebas

    # ======================================================================= 1. HEALTH
    cat = "1. Health check"

    def h01():
        r = http("GET", "/health")
        ok = r["status"] == 200 and r["json"] == {"estado": "ok", "base_datos": "ok"}
        return ("PASA" if ok else "FALLA", f"HTTP {r['status']} {snip(r,80)}", ev(r))
    test("HC-01", cat, "GET /health responde 200 con estado ok", "200 {estado:ok, base_datos:ok}", h01, "Alta")

    def h02():
        r = http("GET", "/health")
        ct = r["headers"].get("Content-Type", "")
        return ("PASA" if "application/json" in ct else "FALLA", ct, ev(r))
    test("HC-02", cat, "Health devuelve Content-Type application/json", "application/json", h02, "Baja")

    # ======================================================================= 2. CLASES
    cat = "2. GET /activos-fijos/clases"

    def c01():
        r = http("GET", "/activos-fijos/clases")
        d = (r["json"] or {}).get("data", [])
        ok = r["status"] == 200 and len(d) == 7
        return ("PASA" if ok else "FALLA", f"HTTP {r['status']}, {len(d)} clases", ev(r, ""))
    test("CL-01", cat, "Lista las 7 clases vigentes del catalogo", "200 con data de 7 clases", c01, "Alta")

    def c02():
        r = http("GET", "/activos-fijos/clases")
        d = r["json"]["data"]
        campos = {"clase_activo_id", "codigo", "nombre", "cuenta_activo", "cuenta_depreciacion", "cuenta_gasto",
                  "depreciable", "vida_util_meses", "tasa_tributaria_max"}
        faltan = [x["codigo"] for x in d if not campos <= set(x)]
        return ("PASA" if not faltan else "FALLA", f"clases con campos faltantes: {faltan}", ev(r))
    test("CL-02", cat, "Cada clase expone los 9 campos del contrato", "9 campos por clase", c02, "Media")

    def c03():
        r = http("GET", "/activos-fijos/clases")
        d = r["json"]["data"]
        idsx = [x["clase_activo_id"] for x in d]
        return ("PASA" if idsx == sorted(idsx) else "FALLA", f"ids={idsx}", ev(r))
    test("CL-03", cat, "Clases ordenadas por clase_activo_id", "orden ascendente", c03, "Baja")

    def c04():
        r = http("GET", "/activos-fijos/clases")
        d = {x["codigo"]: x for x in r["json"]["data"]}
        ter, cmp_ = d["TER"], d["CMP"]
        ok = (ter["depreciable"] is False and ter["vida_util_meses"] is None and ter["tasa_tributaria_max"] == "0.00"
              and cmp_["vida_util_meses"] == 48 and cmp_["tasa_tributaria_max"] == "25.00")
        return ("PASA" if ok else "FALLA", f"TER={ter}, CMP vida={cmp_['vida_util_meses']} tasa={cmp_['tasa_tributaria_max']}", ev(r))
    test("CL-04", cat, "Valores de TER (no depreciable) y CMP (48 m / 25%) correctos", "TER no depreciable; CMP 48 y '25.00'", c04, "Media")

    def c05():
        sql("UPDATE ple.clase_activo SET activo=false WHERE codigo='OTR'")
        r = http("GET", "/activos-fijos/clases")
        sql("UPDATE ple.clase_activo SET activo=true WHERE codigo='OTR'")
        cods = [x["codigo"] for x in r["json"]["data"]]
        return ("PASA" if "OTR" not in cods and len(cods) == 6 else "FALLA", f"codigos={cods}", ev(r))
    test("CL-05", cat, "Una clase desactivada (activo=false) no se lista", "6 clases, sin OTR", c05, "Media")

    # ======================================================================= 3. LISTAR vacio
    cat = "3. GET /activos-fijos (listado)"

    def l01():
        r = http("GET", "/activos-fijos")
        ok = r["status"] == 200 and r["json"] == {"data": [], "page": 1, "limit": 50, "total": 0}
        return ("PASA" if ok else "FALLA", f"HTTP {r['status']} {snip(r,100)}", ev(r))
    test("LI-01", cat, "Listado sin registros devuelve data vacio y total 0", "200 {data:[],page:1,limit:50,total:0}", l01, "Media")

    # ======================================================================= 4. CREAR - camino feliz
    cat = "4. POST /activos-fijos (casos validos)"

    def cr01():
        r = http("POST", "/activos-fijos", body={"empresa_id": 1, "descripcion": "Laptop Lenovo ThinkPad",
                                                  "clase_activo_id": 6, "fecha_adquisicion": "2026-11-01",
                                                  "costo_adquisicion": "4500.00", "marca": "Lenovo",
                                                  "serie_placa": "PF-123456"})
        j = r["json"] or {}
        st["a1"] = j.get("activo_fijo_id")
        chk = dict(codigo_patrimonial="AF-0001", situacion="P", clase_codigo="CMP", vida_util_meses=48,
                   tasa_tributaria="25.00", metodo_depreciacion="1", tipo_activo_fijo="1",
                   estado_activo_fijo="9", valor_residual="0.00", costo_adquisicion="4500.00",
                   marca="Lenovo", serie_placa="PF-123456")
        malos = {k: j.get(k) for k, v in chk.items() if j.get(k) != v}
        ok = r["status"] == 201 and not malos and j.get("fecha_registro")
        return ("PASA" if ok else "FALLA", f"HTTP {r['status']}; discrepancias={malos}", ev(r))
    test("CR-01", cat, "Alta con el ejemplo del README (campos minimos + marca/serie)",
         "201; AF-0001; situacion P; vida 48 y tasa 25.00 tomadas de la clase; defaults metodo=1 tipo=1 estado=9 residual=0.00", cr01, "Alta")

    def cr02():
        r = crear(descripcion="Monitor QA")
        c = (r["json"] or {}).get("codigo_patrimonial")
        return ("PASA" if r["status"] == 201 and c == "AF-0002" else "FALLA", f"codigo={c}", ev(r))
    test("CR-02", cat, "Segundo alta genera el correlativo AF-0002", "AF-0002", cr02, "Alta")

    def cr03():
        r = crear(descripcion="Equipo completo", marca="HP", modelo="ProBook", serie_placa="SN-FULL-1",
                  fecha_inicio_uso="2026-11-05", valor_residual="300.00", vida_util_meses=36, tasa_tributaria="20",
                  metodo_depreciacion="1", tipo_activo_fijo="2", estado_activo_fijo="1",
                  proveedor_id=ids["prov"], area_id=1, ubicacion_id=1, custodio_id=1)
        j = r["json"] or {}
        esperado = dict(marca="HP", modelo="ProBook", serie_placa="SN-FULL-1", fecha_inicio_uso="2026-11-05",
                        valor_residual="300.00", vida_util_meses=36, tasa_tributaria="20.00", tipo_activo_fijo="2",
                        estado_activo_fijo="1", proveedor_id=ids["prov"], area_id=1, ubicacion_id=1, custodio_id=1)
        malos = {k: j.get(k) for k, v in esperado.items() if j.get(k) != v}
        return ("PASA" if r["status"] == 201 and not malos else "FALLA", f"discrepancias={malos}", ev(r))
    test("CR-03", cat, "Alta con los 14 campos opcionales informados", "201 y todos los valores devueltos tal como se enviaron", cr03, "Alta")

    def cr04():
        r = crear(descripcion="Terreno QA", clase_activo_id=1, costo_adquisicion="250000.00")
        j = r["json"] or {}
        ok = r["status"] == 201 and j.get("vida_util_meses") is None and j.get("tasa_tributaria") == "0.00"
        return ("PASA" if ok else "FALLA", f"vida={j.get('vida_util_meses')} tasa={j.get('tasa_tributaria')}", ev(r))
    test("CR-04", cat, "Alta de Terreno (clase no depreciable) queda sin vida util y tasa 0.00", "vida_util null, tasa '0.00'", cr04, "Media")

    def cr05():
        r = crear(descripcion="Override", vida_util_meses=36, tasa_tributaria="30")
        j = r["json"] or {}
        ok = j.get("vida_util_meses") == 36 and j.get("tasa_tributaria") == "30.00"
        return ("PASA" if ok else "FALLA", f"vida={j.get('vida_util_meses')} tasa={j.get('tasa_tributaria')}", ev(r))
    test("CR-05", cat, "Vida util y tasa enviadas por el cliente prevalecen sobre las de la clase", "36 y '30.00'", cr05, "Media")

    def cr06():
        r = crear(descripcion="Costo numerico", costo_adquisicion=4500.5)
        j = r["json"] or {}
        return ("PASA" if r["status"] == 201 and j.get("costo_adquisicion") == "4500.50" else "FALLA",
                f"costo={j.get('costo_adquisicion')}", ev(r))
    test("CR-06", cat, "Importe enviado como numero JSON (4500.5) se normaliza a '4500.50'", "'4500.50'", cr06, "Baja")

    def cr07():
        r = crear(descripcion="Costo maximo", costo_adquisicion="999999999999.99")
        j = r["json"] or {}
        return ("PASA" if r["status"] == 201 and j.get("costo_adquisicion") == "999999999999.99" else "FALLA",
                f"HTTP {r['status']}", ev(r))
    test("CR-07", cat, "Importe en el limite NUMERIC(14,2) (999999999999.99) es aceptado", "201", cr07, "Baja")

    def cr08():
        d = "X" * 200
        r = crear(descripcion=d)
        return ("PASA" if r["status"] == 201 and (r["json"] or {}).get("descripcion") == d else "FALLA", f"HTTP {r['status']}", ev(r))
    test("CR-08", cat, "Descripcion de exactamente 200 caracteres (limite) es aceptada", "201", cr08, "Baja")

    def cr09():
        d = "Cámara fotográfica ñandú - 日本語 😀 'comillas' \"dobles\""
        r = crear(descripcion=d, marca="Pequeña & Cía")
        j = r["json"] or {}
        return ("PASA" if j.get("descripcion") == d and j.get("marca") == "Pequeña & Cía" else "FALLA", snip(r, 120), ev(r))
    test("CR-09", cat, "Acentos, ñ, CJK, emoji y comillas se guardan y devuelven sin alterar (UTF-8)", "texto identico", cr09, "Media")

    def cr10():
        r = crear(descripcion="Mass assignment", situacion="A", activo_fijo_id=9999, codigo_patrimonial="HACK-1",
                  comprobante_id=1, activo_padre_id=1, fecha_registro="2000-01-01 00:00:00")
        j = r["json"] or {}
        ok = (r["status"] == 201 and j.get("situacion") == "P" and j.get("activo_fijo_id") != 9999
              and re.fullmatch(r"AF-\d{4}", j.get("codigo_patrimonial", "")) and not j.get("fecha_registro", "").startswith("2000"))
        return ("PASA" if ok else "FALLA", f"situacion={j.get('situacion')} id={j.get('activo_fijo_id')} cod={j.get('codigo_patrimonial')}", ev(r))
    test("CR-10", cat, "Campos no permitidos (situacion, id, codigo, fecha_registro) son ignorados (mass assignment)",
         "201; situacion P; id/codigo/fecha generados por el sistema", cr10, "Alta")

    def cr11():
        r = crear(empresa_id=ids["emp2"], descripcion="Activo empresa 2")
        c = (r["json"] or {}).get("codigo_patrimonial")
        return ("PASA" if c == "AF-0001" else "FALLA", f"codigo={c}", ev(r))
    test("CR-11", cat, "El correlativo es independiente por empresa (empresa 2 inicia en AF-0001)", "AF-0001", cr11, "Alta")

    def cr12():
        N = 30
        with cf.ThreadPoolExecutor(max_workers=N) as ex:
            rs = list(ex.map(lambda i: http("POST", "/activos-fijos", body=P(empresa_id=ids["emp3"], descripcion=f"Concurrente {i}")), range(N)))
        cods = sorted((x["json"] or {}).get("codigo_patrimonial", "") for x in rs)
        stat = sorted(set(x["status"] for x in rs))
        esperado = [f"AF-{i:04d}" for i in range(1, N + 1)]
        ok = stat == [201] and cods == esperado
        return ("PASA" if ok else "FALLA", f"status={stat}; codigos unicos={len(set(cods))}/{N}; correlativo sin huecos={cods == esperado}",
                f"{N} POST simultaneos a empresa {ids['emp3']} => {stat}; codigos {cods[0]}..{cods[-1]}")
    test("CR-12", cat, "30 altas simultaneas de la misma empresa: codigos unicos y consecutivos (advisory lock)",
         "30x201, AF-0001..AF-0030 sin repetidos ni huecos", cr12, "Critica")

    def cr13():
        n = val("SELECT count(*) FROM ple.auditoria_activo WHERE tabla='activo_fijo' AND operacion='I' AND registro_id=" + str(st["a1"]))
        return ("PASA" if n == "1" else "FALLA", f"filas de auditoria 'I' para el activo {st['a1']}: {n}", f"SELECT en auditoria_activo => {n}")
    test("CR-13", cat, "Cada alta genera su registro de auditoria (operacion I)", "1 fila en auditoria_activo", cr13, "Alta")

    def cr14():
        r = http("GET", f"/activos-fijos/{st['a1']}")
        r2 = crear(descripcion="Consistencia")
        g = http("GET", f"/activos-fijos/{r2['json']['activo_fijo_id']}")
        ok = r["status"] == 200 and g["json"] == r2["json"]
        return ("PASA" if ok else "FALLA", "respuesta del POST == respuesta del GET /:id" if ok else "difieren", ev(g))
    test("CR-14", cat, "La respuesta del POST coincide exactamente con el GET /:id del mismo activo", "cuerpos identicos", cr14, "Media")

    def cr15():
        inj = "x'); DROP TABLE ple.activo_fijo; --"
        r = crear(descripcion=inj)
        existe = val("SELECT to_regclass('ple.activo_fijo') IS NOT NULL")
        ok = r["status"] == 201 and (r["json"] or {}).get("descripcion") == inj and existe == "t"
        return ("PASA" if ok else "FALLA", f"HTTP {r['status']}; tabla existe={existe}; texto guardado literal", ev(r))
    test("CR-15", cat, "Intento de inyeccion SQL en descripcion se guarda como texto; la tabla sigue intacta", "201, texto literal, tabla existe", cr15, "Critica")

    def cr16():
        x = "<script>alert(1)</script>"
        r = crear(descripcion=x)
        return ("PASA" if (r["json"] or {}).get("descripcion") == x else "FALLA",
                "El API guarda y devuelve el texto sin escapar (es JSON); el frontend DEBE escapar al renderizar", ev(r))
    test("CR-16", cat, "Payload XSS en descripcion se almacena literal (el API no ejecuta HTML)", "texto literal en JSON", cr16, "Baja")

    def cr17():
        d = "Prototipo"
        raw = '{"__proto__":{"admin":true},"constructor":{"x":1},"empresa_id":1,"descripcion":"Proto","clase_activo_id":6,"fecha_adquisicion":"2026-11-01","costo_adquisicion":"10.00"}'
        r = http("POST", "/activos-fijos", raw=raw)
        r2 = crear(descripcion="Despues de proto")
        ok = r["status"] == 201 and r2["status"] == 201 and (r2["json"] or {}).get("situacion") == "P"
        return ("PASA" if ok else "FALLA", f"HTTP {r['status']} y luego {r2['status']}", ev(r))
    test("CR-17", cat, "Claves __proto__/constructor en el JSON no afectan al servidor (prototype pollution)", "201 sin efectos secundarios", cr17, "Alta")

    def cr18():
        sql(f"""INSERT INTO ple.activo_fijo(empresa_id,codigo_patrimonial,descripcion,clase_activo_id,fecha_adquisicion,costo_adquisicion)
                VALUES ({ids['emp2']},'AF-9999','Semilla limite',6,'2026-01-01',100)""")
        r = crear(empresa_id=ids["emp2"], descripcion="Despues de 9999")
        c = (r["json"] or {}).get("codigo_patrimonial")
        return ("PASA" if c == "AF-10000" else "FALLA", f"codigo={c}", ev(r))
    test("CR-18", cat, "El correlativo supera 4 digitos sin romperse (AF-9999 -> AF-10000)", "AF-10000", cr18, "Media")

    # ======================================================================= 5. CREAR - negativas
    cat = "5. POST /activos-fijos (validaciones y errores)"

    def neg(id_, titulo, esperado, body=None, raw=None, exp=(400,), cod=None, sev="Media", bad="FALLA", headers=None):
        def fn():
            r = http("POST", "/activos-fijos", body=body, raw=raw, headers=headers)
            codigos = (cod if isinstance(cod, (list, tuple)) else [cod]) if cod else None
            ok = r["status"] in exp and (codigos is None or (r["json"] or {}).get("codigo") in codigos)
            c = (r["json"] or {}).get("codigo", "")
            extra = ""
            if r["status"] == 201:
                extra = f"(creado {(r['json'] or {}).get('codigo_patrimonial')})"
            return ("PASA" if ok else bad, f"HTTP {r['status']} {c} {extra}".strip(), ev(r))
        test(id_, cat, titulo, esperado, fn, sev)

    neg("NG-01", "Body vacio {} se rechaza listando los 5 campos obligatorios", "400 DATOS_FALTANTES", body={}, cod="DATOS_FALTANTES", sev="Alta")
    for i, campo in enumerate(["empresa_id", "descripcion", "clase_activo_id", "fecha_adquisicion", "costo_adquisicion"], start=2):
        neg(f"NG-{i:02d}", f"Falta el campo obligatorio {campo}", "400 DATOS_FALTANTES", body=P(**{campo: "__DEL__"}), cod="DATOS_FALTANTES", sev="Alta")
    neg("NG-07", "Obligatorios enviados como null", "400 DATOS_FALTANTES", body=P(descripcion=None, costo_adquisicion=None), cod="DATOS_FALTANTES")
    neg("NG-08", "Obligatorio enviado como cadena vacia", "400 DATOS_FALTANTES", body=P(descripcion=""), cod="DATOS_FALTANTES")
    neg("NG-09", "Body es un arreglo JSON []", "400 SOLICITUD_INVALIDA", raw="[]", cod="SOLICITUD_INVALIDA")

    def ng10():
        r = http("POST", "/activos-fijos")
        ok = r["status"] == 400 and contrato(r["json"])
        return ("PASA" if ok else "FALLA", f"HTTP {r['status']} {(r['json'] or {}).get('codigo','')}", ev(r))
    test("NG-10", cat, "POST sin body ni Content-Type", "400 con cuerpo {codigo,mensaje,detalle}", ng10, "Media")

    def ng11():
        r = http("POST", "/activos-fijos", raw='{"empresa_id": 1,')
        stack = bool(re.search(r"\bat .*\(.*:\d+:\d+\)", r["text"]))
        ok = r["status"] == 400 and contrato(r["json"])
        obt = f"HTTP {r['status']} Content-Type={r['headers'].get('Content-Type','')}; JSON contrato={contrato(r['json'])}; stack trace expuesto={stack}"
        return ("PASA" if ok else "FALLA", obt, ev(r, ""))
    test("NG-11", cat, "JSON malformado devuelve error en el formato del contrato (sin HTML ni stack trace)",
         "400 {codigo,mensaje,detalle}", ng11, "Media")

    def ng12():
        r = http("POST", "/activos-fijos", raw=json.dumps(P(descripcion="Z" * 200000)))
        ok = r["status"] in (400, 413) and contrato(r["json"])
        obt = f"HTTP {r['status']} Content-Type={r['headers'].get('Content-Type','')}; JSON contrato={contrato(r['json'])}"
        return ("PASA" if ok else "FALLA", obt, ev(r))
    test("NG-12", cat, "Body de ~200 KB (supera el limite de 100 KB) se rechaza con 413/400 en formato del contrato",
         "413/400 {codigo,mensaje,detalle}", ng12, "Media")

    neg("NG-13", "Body JSON primitivo (\"texto\")", "400 en formato del contrato", raw='"texto"', cod=None, sev="Baja")
    neg("NG-14", "empresa_id inexistente (9999)", "400 REFERENCIA_INVALIDA", body=P(empresa_id=9999), cod="REFERENCIA_INVALIDA", sev="Alta")
    neg("NG-15", "empresa_id no numerico (\"abc\")", "400 (no 500)", body=P(empresa_id="abc"), cod="DATO_INVALIDO", sev="Alta")
    neg("NG-16", "empresa_id decimal (1.5)", "400 (no 500)", body=P(empresa_id=1.5), sev="Media")
    neg("NG-17", "empresa_id fuera de rango INTEGER (99999999999)", "400 (no 500)", body=P(empresa_id=99999999999), sev="Media")
    neg("NG-18", "empresa_id con inyeccion SQL (\"1; DROP TABLE x\")", "400 (no 500)", body=P(empresa_id="1; DROP TABLE ple.activo_fijo"), sev="Critica")
    neg("NG-19", "clase_activo_id inexistente (999)", "400 REFERENCIA_INVALIDA", body=P(clase_activo_id=999), cod="REFERENCIA_INVALIDA", sev="Alta")

    def ng20():
        sql("UPDATE ple.clase_activo SET activo=false WHERE codigo='OTR'")
        otr = val("SELECT clase_activo_id FROM ple.clase_activo WHERE codigo='OTR'")
        r = crear(clase_activo_id=int(otr), descripcion="Clase inactiva")
        sql("UPDATE ple.clase_activo SET activo=true WHERE codigo='OTR'")
        ok = r["status"] in (400, 409)
        return ("PASA" if ok else "FALLA", f"HTTP {r['status']} {(r['json'] or {}).get('codigo','')}",
                ev(r, "(clase OTR desactivada temporalmente; el catalogo /clases ya no la lista)"))
    test("NG-20", cat, "Alta con una clase desactivada (activo=false)", "400/409: la clase ya no esta vigente", ng20, "Media")

    neg("NG-21", "fecha_adquisicion en formato dd/mm/aaaa", "400 DATO_INVALIDO", body=P(fecha_adquisicion="01/11/2026"), cod="DATO_INVALIDO", sev="Alta")
    neg("NG-22", "fecha_adquisicion inexistente (2026-02-30)", "400 DATO_INVALIDO", body=P(fecha_adquisicion="2026-02-30"), cod="DATO_INVALIDO", sev="Alta")
    neg("NG-23", "fecha_adquisicion con mes 13", "400 DATO_INVALIDO", body=P(fecha_adquisicion="2026-13-01"), cod="DATO_INVALIDO")
    neg("NG-24", "fecha_adquisicion numerica (20261101)", "400 DATO_INVALIDO", body=P(fecha_adquisicion=20261101), cod="DATO_INVALIDO")
    neg("NG-25", "fecha_adquisicion con hora (2026-11-01T00:00:00)", "400 DATO_INVALIDO", body=P(fecha_adquisicion="2026-11-01T00:00:00"), cod="DATO_INVALIDO", sev="Baja")
    neg("NG-26", "fecha_adquisicion en el futuro (2030-01-01)", "Rechazar o advertir: un bien aun no adquirido no es activo fijo",
        body=P(fecha_adquisicion="2030-01-01"), exp=(400, 409), sev="Baja", bad="OBSERVACION")
    neg("NG-27", "costo_adquisicion = 0", "400 REGLA_INCUMPLIDA", body=P(costo_adquisicion="0"), cod="REGLA_INCUMPLIDA", sev="Alta")
    neg("NG-28", "costo_adquisicion negativo", "400 REGLA_INCUMPLIDA", body=P(costo_adquisicion="-100"), cod="REGLA_INCUMPLIDA", sev="Alta")
    neg("NG-29", "costo_adquisicion no numerico (\"abc\")", "400 DATO_INVALIDO", body=P(costo_adquisicion="abc"), cod="DATO_INVALIDO")
    neg("NG-30", "costo_adquisicion = \"NaN\"", "400: no es un importe valido", body=P(costo_adquisicion="NaN"), exp=(400,), sev="Alta")
    neg("NG-31", "costo_adquisicion = \"Infinity\"", "400 (no 500)", body=P(costo_adquisicion="Infinity"), sev="Media")
    neg("NG-32", "costo_adquisicion desbordado (1000000000000.00, 13 enteros)", "400 DATO_INVALIDO", body=P(costo_adquisicion="1000000000000.00"), cod="DATO_INVALIDO")
    neg("NG-33", "costo_adquisicion con 3 decimales (\"100.999\")", "400, o rechazo explicito; no redondear en silencio",
        body=P(costo_adquisicion="100.999"), exp=(400,), sev="Baja", bad="OBSERVACION")
    neg("NG-34", "valor_residual igual al costo", "400 REGLA_INCUMPLIDA", body=P(valor_residual="4500.00"), cod="REGLA_INCUMPLIDA", sev="Alta")
    neg("NG-35", "valor_residual mayor al costo", "400 REGLA_INCUMPLIDA", body=P(valor_residual="9000.00"), cod="REGLA_INCUMPLIDA", sev="Alta")
    neg("NG-36", "valor_residual negativo", "400 REGLA_INCUMPLIDA", body=P(valor_residual="-1"), cod="REGLA_INCUMPLIDA")
    neg("NG-37", "fecha_inicio_uso anterior a fecha_adquisicion", "400 REGLA_INCUMPLIDA", body=P(fecha_inicio_uso="2026-10-01"), cod="REGLA_INCUMPLIDA", sev="Alta")

    def ng38():
        r = crear(descripcion="QA vida util cero", vida_util_meses=0, fecha_inicio_uso="2026-11-01")
        if r["status"] == 201:
            st["vida0"] = r["json"]["activo_fijo_id"]
        ok = r["status"] == 400
        return ("PASA" if ok else "FALLA", f"HTTP {r['status']} {(r['json'] or {}).get('codigo','')}" + (f" (creado {r['json'].get('codigo_patrimonial')} con vida_util_meses=0)" if r["status"] == 201 else ""), ev(r))
    test("NG-38", cat, "vida_util_meses = 0", "400: la vida util debe ser mayor a 0", ng38, "Alta")
    neg("NG-39", "vida_util_meses negativo (-12)", "400: la vida util debe ser mayor a 0", body=P(vida_util_meses=-12), sev="Alta")
    neg("NG-40", "vida_util_meses fuera de rango SMALLINT (32768)", "400 DATO_INVALIDO", body=P(vida_util_meses=32768), cod="DATO_INVALIDO")
    neg("NG-41", "vida_util_meses decimal (12.5)", "400 DATO_INVALIDO", body=P(vida_util_meses=12.5), cod="DATO_INVALIDO", sev="Baja")
    neg("NG-42", "tasa_tributaria mayor a 100 (101)", "400 REGLA_INCUMPLIDA", body=P(tasa_tributaria=101), cod="REGLA_INCUMPLIDA")
    neg("NG-43", "tasa_tributaria negativa (-1)", "400 REGLA_INCUMPLIDA", body=P(tasa_tributaria=-1), cod="REGLA_INCUMPLIDA")
    neg("NG-44", "tasa_tributaria 90% en Edificios (maximo de la clase = 5%)",
        "400/409: no puede superar tasa_tributaria_max de la clase", body=P(clase_activo_id=2, tasa_tributaria=90, descripcion="Edificio tasa excedida"),
        exp=(400, 409), sev="Alta")
    neg("NG-45", "metodo_depreciacion inexistente ('Z')", "400 REFERENCIA_INVALIDA", body=P(metodo_depreciacion="Z"), cod="REFERENCIA_INVALIDA")
    neg("NG-46", "metodo_depreciacion de 2 caracteres ('12')", "400 DATO_INVALIDO", body=P(metodo_depreciacion="12"), cod="DATO_INVALIDO", sev="Baja")
    neg("NG-47", "tipo_activo_fijo inexistente ('7')", "400 REFERENCIA_INVALIDA", body=P(tipo_activo_fijo="7"), cod="REFERENCIA_INVALIDA", sev="Baja")
    neg("NG-48", "estado_activo_fijo inexistente ('5')", "400 REFERENCIA_INVALIDA", body=P(estado_activo_fijo="5"), cod="REFERENCIA_INVALIDA", sev="Baja")
    neg("NG-49", "proveedor_id inexistente", "400 REFERENCIA_INVALIDA", body=P(proveedor_id=9999), cod="REFERENCIA_INVALIDA")
    neg("NG-50", "proveedor_id de un tercero que NO es proveedor (es_proveedor=false)", "400/409",
        body=P(proveedor_id=ids["noprov"], descripcion="Proveedor invalido"), exp=(400, 409), sev="Media")
    neg("NG-51", "area_id inexistente", "400 REFERENCIA_INVALIDA", body=P(area_id=9999), cod="REFERENCIA_INVALIDA")
    neg("NG-52", "area_id perteneciente a OTRA empresa", "400/409: el area debe ser de la misma empresa",
        body=P(area_id=ids["area2"], descripcion="Area de otra empresa"), exp=(400, 409), sev="Alta")
    neg("NG-53", "ubicacion_id perteneciente a OTRA empresa", "400/409: la ubicacion debe ser de la misma empresa",
        body=P(ubicacion_id=ids["ubic2"], descripcion="Ubicacion de otra empresa"), exp=(400, 409), sev="Alta")
    neg("NG-54", "custodio_id (trabajador) perteneciente a OTRA empresa", "400/409: el custodio debe ser de la misma empresa",
        body=P(custodio_id=ids["trab2"], descripcion="Custodio de otra empresa"), exp=(400, 409), sev="Alta")
    neg("NG-55", "descripcion de 201 caracteres", "400 DATO_INVALIDO", body=P(descripcion="D" * 201), cod="DATO_INVALIDO")
    neg("NG-56", "descripcion compuesta solo por espacios", "400: descripcion obligatoria", body=P(descripcion="     "), sev="Media")
    neg("NG-57", "descripcion enviada como numero (123)", "400: se esperaba texto", body=P(descripcion=123), sev="Baja", bad="OBSERVACION")
    neg("NG-58", "descripcion enviada como objeto {}", "400 DATO_INVALIDO", body=P(descripcion={"a": 1}), cod="DATO_INVALIDO")
    neg("NG-59", "marca de 61 caracteres", "400 DATO_INVALIDO", body=P(marca="M" * 61), cod="DATO_INVALIDO", sev="Baja")
    neg("NG-60", "descripcion con caracter NUL (\\u0000)", "400 (no 500)", body=P(descripcion="a\u0000b"), sev="Media")
    neg("NG-61", "descripcion sin espacios al inicio/fin (\"  Laptop  \")", "Se guarda sin espacios sobrantes (trim)",
        body=P(descripcion="  Laptop con espacios  "), exp=(400,), sev="Baja", bad="OBSERVACION")

    def ng62():
        r1 = crear(descripcion="Serie dup A", serie_placa="PLACA-DUP-1")
        r2 = crear(descripcion="Serie dup B", serie_placa="PLACA-DUP-1")
        ok = r2["status"] in (400, 409)
        return ("PASA" if ok else "OBSERVACION", f"1er alta {r1['status']}, 2do alta con la MISMA serie/placa => {r2['status']}", ev(r2))
    test("NG-62", cat, "Dos activos con la misma serie_placa", "409 DUPLICADO (una placa/serie identifica un unico bien)", ng62, "Media")

    def ng63():
        b = P(descripcion="Reenvio identico", serie_placa="RE-1")
        r1 = http("POST", "/activos-fijos", body=b)
        r2 = http("POST", "/activos-fijos", body=b)
        ok = r2["status"] in (400, 409)
        return ("PASA" if ok else "OBSERVACION",
                f"mismo payload enviado 2 veces => {r1['status']} ({r1['json'].get('codigo_patrimonial')}) y {r2['status']} ({(r2['json'] or {}).get('codigo_patrimonial')})", ev(r2))
    test("NG-63", cat, "Reenvio del mismo POST (doble clic / reintento de red)", "Mecanismo de idempotencia o deteccion de duplicado", ng63, "Media")

    def ng64():
        antes = val("SELECT count(*) FROM ple.activo_fijo WHERE empresa_id=1")
        mx = val("SELECT max(substring(codigo_patrimonial FROM 4)::int) FROM ple.activo_fijo WHERE empresa_id=1")
        r = crear(descripcion="Tras errores")
        c = (r["json"] or {}).get("codigo_patrimonial")
        esp = f"AF-{int(mx)+1:04d}"
        return ("PASA" if c == esp else "FALLA", f"codigo={c} (esperado {esp}); activos previos empresa 1: {antes}", ev(r))
    test("NG-64", cat, "Los intentos fallidos no consumen correlativo (sin huecos tras ~60 rechazos)", "siguiente codigo = max+1", ng64, "Alta")

    # ======================================================================= 6. GET por id
    cat = "6. GET /activos-fijos/:id"

    def g01():
        r = http("GET", f"/activos-fijos/{st['a1']}")
        j = r["json"] or {}
        return ("PASA" if r["status"] == 200 and j.get("codigo_patrimonial") == "AF-0001" else "FALLA", f"HTTP {r['status']} {j.get('codigo_patrimonial')}", ev(r))
    test("GI-01", cat, "Obtiene un activo existente", "200 con AF-0001", g01, "Alta")

    def g02():
        r = http("GET", "/activos-fijos/999999")
        ok = r["status"] == 404 and (r["json"] or {}).get("codigo") == "NO_ENCONTRADO"
        return ("PASA" if ok else "FALLA", f"HTTP {r['status']} {snip(r,90)}", ev(r))
    test("GI-02", cat, "Id inexistente devuelve 404 NO_ENCONTRADO", "404 {codigo:NO_ENCONTRADO}", g02, "Alta")

    def g03():
        out = []
        for i in ("abc", "1abc", "%20"):
            r = http("GET", f"/activos-fijos/{i}")
            out.append((i, r["status"], contrato(r["json"])))
        ok = all(s == 400 and c for _, s, c in out)
        return ("PASA" if ok else "FALLA", "; ".join(f"{i}=>{s}" for i, s, _ in out), "GET /activos-fijos/{abc|1abc|%20}")
    test("GI-03", cat, "Id no numerico (abc, 1abc, espacio) devuelve 400 en formato del contrato", "400", g03, "Media")

    def g04():
        out = {}
        for i in ("1.5", "1e2", "0x10"):
            r = http("GET", f"/activos-fijos/{i}")
            out[i] = (r["status"], (r["json"] or {}).get("codigo_patrimonial"))
        ok = all(v[0] in (400, 404) for v in out.values())
        return ("PASA" if ok else "FALLA", f"{out}", "GET /activos-fijos/1.5, /1e2, /0x10 (existen AF con id 1 y 16..)")
    test("GI-04", cat, "Id decimal/cientifico/hex (1.5, 1e2, 0x10) no se interpreta como otro id", "400 o 404; nunca devolver el activo 1", g04, "Media")

    def g05():
        out = {}
        for i in ("0", "-1", "99999999999", "9999999999999999999999"):
            r = http("GET", f"/activos-fijos/{i}")
            out[i] = r["status"]
        ok = all(v in (400, 404) for v in out.values())
        return ("PASA" if ok else "FALLA", f"{out}", "ids 0, -1, 99999999999 (fuera de INTEGER), 9999999999999999999999")
    test("GI-05", cat, "Ids limite (0, negativo, fuera de rango INTEGER, enorme) responden 400/404 y nunca 500", "400/404", g05, "Alta")

    def g06():
        r = http("GET", "/activos-fijos/1%20OR%201=1")
        return ("PASA" if r["status"] in (400, 404) else "FALLA", f"HTTP {r['status']}", ev(r))
    test("GI-06", cat, "Inyeccion SQL en el id (1 OR 1=1)", "400/404", g06, "Critica")

    # ======================================================================= 7. Listado y paginacion
    cat = "3. GET /activos-fijos (listado)"
    total_bd = int(val("SELECT count(*) FROM ple.activo_fijo"))

    def l02():
        r = http("GET", "/activos-fijos")
        j = r["json"]
        ok = r["status"] == 200 and j["page"] == 1 and j["limit"] == 50 and j["total"] == total_bd and len(j["data"]) == min(50, total_bd)
        return ("PASA" if ok else "FALLA", f"page={j['page']} limit={j['limit']} total={j['total']} filas={len(j['data'])}", ev(r))
    test("LI-02", cat, "Sin parametros usa page=1 y limit=50", "page 1, limit 50, total coincide con BD", l02, "Alta")

    def l03():
        a = http("GET", "/activos-fijos?page=1&limit=3")["json"]
        b = http("GET", "/activos-fijos?page=2&limit=3")["json"]
        ia, ib = [x["activo_fijo_id"] for x in a["data"]], [x["activo_fijo_id"] for x in b["data"]]
        ok = len(ia) == 3 and len(ib) == 3 and not set(ia) & set(ib) and ia + ib == sorted(ia + ib)
        return ("PASA" if ok else "FALLA", f"pag1={ia} pag2={ib}", "GET ?page=1&limit=3 y ?page=2&limit=3")
    test("LI-03", cat, "Paginas 1 y 2 con limit=3 no se solapan y respetan el orden por id", "6 ids distintos ascendentes", l03, "Alta")

    def l04():
        r = http("GET", "/activos-fijos?limit=101")
        r2 = http("GET", "/activos-fijos?limit=100")
        ok = r["json"]["limit"] == 100 and r2["json"]["limit"] == 100 and len(r["json"]["data"]) <= 100
        return ("PASA" if ok else "FALLA", f"limit=101 => {r['json']['limit']}; limit=100 => {r2['json']['limit']}", ev(r))
    test("LI-04", cat, "limit mayor a 100 se limita a 100", "limit devuelto = 100", l04, "Media")

    def l05():
        out = {}
        for q in ("page=0", "page=-1", "page=abc", "page=1.5", "page=1e2", "page=01", "page=%201", "limit=0", "limit=-5", "limit=abc", "limit=1.5"):
            r = http("GET", "/activos-fijos?" + q)
            out[q] = (r["status"], contrato(r["json"]))
        ok = all(v == (400, True) for v in out.values())
        return ("PASA" if ok else "FALLA", "; ".join(f"{k}=>{v[0]}" for k, v in out.items()), "11 combinaciones de page/limit invalidos")
    test("LI-05", cat, "page/limit invalidos (0, negativo, texto, decimal, notacion cientifica, ceros a la izquierda) => 400", "400 en formato del contrato en los 11 casos", l05, "Alta")

    def l06():
        r = http("GET", "/activos-fijos?page=1&limit=")
        r2 = http("GET", "/activos-fijos?page=&limit=2")
        ok = r["status"] == 200 and r["json"]["limit"] == 50 and r2["status"] == 200 and r2["json"]["page"] == 1
        return ("PASA" if ok else "FALLA", f"limit vacio=>{r['json']['limit'] if r['json'] else r['status']}; page vacio=>{r2['json']['page'] if r2['json'] else r2['status']}", ev(r2))
    test("LI-06", cat, "Parametros vacios (page=, limit=) usan los valores por defecto", "200 con defaults", l06, "Baja")

    def l07():
        r = http("GET", "/activos-fijos?page=9999&limit=50")
        j = r["json"]
        return ("PASA" if r["status"] == 200 and j["data"] == [] and j["total"] == total_bd else "FALLA", f"HTTP {r['status']} filas={len(j['data'])} total={j['total']}", ev(r))
    test("LI-07", cat, "Pagina mas alla de la ultima devuelve data vacio conservando total", "200, data [], total correcto", l07, "Media")

    def l08():
        vistos, p = [], 1
        while True:
            j = http("GET", f"/activos-fijos?page={p}&limit=7")["json"]
            if not j["data"]:
                break
            vistos += [x["activo_fijo_id"] for x in j["data"]]
            p += 1
        ok = len(vistos) == len(set(vistos)) == total_bd
        return ("PASA" if ok else "FALLA", f"recorridas {p-1} paginas: {len(vistos)} filas, {len(set(vistos))} unicas, total BD {total_bd}", "recorrido completo con limit=7")
    test("LI-08", cat, "Recorrer todas las paginas devuelve exactamente todos los registros sin duplicados", "N filas unicas = total", l08, "Alta")

    def l09():
        out = {}
        for q in ("page=99999999999999999999", "page=9223372036854775807", "page=1&page=2", "limit=1&limit=2"):
            r = http("GET", "/activos-fijos?" + q)
            out[q] = r["status"]
        ok = all(v in (200, 400) for v in out.values())
        return ("PASA" if ok else "FALLA", str(out), "page desbordado y parametros repetidos")
    test("LI-09", cat, "Page desbordado (>BIGINT) y parametros repetidos no producen 500", "200/400", l09, "Alta")

    def l10():
        r = http("GET", "/activos-fijos?limit=100")
        pat = {"costo_adquisicion": r"^\d+\.\d{2}$", "valor_residual": r"^\d+\.\d{2}$", "fecha_adquisicion": r"^\d{4}-\d{2}-\d{2}$",
               "fecha_registro": r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(\.\d+)?$"}
        malos = []
        for x in r["json"]["data"]:
            for k, rx in pat.items():
                if not isinstance(x[k], str) or not re.match(rx, x[k]):
                    malos.append((x["activo_fijo_id"], k, x[k]))
            for k in ("activo_fijo_id", "empresa_id", "clase_activo_id"):
                if not isinstance(x[k], int):
                    malos.append((x["activo_fijo_id"], k, x[k]))
        return ("PASA" if not malos else "FALLA", f"{len(r['json']['data'])} filas revisadas; incumplimientos={malos[:3]}", ev(r))
    test("LI-10", cat, "Formato: importes como texto con 2 decimales, fechas AAAA-MM-DD, ids enteros", "segun README", l10, "Media")

    def l11():
        r = http("GET", "/activos-fijos?empresa_id=" + str(ids["emp2"]) + "&limit=100")
        emps = sorted(set(x["empresa_id"] for x in r["json"]["data"]))
        r1 = http("GET", "/activos-fijos?empresa_id=1&limit=100")
        emps1 = sorted(set(x["empresa_id"] for x in r1["json"]["data"]))
        ok = emps == [ids["emp2"]] and emps1 == [1]
        return ("PASA" if ok else "FALLA", f"?empresa_id={ids['emp2']} devuelve activos de empresas {emps}; ?empresa_id=1 devuelve {emps1}",
                "GET /activos-fijos?empresa_id=N&limit=100 (el filtro se ignora; no existe aislamiento por empresa)")
    test("LI-11", cat, "El listado permite acotar por empresa (aislamiento multiempresa)", "solo activos de la empresa solicitada", l11, "Alta")

    def l12():
        r = http("GET", f"/activos-fijos/{val(f'SELECT activo_fijo_id FROM ple.activo_fijo WHERE empresa_id={ids[chr(101)+chr(109)+chr(112)+chr(50)]} LIMIT 1')}")
        return ("OBSERVACION" if r["status"] == 200 else "PASA",
                f"un cliente sin identificarse lee activos de la empresa {r['json'].get('empresa_id')} por id (HTTP {r['status']})", ev(r))
    test("LI-12", cat, "GET /:id valida que el activo pertenezca a la empresa del solicitante", "403/404 si es de otra empresa", l12, "Alta")

    # ======================================================================= 8. HTTP / contrato / seguridad
    cat = "7. Contrato HTTP y seguridad"

    def h01_():
        out = {}
        for m, p in (("PUT", "/activos-fijos/1"), ("PATCH", "/activos-fijos/1"), ("DELETE", "/activos-fijos/1"), ("POST", "/activos-fijos/1")):
            r = http(m, p, body={})
            out[f"{m} {p}"] = (r["status"], contrato(r["json"]))
        ok = all(s in (404, 405) and c for s, c in out.values())
        return ("PASA" if ok else "FALLA", "; ".join(f"{k}=>{v[0]}" for k, v in out.items()), "metodos no implementados")
    test("HT-01", cat, "Metodos no implementados (PUT/PATCH/DELETE/POST a /:id) responden 404/405 en formato del contrato", "404/405", h01_, "Media")

    def h02_():
        r = http("GET", "/ruta-que-no-existe")
        ok = r["status"] == 404 and contrato(r["json"]) and r["json"]["codigo"] == "NO_ENCONTRADO"
        return ("PASA" if ok else "FALLA", f"HTTP {r['status']} {snip(r,100)}", ev(r))
    test("HT-02", cat, "Ruta inexistente responde 404 NO_ENCONTRADO", "404", h02_, "Baja")

    def h03_():
        r = http("GET", "/activos-fijos/")
        r2 = http("GET", "/Activos-Fijos")
        return ("PASA" if r["status"] == 200 else "FALLA", f"con '/' final => {r['status']}; con mayusculas => {r2['status']}", ev(r))
    test("HT-03", cat, "Barra final aceptada; rutas distinguen mayusculas", "200 / 404", h03_, "Baja")

    def h04_():
        r = http("OPTIONS", "/activos-fijos", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"})
        acao = r["headers"].get("Access-Control-Allow-Origin")
        return ("OBSERVACION" if acao == "*" else "PASA", f"HTTP {r['status']}; Access-Control-Allow-Origin={acao}", ev(r))
    test("HT-04", cat, "CORS restringido a los origenes del frontend", "Allow-Origin solo para dominios autorizados", h04_, "Media")

    def h05_():
        r = http("GET", "/health")
        h = {k.lower(): v for k, v in r["headers"].items()}
        faltan = [x for x in ("x-content-type-options", "strict-transport-security", "x-frame-options") if x not in h]
        exp = "x-powered-by" in h
        return ("OBSERVACION" if (faltan or exp) else "PASA", f"X-Powered-By expuesto={exp}; cabeceras de seguridad ausentes={faltan}", ev(r))
    test("HT-05", cat, "Cabeceras de seguridad HTTP (helmet) y sin X-Powered-By", "presentes / ocultas", h05_, "Baja")

    def h06_():
        r = http("GET", "/activos-fijos?limit=1")
        r2 = http("POST", "/activos-fijos", body=P(descripcion="Sin autenticacion", serie_placa="NOAUTH"))
        ok = r["status"] in (401, 403) and r2["status"] in (401, 403)
        return ("PASA" if ok else "OBSERVACION", f"GET sin credenciales => {r['status']}; POST sin credenciales => {r2['status']}", ev(r2))
    test("HT-06", cat, "Los endpoints exigen autenticacion/autorizacion", "401/403 sin credenciales", h06_, "Alta")

    def h07_():
        r = http("POST", "/activos-fijos", body=P(clase_activo_id=999))
        t = r["text"]
        filtra = [x for x in ("fk_af_", "ck_af_", "ple.", "constraint") if x in t]
        r2 = http("POST", "/activos-fijos", body=P(costo_adquisicion="0"))
        filtra2 = [x for x in ("fk_af_", "ck_af_") if x in r2["text"]]
        return ("OBSERVACION" if (filtra or filtra2) else "PASA",
                f"nombres internos expuestos al cliente: {sorted(set(filtra+filtra2))}",
                f"{ev(r)} || {ev(r2)}")
    test("HT-07", cat, "Los errores no revelan nombres internos de restricciones/tablas de la BD", "mensajes funcionales sin detalle de esquema", h07_, "Baja")

    def h08_():
        n = val("SELECT count(*) FROM ple.auditoria_activo WHERE tabla='activo_fijo' AND operacion='I'")
        u = val("SELECT usuario FROM ple.auditoria_activo WHERE tabla='activo_fijo' AND operacion='I' ORDER BY auditoria_id LIMIT 1")
        d = val("SELECT count(DISTINCT usuario) FROM ple.auditoria_activo")
        return ("PASA" if u not in ("postgres", "") else "FALLA", f"usuario registrado en auditoria = '{u}' en {n} altas ({d} usuario(s) distinto(s))",
                "SELECT usuario FROM ple.auditoria_activo ... => la API no envia app.usuario")
    test("HT-08", cat, "La auditoria registra al usuario de la aplicacion que hizo el cambio (no la cuenta de BD)", "usuario real (app.usuario)", h08_, "Alta")

    # ======================================================================= 9. Integracion BD / depreciacion
    cat = "8. Integracion API -> BD -> depreciacion"

    def d01():
        rc, out, err = sql("DELETE FROM ple.auditoria_activo WHERE tabla='activo_fijo'")
        rc2, out2, err2 = sql("UPDATE ple.auditoria_activo SET usuario='x' WHERE auditoria_id=1")
        ok = rc != 0 and rc2 != 0 and "no se puede modificar" in (err + err2)
        return ("PASA" if ok else "FALLA", f"DELETE: {err[:70]} | UPDATE: {err2[:70]}", "DELETE/UPDATE sobre ple.auditoria_activo")
    test("DB-01", cat, "El historial de auditoria es inmutable (UPDATE y DELETE rechazados)", "ERROR del trigger", d01, "Alta")

    def d02():
        rc, out, err = sql("""INSERT INTO ple.movimiento_activo(activo_fijo_id,tipo_movimiento,fecha,motivo,estado,registrado_por,aprobado_por,fecha_aprobacion)
                              VALUES (1,'BA','2026-11-10','prueba','A','qa1','qa2',now())""")
        return ("PASA" if rc != 0 and "alta aprobada" in err else "FALLA", err[:140] or out, "INSERT movimiento BA sobre activo con situacion P")
    test("DB-02", cat, "Un activo recien creado por la API (situacion P) no admite movimientos hasta aprobar el alta", "ERROR: aun no tiene el alta aprobada", d02, "Alta")

    def d03():
        r = crear(descripcion="Flujo depreciacion", clase_activo_id=6, costo_adquisicion="4800.00", vida_util_meses=60,
                  fecha_inicio_uso="2026-11-01")
        aid = r["json"]["activo_fijo_id"]
        st["flujo"] = aid
        rc, out, err = sql(f"""INSERT INTO ple.movimiento_activo(activo_fijo_id,tipo_movimiento,fecha,estado,registrado_por,aprobado_por,fecha_aprobacion)
                               VALUES ({aid},'AL','2026-11-01','A','qa_registra','qa_aprueba',now())""")
        sit = val(f"SELECT situacion FROM ple.activo_fijo WHERE activo_fijo_id={aid}")
        rc2, out2, err2 = sql(f"SELECT dep_contable, dep_tributaria FROM ple.fn_calcular_depreciacion(1,'202611',true) WHERE activo_fijo_id={aid}")
        ok = rc == 0 and sit == "A" and out2 == "80.00|100.00"
        return ("PASA" if ok else "FALLA", f"situacion tras aprobar alta={sit}; depreciacion nov-2026 (contable|tributaria)={out2} {err2[:80]}",
                "4800.00 / 60 meses = 80.00 contable; 4800 x 25% / 12 = 100.00 tributaria")
    test("DB-03", cat, "Flujo completo: alta por API -> aprobacion de alta -> calculo de depreciacion mensual", "situacion A; contable 80.00; tributaria 100.00", d03, "Critica")

    def d04():
        v0 = st.get("vida0")
        if not v0:
            return ("PASA", "No aplica: la API rechazo vida_util_meses=0 (NG-38)", "")
        sql(f"""INSERT INTO ple.movimiento_activo(activo_fijo_id,tipo_movimiento,fecha,estado,registrado_por,aprobado_por,fecha_aprobacion)
                VALUES ({v0},'AL','2026-11-01','A','qa_registra','qa_aprueba',now())""")
        rc, out, err = sql("SELECT count(*) FROM ple.fn_calcular_depreciacion(1,'202611',true)")
        buenos = val("SELECT count(*) FROM ple.activo_fijo WHERE empresa_id=1 AND situacion='A'")
        return ("FALLA" if rc != 0 else "PASA",
                f"con 1 activo de vida_util=0 aprobado, el calculo de TODA la empresa falla: '{err[:90]}' (activos en uso: {buenos})",
                "SELECT * FROM fn_calcular_depreciacion(1,'202611',true) => division by zero")
    test("DB-04", cat, "Un activo con vida_util_meses=0 aceptado por la API NO debe romper la depreciacion mensual de toda la empresa",
         "El calculo se ejecuta para todos los activos", d04, "Critica")

    def d05():
        r1 = sql("SELECT 1")
        out = subprocess.run("psql -U postgres -d ple_sunat -q < /home/claude/qa/MODULO_ACTIVOS_FIJOS_FINANCIEROS-main/backend/sql/datos_prueba.sql 2>&1 | grep -i error | head -2; "
                             "psql -U postgres -d ple_sunat -At -c \"select (select count(*) from ple.area where empresa_id=1),(select count(*) from ple.ubicacion where empresa_id=1),(select count(*) from ple.trabajador where empresa_id=1),(select count(*) from ple.tercero where numero_documento='20987654321')\"",
                             shell=True, env=PGENV, capture_output=True, text=True).stdout.strip()
        return ("PASA" if out == "3|3|3|1" else "FALLA", f"area|ubic|trab|prov tras re-ejecutar datos_prueba.sql = {out}", "datos_prueba.sql ejecutado de nuevo")
    test("DB-05", cat, "datos_prueba.sql es idempotente (re-ejecutarlo no duplica registros)", "3|3|3|1", d05, "Baja")

    def d06():
        a = crear(descripcion="Para borrado fisico")
        cod, aid = a["json"]["codigo_patrimonial"], a["json"]["activo_fijo_id"]
        rc, _, err = sql(f"DELETE FROM ple.activo_fijo WHERE activo_fijo_id={aid}")
        r = crear(descripcion="Tras borrado fisico")
        c = (r["json"] or {}).get("codigo_patrimonial")
        return ("OBSERVACION" if (rc == 0 and c == cod) else "PASA", f"se borro {cod} (rc={rc}) y el siguiente alta recibio {c}", "DELETE fisico por SQL + POST")
    test("DB-06", cat, "Tras un borrado fisico, el correlativo no reutiliza un codigo patrimonial ya emitido", "codigo nuevo distinto del borrado", d06, "Baja")

    # ======================================================================= 10. Rendimiento
    cat = "9. Rendimiento"
    val(f"""INSERT INTO ple.activo_fijo(empresa_id,codigo_patrimonial,descripcion,clase_activo_id,fecha_adquisicion,costo_adquisicion)
            SELECT {ids['emp2']},'BULK-'||g,'Activo masivo '||g,6,'2026-01-01',1000+g FROM generate_series(1,5000) g""")
    tot = val("SELECT count(*) FROM ple.activo_fijo")

    def pf01():
        ts = [http("GET", "/activos-fijos?limit=100&page=" + str(p))["ms"] for p in (1, 10, 25, 40, 50) * 2]
        avg, mx = sum(ts) / len(ts), max(ts)
        return ("PASA" if mx < 500 else "OBSERVACION", f"{tot} registros; 10 consultas limit=100 (paginas 1..50): promedio {avg:.0f} ms, maximo {mx:.0f} ms", "")
    test("PF-01", cat, "Listado paginado con ~5,000 registros", "< 500 ms por consulta", pf01, "Media")

    def pf02():
        with cf.ThreadPoolExecutor(max_workers=40) as ex:
            rs = list(ex.map(lambda i: http("GET", "/activos-fijos?limit=100&page=" + str(i % 20 + 1)), range(100)))
        malos = [x["status"] for x in rs if x["status"] != 200]
        mx = max(x["ms"] for x in rs)
        return ("PASA" if not malos and mx < 3000 else "FALLA", f"100 GET con 40 hilos: no-200={len(malos)}; maximo {mx:.0f} ms", "")
    test("PF-02", cat, "100 lecturas concurrentes (40 hilos) sin errores", "100 x 200, max < 3 s", pf02, "Media")

    def pf03():
        ts = []
        for i in range(25):
            r = crear(empresa_id=ids["emp3"], descripcion=f"Perf {i}")
            ts.append(r["ms"])
        avg = sum(ts) / len(ts)
        return ("PASA" if avg < 300 else "OBSERVACION", f"25 altas secuenciales: promedio {avg:.0f} ms, maximo {max(ts):.0f} ms", "")
    test("PF-03", cat, "Altas secuenciales", "promedio < 300 ms", pf03, "Media")
    sql("DELETE FROM ple.activo_fijo WHERE codigo_patrimonial LIKE 'BULK-%'")

    # ======================================================================= 11. Resiliencia (BD caida)
    cat = "10. Resiliencia"
    BACK = "/home/claude/qa/MODULO_ACTIVOS_FIJOS_FINANCIEROS-main/backend"

    def api_viva():
        return http("GET", "/health")["status"] != 0

    def arrancar_api():
        subprocess.Popen(["setsid", "node", "dist/main"], cwd=BACK, stdout=open("/tmp/api2.log", "w"), stderr=subprocess.STDOUT)
        for _ in range(15):
            time.sleep(1)
            if api_viva():
                return True
        return False

    subprocess.run(["pg_ctlcluster", "16", "main", "stop", "-m", "fast"], capture_output=True)
    time.sleep(2.5)

    def rs01():
        r = http("GET", "/health")
        crash = ""
        try:
            log = open("/tmp/api.log").read()
            m = re.search(r"Unhandled 'error' event[\s\S]{0,200}?error: ([^\n]+)", log)
            crash = m.group(1) if m else ""
        except Exception:
            pass
        ok = r["status"] != 0
        return ("PASA" if ok else "FALLA",
                f"tras detener PostgreSQL la API {'sigue viva (HTTP ' + str(r['status']) + ')' if ok else 'TERMINO: conexion rechazada'}" + (f"; log del proceso: \"Unhandled 'error' event: {crash}\"" if crash and not ok else ""),
                "GET /health tras 'pg_ctlcluster stop' => " + str(r["status"]) + " " + snip(r, 80))
    test("RS-01", cat, "Si PostgreSQL se detiene o cierra conexiones, el proceso de la API sigue vivo", "la API permanece activa y responde 503", rs01, "Critica")

    if not api_viva():
        arrancar_api()   # se reinicia la API (con la BD aun caida) para seguir probando el resto

    def rs02():
        r = http("GET", "/health")
        ok = r["status"] == 503 and (r["json"] or {}).get("codigo") == "BD_NO_DISPONIBLE"
        det = json.dumps((r["json"] or {}).get("detalle"))
        return ("PASA" if ok else "FALLA", f"HTTP {r['status']} {(r['json'] or {}).get('codigo','')}; detalle: {det[:70]}", ev(r))
    test("RS-02", cat, "Health con la BD caida responde 503 BD_NO_DISPONIBLE", "503 {codigo:BD_NO_DISPONIBLE}", rs02, "Alta")

    def rs03():
        r = http("GET", "/activos-fijos")
        r2 = http("POST", "/activos-fijos", body=P(descripcion="BD caida"))
        ok = r["status"] in (500, 503) and contrato(r["json"]) and r2["status"] in (500, 503) and contrato(r2["json"])
        stack = bool(re.search(r"\bat .*:\d+:\d+", r["text"] + r2["text"]))
        return ("PASA" if ok and not stack else "FALLA", f"GET => {r['status']} {(r['json'] or {}).get('codigo','')}; POST => {r2['status']} {(r2['json'] or {}).get('codigo','')}; stack trace={stack}", ev(r))
    test("RS-03", cat, "Con la BD caida, listado y alta responden un error controlado en formato del contrato", "5xx {codigo,mensaje,detalle} sin stack trace", rs03, "Media")

    def rs04():
        r = http("GET", "/activos-fijos")
        return ("OBSERVACION" if r["status"] == 500 else "PASA", f"HTTP {r['status']} {(r['json'] or {}).get('codigo','')}: indisponibilidad de la BD informada como 500 ERROR_INTERNO y no como 503", ev(r))
    test("RS-04", cat, "La indisponibilidad de la BD en endpoints de negocio se informa como 503 (igual que /health)", "503", rs04, "Baja")

    subprocess.run(["pg_ctlcluster", "16", "main", "start"], capture_output=True)
    time.sleep(4)

    def rs05():
        ok = False
        for _ in range(10):
            r = http("GET", "/health")
            if r["status"] == 200:
                ok = True
                break
            time.sleep(1)
        r2 = http("GET", "/activos-fijos?limit=1")
        return ("PASA" if ok and r2["status"] == 200 else "FALLA", f"al volver la BD: health={r['status']}, listado={r2['status']}", ev(r2))
    test("RS-05", cat, "Al volver la BD, la API (ya iniciada) atiende de nuevo sin intervencion", "200", rs05, "Alta")

    # ======================================================================= Chequeos globales
    cat = "7. Contrato HTTP y seguridad"
    errs = [x for x in ALL if x["status"] >= 400 and not x["tid"].startswith("RS-")]

    def gl1():
        malos = [x for x in errs if not contrato(x["json"])]
        ids_ = sorted(set(x["tid"] for x in malos))
        return ("PASA" if not malos else "FALLA", f"{len(errs)} respuestas de error revisadas; {len(malos)} NO cumplen {{codigo,mensaje,detalle}} (pruebas: {', '.join(ids_)})", "revision global de todas las respuestas 4xx")
    test("HT-09", cat, "TODAS las respuestas de error cumplen el contrato {codigo,mensaje,detalle}", "100% conformes", gl1, "Media")

    def gl2():
        c5 = [x for x in ALL if x["status"] >= 500 and not x["tid"].startswith("RS-")]
        return ("PASA" if not c5 else "FALLA", f"{len(ALL)} peticiones ejecutadas; respuestas 5xx fuera de la prueba de BD caida: {len(c5)} " + str(sorted(set(x['tid'] for x in c5))), "")
    test("HT-10", cat, "Ninguna entrada de usuario provoca un 500 (el README solo promete 400/404/409)", "0 respuestas 5xx", gl2, "Alta")

    # ----------------------------------------------------------------------------- salida
    resumen = {}
    for x in R:
        resumen[x["estado"]] = resumen.get(x["estado"], 0) + 1
    meta = dict(fecha=time.strftime("%Y-%m-%d %H:%M:%S"), peticiones_http=len(ALL), total_pruebas=len(R), resumen=resumen)
    with open("/home/claude/qa/resultados.json", "w") as f:
        json.dump(dict(meta=meta, resultados=R), f, ensure_ascii=False, indent=1)
    print("\n== RESUMEN ==", meta)


if __name__ == "__main__":
    main()
