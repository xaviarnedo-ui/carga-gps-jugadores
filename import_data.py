#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Importa los microciclos reales (Excel) y genera data.js para la app de carga GPS.

Fuente: ~/Desktop/AT BALEARES 26-27/GPS/
  - Microciclo_Tipo.xlsx  (hojas MICROCICLOS = coeficientes, REF_PARTIDO)
  - Microciclos/Microciclo 1..6.xlsx  (hojas Sxx_GPS, PTx_GPS, CARGAS_OBJETIVO|Acumulado, CARGA_AC)

Uso:  python3 import_data.py                (regenera data.js Y avisa a los suscritos)
      python3 import_data.py --sin-avisar   (regenera sin mandar notificación)
      python3 import_data.py --solo-avisar  (solo manda el aviso con el data.js actual)
Salida:  data.js  ->  window.GPS_DATA_ALL = { meta, refPartido, coeficientes, microciclos, M1..M8 }

La app SOLO muestra lo que hay en el Excel (obj / real / dif / ACWR / medias ya calculados).
Lo único que calcula este script: el 'real' acumulado solo-sesiones (el Excel mezcla el
partido) y la serie diaria de Player Load de 28 días para la gráfica de Carga A:C.
"""
import json, re, glob, os, sys, datetime as dt
import openpyxl

GPS_DIR = os.path.expanduser("~/Desktop/AT BALEARES 26-27/GPS")
MICRO_DIR = os.path.join(GPS_DIR, "Microciclos")
TIPO_XLSX = os.path.join(GPS_DIR, "Microciclo_Tipo.xlsx")
OUT = os.path.join(os.path.dirname(__file__), "data.js")

METRICS = ["distancia", "hmld", "hsr", "sprint", "acc", "dec"]
MES = {1: "ENE", 2: "FEB", 3: "MAR", 4: "ABR", 5: "MAY", 6: "JUN",
       7: "JUL", 8: "AGO", 9: "SEP", 10: "OCT", 11: "NOV", 12: "DIC"}


# ---------------------------------------------------------------- utilidades
def num(v):
    if v is None or v == "" or v == "·":
        return None
    if isinstance(v, (int, float)):
        return v
    s = str(v).strip().replace("\xa0", "").replace(",", ".")
    try:
        f = float(s)
        return int(f) if f == int(f) else round(f, 2)
    except ValueError:
        return None


def find_date(text):
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text or "")
    if not m:
        return None
    d, mo, y = map(int, m.groups())
    return dt.date(y, mo, d)


def iso(d):
    return d.isoformat() if d else None


def hms_to_s(t):
    if not t:
        return None
    parts = str(t).strip().split(":")
    try:
        parts = [int(float(x)) for x in parts]
    except ValueError:
        return None
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return None


def s_to_hms(s):
    s = int(round(s))
    return "%d:%02d:%02d" % (s // 3600, (s % 3600) // 60, s % 60)


def team_extras(team, players):
    """Rellena la media de velMax / playerLoad y la duración del equipo a partir de los
    jugadores participantes (el Excel no trae estas medias)."""
    parts = [p for p in players if p.get("estado") not in ("na", "rehab")]

    def mean(key):
        vals = [p.get(key) for p in parts if p.get(key) is not None]
        return sum(vals) / len(vals) if vals else None

    vmax = mean("velMax")
    pl = mean("playerLoad")
    durs = [hms_to_s(p.get("duracion")) for p in parts]
    durs = [d for d in durs if d]
    if team is None and (vmax is not None or pl is not None):
        team = {}
    if team is not None:
        if team.get("velMax") is None and vmax is not None:
            team["velMax"] = round(vmax, 1)
        if team.get("playerLoad") is None and pl is not None:
            team["playerLoad"] = round(pl)
        if team.get("duracion") is None and durs:
            team["duracion"] = s_to_hms(max(durs))
    return team


def header_row(ws, key="Dorsal"):
    for i, row in enumerate(ws.iter_rows(values_only=True), start=1):
        if row and str(row[0]).strip() == key:
            return i, row
    return None, None


def nota_dia(ws, hdr_idx):
    """Notas del día que escribe el pipeline bajo la tabla (estados, fallos de GPS, datos
    pendientes...). Sin la línea que describe el objetivo."""
    if not hdr_idx:
        return None
    out = []
    for row in ws.iter_rows(min_row=hdr_idx + 1, max_col=1, values_only=True):
        v = row[0]
        if isinstance(v, str) and v.strip() and not v.strip().isdigit() \
                and not v.upper().startswith(("MEDIA", "OBJETIVO")):
            out.append(v.strip())
    return " ".join(out) or None


def player_rows(ws, hdr_idx):
    """Filas de jugador (col A = dorsal numérico) y la fila MEDIA EQUIPO si existe."""
    rows, media = [], None
    for row in ws.iter_rows(min_row=hdr_idx + 1, values_only=True):
        a, b = row[0], (row[1] if len(row) > 1 else None)
        if a is not None and str(a).strip().isdigit():
            rows.append(row)
        elif b and "MEDIA" in str(b).upper():
            media = row
        elif media is None and rows and not a and not b and any(
                isinstance(c, (int, float)) for c in row[3:]):
            media = row  # fila resumen sin etiqueta (justo tras los jugadores)
    return rows, media


def role_from_title(a3, a2):
    """Extrae el rol del día (MD-3, +1 Suplentes, Mixto, Other...) del título/nota."""
    t = (a3 or "")
    parts = [p.strip() for p in t.split("·")]
    if len(parts) >= 3:
        r = parts[2]
    else:
        r = ""
    r = r.strip()
    low = (r + " " + (a2 or "")).lower()
    if not r or r.upper().startswith("TIPO"):
        if "sesión \"other\"" in low or 'sesion "other"' in low or "sesiones \"other\"" in low:
            r = "Other"
        elif "mixto" in low:
            r = "Mixto"
        else:
            r = ""
    # normaliza
    rr = r.upper()
    if rr.startswith("SIN OBJETIVOS"):
        return "Sin objetivos"
    if "SUPLENT" in rr:
        return "+1 Supl."
    if "TITULAR" in rr:
        return "+1 Tit."
    if rr.startswith("MD-") or re.match(r"-\d", rr):
        return rr.replace("MD-", "MD-") if rr.startswith("MD-") else "MD" + rr
    if "MIXTO" in rr:
        return "Mixto"
    if "OTHER" in rr:
        return "Other"
    return r or "—"


# ---------------------------------------------------------------- REF_PARTIDO + coeficientes
def load_tipo():
    wb = openpyxl.load_workbook(TIPO_XLSX, data_only=True)

    # --- coeficientes ---
    ws = wb["MICROCICLOS"]
    rows = list(ws.iter_rows(values_only=True))
    coef, cur = {}, None
    day_keys = ["+1 Suplentes", "+1 Titulares", "MD-4", "MD-3", "MD-2", "MD-1", "Acumulado Semana"]
    for row in rows:
        c0 = str(row[0] or "").strip()
        mt = re.match(r"MICROCICLO TIPO ([ABC])", c0)
        if mt:
            cur = mt.group(1)
            coef[cur] = {}
            continue
        if cur and c0.upper() in ("DISTANCIA", "HMLD", "HSR", "SPRINT", "ACC", "DEC"):
            mkey = {"SPRINT": "sprint"}.get(c0.upper(), c0.lower())
            for j, dk in enumerate(day_keys, start=1):
                v = num(row[j]) if j < len(row) else None
                if v is not None:
                    coef[cur].setdefault(dk, {})[mkey] = v
    # renombra días a claves cortas
    ren = {"+1 Suplentes": "+1S", "+1 Titulares": "+1T", "MD-4": "MD-4",
           "MD-3": "MD-3", "MD-2": "MD-2", "MD-1": "MD-1", "Acumulado Semana": "ACUM"}
    coef = {t: {ren[d]: mm for d, mm in days.items()} for t, days in coef.items()}

    # --- REF_PARTIDO ---
    ws = wb["REF_PARTIDO"]
    hi, hdr = header_row(ws)
    ref = {}
    notas = []
    for row in ws.iter_rows(min_row=hi + 1, values_only=True):
        a = row[0]
        if a is not None and str(a).strip().isdigit():
            ref[int(a)] = dict(
                dorsal=int(a), jugador=titlecase(row[1]), grupo=(row[2] or "").strip(),
                distancia=num(row[3]), hmld=num(row[4]), hsr=num(row[5]),
                sprint=num(row[6]), acc=num(row[7]), dec=num(row[8]))
        elif row[0] and not any(row[1:]):
            notas.append(str(row[0]))
    return coef, ref, notas


def titlecase(name):
    if not name:
        return name
    s = str(name).strip()
    # "MONTCHEU, F." -> "Montcheu, F."
    parts = s.split(",")
    ape = parts[0].strip().title()
    ini = parts[1].strip().upper() if len(parts) > 1 else ""
    return f"{ape}, {ini}" if ini else ape


# ---------------------------------------------------------------- sesiones / partidos
def marcar_proxies(ws, players):
    """Fallo de GPS cubierto con los datos de un compañero ("X: fallo de dispositivo GPS — datos
    de Y (...)" en las notas de la hoja): marca al jugador con proxyDe=Y para avisarle en su app."""
    txt = " ".join(c.value for c in ws["A"] if isinstance(c.value, str))
    for m in re.finditer(r"([^.·:()]+?, [^\W\d_]\.)\s*: fallo de dispositivo GPS — datos de ([^()]+?) \(", txt):
        dest, src = titlecase(m.group(1).strip()), m.group(2).strip()
        src = src if src.startswith("la media") else titlecase(src)
        for p in players:
            if p["jugador"] == dest:
                p["proxyDe"] = src


def _estados_sesion():
    """{key: {dorsal(str): estado}} del registro de GPS/estados_jugadores.json."""
    ruta = os.path.join(GPS_DIR, "estados_jugadores.json")
    if not os.path.exists(ruta):
        return {}
    with open(ruta, encoding="utf-8") as f:
        return {k: v.get("estados", {}) for k, v in json.load(f).get("sesiones", {}).items()}


ESTADOS_SESION = _estados_sesion()


def parse_session(ws):
    a1 = ws.cell(1, 1).value or ""
    a2 = ws.cell(2, 1).value or ""
    a3 = ws.cell(3, 1).value or ""
    date = find_date(a1) or find_date(a2)
    tipo = None
    mt = re.search(r"TIPO ([ABC])", a3 + " " + a2)
    if mt:
        tipo = mt.group(1)
    role = role_from_title(a3, a2)
    # semana sin objetivos: nadie lleva Dif; quién está en readaptación lo dice el registro de estados
    sin_obj = role == "Sin objetivos"
    est_dia = ESTADOS_SESION.get(ws.title[:-4], {}) if sin_obj else {}
    hi, hdr = header_row(ws)
    prows, media = player_rows(ws, hi)

    def cell(row, base):  # base = índice de la col Obj
        o, r, d = num(row[base]), num(row[base + 1]), num(row[base + 2])
        if o is None and r is None and d is None:
            return None
        return dict(obj=o, real=r, dif=d)

    players = []
    for row in prows:
        rec = dict(dorsal=int(row[0]), jugador=titlecase(row[1]), grupo=(row[2] or "").strip())
        allnull = True
        for k, base in zip(METRICS, range(3, 3 + 18, 3)):
            c = cell(row, base)
            rec[k] = c
            if c and (c["real"] is not None or c["obj"] is not None):
                allnull = allnull and (c["real"] is None)
        rec["velMax"] = num(row[21])
        rec["playerLoad"] = num(row[22])
        rec["duracion"] = (str(row[23]).strip() if row[23] not in (None, "·", "") else None)
        # distancia en sprint (banda 6): solo la escribe el pipeline para readaptación
        if len(row) > 24 and num(row[24]) is not None:
            rec["distSprint"] = num(row[24])
        # estado:
        #  - sin ningún real ni PL              -> "na" (no participó)
        #  - con real pero SIN Dif en ninguna   -> "rehab" (trabajo individual, no se
        #    compara con el objetivo ni cuenta para la media; el Excel deja Dif vacío)
        has_real = any(rec[k] and rec[k]["real"] is not None for k in METRICS) or rec["playerLoad"] is not None
        has_dif = any(rec[k] and rec[k]["dif"] is not None for k in METRICS)
        if not has_real:
            rec["estado"] = "na"
        elif (est_dia.get(str(rec["dorsal"])) == "rehab") if sin_obj else not has_dif:
            rec["estado"] = "rehab"
        players.append(rec)

    team = None
    if media:
        team = {}
        for k, base in zip(METRICS, range(3, 3 + 18, 3)):
            o, r, d = num(media[base]), num(media[base + 1]), num(media[base + 2])
            team[k] = dict(obj=o, real=r, dif=d)
        team["velMax"] = num(media[21])
        team["playerLoad"] = num(media[22])
    team = team_extras(team, players)

    # Si NINGÚN jugador tiene dato real, la sesión aún no se ha hecho aunque la
    # fila MEDIA EQUIPO traiga valores (son planificados, no reales).
    if team and not _hecha(players):
        for k in METRICS:
            if isinstance(team.get(k), dict):
                team[k]["real"] = team[k]["dif"] = None
        team["velMax"] = team["playerLoad"] = None
        team.pop("duracion", None)

    marcar_proxies(ws, players)
    return dict(date=iso(date), role=role, tipo=tipo, nota=a2, titulo=a1,
                players=players, teamAvg=team, notaDia=nota_dia(ws, hi))


def _hecha(players):
    """True si algún jugador tiene un dato real (la sesión/partido ya se disputó)."""
    return any(
        p.get("playerLoad") is not None
        or any(isinstance(p.get(k), dict) and p[k].get("real") is not None for k in METRICS)
        for p in players
    )


def parse_match(ws):
    a1 = ws.cell(1, 1).value or ""
    a2 = ws.cell(2, 1).value or ""
    date = find_date(a1) or find_date(a2)
    mr = re.search(r"vs ([^(·]+?)\s*[\(·]", a1)
    rival = mr.group(1).strip() if mr else ""
    hi, hdr = header_row(ws)
    prows, media = player_rows(ws, hi)
    players = []
    for row in prows:
        rec = dict(dorsal=int(row[0]), jugador=titlecase(row[1]), grupo=(row[2] or "").strip())
        vals = [num(row[3 + i]) for i in range(6)]
        for k, v in zip(METRICS, vals):
            rec[k] = dict(obj=None, real=v, dif=None) if v is not None else dict(obj=None, real=None, dif=None)
        rec["velMax"] = num(row[9])
        rec["playerLoad"] = num(row[10])
        rec["duracion"] = (str(row[11]).strip() if row[11] not in (None, "·", "") else None)
        if all(v is None for v in vals) and rec["playerLoad"] is None:
            rec["estado"] = "na"
        # bloque OBJETIVO (col N en adelante) que escribe el pipeline en los partidos de Liga
        if len(row) > 18 and str(hdr[13] or "").startswith("Obj"):
            for k, i in zip(METRICS, range(13, 19)):
                o = num(row[i])
                if o is not None and rec[k]["real"] is not None:
                    rec[k]["obj"] = o
                    rec[k]["dif"] = round(rec[k]["real"] - o, 1)
        players.append(rec)
    team = None
    if media:
        team = {}
        for k, i in zip(METRICS, range(3, 9)):
            v = num(media[i])
            team[k] = dict(obj=None, real=v, dif=None)
        team["velMax"] = num(media[9])
        team["playerLoad"] = num(media[10])
        if len(media) > 18 and str(hdr[13] or "").startswith("Obj"):
            for k, i in zip(METRICS, range(13, 19)):
                o = num(media[i])
                if o is not None:
                    team[k]["obj"] = o
                    team[k]["dif"] = round(team[k]["real"] - o, 1) if team[k]["real"] is not None else None
    team = team_extras(team, players)
    if team and not _hecha(players):
        for k in METRICS:
            if isinstance(team.get(k), dict):
                team[k]["real"] = team[k]["dif"] = None
        team["velMax"] = team["playerLoad"] = None
        team.pop("duracion", None)
    # nota: A2 + cualquier nota "ESTIMADO…" del pie (p.ej. GPS extraviado).
    nota = str(a2).strip()
    estimado = False
    for r in range(hi + 1, ws.max_row + 1):
        c = str(ws.cell(r, 1).value or "").strip()
        if c[:8].upper() == "ESTIMADO":
            estimado = True
            nota = c if (not nota or "pendiente" in nota.lower()) else nota + " · " + c
            break
    # aviso por jugador: línea del pie "Apellido, N.: ... estimado ..." (p.ej. fallo de GPS)
    for r in range(hi + 1, ws.max_row + 1):
        c = str(ws.cell(r, 1).value or "").strip()
        if not c or c[:8].upper() == "ESTIMADO" or "estimad" not in c.lower():
            continue
        for p in players:
            nom = str(p.get("jugador") or "").strip()
            if nom and c.lower().startswith(nom.lower()):
                p["estimado"] = True
    marcar_proxies(ws, players)
    obj_nota = ws.cell(hi - 1, 14).value if str(ws.cell(hi, 14).value or "").startswith("Obj") else None
    out = dict(date=iso(date), role="Partido", rival=rival, nota=nota, titulo=a1,
               estimado=estimado, players=players, teamAvg=team)
    if obj_nota:
        out["objNota"] = str(obj_nota)
    return out


def parse_extra(ws):
    """Hoja 'Extra_*_GPS': sesión individual/rehab controlado fuera de la
    planificación semanal, solo para los jugadores que aparecen en la hoja
    (mismo layout de 12 columnas que un partido, sin objetivo ni media)."""
    a1 = ws.cell(1, 1).value or ""
    a2 = ws.cell(2, 1).value or ""
    date = find_date(a1) or find_date(a2)
    hi, hdr = header_row(ws)
    prows, _media = player_rows(ws, hi)
    players = []
    for row in prows:
        rec = dict(dorsal=int(row[0]), jugador=titlecase(row[1]), grupo=(row[2] or "").strip())
        vals = [num(row[3 + i]) for i in range(6)]
        for k, v in zip(METRICS, vals):
            rec[k] = dict(obj=None, real=v, dif=None)
        rec["velMax"] = num(row[9])
        rec["playerLoad"] = num(row[10])
        rec["duracion"] = (str(row[11]).strip() if row[11] not in (None, "·", "") else None)
        if len(row) > 12 and num(row[12]) is not None:   # distancia en sprint (solo readaptación)
            rec["distSprint"] = num(row[12])
        players.append(rec)
    return dict(date=iso(date), titulo=str(a1).strip(), nota=str(a2).strip(),
               players=players, soloJugadores=[p["dorsal"] for p in players])


_PARTIDOS_REF = None


def marcar_partido_filial(key, ex):
    """Un Extra que cuenta como partido para la REF de alguno de sus jugadores (partido con el
    juvenil/filial, `procesar --extra --ref-duracion`) sale también en la pestaña Partidos de
    ese jugador: partidoFilial = [dorsales] + rival sacado del título."""
    global _PARTIDOS_REF
    if _PARTIDOS_REF is None:
        try:
            with open(os.path.join(GPS_DIR, "ref_componentes.json"), encoding="utf-8") as f:
                comp = json.load(f)
            _PARTIDOS_REF = {int(d): set((v.get("partidos") or {}).keys()) for d, v in comp.items()}
        except (OSError, ValueError):
            _PARTIDOS_REF = {}
    dors = [d for d in ex.get("soloJugadores", []) if key in _PARTIDOS_REF.get(d, ())]
    if not dors:
        return
    t = ex.get("titulo", "").split("—", 1)[-1].strip()
    t = re.sub(r"^(partido\s+)?(juvenil|juv)\.?\s*(vs\.?\s*)?", "", t, flags=re.I).strip()
    if re.fullmatch(r"\d*", t):
        t = ""
    ex["partidoFilial"] = dors
    ex["rival"] = t.title() if t.isupper() else t


def parse_acumulado(ws):
    hi, hdr = header_row(ws)
    prows, media = player_rows(ws, hi)
    a3 = ws.cell(3, 1).value or ""
    a4 = ws.cell(4, 1).value or ""

    def rowrec(row):
        rec = dict(dorsal=int(row[0]), jugador=titlecase(row[1]), grupo=(row[2] or "").strip())
        for k, base in zip(METRICS, range(3, 3 + 18, 3)):
            rec[k] = dict(obj=num(row[base]), real=num(row[base + 1]), dif=num(row[base + 2]))
        return rec

    players = [rowrec(r) for r in prows]
    team = None
    if media:
        team = {}
        for k, base in zip(METRICS, range(3, 3 + 18, 3)):
            team[k] = dict(obj=num(media[base]), real=num(media[base + 1]), dif=num(media[base + 2]))
    return dict(players=players, teamAvg=team, semana=a3, nota=a4)


def parse_carga_ac(ws):
    hi, hdr = header_row(ws)
    n = len(hdr)
    # La hoja trae 1 bloque (solo PL) en los micros antiguos, o 3 bloques
    # (PL, HSR, Sprint) desde M8: cada bloque = [ACWR x, <métrica Sxx...>, aguda, crónica].
    SUF = {"PL": "", "HSR": "Hsr", "SPRINT": "Sprint"}
    starts = []
    for j in range(n):
        mm = re.match(r"\s*ACWR(?:\s+(PL|HSR|Sprint))?\s*$", str(hdr[j] or ""), re.I)
        if mm:
            starts.append((j, SUF[(mm.group(1) or "PL").upper()]))
    if not starts:
        starts = [(3, "")]
    blocks = []
    for i, (j, suf) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else n
        blocks.append((j, end, suf))

    prows, media = player_rows(ws, hi)

    def block_vals(row, j, end, suf):
        d = {"acwr" + suf: num(row[j]),
             "cargaAguda" + suf: num(row[end - 2]),
             "cargaCronica" + suf: num(row[end - 1])}
        if suf == "":  # solo el bloque PL guarda las columnas por sesión (para la gráfica)
            for c in range(j + 1, end - 2):
                m = re.search(r"PL\s+(S\d+\w*|PT\d+|J\d+|COPA\d+)", str(hdr[c] or ""))
                if m:
                    d["pl" + m.group(1)] = num(row[c])
        return d

    players = []
    for row in prows:
        rec = dict(dorsal=int(row[0]), jugador=titlecase(row[1]), grupo=(row[2] or "").strip())
        for b in blocks:
            rec.update(block_vals(row, *b))
        players.append(rec)
    team = None
    if media:
        team = {}
        for b in blocks:
            team.update(block_vals(media, *b))
    a2 = ws.cell(2, 1).value or ""
    a3 = ws.cell(3, 1).value or ""
    calc = find_date(a2)
    if not calc:
        m = re.search(r"[Ff]echa de c[aá]lculo[^(]*\((\d{1,2})/(\d{1,2})", a2)
        if m:
            calc = dt.date(2026, int(m.group(2)), int(m.group(1)))
    return dict(players=players, teamAvg=team, nota=(a2 + " " + a3).strip(),
                calcISO=iso(calc))


# ---------------------------------------------------------------- microciclos
def week_label(a3, n):
    m = re.search(r"SEMANA:\s*([^·]+)", a3 or "")
    if m:
        return m.group(1).strip()
    m = re.search(r"MICROCICLO\s*\d+\s*\(([^)]+)\)", a3 or "")
    return (m.group(1).strip() if m else f"Microciclo {n}")


def load_microcycle(path):
    n = int(re.search(r"Microciclo (\d+)", path).group(1))
    wb = openpyxl.load_workbook(path, data_only=True)
    sesiones, partidos, extras, orden = {}, {}, {}, []
    for name in wb.sheetnames:
        if not name.endswith("_GPS"):
            continue
        key = name[:-4]
        # sesiones (Sxx) y partidos (PTx / Jx) van a "orden" normal. Las hojas
        # "Extra_*" (rehab controlado fuera de la planificación semanal) NO
        # entran en orden/cargasObjetivo/Disponibilidad: son visibles solo
        # para los jugadores de esa hoja (y el entrenador) — ver "extras".
        if not re.match(r"(S\d+|PT\d+|J\d+|COPA\d+)\w*$", key):
            if key.lower().startswith("extra"):
                extras[key] = parse_extra(wb[name])
                marcar_partido_filial(key, extras[key])
            continue
        a1 = str(wb[name].cell(1, 1).value or "").upper()
        # hoja de partido: PTx_GPS (pretemporada) o Jx_GPS (liga); A1 empieza por "PARTIDO"
        if a1.startswith("PARTIDO") or re.match(r"(PT|J|COPA)\d", key):
            partidos[key] = parse_match(wb[name])
            orden.append(("partido", key, partidos[key]["date"]))
        else:
            # S6a/S6b -> se mantienen separadas (así están en el Excel)
            sesiones[key] = parse_session(wb[name])
            orden.append(("sesion", key, sesiones[key]["date"]))
    orden.sort(key=lambda t: (t[2] or "9999"))
    # Extra de una semana de parón anterior (sin microciclo propio): cuenta en el ACWR por su
    # fecha, pero no en el acumulado de esta semana (igual que pipeline/acumulado.py)
    if orden and orden[0][2]:
        f0 = dt.date.fromisoformat(orden[0][2])
        lunes = (f0 - dt.timedelta(days=f0.weekday())).isoformat()
        for ex in extras.values():
            if ex.get("date") and ex["date"] < lunes:
                ex["previa"] = True

    acu_name = "Acumulado" if "Acumulado" in wb.sheetnames else "CARGAS_OBJETIVO"
    acu = parse_acumulado(wb[acu_name])
    cac = parse_carga_ac(wb["CARGA_AC"])

    tipo = None
    for _, k, _ in orden:
        s = sesiones.get(k)
        if s and s["tipo"]:
            tipo = s["tipo"]
            break

    ses_keys = [k for kind, k, _ in orden if kind == "sesion"]

    def any_load(src):
        return src is not None and any(p.get("playerLoad") is not None for p in src["players"])
    done_dates = [dat for kind, k, dat in orden
                  if dat and any_load(sesiones.get(k) or partidos.get(k))]

    a3 = acu["semana"]
    # el día real del último dato manda sobre la nota "fecha de cálculo" (que a veces viene desfasada)
    calc = (max(done_dates) if done_dates
            else (cac["calcISO"] or (orden[-1][2] if orden else None)))

    # ¿todas las sesiones Y partidos del microciclo tienen datos?
    completo = bool(orden) and all(any_load(sesiones.get(k) or partidos.get(k))
                                   for kind, k, _ in orden)

    # el "activo" lo decide main() (siempre el microciclo más reciente); aquí solo la meta base
    meta = dict(n=n, titulo=f"Microciclo {n}", tipo=tipo,
                semana=week_label(a3, n), temporada="2026-27",
                calculoISO=calc,
                calculoFecha=(dt.date.fromisoformat(calc).strftime("%d/%m") if calc else "—"),
                estado="cerrado", completo=completo)

    # cargasObjetivo (solo sesiones): obj = del Excel (ya es solo-sesiones), real = Σ sesiones
    # + sesiones "extra" (el Acumulado del propio Excel también las suma al real, aunque no
    # tengan objetivo propio)
    cargas_obj = build_sessions_only(sesiones, ses_keys, acu, extras)

    return n, dict(
        meta=meta,
        orden=[dict(tipo=kind, key=k) for kind, k, _ in orden],
        sesiones=sesiones, partidos=partidos, extras=extras,
        cargasObjetivo=cargas_obj,
        cargasSemana=dict(players=acu["players"], teamAvg=acu["teamAvg"],
                          nota="Acumulado de toda la semana: sesiones de entrenamiento + partido(s). " + acu["nota"]),
        cargaAC=dict(players=cac["players"], teamAvg=cac["teamAvg"], nota=cac["nota"]),
    ), cac


def _fuera_media():
    """[(dorsal, desde, hasta)] de GPS/estados_jugadores.json: objetivo individual, fuera de la media."""
    ruta = os.path.join(GPS_DIR, "estados_jugadores.json")
    if not os.path.exists(ruta):
        return []
    with open(ruta, encoding="utf-8") as f:
        return [(int(x["dorsal"]), x["desde"], x["hasta"]) for x in json.load(f).get("fuera_media", [])]


FUERA_MEDIA = _fuera_media()


def _obj_manuales():
    """{(key, dorsal)} con objetivo fijado a mano (readaptación con objetivos individuales)."""
    ruta = os.path.join(GPS_DIR, "estados_jugadores.json")
    if not os.path.exists(ruta):
        return set()
    with open(ruta, encoding="utf-8") as f:
        om = json.load(f).get("objetivos_manuales", {})
    return {(k, int(d)) for k, v in om.items() for d in v}


OBJ_MANUAL = _obj_manuales()


def es_fuera_media(dorsal, iso):
    return bool(iso) and any(d == dorsal and a <= iso <= b for d, a, b in FUERA_MEDIA)


def build_sessions_only(sesiones, ses_keys, acu, extras=None):
    extras = extras or {}
    for sk in ses_keys:                       # marca por sesión (app y dashboard lo excluyen de la media)
        for x in sesiones[sk]["players"]:
            if es_fuera_media(x["dorsal"], sesiones[sk].get("date")):
                x["fueraMedia"] = True
            if (sk, x["dorsal"]) in OBJ_MANUAL:
                x["readaptObj"] = True
    obj_by = {p["dorsal"]: p for p in acu["players"]}
    players = []
    for dor, ap in obj_by.items():
        rec = dict(dorsal=dor, jugador=ap["jugador"], grupo=ap["grupo"])
        # quien tiene objetivo semanal acumula solo desde su primer día con objetivo (la
        # readaptación previa no se compara con el objetivo); sin objetivo: todo, informativo
        def _pr(s):
            return next((x for x in s["players"] if x["dorsal"] == dor), None)

        def _con_obj(pr):
            return pr is not None and any(isinstance(pr.get(m), dict) and pr[m].get("obj") is not None
                                          for m in METRICS)
        desde = next((sesiones[sk]["date"] for sk in ses_keys if _con_obj(_pr(sesiones[sk]))), None)
        for k in METRICS:
            o = ap[k]["obj"]
            # objetivo "a fecha" = Σ Obj de las sesiones de la semana que ya se han hecho
            of, has_of = 0, False
            for sk in ses_keys:
                pr = _pr(sesiones[sk])
                if _hecha(sesiones[sk]["players"]) and pr and pr.get(k) and pr[k].get("obj") is not None:
                    of += pr[k]["obj"]
                    has_of = True
            real = 0
            has = False
            for sk in ses_keys:
                pr = _pr(sesiones[sk])
                if desde is not None and not _con_obj(pr):
                    continue
                if pr and pr[k] and pr[k]["real"] is not None:
                    real += pr[k]["real"]
                    has = True
            for ex in extras.values():
                if ex.get("previa"):
                    continue
                if desde is not None and (ex.get("date") or "") < desde:
                    continue
                pr = _pr(ex)
                if pr and pr.get(k) and pr[k]["real"] is not None:
                    real += pr[k]["real"]
                    has = True
            rec[k] = dict(obj=o, real=(round(real, 2) if has else None),
                          dif=(round(real - o, 2) if (has and o is not None) else None),
                          objFecha=(round(of, 1) if has_of else None))
        players.append(rec)
    # media del equipo = jugadores con objetivo semanal (si aún no tienen real cuentan 0), como el Excel
    team = {}
    for p in players:
        if any(es_fuera_media(p["dorsal"], sesiones[sk].get("date")) for sk in ses_keys):
            p["fueraMedia"] = True
    con_obj = [p for p in players if any(p[m]["obj"] is not None for m in METRICS) and not p.get("fueraMedia")]
    for k in METRICS:
        o = acu["teamAvg"][k]["obj"] if acu["teamAvg"] else None
        n = len(con_obj)
        r = round(sum(p[k]["real"] or 0 for p in con_obj) / n, 1) if n else None
        of = round(sum(p[k]["objFecha"] or 0 for p in con_obj) / n, 1) if n else None
        team[k] = dict(obj=o, real=r, dif=(None if (o is None or r is None) else round(r - o, 1)), objFecha=of)
    return dict(players=players, teamAvg=team,
                nota="Objetivo acumulado de las sesiones de entrenamiento de la semana (sin partido).")


# ---------------------------------------------------------------- serie diaria de Player Load
def _rolling_asof(days_dict, dor, asof_date):
    """aguda(7d)/crónica(28d)/ACWR de una métrica para un jugador, a fecha asof_date."""
    w = sum(days_dict.get((asof_date - dt.timedelta(days=k)).isoformat(), {}).get(dor, 0) or 0 for k in range(7))
    mo = sum(days_dict.get((asof_date - dt.timedelta(days=k)).isoformat(), {}).get(dor, 0) or 0 for k in range(28))
    a, c = w / 7, mo / 28
    return round(a, 2), round(c, 2), (round(a / c, 2) if c else 0.0)


def build_series(all_days, all_days_hsr, all_days_spr, micro_data, cac_by_n):
    """all_days: dict iso_date -> {dorsal: pl}. Rellena cargaAC[i].serie de CADA microciclo
    con fecha de cálculo: ventana de 28 días que acaba en su fecha de cálculo. El activo la usa
    en la pestaña Carga A:C; los cerrados, en Historial."""
    for n, m in micro_data.items():
        calc = m["meta"]["calculoISO"]
        if not calc:
            continue
        extras = m.get("extras", {})
        # si una sesión "extra" tiene fecha posterior al cálculo normal del
        # microciclo, se alarga la ventana hasta ese día: para quien NO tuvo
        # esa sesión, ese día cuenta como descanso (PL 0) en su ACWR — para
        # quien sí la tuvo, su ACWR de Excel (CARGA_AC) ya está fechado ahí.
        extra_dates = [s["date"] for s in extras.values() if s.get("date")]
        asof_iso = max([calc] + extra_dates)
        extendido = asof_iso != calc
        asof = dt.date.fromisoformat(asof_iso)
        dias = [(asof - dt.timedelta(days=k)) for k in range(27, -1, -1)]
        m["cargaAC"]["serieDias"] = [d.isoformat() for d in dias]
        # etiqueta de sesión por día (según ESTE microciclo)
        seslabel = {}
        for kind, k, _ in [(o["tipo"], o["key"], None) for o in m["orden"]]:
            src = m["sesiones"].get(k) or m["partidos"].get(k)
            if src and src["date"]:
                seslabel[src["date"]] = k
        for ek, ex in extras.items():
            if ex.get("date"):
                seslabel.setdefault(ex["date"], "Extra")
        # dorsales cuyo ACWR de Excel (CARGA_AC) está fechado exactamente en asof_iso:
        # todo el equipo si no se alargó la ventana, o solo quien tuvo el extra de ese día.
        excel_asof = set(p["dorsal"] for p in m["cargaAC"]["players"]) if not extendido else set()
        for ex in extras.values():
            if ex.get("date") == asof_iso:
                excel_asof.update(ex.get("soloJugadores", []))
        for p in m["cargaAC"]["players"]:
            dor = p["dorsal"]
            pl = []
            for d in dias:
                pl.append(all_days.get(d.isoformat(), {}).get(dor, 0) or 0)
            aguda, cron, acwr, ses = [], [], [], []
            for i, d in enumerate(dias):
                w = sum(all_days.get((d - dt.timedelta(days=k)).isoformat(), {}).get(dor, 0) or 0 for k in range(7))
                mo = sum(all_days.get((d - dt.timedelta(days=k)).isoformat(), {}).get(dor, 0) or 0 for k in range(28))
                a, c = round(w / 7), round(mo / 28)
                aguda.append(a)
                cron.append(c)
                acwr.append(round(a / c, 2) if c else 0.0)
                ses.append(seslabel.get(d.isoformat(), "") if pl[i] else "")
            # el último punto lo fija el Excel SOLO si su CARGA_AC está fechado justo
            # ahí (si alargamos la ventana por un extra, el resto se queda con nuestro
            # recálculo — su último día real de Excel es el anterior, no éste)
            if dor in excel_asof:
                if p.get("cargaAguda") is not None:
                    aguda[-1] = round(p["cargaAguda"])
                if p.get("cargaCronica") is not None:
                    cron[-1] = round(p["cargaCronica"])
                if p.get("acwr") is not None:
                    acwr[-1] = p["acwr"]
            elif extendido:
                # sin extra ese día: se actualiza también el ACWR "de cabecera" (PL, HSR,
                # Sprint) con nuestro propio recálculo — el de Excel se quedó en el día
                # anterior y no cuenta el descanso de hoy.
                p["acwr"], p["cargaAguda"], p["cargaCronica"] = acwr[-1], aguda[-1], cron[-1]
                for suf, dias_met in (("Hsr", all_days_hsr), ("Sprint", all_days_spr)):
                    a2, c2, ac2 = _rolling_asof(dias_met, dor, asof)
                    p["acwr" + suf], p["cargaAguda" + suf], p["cargaCronica" + suf] = ac2, a2, c2
            p["serie"] = dict(pl=pl, aguda=aguda, cronica=cron, acwr=acwr, ses=ses)

        # serie de la MEDIA DEL EQUIPO (media diaria de los jugadores de campo con datos)
        field = [p for p in m["cargaAC"]["players"] if p["grupo"]]
        def col_mean(key, i):
            vals = [p["serie"][key][i] for p in field if p["serie"][key][i]]
            return round(sum(vals) / len(vals)) if vals else 0
        tpl = [col_mean("pl", i) for i in range(28)]
        tag_ = [col_mean("aguda", i) for i in range(28)]
        tcr = [col_mean("cronica", i) for i in range(28)]
        tac = [round(tag_[i] / tcr[i], 2) if tcr[i] else 0.0 for i in range(28)]
        tse = [seslabel.get(d.isoformat(), "") if tpl[i] else "" for i, d in enumerate(dias)]
        ta = m["cargaAC"].get("teamAvg") or {}
        # la media de equipo del Excel también queda desfasada un día si alargamos
        # la ventana por un extra (solo 3 jugadores cambiaron, no todo el equipo)
        if not extendido:
            if ta.get("cargaAguda") is not None:
                tag_[-1] = round(ta["cargaAguda"])
            if ta.get("cargaCronica") is not None:
                tcr[-1] = round(ta["cargaCronica"])
            if ta.get("acwr") is not None:
                tac[-1] = ta["acwr"]
        m["cargaAC"]["serieTeam"] = dict(pl=tpl, aguda=tag_, cronica=tcr, acwr=tac, ses=tse)


# ---------------------------------------------------------------- avisos push
def _load_env():
    env = {}
    p = os.path.join(os.path.dirname(__file__), ".env")
    if os.path.exists(p):
        for line in open(p, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def _first_name(nom):
    # "Espiñeiro, A." -> "Espiñeiro A." (con inicial: hay apellidos repetidos, p.ej. dos Catalá)
    partes = str(nom or "").split(",")
    ap = partes[0].strip()
    ini = partes[1].strip() if len(partes) > 1 else ""
    return (ap + " " + ini).strip() or str(nom or "").strip()


def _danger_line(DATA):
    """Jugadores con ACWR de HSR o Sprints en zona de peligro (>1,30) en el micro activo."""
    activo = next((k for k in DATA if re.match(r"^M\d+$", k)
                   and DATA[k].get("meta", {}).get("estado") == "activo"), None)
    if not activo:
        return ""
    calc = DATA[activo]["meta"].get("calculoISO")
    primera = {p["dorsal"]: p.get("primeraFecha") for p in DATA["refPartido"]["players"]}
    dispo = {p["dorsal"]: p.get("dispo") for p in DATA["refPartido"]["players"]}

    def base_ok(dor):
        # se excluye a quien está de baja/readaptación (su ACWR se dispara por
        # falta de carga reciente, no por sobrecarga — ya se avisa en Disponibilidad)
        # y a quien lleva <21 días en el equipo (fichajes recientes, sin histórico).
        if dispo.get(dor) not in (None, "ok"):
            return False
        pf = primera.get(dor)
        if not pf or not calc:
            return True
        return (dt.date.fromisoformat(calc) - dt.date.fromisoformat(pf)).days >= 21

    hsr, spr = [], []
    for p in DATA[activo]["cargaAC"]["players"]:
        if (p.get("acwrHsr") or 0) > 1.30 and base_ok(p["dorsal"]):
            hsr.append(_first_name(p["jugador"]))
        if (p.get("acwrSprint") or 0) > 1.30 and base_ok(p["dorsal"]):
            spr.append(_first_name(p["jugador"]))
    parts = []
    if hsr:
        parts.append("HSR: " + ", ".join(hsr))
    if spr:
        parts.append("Sprints: " + ", ".join(spr))
    return (" ⚠️ ACWR alto — " + " · ".join(parts)) if parts else ""


def notificar(DATA=None):
    """Llama a la Edge Function gps-notify: manda un push a los jugadores suscritos."""
    import urllib.request
    import urllib.error
    env = _load_env()
    base = env.get("SUPABASE_URL", "https://laqwymoxwegemdjlqqya.supabase.co").rstrip("/")
    secret = env.get("GPS_NOTIFY_SECRET")
    anon = env.get("SUPABASE_ANON_KEY", "")
    if not secret:
        print("  aviso NO enviado: falta GPS_NOTIFY_SECRET en .env (copia .env.example a .env)")
        return
    body_txt = f"Datos de GPS actualizados · {dt.datetime.now().strftime('%d/%m %H:%M')}"
    if DATA:
        body_txt += _danger_line(DATA)
    payload = json.dumps({
        "title": "Carga GPS",
        "body": body_txt,
        "url": "./jugador.html",
    }).encode("utf-8")
    req = urllib.request.Request(
        base + "/functions/v1/gps-notify", data=payload, method="POST",
        headers={"Content-Type": "application/json",
                 "x-gps-secret": secret,
                 "apikey": anon,
                 "Authorization": "Bearer " + anon})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            print("  aviso enviado:", r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        print("  aviso ERROR", e.code, e.read().decode("utf-8", "replace"))
    except Exception as e:
        print("  aviso ERROR:", e)


def compute_primera_fecha(micro_data):
    """dorsal -> primer día (ISO) en el que aparece en cualquier sesión/partido.
    Sirve para no disparar avisos de ACWR por poca base histórica (fichajes)."""
    first = {}
    for m in micro_data.values():
        for bucket in (m["sesiones"], m["partidos"]):
            for s in bucket.values():
                d = s.get("date")
                if not d:
                    continue
                for p in s["players"]:
                    dor = p["dorsal"]
                    if dor not in first or d < first[dor]:
                        first[dor] = d
    return first


def salidas():
    """Dorsales que han dejado el equipo (`gps.py salida`): fuera de las listas de plantilla actual;
    sus datos siguen en los microciclos en los que estuvo."""
    ruta = os.path.join(GPS_DIR, "estados_jugadores.json")
    if not os.path.exists(ruta):
        return set()
    with open(ruta, encoding="utf-8") as f:
        sal = json.load(f).get("salidas", {})
    hoy = dt.date.today().isoformat()
    return {int(d) for d, x in sal.items() if x["desde"] <= hoy}


def compute_dispo(micro_data, ref_players):
    """Marca la disponibilidad de cada jugador:
      - ok     : ha entrenado normal o jugado un partido en los últimos ~6 días
      - rehab  : sin entrenar normal, pero con trabajo individual reciente (readaptación)
      - baja   : sin entrenar normal ni jugar (lesión / baja)
    Si existe GPS/estados_jugadores.json (lo mantiene gps.py) manda su estado vigente: así un
    descanso o gestión de cargas de varios días no se confunde con una baja.
    """
    ruta_est = os.path.join(GPS_DIR, "estados_jugadores.json")
    if os.path.exists(ruta_est):
        with open(ruta_est, encoding="utf-8") as f:
            vig = json.load(f).get("vigente", {})
        for p in ref_players:
            e = vig.get(str(p["dorsal"]), {}).get("estado", "full")
            p["dispo"] = {"lesion": "baja", "rehab": "rehab"}.get(e, "ok")
        return
    ev = []  # (iso, dorsal, clase)  clase: normal | rehab | match | na
    for m in micro_data.values():
        for s in m["sesiones"].values():
            if not s.get("date"):
                continue
            for p in s["players"]:
                est = p.get("estado")
                ev.append((s["date"], p["dorsal"],
                           "rehab" if est == "rehab" else ("na" if est == "na" else "normal")))
        for s in m["partidos"].values():
            if not s.get("date"):
                continue
            for p in s["players"]:
                ev.append((s["date"], p["dorsal"], "na" if p.get("estado") == "na" else "match"))
    real = [e for e in ev if e[2] != "na"]
    if not real:
        return
    cutoff = max(e[0] for e in real)                      # último día con actividad real
    cut = dt.date.fromisoformat(cutoff)
    lim_ok = (cut - dt.timedelta(days=6)).isoformat()     # "entrena normal" = en la última semana
    lim_reh = (cut - dt.timedelta(days=13)).isoformat()   # readaptación = últimas 2 semanas
    for p in ref_players:
        mine = [(d, c) for (d, dor, c) in ev if dor == p["dorsal"] and d <= cutoff]
        activo = any(c in ("normal", "match") and d >= lim_ok for d, c in mine)
        # dos eventos seguidos "no participó"/"rehab" (sesión/partido) tras su última actividad = baja ya,
        # sin esperar a que pasen 6 días (p.ej. lesión con el parte ya en el Excel)
        ultimos = [c for d, c in sorted(mine, key=lambda x: x[0])][-2:]
        if activo and len(ultimos) == 2 and all(c in ("na", "rehab") for c in ultimos):
            activo = False
        if activo:
            p["dispo"] = "ok"
        elif any(c == "rehab" and d >= lim_reh for d, c in mine):
            p["dispo"] = "rehab"
        elif any(c in ("normal", "match", "rehab") for d, c in mine):
            p["dispo"] = "baja"
        else:
            p["dispo"] = "ok"  # nunca ha aparecido con datos: no marcamos


# ---------------------------------------------------------------- main
def _minutos(dur):
    """'1:39:16' / '0:08:49' / '99.3' -> minutos (float)."""
    if dur in (None, ""):
        return None
    s = str(dur).strip()
    if ":" in s:
        p = [int(x) for x in s.split(":")]
        return p[0] * 60 + p[1] + p[2] / 60 if len(p) == 3 else p[0] + p[1] / 60
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return None


def aplicar_objetivos_partido(micro_data, ref):
    """Objetivo de cada jugador en los partidos de Liga (J2 en adelante): lo que habría hecho con
    su REF_PARTIDO de justo antes de ese partido en los minutos que jugó (fórmula de fatiga
    inversa, T = duración real del partido). J1 y amistosos: sin objetivo (sin historial de REF)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from pipeline import ref_historial
    ruta_log = os.path.join(GPS_DIR, "pipeline_ref_log.json")
    log = json.load(open(ruta_log, encoding="utf-8")) if os.path.exists(ruta_log) else {}
    eventos, partidos = [], []
    for m in micro_data.values():
        for k, s in m["partidos"].items():
            mj = re.match(r"J(\d+)$", k)
            if not mj or int(mj.group(1)) < 2 or s.get("estimado") or not s.get("date"):
                continue
            mins = {p["dorsal"]: _minutos(p.get("duracion")) for p in s["players"]}
            T = max([v for v in mins.values() if v] or [0]) or None
            if not T:
                continue                                  # partido aún sin datos
            reales = {p["dorsal"]: ({k2: (p.get(k2) or {}).get("real") for k2 in METRICS}, mins[p["dorsal"]])
                      for p in s["players"] if not p.get("estimado") and mins.get(p["dorsal"])
                      and (p.get("distancia") or {}).get("real") is not None}
            eventos.append((s["date"], k, reales, T))
            partidos.append((k, s, mins, T))
        for k, s in m.get("extras", {}).items():
            if k in log and s.get("date"):
                reales = {p["dorsal"]: ({k2: (p.get(k2) or {}).get("real") for k2 in METRICS},
                                        _minutos(p.get("duracion"))) for p in s["players"]}
                eventos.append((s["date"], k, reales, log[k].get("duracion")))
    antes = ref_historial.ref_antes(ref, eventos, log)
    for k, s, mins, T in partidos:
        if s.get("objNota"):
            continue          # el Excel ya trae el objetivo (lo escribe el pipeline): manda el Excel
        r_ant = antes.get(k, {})
        con_obj = []
        for p in s["players"]:
            if (p.get("distancia") or {}).get("real") is None or not mins.get(p["dorsal"]):
                continue
            obj = ref_historial.objetivo_partido(r_ant.get(p["dorsal"]), mins[p["dorsal"]], T)
            if not obj:
                continue
            for m in METRICS:
                c = p.get(m) or {}
                c["obj"] = obj[m]
                c["dif"] = round(c["real"] - obj[m], 1) if c.get("real") is not None and obj[m] is not None else None
                p[m] = c
            con_obj.append(p)
        ta = s.get("teamAvg") or {}
        for m in METRICS:
            vals = [p[m]["obj"] for p in con_obj if p[m].get("obj") is not None]
            if isinstance(ta.get(m), dict) and vals:
                ta[m]["obj"] = round(sum(vals) / len(vals), 1)
                ta[m]["dif"] = round(ta[m]["real"] - ta[m]["obj"], 1) if ta[m].get("real") is not None else None
        s["objNota"] = (f"Objetivo = lo que habría hecho cada jugador con su REF_PARTIDO de antes de este partido "
                        f"en los minutos que jugó (fórmula de fatiga, duración del partido {T:.1f}')."
                        + (" REF previa reconstruida (±0,1)." if log.get(k, {}).get("bloqueado") else ""))


def load_lesiones(ref_players):
    """Registro de lesiones (GPS/lesiones.json, lo mantiene gps.py): baja, alta, tipo."""
    ruta = os.path.join(GPS_DIR, "lesiones.json")
    if not os.path.exists(ruta):
        return []
    with open(ruta, encoding="utf-8") as f:
        lst = json.load(f)
    nombres = {r["dorsal"]: r["jugador"] for r in ref_players}
    return [dict(l, jugador=nombres.get(l["dorsal"], f"#{l['dorsal']}")) for l in lst]


def load_whoop():
    """Datos de Whoop por sesión (GPS/whoop.json, prueba con jugadores en readaptación)."""
    ruta = os.path.join(GPS_DIR, "whoop.json")
    if not os.path.exists(ruta):
        return []
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def main():
    if "--solo-avisar" in sys.argv:
        # manda el push con el data.js ya generado (el pipeline lo usa DESPUÉS del git push,
        # para que el aviso llegue cuando GitHub Pages ya tiene los datos nuevos)
        with open(OUT, encoding="utf-8") as f:
            txt = f.read()
        notificar(json.loads(txt[txt.index("=") + 1:].strip().rstrip(";")))
        return
    coef, ref, ref_notas = load_tipo()

    paths = sorted(glob.glob(os.path.join(MICRO_DIR, "Microciclo *.xlsx")),
                   key=lambda p: int(re.search(r"(\d+)", os.path.basename(p)).group(1)))
    micro_data = {}
    cac_by_n = {}
    all_days = {}       # iso -> {dorsal: playerLoad}
    all_days_hsr = {}   # iso -> {dorsal: hsr real}
    all_days_spr = {}   # iso -> {dorsal: sprint real}
    velmax_match = {}
    velmax_sess = {}
    partidos_jugados = {}

    def _add_day(dst, date, dor, val):
        if date and val is not None:
            dst.setdefault(date, {})[dor] = val

    velmax_hist = {}   # {dorsal: [(fecha, velMax de partido o entreno)]} para el cambio de REF
    for path in paths:
        n, m, cac = load_microcycle(path)
        micro_data[n] = m
        cac_by_n[n] = cac
        # recolecta PL/HSR/Sprint diario + velmax + partidos
        for k, s in list(m["sesiones"].items()):
            for p in s["players"]:
                _add_day(all_days, s["date"], p["dorsal"], p.get("playerLoad"))
                _add_day(all_days_hsr, s["date"], p["dorsal"], (p.get("hsr") or {}).get("real"))
                _add_day(all_days_spr, s["date"], p["dorsal"], (p.get("sprint") or {}).get("real"))
                if p.get("velMax") is not None and not p.get("proxyDe") and not p.get("estimado"):
                    velmax_sess[p["dorsal"]] = max(velmax_sess.get(p["dorsal"], 0), p["velMax"])
                    velmax_hist.setdefault(p["dorsal"], []).append((s["date"], p["velMax"]))
        for k, s in list(m["partidos"].items()):
            valido_ref = k not in ("PT4",)   # PT4 anulado como referencia de partido
            for p in s["players"]:
                _add_day(all_days, s["date"], p["dorsal"], p.get("playerLoad"))
                _add_day(all_days_hsr, s["date"], p["dorsal"], (p.get("hsr") or {}).get("real"))
                _add_day(all_days_spr, s["date"], p["dorsal"], (p.get("sprint") or {}).get("real"))
                if valido_ref and p.get("velMax") is not None:
                    velmax_match[p["dorsal"]] = max(velmax_match.get(p["dorsal"], 0), p["velMax"])
                    velmax_hist.setdefault(p["dorsal"], []).append((s["date"], p["velMax"]))
                if valido_ref and p.get(METRICS[0]) and p[METRICS[0]]["real"] is not None:
                    partidos_jugados[p["dorsal"]] = partidos_jugados.get(p["dorsal"], 0) + 1
        # sesiones "extra" (fuera de planificación): su carga sí entra en la serie de
        # 28 días de esos jugadores, igual que ya lo tiene en cuenta el CARGA_AC del Excel
        for k, s in list(m.get("extras", {}).items()):
            for p in s["players"]:
                _add_day(all_days, s["date"], p["dorsal"], p.get("playerLoad"))
                _add_day(all_days_hsr, s["date"], p["dorsal"], (p.get("hsr") or {}).get("real"))
                _add_day(all_days_spr, s["date"], p["dorsal"], (p.get("sprint") or {}).get("real"))
                if p.get("velMax") is not None and not p.get("proxyDe") and not p.get("estimado"):
                    velmax_sess[p["dorsal"]] = max(velmax_sess.get(p["dorsal"], 0), p["velMax"])
                    velmax_hist.setdefault(p["dorsal"], []).append((s["date"], p["velMax"]))

    build_series(all_days, all_days_hsr, all_days_spr, micro_data, cac_by_n)
    aplicar_objetivos_partido(micro_data, ref)

    # nº de partidos que hay DETRÁS de la tabla REF_PARTIDO. Según las notas de la hoja,
    # la referencia vigente es la media de PT1-PT3, PT5-PT9 (PT4 anulado; días "Modified"
    # y la sustitución de GPS de Hernández fuera). Cierre de pretemporada tras PT9.
    # Desde el 14/09 la pretemporada cuenta como UN solo bloque y cada partido de Liga con
    # GPS real (J1 excluido, estimado sin GPS) se suma como un dato más — LIGA_REF recoge
    # esos partidos de Liga para que el contador de "partidos" los refleje.
    # LIGA_REF y los jugadores estimados de Liga se deducen de los datos (J2 en adelante con
    # GPS real; quien lleva la marca de "estimado" en el pie de la hoja no cuenta).
    REF_MATCHES = {"PT1", "PT2", "PT3", "PT5", "PT6", "PT7", "PT8", "PT9"}
    NO_REF = {(17, "PT2"), (24, "PT2"), (24, "PT3"), (23, "PT3"), (14, "PT3")}
    LIGA_REF = set()
    for m in micro_data.values():
        for k, s in m["partidos"].items():
            mj = re.match(r"J(\d+)$", k)
            if not mj or int(mj.group(1)) < 2 or s.get("estimado"):
                continue
            LIGA_REF.add(k)
            NO_REF |= {(p["dorsal"], k) for p in s["players"] if p.get("estimado")}
    partidos_ref = {}
    for n, m in sorted(micro_data.items()):
        for k, s in m["partidos"].items():
            if k not in REF_MATCHES and k not in LIGA_REF:
                continue
            for p in s["players"]:
                if (p["dorsal"], k) in NO_REF:
                    continue
                if p.get(METRICS[0]) and p[METRICS[0]]["real"] is not None:
                    partidos_ref[p["dorsal"]] = partidos_ref.get(p["dorsal"], 0) + 1

    # fichajes recientes: jugadores que ya aparecen en los datos pero aún no
    # tienen fila propia en REF_PARTIDO (Microciclo_Tipo.xlsx). Se añaden con
    # referencia vacía para que salgan en la plantilla y puedan usar la app.
    for n, m in micro_data.items():
        for bucket in (m["sesiones"], m["partidos"]):
            for s in bucket.values():
                for p in s["players"]:
                    d = p["dorsal"]
                    if d not in ref:
                        ref[d] = dict(dorsal=d, jugador=p.get("jugador") or f"#{d}",
                                      grupo=(p.get("grupo") or "").strip(),
                                      distancia=None, hmld=None, hsr=None,
                                      sprint=None, acc=None, dec=None)
        for p in m["cargaAC"]["players"]:
            d = p["dorsal"]
            if d not in ref:
                ref[d] = dict(dorsal=d, jugador=p.get("jugador") or f"#{d}",
                              grupo=(p.get("grupo") or "").strip(),
                              distancia=None, hmld=None, hsr=None,
                              sprint=None, acc=None, dec=None)

    # REF_PARTIDO: añade velMax (mejor registro de partido o entrenamiento, desde 12/12) y nº de partidos
    ref_players = []
    for dor, r in sorted(ref.items()):
        r = dict(r)
        vms = [v for v in (velmax_match.get(dor), velmax_sess.get(dor)) if v]
        r["velMax"] = max(vms) if vms else None
        r["partidos"] = partidos_ref.get(dor, partidos_jugados.get(dor, 0))
        ref_players.append(r)
    todos = ref_players                      # con los que ya no están (nombres de las lesiones)
    fuera = salidas()
    ref_players = [r for r in ref_players if r["dorsal"] not in fuera]
    field = ref_players
    tavg = {}
    for k in METRICS + ["velMax"]:
        vals = [p[k] for p in field if p.get(k) is not None]
        tavg[k] = round(sum(vals) / len(vals), 1 if k == "velMax" else 0)
        if k != "velMax":
            tavg[k] = int(tavg[k])

    # de qué datos sale cada REF (GPS/ref_componentes.json): pretemporada + cada partido (con su peso)
    from pipeline.ref_componentes import peso as RC_peso, ref_de as RC_ref
    ruta_comp = os.path.join(GPS_DIR, "ref_componentes.json")
    comp = json.load(open(ruta_comp, encoding="utf-8")) if os.path.exists(ruta_comp) else {}
    for r in ref_players:
        c = comp.get(str(r["dorsal"]), {})
        datos = []
        if c.get("pretemporada"):
            datos.append({"key": "Pret", "valores": c["pretemporada"]})
        for k, v in sorted((c.get("partidos") or {}).items(), key=lambda t: t[1].get("fecha", "")):
            datos.append({"key": "Juvenil" if k.startswith("Extra") else k, "fecha": v.get("fecha"),
                          "min": v.get("minutos"), "T": v.get("duracion"), "peso": round(RC_peso(v), 2),
                          "valores": {m: round(x, 1) for m, x in v["valores"].items()}})
        r["datosRef"] = datos
        # cuánto ha cambiado la REF con su último partido (misma fórmula, sin ese partido)
        partidos = c.get("partidos") or {}
        if partidos:
            ult_k, ult = max(partidos.items(), key=lambda t: t[1].get("fecha", ""))
            previo = RC_ref(c, sin=ult_k)
            # todo lo demás (partidos y entrenos, antes o después), menos ese último partido
            vh = [v for f, v in velmax_hist.get(r["dorsal"], []) if f != ult.get("fecha", "")]
            previo["velMax"] = max(vh) if vh else None
            r["refCambio"] = {"key": "Juvenil" if ult_k.startswith("Extra") else ult_k,
                              "fecha": ult.get("fecha"), "previo": previo}

    compute_dispo(micro_data, ref_players)
    primera = compute_primera_fecha(micro_data)
    for r in ref_players:
        r["primeraFecha"] = primera.get(r["dorsal"])

    # el microciclo más reciente es el "activo"
    n_activo = max(micro_data)
    micro_data[n_activo]["meta"]["estado"] = "activo"

    micro_keys = [f"M{n}" for n in sorted(micro_data, reverse=True)]
    DATA = {
        "meta": {
            "temporada": "2026-27",
            "club": "AT BALEARES",
            "generado": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "fuente": "AT BALEARES 26-27/GPS (Microciclo 1-%d)" % max(micro_data),
        },
        "refPartido": {
            "nota": ("REF_PARTIDO = media ponderada por minutos jugados (desde 19/10; antes, media simple) de la "
                     "pretemporada completa (PT1-PT3, PT5-PT9; PT4 anulado; días 'Modified' fuera) como UN dato "
                     "de peso 1 y de cada partido de Liga con GPS real (J1 excluido, sin GPS), con peso = minutos "
                     "jugados / duración del partido. "
                     "Cada partido de Liga se extrapola con la fórmula de fatiga a su DURACIÓN REAL "
                     "(minutos del jugador que más jugó, con descuento), no a 95' (desde 25/09; J2 y J3 recalculados). "
                     "La media del equipo se calcula con toda la plantilla de campo. "
                     "Vel. máx = mejor registro de partido o entrenamiento (desde 12/12; antes, solo partido)."),
            "players": ref_players,
            "teamAvg": tavg,
            "notas": ref_notas,
        },
        "coeficientes": {"nota": "Coeficiente de carga por Tipo de microciclo y día (hoja MICROCICLOS).",
                         "tipos": coef},
        "microciclos": micro_keys,
        "lesiones": load_lesiones(todos),
        "whoop": load_whoop(),
    }
    for n, m in micro_data.items():
        DATA[f"M{n}"] = m

    with open(OUT, "w", encoding="utf-8") as f:
        f.write("/* Datos reales de carga GPS — AT BALEARES 26-27. Generado por import_data.py. */\n")
        f.write("/* NO editar a mano: se regenera desde los Excel de ~/Desktop/AT BALEARES 26-27/GPS/. */\n")
        f.write("window.GPS_DATA_ALL = ")
        json.dump(DATA, f, ensure_ascii=False, indent=1)
        f.write(";\n")

    print("data.js generado.")
    for n in sorted(micro_data):
        m = micro_data[n]
        print(f"  M{n} [{m['meta']['estado']}] {m['meta']['semana']} · "
              f"{len(m['sesiones'])} sesiones + {len(m['partidos'])} partidos · calc {m['meta']['calculoFecha']}")
    print("  jugadores REF_PARTIDO:", len(ref_players))

    # Por defecto SIEMPRE se avisa a los suscritos. Para regenerar sin avisar
    # (pruebas, comprobaciones), usar:  python3 import_data.py --sin-avisar
    if any(a in sys.argv for a in ("--sin-avisar", "--no-avisar")):
        print("  (aviso omitido: --sin-avisar)")
    else:
        notificar(DATA)


if __name__ == "__main__":
    main()
