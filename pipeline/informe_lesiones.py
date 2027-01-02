"""Informe de una página: lesiones que han costado partidos, por grupo (02/01/2027).

Fuente: lesiones.json + data.js. Partido perdido = entre la baja y el alta, sin minutos en la hoja del
partido. Grupos decididos por el preparador (02/01/2027): musculares, por contusión (fracturas y edema
óseo) y articulares (esguinces). La de Bonet, sin diagnóstico, cuenta como muscular.
"""
import base64
import datetime as dt
import json
import os
import re

from . import config as C
from .comparativa import pdf
from .exposicion import CSS, cargar

GRUPOS = [("m", "Musculares"), ("c", "Por contusión"), ("a", "Articulares (esguinces)")]
GRUPO_FIJO = {10: "m"}         # id de lesiones.json -> grupo (Bonet, pendiente de diagnóstico)
TEXTO_FIJO = {10: "Muscular, sin diagnóstico confirmado¹", 5: "Rotura isquiotibial, con recaída el 15/10"}


def grupo(l):
    if l["id"] in GRUPO_FIJO:
        return GRUPO_FIJO[l["id"]]
    t = l["tipo"].lower()
    for g, pat in (("m", "isquio|muscular|rotura|cuádriceps"), ("a", "esguince"), ("c", "fractura|edema|contus|golpe")):
        if re.search(pat, t):
            return g
    return None


def calcular():
    D = cargar()
    part, nombres = [], {}
    for mk in D["microciclos"]:
        for k, s in D[mk]["partidos"].items():
            part.append((s["date"], k, {p["dorsal"] for p in s["players"] if p.get("duracion")}))
        for s in D[mk]["sesiones"].values():
            nombres.update({p["dorsal"]: p["jugador"] for p in s["players"]})
    part.sort(key=lambda x: x[:2])
    with open(os.path.join(C.GPS_DIR, "lesiones.json"), encoding="utf-8") as f:
        todas = json.load(f)
    hoy = dt.date.today()
    out, sin_grupo = [], []
    for l in todas:
        per = [k for f, k, j in part if l["baja"] <= f <= (l["alta"] or "9") and l["dorsal"] not in j]
        if not per:
            continue
        g = grupo(l)
        if g is None:
            sin_grupo.append(l)
            continue
        fin = dt.date.fromisoformat(l["alta"]) if l["alta"] else hoy
        out.append(dict(l, g=g, nombre=nombres[l["dorsal"]], dias=(fin - dt.date.fromisoformat(l["baja"])).days,
                        ofi=[k for k in per if not k.startswith("PT")], ami=[k for k in per if k.startswith("PT")]))
    if sin_grupo:
        raise SystemExit(f"Lesiones con partidos perdidos y sin grupo: {sin_grupo}. Pregunta al preparador.")
    return dict(les=out, total=len(todas), part=part, ofi=[k for _, k, _ in part if not k.startswith("PT")])


def _tramos(ks, orden):
    """['J1','J2','J3','COPA1'] -> 'J1-J3 y Copa'."""
    js = [int(k[1:]) for k in ks if k[0] == "J"]
    t, i = [], 0
    while i < len(js):
        j = i
        while j + 1 < len(js) and js[j + 1] == js[j] + 1:
            j += 1
        t.append(f"J{js[i]}" if i == j else f"J{js[i]}-J{js[j]}")
        i = j + 1
    return ", ".join(t) + (" y Copa" if any(k.startswith("COPA") for k in ks) else "")


def _f(iso):
    return f"{dt.date.fromisoformat(iso):%d/%m}" if iso else "sigue"


CSS_L = """
i.m { background:#0f7a5c } i.c { background:#d9822b } i.a { background:#3f6fb5 }
.kpis { grid-template-columns:repeat(4,1fr) } .kpi em { font-style:normal; color:#55635e; display:block }
.kpi span i { display:inline-block; width:9px; height:9px; border-radius:2px; margin-right:5px }
.cols { gap:2.5mm; padding:0 } .pl { height:40mm } .pl i { width:7.5mm }
table { flex:1 } td.t, th.t { text-align:left } tr.g th { background:#f3f5f4; font-size:12px; border-bottom:1px solid #aab5b0 }
tr.g td { background:#f3f5f4; font-weight:700; border-bottom:1px solid #aab5b0 }
tr.g i { display:inline-block; width:9px; height:9px; border-radius:2px; margin-right:6px }
td.j { font-weight:600 }
"""


