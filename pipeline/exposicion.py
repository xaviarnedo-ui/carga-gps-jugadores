"""Informe de exposición (PDF, 3 páginas A4): entrenamiento, partido y suma de los dos.

Exposición = duración que registra Catapult por jugador. Fuente: data.js (hojas de microciclo).
  entrenamiento: sesiones del equipo + readaptación + Extra individuales
  partido: amistosos, Liga, Copa y los del juvenil (Extra marcadas como partido)
Todo en minutos. Dos medidas distintas (corrección del preparador, 29/12/2026):
  equipo  = lo que duró cada sesión o partido (no la suma de los jugadores)
  jugador = lo que hizo cada uno
"""
import base64
import datetime as dt
import json
import os
from collections import Counter, defaultdict

from . import config as C
from .comparativa import pdf
from .pdf_catapult import dur_a_min

LIGA_DESDE = "2026-08-31"      # lunes de la semana de la J1: antes, pretemporada
MESES = ["", "Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]

# S1-S6a: las hojas no guardan la duración; leída el 29/12/2026 de sus PDF (GPS/Sesiones).
# "resto" = el resto de jugadores de la sesión. None = no participó (nota de la hoja), aunque la
# fila tenga por error un Player Load de otra sesión.
DUR_PDF = {
    "S1": {"resto": "0:48:19"}, "S2": {"resto": "0:50:32"}, "S3": {"resto": "1:00:31"},
    "S4": {"resto": "1:05:57", 10: "0:56:34", 7: "0:54:29",
           **{d: "1:03:53" for d in (16, 20, 6, 21, 9, 19, 18, 2)}},
    "S5": {"resto": "1:18:54", 20: "0:43:18", 18: None},
    "S6a": {"resto": "0:22:37", 20: None, **{d: "0:22:45" for d in (16, 23, 19, 2)}},
}

# Amistosos con un equipo en cada parte: ningún jugador hizo el partido entero. Duración = primera +
# segunda parte del PDF (sin los bloques Modified, Adaptado y Extra).
DUR_AMISTOSO = {
    "PT1": ("0:46:39", "0:48:16"), "PT2": ("0:45:19", "0:45:11"), "PT3": ("0:47:23", "0:44:00"),
    "PT4": ("0:45:33", "0:44:53"), "PT5": ("0:46:42", "0:48:05"), "PT6": ("0:48:47", "0:45:43"),
}


def cargar():
    with open(os.path.join(C.REPO_DIR, "data.js"), encoding="utf-8") as f:
        s = f.read()
    return json.JSONDecoder().raw_decode(s[s.index("{"):])[0]


def _minutos(key, p):
    if key in DUR_PDF and p.get("playerLoad") is not None:
        return dur_a_min(DUR_PDF[key].get(p["dorsal"], DUR_PDF[key]["resto"]))
    return dur_a_min(p["duracion"]) if p.get("duracion") else None


def registros(D):
    """[(fecha, key, tipo, dorsal, minutos)]; tipo: equipo, rehab, amistoso, liga, copa o juvenil."""
    out, nombres = [], {}
    for mk in D["microciclos"]:
        for grupo in ("sesiones", "partidos", "extras"):
            for key, s in D[mk][grupo].items():
                for p in s["players"]:
                    nombres.setdefault(p["dorsal"], (p["jugador"], p["grupo"]))
                    m = _minutos(key, p)
                    if not m:
                        continue
                    if grupo == "sesiones":
                        tipo = "rehab" if p.get("estado") == "rehab" else "equipo"
                    elif grupo == "partidos":
                        tipo = ("amistoso" if key.startswith("PT") else
                                "copa" if key.startswith("COPA") else "liga")
                    else:
                        t = s["titulo"].upper().split("—", 1)[-1]
                        tipo = "juvenil" if s.get("partidoFilial") or "JUV" in t else "rehab"
                    out.append((s["date"], key, tipo, p["dorsal"], m))
    return sorted(out), nombres


def equipo(D):
    """{key: (fecha, "ent"|"par", minutos)}: duración de cada sesión y partido del equipo.
    Sesión: la del grupo que más tiempo entrenó (la mayor que comparten al menos dos jugadores que
    no estén en readaptación). Partido: la del jugador que más jugó, o las dos partes en DUR_AMISTOSO."""
    out = {}
    for mk in D["microciclos"]:
        for key, s in D[mk]["sesiones"].items():
            ms = [_minutos(key, p) for p in s["players"] if p.get("estado") != "rehab" and not p.get("readaptObj")]
            c = Counter(m for m in ms if m)
            if c:
                out[key] = (s["date"], "ent", max([m for m, n in c.items() if n >= 2] or c))
        for key, s in D[mk]["partidos"].items():
            ms = [m for m in (_minutos(key, p) for p in s["players"]) if m]
            if ms:
                out[key] = (s["date"], "par", sum(map(dur_a_min, DUR_AMISTOSO[key])) if key in DUR_AMISTOSO else max(ms))
    return out


def calcular():
    D = cargar()
    regs, nombres = registros(D)
    j = {d: defaultdict(float) for d in nombres}
    mes = defaultdict(lambda: [0, 0])
    eq = defaultdict(float)
    for key, (f, t, m) in equipo(D).items():
        mes[f[:7]][t == "par"] += m
        eq[t] += m
        eq["n_" + t] += 1
        eq["tot"] += m
        if t == "ent":
            eq["ent_pre" if f < LIGA_DESDE else "ent_temp"] += m
        else:
            eq["amistoso" if key.startswith("PT") else "copa" if key.startswith("COPA") else "liga"] += m
    for f, key, tipo, d, m in regs:
        x = j[d]
        entreno = tipo in ("equipo", "rehab")
        x[tipo] += m
        x["ent" if entreno else "par"] += m
        x["n_ent" if entreno else "n_par"] += 1
        if entreno:
            x["ent_pre" if f < LIGA_DESDE else "ent_temp"] += m
    for x in j.values():
        x["tot"] = x["ent"] + x["par"]
    return dict(j=j, nombres=nombres, mes=dict(sorted(mes.items())), eq=eq,
                desde=regs[0][0], hasta=regs[-1][0])


def _n(v, dec=0):
    return f"{v:,.{dec}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def _f(iso):
    return f"{dt.date.fromisoformat(iso):%d/%m/%Y}"


def _columnas(R, series):
    """Columnas por mes en minutos del equipo. series: [(índice en mes, clase)] de abajo arriba."""
    alto = 27                                                   # mm de la columna más alta
    tot = {k: sum(v[i] for i, _ in series) for k, v in R["mes"].items()}
    tope = max(tot.values())
    cols = ""
    for k, v in R["mes"].items():
        segs = "".join(f'<i class="{c}" style="height:{v[i] / tope * alto:.2f}mm"></i>'
                       for i, c in reversed(series) if v[i])
        cols += (f'<div class="col"><div class="pl"><b>{_n(tot[k])}</b>{segs}</div>'
                 f'<span>{MESES[int(k[5:])]}</span></div>')
    return f'<div class="cols">{cols}</div>'


def _barra(partes, tope):
    segs = "".join(f'<i class="{c}" style="width:{v / tope * 100:.2f}%"></i>' for v, c in partes if v)
    return f'<div class="bar">{segs}</div>'


def _tabla(R, orden, cab, celdas, barra, pie):
    filas = ""
    for d in sorted(R["j"], key=lambda d: -R["j"][d][orden]):
        x = R["j"][d]
        tds = "".join(f"<td>{c}</td>" for c in celdas(x))
        filas += f'<tr><td class="dor">{d}</td><th>{R["nombres"][d][0]}</th>{tds}<td class="b">{barra(x)}</td></tr>'
    cabs = "".join(f"<th>{c}</th>" for c in cab)
    pies = ""
    for t, cs in pie:
        pies += f"<tr><td></td><th>{t}</th>" + "".join(f"<td>{c}</td>" for c in cs) + "<td></td></tr>"
    return (f'<table><thead><tr><th></th><th class="l">Jugador</th>{cabs}<th></th></tr></thead>'
            f"<tbody>{filas}</tbody><tfoot>{pies}</tfoot></table>")


def _pagina(n, R, titulo, lead, kpis, tit_graf, graf, tabla, nota, leyenda=""):
    with open(os.path.join(C.REPO_DIR, "icons", "escudo.png"), "rb") as f:
        esc = base64.b64encode(f.read()).decode()
    k = "".join(f"<div class='kpi'><span>{a}</span><b>{b}<small>{u}</small></b></div>" for a, b, u in kpis)
    return f'''<section class="pag"><header><img src="data:image/png;base64,{esc}" alt="">
<div><h1>{titulo}</h1><p>{lead}</p></div><em>{_f(R["desde"])} – {_f(R["hasta"])}</em></header>
<div class="kpis">{k}</div>
<div class="graf"><h2>{tit_graf}</h2>{leyenda}{graf}</div>
{tabla}
<footer><p>{nota}</p><span>{n}/3</span></footer></section>'''


def pagina(R):
    J, Q = list(R["j"].values()), R["eq"]
    N = len(J)

    def med(k):
        return sum(x[k] for x in J) / N

    def M(v):
        return _n(v) if v else "–"

    def pct(x):
        return f"{x['par'] / x['tot'] * 100:.0f} %"

    def fila(x, ks):
        return [M(x[k]) for k in ks[:-1]] + [f"<b>{M(x[ks[-1]])}</b>"]

    t1, t2, t3 = (max(x[k] for x in J) for k in ("ent", "par", "tot"))
    k1 = ["n_ent", "ent_pre", "ent_temp", "rehab", "ent"]
    k2 = ["n_par", "amistoso", "liga", "copa", "juvenil", "par"]
    k3 = ["ent", "par", "tot"]
    media = {k: med(k) for k in set(k1 + k2 + k3)}

    p1 = _pagina(
        1, R, "Minutos de entrenamiento", "Lo que ha entrenado el equipo y lo que ha entrenado cada jugador.",
        [("Ha entrenado el equipo", _n(Q["ent"]), " min"), ("Media por jugador", _n(media["ent"]), " min"),
         ("Sesiones del equipo", _n(Q["n_ent"]), ""), ("Duración media de la sesión", _n(Q["ent"] / Q["n_ent"]), " min")],
        "Minutos entrenados por el equipo cada mes", _columnas(R, [(0, "e")]),
        _tabla(R, "ent", ["Sesiones", "Pretemporada", "Temporada", "Readaptación*", "Total min"],
               lambda x: fila(x, k1), lambda x: _barra([(x["ent"], "e")], t1),
               [("Equipo", fila(Q, k1)), ("Media por jugador", fila(media, k1))]),
        "Equipo = suma de lo que duró cada sesión; si hubo grupos, la del que más tiempo entrenó. Pretemporada, hasta el "
        "30/08. * Trabajo de readaptación o individual, ya incluido en el total y en las sesiones del jugador. De Fontanet "
        "no constan los entrenamientos con el juvenil.")
    p2 = _pagina(
        2, R, "Minutos de partido", "Lo que ha jugado el equipo y lo que ha jugado cada jugador.",
        [("Ha jugado el equipo", _n(Q["par"]), " min"), ("Media por jugador", _n(media["par"]), " min"),
         ("Partidos del equipo", _n(Q["n_par"]), ""), ("Duración media del partido", _n(Q["par"] / Q["n_par"]), " min")],
        "Minutos jugados por el equipo cada mes", _columnas(R, [(1, "p")]),
        _tabla(R, "par", ["Partidos", "Amistosos", "Liga", "Copa", "Juvenil", "Total min"],
               lambda x: fila(x, k2), lambda x: _barra([(x["par"], "p")], t2),
               [("Equipo", fila(Q, k2)), ("Media por jugador", fila(media, k2))]),
        "Equipo = suma de lo que duró cada partido, con el descuento. En la J1 (GPS extraviado) se usan los minutos "
        "jugados. Los partidos con el juvenil son solo de Fontanet; el del 19/12 no llevó GPS y está estimado en 95 min.")
    p3 = _pagina(
        3, R, "Minutos totales", "Entrenamiento más partido, del equipo y de cada jugador.",
        [("Total del equipo", _n(Q["tot"]), " min"), ("Media por jugador", _n(media["tot"]), " min"),
         ("Entrenamiento del equipo", _n(Q["ent"]), " min"), ("Partido del equipo", _n(Q["par"]), " min")],
        "Minutos totales del equipo cada mes", _columnas(R, [(0, "e"), (1, "p")]),
        _tabla(R, "tot", ["Entrenamiento", "Partido", "Total min", "% partido"],
               lambda x: fila(x, k3) + [pct(x)], lambda x: _barra([(x["ent"], "e"), (x["par"], "p")], t3),
               [("Equipo", fila(Q, k3) + [pct(Q)]), ("Media por jugador", fila(media, k3) + [pct(media)])]),
        "Jugadores de campo con GPS, sin porteros. Montcheu dejó el equipo el 28/12. "
        "Las sumas pueden variar 1 min por el redondeo.",
        '<div class="ley"><span><i class="e"></i>Entrenamiento</span><span><i class="p"></i>Partido</span></div>')
    return (f'<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Exposición</title>'
            f"<style>{CSS}</style></head><body>{p1}{p2}{p3}</body></html>")


CSS = """
@page { size:A4; margin:0 }
* { box-sizing:border-box; margin:0 }
body { font:10.5px/1.35 "Source Sans 3","Helvetica Neue",Arial,sans-serif; color:#15211d;
  -webkit-print-color-adjust:exact; print-color-adjust:exact }
.pag { width:210mm; height:297mm; padding:11mm 13mm 9mm; display:flex; flex-direction:column; gap:4.5mm;
  break-after:page; overflow:hidden }
.pag:last-child { break-after:auto }
header { display:flex; align-items:center; gap:4mm; border-bottom:1.5px solid #15211d; padding-bottom:3mm }
header img { height:14mm } header div { flex:1 } header p { color:#55635e; font-size:12px }
header em { font-style:normal; color:#55635e; font-size:11px; white-space:nowrap }
h1 { font-size:24px; line-height:1.1 } h2 { font-size:12px; font-weight:600 }
.kpis { display:grid; grid-template-columns:repeat(4,1fr); gap:3mm }
.kpi { border:1px solid #d9e0dd; border-radius:6px; padding:2.5mm 3mm }
.kpi span { color:#55635e; display:block } .kpi b { font-size:22px; line-height:1.15 }
.kpi small { font-size:12px; font-weight:500; color:#55635e }
.graf { position:relative } .cols { display:flex; gap:6mm; margin-top:1mm; padding:0 6mm }
.col { flex:1; text-align:center; color:#55635e }
.pl { height:33mm; display:flex; flex-direction:column; justify-content:flex-end; align-items:center;
  border-bottom:1px solid #aab5b0 }
.pl b { color:#15211d; font-size:11px; font-weight:600 } .pl i { display:block; width:14mm; flex:none }
.pl b + i { border-radius:4px 4px 0 0 } .pl i + i { border-top:2px solid #fff }
i.e { background:#0f7a5c } i.p { background:#d9822b }
.ley { position:absolute; right:0; top:0; display:flex; gap:5mm }
.ley i { display:inline-block; width:9px; height:9px; border-radius:2px; margin-right:5px }
table { width:100%; border-collapse:collapse; flex:1; font-variant-numeric:tabular-nums }
th,td { text-align:right; padding:0 2mm; border-bottom:1px solid #e6ebe9; white-space:nowrap; font-size:11.5px }
tbody th, tfoot th { text-align:left; font-weight:600 }
thead th { color:#55635e; font-weight:600; font-size:10.5px; border-bottom:1px solid #aab5b0; height:6mm }
thead th.l { text-align:left }
.dor { color:#55635e; width:8mm } td.b { width:44mm; padding-right:0 }
.bar { display:flex; gap:2px; height:3mm } .bar i { display:block; height:100% }
.bar i:last-child { border-radius:0 3px 3px 0 }
tfoot tr:first-child > * { border-top:1.5px solid #15211d }
tfoot td, tfoot th { font-weight:700; background:#f3f5f4 }
footer { display:flex; gap:6mm; color:#55635e; font-size:10px } footer p { flex:1 }
"""


def generar(destino=None):
    R = calcular()
    nombre = f"Exposición entrenamiento y partido {dt.date.fromisoformat(R['hasta']):%d-%m-%Y}.pdf"
    return R, pdf(pagina(R), destino or os.path.join(C.GPS_DIR, "Informes", nombre))
