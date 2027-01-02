"""Apertura de un microciclo nuevo a partir del anterior. Semana tipo (Tipo A/B/C):

Lunes MD+1 · Martes descanso · Miércoles MD-4 · Jueves MD-3 · Viernes MD-2 · Sábado MD-1 ·
Domingo partido. Con `dias` se monta otra semana (p. ej. dos partidos: Copa entre semana). Objetivo = REF_PARTIDO vigente × coeficiente del día; MD+1 según el rol en el
último partido (titular ≥60', suplente <60' o no jugó); lesión/rehab = sin objetivo.
"""
import datetime as dt
import os
import re

import openpyxl

from . import acumulado, carga_ac, estados as E, referencia, sesion
from . import config as C
from .xlsx import (backup, filas_jugadores, fecha_hoja, microciclos_existentes, num, pinta,
                   ruta_microciclo, vaciar)

DIAS_SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
MESES_CORTOS = ["", "ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC"]
ESTRUCTURA = [(0, "MD+1"), (2, "MD-4"), (3, "MD-3"), (4, "MD-2"), (5, "MD-1")]   # (offset, día)
TITULAR_MIN = 60
LEYENDA = ("LEYENDA: VERDE = en zona (Distancia y HMLD ±10%, HSR/ACC/DEC ±20%, Sprints ±2) · AZUL = por "
           "debajo · NARANJA = por encima hasta el doble de la tolerancia · ROJO = más.")


def roles_md1(ws_partido):
    """{dorsal: 'T'|'S'} según los minutos del último partido."""
    filas, _ = filas_jugadores(ws_partido)
    out = {}
    for d, r in filas.items():
        v = ws_partido.cell(r, C.MAT_DUR).value
        mins = None
        if v not in (None, ""):
            from .pdf_catapult import dur_a_min
            mins = dur_a_min(v)
        out[d] = "T" if mins is not None and mins >= TITULAR_MIN else "S"
    return out


def _limpia_filas(ws, cols, desde_fila, hasta_fila):
    for r in range(desde_fila, hasta_fila + 1):
        for c in cols:
            vaciar(ws.cell(r, c))
            pinta(ws.cell(r, c), None)


def _ajusta_carga_ac(wc, hdr, n_eventos):
    """Deja en cada bloque de CARGA_AC (PL, HSR, Sprint) una columna por evento de la semana:
    inserta o borra columnas al final de las de cada día (semanas con dos partidos, p. ej. Copa)."""
    from copy import copy
    from openpyxl.utils import get_column_letter
    merged = [str(r) for r in wc.merged_cells.ranges if r.min_row <= 3]
    for r in merged:
        wc.unmerge_cells(r)
    for b in reversed(carga_ac._bloques(wc, hdr)):
        dif = n_eventos - len(b["dias"])
        ult = b["dias"][-1][0]
        if dif > 0:
            wc.insert_cols(ult + 1, dif)
            pref = str(wc.cell(hdr, ult).value or "").split()[0]
            for c in range(ult + 1, ult + 1 + dif):
                for r in range(1, wc.max_row + 1):
                    src, dst = wc.cell(r, ult), wc.cell(r, c)
                    if src.has_style:
                        dst._style = copy(src._style)
                wc.cell(hdr, c).value = f"{pref} NUEVA\n"     # cabecera provisional (se renombra luego)
        elif dif < 0:
            wc.delete_cols(ult + dif + 1, -dif)
    for c in range(1, wc.max_column + 1):           # anchos por columna (insert/delete no los mueve)
        h = str(wc.cell(hdr, c).value or "")
        wc.column_dimensions[get_column_letter(c)].width = (
            6 if c == 1 else 18 if c == 2 else 7 if c == 3 else 11 if ("aguda" in h.lower() or "crónica" in h.lower()) else 9)
    for r in merged:
        fila = int(re.search(r"(\d+)$", r).group(1))
        wc.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=wc.max_column)


def quitar_jugadores(wb, dorsales):
    """Borra de todas las hojas las filas de esos dorsales (jugadores que han dejado el equipo).
    Las celdas combinadas están todas por encima de los jugadores: no hay que desplazarlas."""
    quitados = set()
    for ws in wb.worksheets:
        for d in dorsales:
            r = filas_jugadores(ws)[0].get(d)
            if r is None:
                continue
            quitados.add(d)
            ws.delete_rows(r)
    return quitados


