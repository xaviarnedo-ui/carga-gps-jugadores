"""Hoja PDF de objetivos de una sesión para llevar al entrenamiento (A4 apaisado).

Objetivo de cada jugador por métrica + zona verde (C.TOLERANCIA), agrupado por posición; quien no tiene
objetivo (lesión, rehab, descanso) va aparte. HTML → PDF con Chrome headless.

Con `compensar=SXX` (sesión anterior) añade a cada jugador lo que le faltó en ella: en cada métrica
que quedó por debajo de la zona verde, extra = objetivo − real. No se compensa a quien tiene
objetivo individual de readaptación (su plan manda) ni la métrica cuyo ACWR está en rojo (>1,5;
PL para distancia/HMLD/ACC/DEC).

Con `bloque={dorsal: {métrica: extra}}` (gps.py objetivos … --bloque 2=hsr:150,sprint:4) se suma un
extra decidido por el preparador (p. ej. no titulares con ACWR de HSR/sprints < 0,8) y se anota en la fila.
"""
import datetime as dt
import os
import subprocess
import tempfile

import openpyxl

from . import carga_ac
from . import config as C
from . import estados as E
from . import sesion
from .xlsx import fecha_hoja, filas_jugadores, microciclos_existentes, num, semaforo

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
SALIDA = os.path.join(C.GPS_DIR, "Informes", "Objetivos")
DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
POS = [("D", "Defensas"), ("M", "Medios"), ("DL", "Delanteros")]
COLS = [("distancia", "Distancia", "m", 0), ("hmld", "HMLD", "m", 0), ("hsr", "HSR", "m", 0),
        ("sprint", "Sprints", "", 1), ("acc", "ACC", "", 1), ("dec", "DEC", "", 1)]
ESTADO_TXT = {C.LESION: "Lesión", C.REHAB: "Readaptación", C.DESCANSO: "Descanso"}


def _fmt(v, dec):
    if v is None:
        return "–"
    s = f"{v:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s[:-2] if dec and s.endswith(",0") else s


def _buscar(key):
    for n, ruta in sorted(microciclos_existentes().items()):
        wb = openpyxl.load_workbook(ruta)
        if f"{key}_GPS" in wb.sheetnames:
            return n, wb, wb[f"{key}_GPS"]
    raise ValueError(f"No encuentro la sesión {key}")


ACWR_MET = {"distancia": "pl", "hmld": "pl", "acc": "pl", "dec": "pl", "hsr": "hsr", "sprint": "sprint"}
ACWR_TXT = {"pl": "PL", "hsr": "HSR", "sprint": "Sprint"}


def _deficits(key_ant, fecha):
    """{dorsal: {métrica: extra}} de la sesión anterior y {dorsal: motivo} de quien no se compensa."""
    _, _, ws = _buscar(key_ant)
    filas, _ = filas_jugadores(ws)
    hist = carga_ac.historial()
    asof = fecha - dt.timedelta(1)
    est = E.cargar()
    extra, motivo = {}, {}
    for d, r in filas.items():
        obj = {k: num(ws.cell(r, C.SES_OBJ_COL[k]).value) for k, *_ in COLS}
        real = {k: num(ws.cell(r, C.SES_OBJ_COL[k] + 1).value) for k, *_ in COLS}
        if not any(v is not None for v in real.values()):
            continue
        falta = {k: obj[k] - real[k] for k, *_ in COLS
                 if obj[k] and real[k] is not None and semaforo(real[k], obj[k], k) == C.AZUL}
        if not falta:
            continue
        if E.objetivo_manual(key_ant, d, est):
            motivo[d] = "plan de readaptación: sin extra"
            continue
        rojos = {m for m in set(ACWR_MET.values()) if carga_ac.acwr(hist[m], d, asof)[0] > 1.5}
        quitadas = sorted({ACWR_TXT[ACWR_MET[k]] for k in falta if ACWR_MET[k] in rojos})
        falta = {k: v for k, v in falta.items() if ACWR_MET[k] not in rojos}
        if quitadas:
            motivo[d] = f"ACWR {'/'.join(quitadas)} >1,5: sin extra" + (" ahí" if falta else "")
        if falta:
            extra[d] = falta
    return extra, motivo