def pagina(R):
    L, O = R["les"], R["ofi"]
    tot = sum(len(l["ofi"]) for l in L)
    with open(os.path.join(C.REPO_DIR, "icons", "escudo.png"), "rb") as f:
        esc = base64.b64encode(f.read()).decode()

    def pl(n, uno, varios):
        return f"{n} {uno if n == 1 else varios}"

    kp = [f"<div class='kpi'><span>Total</span><b>{tot}<small> partidos oficiales</small></b>"
          f"<em>{pl(len(L), 'lesión', 'lesiones')}, {len({l['dorsal'] for l in L})} jugadores</em></div>"]
    filas = ""
    for g, tit in GRUPOS:
        G = sorted((l for l in L if l["g"] == g), key=lambda l: (-len(l["ofi"]), -l["dias"]))
        o, a, d = (sum(x) for x in zip(*[(len(l["ofi"]), len(l["ami"]), l["dias"]) for l in G])) if G else (0, 0, 0)
        kp.append(f"<div class='kpi'><span><i class='{g}'></i>{tit.split(' (')[0]}</span><b>{o}<small> "
                  f"{'partido' if o == 1 else 'partidos'}</small></b>"
                  f"<em>{pl(len(G), 'lesión', 'lesiones')}, {o / tot * 100:.0f} % del total</em></div>")
        filas += (f"<tr class='g'><th colspan='4' class='t'><i class='{g}'></i>{tit}</th><td>{d}</td>"
                  f"<td></td><td>{o}</td><td>{a or '–'}</td></tr>")
        for l in G:
            filas += (f"<tr><td class='t j'>{l['nombre']}</td><td class='t'>{TEXTO_FIJO.get(l['id'], l['tipo'])}</td>"
                      f"<td>{_f(l['baja'])}</td><td>{_f(l['alta'])}</td><td>{l['dias']}</td>"
                      f"<td class='t'>{_tramos(l['ofi'], O)}</td><td><b>{len(l['ofi'])}</b></td>"
                      f"<td>{len(l['ami']) or '–'}</td></tr>")
    n = {k: [sum(k in l["ofi"] for l in L if l["g"] == g) for g, _ in GRUPOS] for k in O}
    tope = max(map(sum, n.values()))
    cols = ""
    for k in O:
        seg = "".join(f"<i class='{g}' style='height:{v / tope * 34:.2f}mm'></i>"
                      for (g, _), v in reversed(list(zip(GRUPOS, n[k]))) if v)
        cols += f"<div class='col'><div class='pl'><b>{sum(n[k])}</b>{seg}</div>{'Copa' if k.startswith('COPA') else k}</div>"
    ley = "".join(f"<span><i class='{g}'></i>{t.split(' (')[0]}</span>" for g, t in GRUPOS)
    d = sum(l["dias"] for l in L)
    a = sum(len(l["ami"]) for l in L)
    f0, f1 = (f"{dt.date.fromisoformat(R['part'][i][0]):%d/%m/%Y}" for i in (0, -1))
    return f'''<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Lesiones</title><style>{CSS}{CSS_L}</style></head>
<body><section class="pag"><header><img src="data:image/png;base64,{esc}" alt=""><div><h1>Lesiones con pérdida de partido</h1>
<p>{len(O)} partidos oficiales ({len(O) - 1} de Liga y 1 de Copa) y {len(R["part"]) - len(O)} amistosos.</p></div><em>{f0} – {f1}</em></header>
<div class="kpis">{"".join(kp)}</div>
<div class="graf"><h2>Jugadores de baja por lesión en cada partido oficial</h2><div class="ley">{ley}</div><div class="cols">{cols}</div></div>
<table><thead><tr><th class="t">Jugador</th><th class="t">Lesión</th><th>Baja</th><th>Alta</th><th>Días</th>
<th class="t">Partidos perdidos</th><th>Oficiales</th><th>Amistosos</th></tr></thead><tbody>{filas}</tbody>
<tfoot><tr><th colspan="4">Total</th><td>{d}</td><td></td><td>{tot}</td><td>{a or '–'}</td></tr></tfoot></table>
<footer><p>Partido perdido = disputado entre la baja y el alta sin que el jugador participe; se suman
los de cada jugador. Por contusión incluye la fractura de
nariz y el edema óseo. ¹ Bonet tenía además sanción en la J4 y la J5. {R["total"] - len(L)} lesiones registradas no costaron
ningún partido y no figuran.</p></footer></section></body></html>'''


def generar(destino=None):
    R = calcular()
    nombre = f"Lesiones con pérdida de partido {dt.date.today():%d-%m-%Y}.pdf"
    return R, pdf(pagina(R), destino or os.path.join(C.GPS_DIR, "Informes", nombre))