def salida(dorsal, desde, nota=""):
    """El jugador deja el equipo: fuera de los microciclos que empiezan esa semana o después.
    -> [n] de los microciclos cambiados. Su histórico (microciclos anteriores y REF) no se toca."""
    data = E.cargar()
    lunes = desde - dt.timedelta(days=desde.weekday())
    cambiados = {}
    for n, ruta in microciclos_existentes().items():
        wb = openpyxl.load_workbook(ruta)
        if acumulado.lunes_semana(wb) < lunes:
            continue
        for ws in carga_ac.hojas_gps(wb):
            if (fecha_hoja(ws) or desde) >= lunes and carga_ac.valor_en_hoja(ws, dorsal, "pl") is not None:
                raise ValueError(f"El {dorsal} tiene datos en {ws.title} (Microciclo {n}): no se quita")
        if quitar_jugadores(wb, {dorsal}):
            cambiados[n] = (ruta, wb)
    backup([C.ESTADOS_JSON] + [ruta for ruta, _ in cambiados.values()])
    for n, (ruta, wb) in cambiados.items():
        acumulado.recalcular(wb)
        wb.save(ruta)
    data.setdefault("salidas", {})[str(dorsal)] = {"desde": desde.isoformat(), "nota": nota}
    data["vigente"].pop(str(dorsal), None)
    E.guardar(data)
    return sorted(cambiados)


def _competicion(key):
    if re.match(r"^J\d+$", key):
        return f"Liga, Jornada {key[1:]}"
    if key.startswith("COPA"):
        return "Copa"
    return "Amistoso"