def generar(key, compensar=None, por_dorsal=True, sin_lesionados=False, bloque=None, nota_bloque=None,
            notas=None, partir=False):
    """partir: titulares (≥60' en el último partido) y suplentes por separado, cada grupo con su media
    (en el MD+1 se hace siempre)."""
    n, wb, ws = _buscar(key)
    if sesion.sin_objetivos(ws):
        raise ValueError(f"{key} es un entrenamiento sin objetivos: no hay hoja que generar")
    fecha = fecha_hoja(ws)
    tipo, dia = sesion.tipo_y_dia(ws)
    filas, media = filas_jugadores(ws)
    est = E.cargar()
    fuera = E.fuera_media(fecha, est)
    hojas_p = sorted((s for s in wb.sheetnames if C.SHEET_KEY_RE.match(s) and C.is_match_key(s[:-4])),
                     key=lambda s: fecha_hoja(wb[s]) or dt.date.max)
    partido = next((s for s in hojas_p if (fecha_hoja(wb[s]) or dt.date.max) >= fecha), hojas_p[-1] if hojas_p else None)
    rival = ""
    if partido:
        a1 = str(wb[partido].cell(1, 1).value or "")
        rival = a1.split("vs ", 1)[1].split("(")[0].strip() if "vs " in a1 else ""

    con, sin, readapt = {g: [] for g, _ in POS}, [], []
    fuera_hoja = {}
    for d, r in sorted(filas.items()):
        if sin_lesionados and E.vigente(est, d) in (C.REHAB, C.LESION):   # hoja solo del grupo
            fuera_hoja[d] = True
            continue
        nombre, grupo = ws.cell(r, 2).value, (ws.cell(r, 3).value or "").strip()
        obj = {k: num(ws.cell(r, C.SES_OBJ_COL[k]).value) for k, *_ in COLS}
        if any(v is not None for v in obj.values()) and E.vigente(est, d) == C.REHAB \
                and E.objetivo_manual(key, d, est):        # readaptación con objetivo propio: grupo aparte
            readapt.append((d, nombre, obj))
        elif any(v is not None for v in obj.values()):
            con.setdefault(grupo, []).append((d, nombre, obj))
        else:
            sin.append((d, nombre, ESTADO_TXT.get(E.vigente(est, d), "Sin objetivo")))
    con_obj = {d for g in con.values() for d, _, _ in g}   # (readaptación: ya va en su grupo)
    fuera = {d: v for d, v in fuera.items() if d in con_obj}   # solo quien sale con objetivo hoy
    med = {k: num(ws.cell(media, C.SES_OBJ_COL[k]).value) for k, *_ in COLS}
    extra, motivo = _deficits(compensar.upper(), fecha) if compensar else ({}, {})
    TXT = {"distancia": "m", "hmld": "m HMLD", "hsr": "m HSR", "sprint": "spr", "acc": "acc", "dec": "dec"}
    for d, mets in (bloque or {}).items():
        for k, v in mets.items():
            extra.setdefault(d, {})[k] = extra.get(d, {}).get(k, 0) + v
        txt = "Bloque ACWR: " + " · ".join(f"+{_fmt(v, 0)} {TXT[k]}" for k, v in mets.items())
        motivo[d] = f"{motivo[d]}; {txt}" if motivo.get(d) else txt
    for d, t in (notas or {}).items():   # notas a mano del preparador (p. ej. topes por ACWR)
        motivo[d] = f"{motivo[d]}; {t}" if motivo.get(d) else t
    if compensar or bloque:  # media equipo: objetivo + extra medio de los mismos jugadores que la media
        en_media = [(d, o) for g in con.values() for d, _, o in g if d not in fuera]
        for k, *_ in COLS:
            vals = [extra.get(d, {}).get(k, 0) for d, o in en_media if o[k] is not None]
            med[k] = (med[k], sum(vals) / len(vals)) if vals and med[k] is not None else med[k]

    def zona(v, k):
        tipo, t = C.TOLERANCIA.get(k, ("pct", 10))
        return (max(0, v - t), v + t) if tipo == "abs" else (v * (1 - t / 100), v * (1 + t / 100))

    def celda(v, dec, mas=None, k=None):
        if v is None:
            return '<td class="v">–</td>'
        if isinstance(v, tuple):  # media con compensación: (objetivo, extra medio)
            v, mas = v
            mas = mas if mas >= 0.05 else None
        if mas:
            return (f'<td class="v x"><b>{_fmt(v + mas, dec)}</b>'
                    f'<span>{_fmt(v, dec)} <i>+{_fmt(mas, dec)}</i></span></td>')
        lo, hi = zona(v, k)
        return (f'<td class="v"><b>{_fmt(v, dec)}</b>'
                f'<span>{_fmt(lo, dec)}–{_fmt(hi, dec)}</span></td>')

    def media_grupo(lista):
        """Media del objetivo (y del extra) de un grupo, sin los que están fuera de la media."""
        en = [(d, o) for d, _, o in lista if d not in fuera]
        out = {}
        for k, *_ in COLS:
            vals = [(o[k], extra.get(d, {}).get(k, 0)) for d, o in en if o[k] is not None]
            if not vals:
                out[k] = None
                continue
            m, x = sum(v for v, _ in vals) / len(vals), sum(e for _, e in vals) / len(vals)
            out[k] = (m, x) if (compensar or bloque) else m
        return out

    todos = sorted((x for g in con.values() for x in g), key=lambda x: x[0])
    # MD+1: titulares (solo objetivo de distancia y HMLD = recuperación) y suplentes por separado,
    # cada grupo con su media (decisión del preparador, 09/11/2026)
    partir_md1 = (dia == "MD+1" or partir) and por_dorsal
    if partir_md1 and dia == "MD+1":
        tit = [x for x in todos if x[2]["hsr"] is None]
        bloques = [("Titulares · recuperación (solo distancia y HMLD)", tit, "Media titulares"),
                   ("Suplentes · sesión completa", [x for x in todos if x not in tit], "Media suplentes")]
    elif partir_md1:
        # titulares / suplentes según los minutos del último partido (o el rol fijado a mano)
        from . import microciclo
        from .procesar import _ultimo_partido_antes
        ult = _ultimo_partido_antes(fecha)
        roles = microciclo.roles_md1(ult) if ult is not None else {}
        nom_p = ult.title[:-4] if ult is not None else "último partido"
        es_tit = lambda d: (E.rol_md1(key, d, est) or roles.get(d, "S")) == "T"
        tit = [x for x in todos if es_tit(x[0])]
        bloques = [(f"Titulares {nom_p} (≥60′)", tit, "Media titulares"),
                   ("Suplentes", [x for x in todos if x not in tit], "Media suplentes")]
    else:
        bloques = ([(None, todos, None)] if por_dorsal
                   else [(titulo, con.get(g), None) for g, titulo in POS])
    filas_html = []
    for titulo, lista, nom_media in bloques:
        if not lista:
            continue
        if titulo:
            filas_html.append(f'<tr class="grp"><td colspan="{len(COLS) + 3}">{titulo}</td></tr>')
        for d, nombre, obj in lista:
            tag = (' <em class="ro">readapt. · obj. individual</em>' if E.objetivo_manual(key, d, est)
                   else ' <em>fuera de media</em>' if d in fuera else "")
            filas_html.append(f'<tr><td class="d">{d}</td><td class="n">{nombre}{tag}</td>'
                              + "".join(celda(obj[k], dec, extra.get(d, {}).get(k), k) for k, _, _, dec in COLS)
                              + f'<td class="nt">{motivo.get(d, "")}</td></tr>')
        if nom_media:
            mg = media_grupo(lista)
            filas_html.append(f'<tr class="med"><td></td><td class="n">{nom_media}</td>'
                              + "".join(celda(mg[k], dec, None, k) for k, _, _, dec in COLS) + '<td class="nt"></td></tr>')
    if not partir_md1:
        filas_html.append('<tr class="med"><td></td><td class="n">Media equipo</td>'
                          + "".join(celda(med[k], dec, None, k) for k, _, _, dec in COLS) + '<td class="nt"></td></tr>')
    if readapt:
        filas_html.append(f'<tr class="grp"><td colspan="{len(COLS) + 3}">Readaptación · objetivo individual '
                          f'(no cuentan para la media)</td></tr>')
        for d, nombre, obj in readapt:
            filas_html.append(f'<tr><td class="d">{d}</td><td class="n">{nombre}</td>'
                              + "".join(celda(obj[k], dec, None, k) for k, _, _, dec in COLS)
                              + '<td class="nt"></td></tr>')

    sin_html = " · ".join(f"<b>{d}</b> {nom} <span>({e})</span>" for d, nom, e in sin) or "—"
    notas_fm = "; ".join(sorted({v for v in fuera.values() if v}))
    sub = f"Objetivo individual = REF_PARTIDO × coeficiente {dia} (Tipo {tipo}) · en verde, zona: Dist./HMLD ±10% · HSR/ACC/DEC ±20% · Sprints ±2"
    if compensar or bloque:
        sub = (f"Naranja: total = objetivo hoy <b>+ "
               + (f"lo que faltó en {compensar.upper()}" if compensar else "")
               + (" + " if compensar and bloque else "") + ("bloque ACWR" if bloque else "")
               + "</b> · resto: objetivo y zona verde")
    html = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Objetivos {key}</title><style>