def abrir(tipo, partido_key, rival, lunes, estados=None, ref=None, coefs=None,
          destino=None, n_prev=None, liga=True, dias=None, rivales=None, sin_objetivos=False):
    """dias: 7 entradas de lunes a domingo — día de sesión ("MD+1", "MD-4"...), None (descanso) o la
    clave de un partido ("J9", "COPA1"). Por defecto la semana tipo: MD+1, descanso, MD-4, MD-3,
    MD-2, MD-1 y partido. rivales: {clave_partido: rival}.
    sin_objetivos: semana sin partido ni objetivos (parón): en `dias`, cualquier texto = entreno."""
    existentes = microciclos_existentes()
    n_prev = n_prev or max(existentes)
    n = n_prev + 1
    destino = destino or ruta_microciclo(n)
    if os.path.exists(destino):
        raise FileExistsError(f"Ya existe {destino}")
    if lunes.weekday() != 0:
        raise ValueError(f"{lunes} no es lunes")
    dias = dias or ["MD+1", None, "MD-4", "MD-3", "MD-2", "MD-1", partido_key]
    if len(dias) != 7:
        raise ValueError("dias: hacen falta 7 entradas (lunes a domingo)")
    rivales = dict(rivales or {})
    rivales.setdefault(partido_key, rival)
    es_partido = lambda x: bool(x) and C.is_match_key(x)
    estructura = [(off, d) for off, d in enumerate(dias) if d and not es_partido(d)]
    partidos_sem = [(off, d) for off, d in enumerate(dias) if es_partido(d)]
    if not 1 <= len(estructura) <= 6:
        raise ValueError(f"La semana debe tener entre 1 y 6 sesiones (tiene {len(estructura)})")
    if sin_objetivos and partidos_sem:
        raise ValueError("Una semana sin objetivos no lleva partido")
    if not partidos_sem and not sin_objetivos:
        raise ValueError("La semana no tiene ningún partido")

    wb = openpyxl.load_workbook(existentes[n_prev])
    estados = estados if estados is not None else E.cargar()
    fuera = E.salidas(lunes, estados)
    quitar_jugadores(wb, fuera)
    if ref is None or coefs is None:
        wt = openpyxl.load_workbook(C.TIPO_XLSX)
        ref = ref or referencia.ref_partido(wt)
        coefs = coefs or referencia.coeficientes(wt)
    if not sin_objetivos and tipo not in coefs:
        raise ValueError(f"No hay coeficientes para el Tipo {tipo} en Microciclo_Tipo.xlsx")

    ses = sesion.hojas_sesion(wb)
    if not ses:
        raise ValueError(f"Microciclo {n_prev}: no tiene ninguna sesión")
    ult = max(int(re.match(r"S(\d+)", k).group(1)) for k, _, _ in ses)
    if not any(C.SHEET_KEY_RE.match(x) and C.is_match_key(x[:-4]) for x in wb.sheetnames):
        # la semana anterior no tuvo partido: la estructura (y el rol del MD+1) sale de la última que sí
        plantel = set(filas_jugadores(ses[0][1])[0])
        for k in sorted((k for k in existentes if k < n_prev), reverse=True):
            wb = openpyxl.load_workbook(existentes[k])
            if any(C.SHEET_KEY_RE.match(x) and C.is_match_key(x[:-4]) for x in wb.sheetnames):
                break
        quitar_jugadores(wb, fuera)
        ses = sesion.hojas_sesion(wb)
        if ses and set(filas_jugadores(ses[0][1])[0]) != plantel:
            raise ValueError(f"La plantilla del Microciclo {n_prev} no coincide con la del último con "
                             f"partido: hay que actualizarla a mano antes de abrir")
    partidos = sorted((wb[x] for x in wb.sheetnames if C.SHEET_KEY_RE.match(x) and C.is_match_key(x[:-4])),
                      key=lambda w: fecha_hoja(w) or dt.date.min)
    if not ses or not partidos:
        raise ValueError(f"Microciclo {n_prev}: esperaba al menos 1 sesión y 1 partido para copiar "
                         f"la estructura; hay {len(ses)} y {len(partidos)}")
    ws_part_prev = partidos[-1]                       # el último partido manda el rol del MD+1
    prev_key = ws_part_prev.title[:-4]
    roles = roles_md1(ws_part_prev)
    for w in partidos[:-1]:                           # otros partidos de la semana anterior (Copa...)
        del wb[w.title]
    for x in [x for x in wb.sheetnames if x.lower().startswith("extra")]:
        del wb[x]

    # semanas con más o menos sesiones que la anterior (descansos, dobles jornadas…)
    while len(ses) < len(estructura):
        k0, w0, f0 = ses[-1]
        nueva = wb.copy_worksheet(w0)
        nueva.title = f"_nueva{len(ses)}_GPS"
        ses.append((k0, nueva, f0))
    for _, w, _ in ses[len(estructura):]:
        del wb[w.title]
    ses = ses[:len(estructura)]
    claves = []
    for i, ((_, ws, _), (off, dia)) in enumerate(zip(ses, estructura)):
        key = f"S{ult + 1 + i}"
        fecha = lunes + dt.timedelta(days=off)
        claves.append((key, dia, fecha))
        ws.title = f"{key}_GPS"
        ws.cell(1, 1).value = (f"SESIÓN {key} ({DIAS_SEMANA[fecha.weekday()]} {fecha:%d/%m/%Y}) "
                               f"— OBJETIVO vs REAL")
        extra = (" o Suplentes (<60' o no jugó)" if dia == "MD+1" else "")
        coef_txt = (f"coeficiente +1 Titulares (jugó ≥60' en {prev_key}){extra}"
                    if dia == "MD+1" else f"coeficiente {dia} de Tipo {tipo}")
        ws.cell(2, 1).value = (f"Microciclo {n} — Tipo {tipo}, objetivo {dia}. Objetivo INDIVIDUAL: "
                               f"REF_PARTIDO propio de cada jugador × {coef_txt}. Real pendiente de "
                               f"cargar. {LEYENDA}")
        ws.cell(3, 1).value = f"MICROCICLO {n} · TIPO {tipo} · {dia}"
        if sin_objetivos:
            ws.cell(2, 1).value = (f"Microciclo {n} — entrenamiento sin objetivos (semana sin partido): datos "
                                   f"informativos. Cuentan para la MEDIA EQUIPO, el Acumulado y el ACWR.")
            ws.cell(3, 1).value = f"MICROCICLO {n} · ENTRENAMIENTO · SIN OBJETIVOS"
        filas, media = filas_jugadores(ws)
        cols = [c + k for c in C.SES_OBJ_COL.values() for k in (1, 2)] + [C.SES_VMAX, C.SES_PL, C.SES_DUR, C.SES_DSPRINT]
        _limpia_filas(ws, cols, min(filas.values()), media)
        for c in C.SES_OBJ_COL.values():
            vaciar(ws.cell(media, c))
        for d, r in filas.items():
            est = E.vigente(estados, d)
            if sin_objetivos or est != C.FULL or d not in ref:
                obj = None
            else:
                clave_dia = dia + roles.get(d, "S") if dia == "MD+1" else dia
                obj = referencia.objetivo(ref[d], coefs[tipo][clave_dia])
            sesion._escribe_obj(ws, r, obj)
        sesion.escribir_media(ws, filas, media, {d: C.FULL for d, r in filas.items()
                                                 if sesion.tiene_objetivo(ws, r)})
        for rr in range(media + 1, media + 6):
            vaciar(ws.cell(rr, 1))
        ws.cell(media + 1, 1).value = (
            f"Objetivo {dia} (Tipo {tipo}) — INDIVIDUAL por jugador (REF_PARTIDO propio × coeficiente"
            + (f" Titular/Suplente según minutos jugados en {prev_key})." if dia == "MD+1" else ")."))
        if sin_objetivos:
            ws.cell(media + 1, 1).value = "Objetivo: ninguno (entrenamiento sin objetivos)."
        nombres = {d: ws.cell(r, 2).value for d, r in filas.items()}
        est_dia = {d: E.vigente(estados, d) for d in filas}
        ws.cell(media + 2, 1).value = sesion.nota_estados(nombres, est_dia)

    # partido(s): el primero reutiliza la hoja del anterior; el resto, copias de ella
    plantilla = ws_part_prev
    hojas_p = [plantilla] + [wb.copy_worksheet(plantilla) for _ in partidos_sem[1:]]
    info_p = []
    if not partidos_sem:
        hojas_p = []
        del wb[plantilla.title]
    for ws, (off, pk) in zip(hojas_p, partidos_sem):
        fecha_p = lunes + dt.timedelta(days=off)
        comp = _competicion(pk)
        ws.title = f"{pk}_GPS"
        ws.cell(1, 1).value = (f"PARTIDO {pk} · vs {rivales.get(pk, '—')} ({fecha_p:%d/%m/%Y}) — DATOS DE "
                               f"PARTIDO ({comp})")
        ws.cell(2, 1).value = "No lleva Obj/Dif. Datos pendientes de cargar tras el encuentro."
        tag = "LIGA " if pk.startswith("J") else "COPA " if pk.startswith("COPA") else ""
        ws.cell(3, 1).value = f"MICROCICLO {n} · PARTIDO {tag}{pk}"
        filas, media = filas_jugadores(ws)
        _limpia_filas(ws, range(4, 13), min(filas.values()), media)
        for rr in range(media + 1, media + 8):
            vaciar(ws.cell(rr, 1))
        info_p.append((pk, fecha_p, comp))

    # hojas en orden cronológico; Acumulado y CARGA_AC al final
    fechas = {f"{k}_GPS": f for k, _, f in claves}
    fechas.update({f"{k}_GPS": f for k, f, _ in info_p})
    wb._sheets.sort(key=lambda w: (0, fechas[w.title]) if w.title in fechas else
                    (1, ["Acumulado", "CARGA_AC"].index(w.title) if w.title in ("Acumulado", "CARGA_AC") else 9))

    # Acumulado
    wa = wb["Acumulado"]
    fin = lunes + dt.timedelta(days=6)
    rango = (f"{lunes.day}-{fin.day} {MESES_CORTOS[fin.month]}" if lunes.month == fin.month
             else f"{lunes.day} {MESES_CORTOS[lunes.month]}-{fin.day} {MESES_CORTOS[fin.month]}")
    por_off = {off: f"{k} ({dia})" for (k, dia, f) in claves for off in [(f - lunes).days]}
    por_off.update({(f - lunes).days: f"{k} vs {rivales.get(k, '—')} ({c.split(',')[0]}, {f:%d/%m})"
                    for k, f, c in info_p})
    if sin_objetivos:
        por_off = {(f - lunes).days: k for k, _, f in claves}
    partes = [por_off.get(o, f"Descanso ({DIAS_SEMANA[o]})") for o in range(7)]
    wa.cell(3, 1).value = (f"SEMANA: MICROCICLO {n} ({rango}) · TIPO {tipo} · SESIONES: " + " · ".join(partes))
    wa.cell(4, 1).value = (f"Objetivo de la semana completa de Microciclo {n} ("
                           + " + ".join(f"{DIAS_SEMANA[f.weekday()]} {dia}" + (
                               f" individual según rol en {prev_key}" if dia == "MD+1" else "")
                                        for _, dia, f in claves)
                           + "). Acumulado (Real) pendiente de cargar sesión a sesión.")
    if sin_objetivos:
        wa.cell(3, 1).value = f"SEMANA: MICROCICLO {n} ({rango}) · SIN OBJETIVOS · SESIONES: " + " · ".join(partes)
        wa.cell(4, 1).value = "Semana sin partido ni objetivos: acumulado (Real) informativo, sesión a sesión."
    filas_a, media_a = filas_jugadores(wa)
    for rr in range(media_a + 1, media_a + 5):
        vaciar(wa.cell(rr, 1))
    wa.cell(media_a + 2, 1).value = f"Microciclo {n} EN CURSO."
    acumulado.recalcular(wb)

    # CARGA_AC: una columna por evento (sesiones + partidos), cabeceras nuevas y vacías
    wc = wb["CARGA_AC"]
    hdr = [r for r in range(1, 10) if wc.cell(r, 1).value == "Dorsal"][0]
    eventos = sorted([(k, f, None) for k, _, f in claves] + [(k, f, c) for k, f, c in info_p],
                     key=lambda t: t[1])
    _ajusta_carga_ac(wc, hdr, len(eventos))
    for b in carga_ac._bloques(wc, hdr):
        pref = {"pl": "PL", "hsr": "HSR", "sprint": "Sprint"}[b["metrica"]]
        for (col, _), (k, f, comp) in zip(b["dias"], eventos):
            suf = f" ({comp.split(',')[0]})" if comp else ""
            wc.cell(hdr, col).value = f"{pref} {k}\n{f:%d/%m}{suf}"
            filas_c, media_c = filas_jugadores(wc)
            for r in list(filas_c.values()) + ([media_c] if media_c else []):
                vaciar(wc.cell(r, col))
    wb.save(destino)

    # ACWR de arranque: a fecha del último dato disponible (el nuevo aún no tiene ninguno)
    wb = openpyxl.load_workbook(destino)
    hist = carga_ac.historial({n: wb} if os.path.dirname(destino) == C.MICRO_DIR else None)
    ultimo = max((f for serie in hist.values() for (_, f) in serie), default=None)
    carga_ac.rellenar(wb, n, hist, asof=ultimo)
    wb.save(destino)
    return destino, claves, [(k, f) for k, f, _ in info_p], roles