@page {{ size: A4 landscape; margin: 7mm 10mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: -apple-system, Helvetica, Arial, sans-serif; color: #111; margin: 0; font-size: 10pt; }}
.head {{ display: flex; justify-content: space-between; align-items: flex-end; border-bottom: 2.5px solid #0e2a52; padding-bottom: 5px; margin-bottom: 6px; }}
h1 {{ font-size: 20pt; margin: 0; letter-spacing: -.01em; }} h1 small {{ font-size: 12pt; color: #555; font-weight: 600; }}
.club {{ text-align: right; font-size: 9pt; color: #444; line-height: 1.35; }}
table {{ width: 100%; border-collapse: collapse; }}
th {{ font-size: 9pt; text-transform: uppercase; letter-spacing: .04em; color: #444; border-bottom: 1.5px solid #333; padding: 3px 4px; text-align: center; }}
th small {{ text-transform: none; color: #777; font-weight: 400; }}
td {{ border-bottom: 1px solid #d8d8d8; padding: 1px 4px; height: 22px; }}
td.d {{ width: 26px; text-align: right; font-weight: 700; color: #555; }}
td.n {{ width: 175px; font-weight: 600; white-space: nowrap; }}
td.n em.ro {{ color: #a3401a; background: #fde3d6; }}
td.n em {{ font-style: normal; font-size: 7.5pt; font-weight: 700; color: #8a6d16; background: #fbf1d0; border-radius: 8px; padding: 0 5px; margin-left: 3px; }}
td.v {{ text-align: center; font-variant-numeric: tabular-nums; }}
td.v b {{ font-size: 11.5pt; display: block; line-height: 1; }}
td.v span {{ font-size: 7pt; color: #2b8a3e; display: block; line-height: 1.05; }}
td.nt {{ width: 120px; border-left: 1px solid #d8d8d8; font-size: 7pt; color: #a3401a; line-height: 1.15; }}
td.v.x {{ background: #fff4e6 !important; }} td.v.x b {{ color: #b8520a; }}
td.v.x span {{ color: #555; }} td.v.x i {{ font-style: normal; font-weight: 700; color: #b8520a; }}
tr.grp td {{ font-size: 8pt; font-weight: 700; text-transform: uppercase; letter-spacing: .06em; color: #0e2a52; background: #eef1f6; height: 15px; padding: 0 6px; }}
tr.med td {{ border-top: 1.5px solid #333; background: #f6f6f3; }}
tr:nth-child(even):not(.grp):not(.med) td {{ background: #fafafa; }}
.foot {{ margin-top: 6px; font-size: 8.5pt; color: #333; line-height: 1.45; }}
.foot span {{ color: #777; }}
{"td { height: 19px; padding-top: 0; padding-bottom: 0; } .foot { margin-top: 3px; line-height: 1.3; }" if compensar or bloque or partir_md1 else ""}
</style></head><body>
<div class="head"><h1>{key} · {dia}{" + compensación" if compensar else ""}{" + bloque ACWR" if bloque else ""} <small>Tipo {tipo} · {DIAS[fecha.weekday()]} {fecha:%d/%m/%Y}</small></h1>
<div class="club">AT BALEARES · Microciclo {n}{(" · " + partido[:-4] + " vs " + rival) if rival else ""}<br>
{sub}</div></div>
<table><thead><tr><th>#</th><th style="text-align:left">Jugador</th>"""
    html += "".join(f"<th>{t}{(' <small>(' + u + ')</small>') if u else ''}</th>" for _, t, u, _ in COLS)
    html += f"""<th>Notas</th></tr></thead><tbody>{''.join(filas_html)}</tbody></table>
<div class="foot">{"<b>Sin objetivo hoy:</b> " + sin_html if sin or not sin_lesionados else "Sin los jugadores en readaptación o lesionados."}"""
    if fuera:
        html += f"<br><b>Fuera de media</b> (objetivo individual, no cuentan para la media del equipo){': ' + notas_fm if notas_fm else ''}."
    if compensar:
        html += (f"<br><b>Compensación {compensar.upper()}:</b> en cada métrica que quedó por debajo de la zona "
                 f"verde (Dist./HMLD −10%, HSR/ACC/DEC −20%, Sprints −2) se suma lo que faltó para llegar al 100%. No se compensa la "
                 f"métrica con ACWR en rojo (&gt;1,5) ni a quien sigue un plan individual de readaptación. "
                 f"La media equipo muestra el total y, debajo, objetivo + extra medio.")
    if bloque:
        html += (f"<br><b>Bloque ACWR &lt;0,8</b> (no titulares; notas a la derecha): "
                 + (nota_bloque or "extra decidido por el preparador.") + " Incluido en el total naranja.")
    html += f"""<br><span>Generado el {dt.date.today():%d/%m/%Y} desde el Excel del Microciclo {n}.</span></div>
</body></html>"""

    os.makedirs(SALIDA, exist_ok=True)
    pdf = os.path.join(SALIDA, f"Objetivos {key} {fecha:%d-%m}"
                       + (f" + compensación {compensar.upper()}" if compensar else "")
                       + (" (grupo)" if sin_lesionados else "") + ".pdf")
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as f:
        f.write(html)
    antes = os.path.getmtime(pdf) if os.path.exists(pdf) else 0
    r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={pdf}", "file://" + f.name], capture_output=True, text=True)
    # Chrome a veces sale con código ≠ 0 al cerrar ("Teardown watchdog") aunque el PDF ya está escrito
    if not os.path.exists(pdf) or os.path.getmtime(pdf) <= antes:
        raise RuntimeError("Chrome no generó el PDF:\n" + (r.stderr or "")[-800:])
    os.unlink(f.name)
    return pdf