def anadir_entreno(n, key, fecha, destino=None):
    """Añade un entreno a una semana SIN OBJETIVOS ya abierta (se decide sobre la marcha, p. ej. la
    S112 del 02/01/2027): hoja nueva, su columna en CARGA_AC y la línea de SESIONES del Acumulado."""
    ruta = ruta_microciclo(n)
    wb = openpyxl.load_workbook(ruta)
    ses = sesion.hojas_sesion(wb)
    if not ses or not all(sesion.sin_objetivos(w) for _, w, _ in ses):
        raise ValueError(f"El Microciclo {n} tiene objetivos: el día se fija al abrirlo (o va con --extra)")
    if f"{key}_GPS" in wb.sheetnames:
        raise ValueError(f"El Microciclo {n} ya tiene la hoja {key}_GPS")
    ult_k, ult_ws, ult_f = ses[-1]
    lunes = ult_f - dt.timedelta(days=ult_f.weekday())
    if not ult_f < fecha <= lunes + dt.timedelta(days=6):
        raise ValueError(f"{fecha:%d/%m/%Y} no es posterior a la {ult_k} dentro de la semana del {lunes:%d/%m/%Y}")
    ws = wb.copy_worksheet(ult_ws)
    ws.title = f"{key}_GPS"
    ws.cell(1, 1).value = f"SESIÓN {key} ({DIAS_SEMANA[fecha.weekday()]} {fecha:%d/%m/%Y}) — OBJETIVO vs REAL"
    filas, media = filas_jugadores(ws)
    cols = [c + k for c in C.SES_OBJ_COL.values() for k in (1, 2)] + [C.SES_VMAX, C.SES_PL, C.SES_DUR, C.SES_DSPRINT]
    _limpia_filas(ws, cols, min(filas.values()), media)
    for rr in range(media + 2, media + 6):
        vaciar(ws.cell(rr, 1))
    wb.move_sheet(ws, wb.sheetnames.index(ult_ws.title) + 1 - wb.sheetnames.index(ws.title))

    wa = wb["Acumulado"]
    wa.cell(3, 1).value = str(wa.cell(3, 1).value).replace(f"Descanso ({DIAS_SEMANA[fecha.weekday()]})", key)

    wc = wb["CARGA_AC"]
    hdr = [r for r in range(1, 10) if wc.cell(r, 1).value == "Dorsal"][0]
    _ajusta_carga_ac(wc, hdr, len(ses) + 1)
    for b in carga_ac._bloques(wc, hdr):
        pref = {"pl": "PL", "hsr": "HSR", "sprint": "Sprint"}[b["metrica"]]
        wc.cell(hdr, b["dias"][-1][0]).value = f"{pref} {key}\n{fecha:%d/%m}"
    wb.save(destino or ruta)
    return destino or ruta


def cambiar_tipo(n, tipo, estados=None):
    """Cambia el Tipo (A/B/C) de un microciclo ya abierto: recalcula los Objetivos de todas sus
    sesiones (solo a quien ya tenía objetivo ese día) y, en las ya cargadas, Dif/semáforo/media.
    Devuelve [(sesión, día, nº de objetivos recalculados)]."""
    from .xlsx import backup
    ruta = ruta_microciclo(n)
    wt = openpyxl.load_workbook(C.TIPO_XLSX)
    ref, coefs = referencia.ref_partido(wt), referencia.coeficientes(wt)
    if tipo not in coefs:
        raise ValueError(f"No hay coeficientes para el Tipo {tipo}")
    estados = estados if estados is not None else E.cargar()
    backup([ruta])
    wb = openpyxl.load_workbook(ruta)
    ses = sesion.hojas_sesion(wb)
    # rol del lunes MD+1 según el último partido anterior a la semana
    from . import procesar as P
    ult = P._ultimo_partido_antes(ses[0][2])
    roles = roles_md1(ult) if ult is not None else {}
    if any(sesion.sin_objetivos(ws) for _, ws, _ in ses):
        raise ValueError(f"El Microciclo {n} es una semana sin objetivos: no tiene Tipo")
    hechos = []
    for key, ws, fecha in ses:
        viejo, dia = sesion.tipo_y_dia(ws)
        for r in (1, 2, 3):
            if ws.cell(r, 1).value:
                ws.cell(r, 1).value = re.sub(r"(TIPO|Tipo) " + (viejo or "[A-C]"),
                                             lambda m: m.group(1) + " " + tipo, str(ws.cell(r, 1).value))
        filas, media = filas_jugadores(ws)
        for rr in (media + 1,):
            if ws.cell(rr, 1).value:
                ws.cell(rr, 1).value = re.sub(r"Tipo [A-C]", "Tipo " + tipo, str(ws.cell(rr, 1).value))
        cuantos = 0
        for d, fila in filas.items():
            if not sesion.tiene_objetivo(ws, fila) or d not in ref:
                continue
            clave = dia + (E.rol_md1(key, d, estados) or roles.get(d, "S")) if dia == "MD+1" else dia
            sesion._escribe_obj(ws, fila, referencia.objetivo(ref[d], coefs[tipo][clave]))
            cuantos += 1
        if sesion.hecha(ws):
            reg = estados.get("sesiones", {}).get(key, {}).get("estados", {})
            est_dia = {d: reg.get(str(d)) or (C.FULL if sesion.tiene_objetivo(ws, f) else C.LESION)
                       for d, f in filas.items()}
            datos = {}
            for d, f in filas.items():
                if est_dia[d] in (C.FULL, C.REHAB):
                    datos[d] = {m: num(ws.cell(f, c + 1).value) for m, c in C.SES_OBJ_COL.items()}
                    datos[d].update(vmax=ws.cell(f, C.SES_VMAX).value, pl=ws.cell(f, C.SES_PL).value,
                                    dur=ws.cell(f, C.SES_DUR).value)
            sesion.rellenar(ws, datos, est_dia)
        else:   # sesión aún por hacer: solo la fila MEDIA EQUIPO del objetivo
            sesion.escribir_media(ws, filas, media, {d: C.FULL for d, f in filas.items()
                                                     if sesion.tiene_objetivo(ws, f)})
        hechos.append((key, dia, cuantos))
    wa = wb["Acumulado"]
    for r in (3, 4):
        if wa.cell(r, 1).value:
            wa.cell(r, 1).value = re.sub(r"TIPO [A-C]", "TIPO " + tipo, str(wa.cell(r, 1).value))
    acumulado.recalcular(wb)
    wb.save(ruta)
    return hechos


def refrescar_pendiente(ws, estados):
    """Sesión aún no cargada: rehace la MEDIA EQUIPO del objetivo (full = quien tiene objetivo,
    sin los fuera de la media) y la nota de estados según el estado vigente de `estados`."""
    filas, media = filas_jugadores(ws)
    sesion.escribir_media(ws, filas, media, {d: C.FULL for d, r in filas.items()
                                             if sesion.tiene_objetivo(ws, r)})
    nombres = {d: ws.cell(r, 2).value for d, r in filas.items()}
    sesion.escribir_notas(ws, media, sesion.nota_estados(nombres, {d: E.vigente(estados, d) for d in filas}))


def propagar_estados(n, dorsales, estados=None):
    """Cambio de estado confirmado fuera de un PDF (p. ej. diagnóstico de lesión o alta): lo
    aplica a las sesiones AÚN NO CARGADAS del microciclo `n` (las cargadas no se tocan).
    Rehab/lesión quitan el Objetivo; full lo pone (REF × coeficiente; MD+1 según el último
    partido). Se reescriben la MEDIA EQUIPO, la nota de estados y el Acumulado.
    Devuelve [sesiones tocadas]."""
    from .xlsx import backup
    ruta = ruta_microciclo(n)
    estados = estados if estados is not None else E.cargar()
    backup([ruta])
    wb = openpyxl.load_workbook(ruta)
    wt = openpyxl.load_workbook(C.TIPO_XLSX)
    ref, coefs = referencia.ref_partido(wt), referencia.coeficientes(wt)
    ses = sesion.hojas_sesion(wb)
    from . import procesar as P
    ult = P._ultimo_partido_antes(ses[0][2])
    roles = roles_md1(ult) if ult is not None else {}
    tocadas = []
    for key, ws, _ in ses:
        if sesion.hecha(ws):           # cargada: solo se rehace su MEDIA EQUIPO (p. ej. fuera de media)
            filas, media = filas_jugadores(ws)
            reg = estados.get("sesiones", {}).get(key, {}).get("estados", {})
            sesion.escribir_media(ws, filas, media, {d: reg.get(str(d)) or (
                C.FULL if sesion.tiene_objetivo(ws, f) else C.LESION) for d, f in filas.items()})
            continue
        filas, media = filas_jugadores(ws)
        tipo, dia = sesion.tipo_y_dia(ws)
        for d in dorsales:
            if d not in filas or sesion.sin_objetivos(ws):
                continue
            if E.vigente(estados, d) in (C.REHAB, C.LESION):
                manual = E.objetivo_manual(key, d, estados) if E.vigente(estados, d) == C.REHAB else None
                sesion._escribe_obj(ws, filas[d], manual)
            elif E.vigente(estados, d) == C.FULL and d in ref:     # alta: objetivo del día
                clave = dia + (E.rol_md1(key, d, estados) or roles.get(d, "S")) if dia == "MD+1" else dia
                sesion._escribe_obj(ws, filas[d], referencia.objetivo(ref[d], coefs[tipo][clave]))
        refrescar_pendiente(ws, estados)
        tocadas.append(key)
    acumulado.recalcular(wb)
    wb.save(ruta)
    return tocadas
