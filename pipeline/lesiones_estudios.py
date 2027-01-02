"""Lesiones del equipo frente a la literatura (02/01/2027): PDF de 2 páginas.

Mismas medidas que los estudios (consenso UEFA): lesión = baja en lesiones.json; días = de la baja al alta
(abiertas, hasta hoy); horas = entreno del equipo + partido por jugador, SIN la readaptación. Una recaída
durante la readaptación alarga la misma lesión. Sin porteros (no llevan GPS).
Los textos de lectura y de «qué hacer» son de enero de 2027: revisarlos si se repite el informe.
"""
import base64
import datetime as dt
import json
import os

from . import config as C
from .comparativa import pdf
from .exposicion import CSS, cargar, registros

PARTIDO = ("amistoso", "liga", "copa", "juvenil")
TRAMOS = [("Pretemporada", "2026-07-16", "2026-08-30"), ("J1 a J5", "2026-08-31", "2026-10-04"),
          ("J6 a J11", "2026-10-05", "2026-11-15"), ("J12 a hoy", "2026-11-16", None)]

# Cifras leídas de los artículos (02/01/2027). (*) = cuenta hecha con sus datos.
UEFA, ING, ESP = "UEFA, élite", "Inglaterra, 2ª y 3ª", "Segunda B"
REF = {
    "inc": [(UEFA, 6.6), (ING, 6.5), (ESP, 10.9)],
    "carga": [(UEFA, 131), (ING, 120), (ESP, 86)],            # * 60,5 y 504,6 por horas; 6,5 × 18,4; 2.454 días/28.694 h
    "baja": [(UEFA, 11.3), (ESP, 7.4)],
    "isq": [(UEFA, 1.24), (ING, 1.1), (ESP, 1.0)],            # * 2.636/2.131.561 h; 150/907 × 6,5
    "isq_dias": [(UEFA, 16), (ING, 18)],                      # * 19,7/1,20; 17,59
    "isq_carga": [(UEFA, 20), ("UEFA, nórdico individual", 35), ("UEFA, nórdico en grupo", 12)],
}
FUENTES = [
    "UEFA: Ekstrand et al., Br J Sports Med 2021 (18 temporadas, 11.820 lesiones)",
    "UEFA, isquiotibiales: Ekstrand et al., Br J Sports Med 2016 y 2023 (13 y 21 temporadas)",
    "Inglaterra: Jones et al., 11 temporadas de un club por temporada, 907 lesiones",
    "Segunda B: Mallo et al., J Sports Sci Med 2011 (un club, 2003 a 2007, 313 lesiones)",
    "Nórdico: Ekstrand et al., BMJ Open Sport Exerc Med 2022 (16 equipos); van Dyk et al., Br J Sports Med 2019",
    "Velocidad: Buchheit et al., Biol Sport 2023",
]


def calcular(hoy=None):
    hoy = hoy or dt.date.today()
    F = dt.date.fromisoformat
    D = cargar()
    regs, nombres = registros(D)
    with open(os.path.join(C.GPS_DIR, "lesiones.json"), encoding="utf-8") as f:
        L = json.load(f)
    with open(os.path.join(C.GPS_DIR, "estados_jugadores.json"), encoding="utf-8") as f:
        salidas = {int(d): (v["desde"] if isinstance(v, dict) else v) for d, v in json.load(f).get("salidas", {}).items()}
    for l in L:
        l["dias"] = ((F(l["alta"]) if l["alta"] else hoy) - F(l["baja"])).days
        l["isq"] = "isquio" in l["tipo"].lower()
        l["nombre"] = nombres[l["dorsal"]][0]
    horas = lambda a="0", b="9": sum(m for f, _, t, _, m in regs if a <= f <= b and t != "rehab") / 60
    h, isq = horas(), [l for l in L if l["isq"]]
    desde = {}
    for f, _, _, d, _ in regs:
        desde.setdefault(d, f)
    por_partido = []
    for mk in D["microciclos"]:
        for k, s in D[mk]["partidos"].items():
            if k.startswith("PT"):
                continue
            f, jug = s["date"], {p["dorsal"] for p in s["players"] if p.get("duracion")}
            pl = [d for d in nombres if desde[d] <= f < salidas.get(d, "9")]
            b = [d for d in pl if d not in jug and any(
                l["dorsal"] == d and l["baja"] <= f <= (l["alta"] or "9") for l in L)]
            por_partido.append((f, k, len(b), len(pl)))
    por_partido.sort()
    tramos = []
    for t, a, b in TRAMOS:
        b = b or hoy.isoformat()
        P = [x for x in por_partido if a <= x[0] <= b]
        N = [l for l in L if a <= l["baja"] <= b]
        tramos.append((t, horas(a, b), len(N), sum(l["isq"] for l in N),
                       sum(x[2] for x in P) / sum(x[3] for x in P) * 100 if P else None))
    ult = max(l["baja"] for l in isq)
    return dict(
        hoy=hoy, L=L, isq=isq, h=h, hp=sum(m for _, _, t, _, m in regs if t in PARTIDO) / 60,
        inc=len(L) / h * 1000, carga=sum(l["dias"] for l in L) / h * 1000, dias=sum(l["dias"] for l in L),
        baja=sum(x[2] for x in por_partido) / sum(x[3] for x in por_partido) * 100,
        i_inc=len(isq) / h * 1000, i_dias=sum(l["dias"] for l in isq) / len(isq),
        i_sin=sum(sorted(l["dias"] for l in isq)[:-1]) / (len(isq) - 1), i_carga=sum(l["dias"] for l in isq) / h * 1000,
        i_graves=sum(l["dias"] > 28 for l in isq), resto=sum(l["dias"] for l in L if not l["isq"]) / h * 1000,
        graves=sum(l["dias"] > 28 for l in L) / h * 1000,
        h_sin=horas((F(ult) + dt.timedelta(1)).isoformat()), ult=ult, pp=por_partido, tramos=tramos,
        ventana=sorted((l["nombre"], F(l["alta"]) + dt.timedelta(61)) for l in isq
                       if l["alta"] and F(l["alta"]) + dt.timedelta(61) >= hoy))


def _n(v, d=0):
    return f"{v:,.{d}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


CSS_E = """
.pag { font-size:12px; line-height:1.42; gap:5mm }
.ver { background:#f3f5f4; border-radius:6px; padding:4mm 5mm; font-size:14px; line-height:1.45 }
.pan { display:grid; grid-template-columns:1fr 1fr 1fr; gap:4mm 5mm; flex:1 }
.p { border:1px solid #d9e0dd; border-radius:6px; padding:3.5mm 4mm; display:flex; flex-direction:column }
.p h2 { font-size:13.5px } .p p { color:#55635e; font-size:11px; line-height:1.3; margin-bottom:2.5mm }
.f { flex:1; display:flex; flex-direction:column; justify-content:center } .f span { font-size:11.5px }
.f div { display:flex; align-items:center; gap:2mm } .f i { display:block; height:4.2mm; background:#b4bfbb; border-radius:0 3px 3px 0 }
.f b { font-weight:600; font-variant-numeric:tabular-nums } .f.n i { background:#0f7a5c } .f.n span, .f.n b { font-weight:700 }
h3 { font-size:15px } .dos { display:grid; grid-template-columns:1fr 1fr; gap:6mm } .dos p + p { margin-top:2mm }
.cm { position:relative; display:flex; gap:2.5mm; height:42mm; align-items:flex-end; border-bottom:1px solid #aab5b0; margin-top:4mm; padding-right:31mm }
.cm div { flex:1; text-align:center; font-size:11px } .cm div i { display:block; background:#0f7a5c; border-radius:3px 3px 0 0; margin:0 1mm }
.cm u { position:absolute; left:0; right:0; border-top:1.5px dashed #55635e; text-decoration:none; text-align:right; font-size:11px; color:#55635e; line-height:1.2 }
.ej { display:flex; gap:2.5mm; padding-right:31mm; color:#55635e; font-size:11px } .ej span { flex:1; text-align:center }
table { flex:none } td, th { height:7mm; font-size:12px } thead th { font-size:11px } td.t, th.t { text-align:left }
ol { padding-left:5mm; display:flex; flex-direction:column; gap:2mm; flex:1; justify-content:space-between }
footer { font-size:10px; line-height:1.35 }
"""


def _panel(tit, sub, mio, refs, dec=0, suf=""):
    filas, tope = [("Nosotros", mio)] + refs, max([mio] + [v for _, v in refs])
    x = "".join(f"<div class='f{' n' if i == 0 else ''}'><span>{n}</span><div><i style='width:{v / tope * 74:.1f}%'></i>"
                f"<b>{_n(v, dec)}{suf}</b></div></div>" for i, (n, v) in enumerate(filas))
    return f"<div class='p'><h2>{tit}</h2><p>{sub}</p>{x}</div>"


def pagina(R):
    with open(os.path.join(C.REPO_DIR, "icons", "escudo.png"), "rb") as f:
        esc = base64.b64encode(f.read()).decode()
    cab = lambda t, s: (f"<header><img src='data:image/png;base64,{esc}' alt=''><div><h1>{t}</h1><p>{s}</p></div>"
                        f"<em>16/07/2026 – {R['hoy']:%d/%m/%Y}</em></header>")
    pan = (_panel("Lesiones", "por cada 1.000 horas de juego", R["inc"], REF["inc"], 1)
           + _panel("Días de baja", "por cada 1.000 horas", R["carga"], REF["carga"])
           + _panel("De baja por partido", "% de la plantilla lesionada, partidos oficiales", R["baja"], REF["baja"], 1, " %")
           + _panel("Isquiotibiales", "lesiones por cada 1.000 horas", R["i_inc"], REF["isq"], 1)
           + _panel("Duración de la baja", "días de media por lesión de isquiotibiales", R["i_dias"], REF["isq_dias"])
           + _panel("Días por isquiotibiales", "por cada 1.000 horas", R["i_carga"], REF["isq_carga"]))
    alto, tope = 34, max(b / p for _, _, b, p in R["pp"]) * 100
    col = "".join(f"<div>{_n(b / p * 100)}<i style='height:{b / p * 100 / tope * alto:.1f}mm'></i></div>" for _, _, b, p in R["pp"])
    eje = "".join(f"<span>{'Copa' if k.startswith('COPA') else k}</span>" for _, k, _, _ in R["pp"])
    lin = "".join(f"<u style='bottom:{v / tope * alto:.1f}mm'>{t} {_n(v, 1)} %</u>" for t, v in REF["baja"])
    tr = "".join(f"<tr><th class='t'>{t}</th><td>{_n(h)}</td><td>{n}</td><td>{i}</td><td>{'–' if b is None else _n(b) + ' %'}</td></tr>"
                 for t, h, n, i, b in R["tramos"])
    porf = {}
    for n, f in R["ventana"]:
        porf.setdefault(f, []).append(n.split(",")[0])
    vent = "; ".join(f"{' y '.join(ns)}, hasta el {f:%d/%m}" for f, ns in sorted(porf.items(), reverse=True))
    k, g = len(R["isq"]), R["i_graves"]
    return f'''<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Lesiones frente a los estudios</title><style>{CSS}{CSS_E}</style></head><body>
<section class="pag">{cab("Lesiones frente a los estudios", f"{len(R['L'])} lesiones y {R['dias']} días de baja en {_n(R['h'])} horas de entrenamiento y partido.")}
<div class="ver"><b>Nos lesionamos con la frecuencia normal, pero las bajas son más largas.</b> La diferencia está en el isquiotibial:
{k} lesiones con {_n(R['i_dias'])} días de media, cuando lo habitual son entre 16 y 18. Sin contarlas, el equipo queda en {_n(R['resto'])} días de baja
por 1.000 horas, la mitad que la élite europea (unos 113).</div>
<div class="pan">{pan}</div>
<div class="dos"><div><h3>Qué está en lo normal</h3><p>El número de lesiones ({_n(R['inc'], 1)} por 1.000 horas) es igual al de la UEFA y al del fútbol
inglés de 2ª y 3ª, y menor que el del estudio de Segunda B.</p><p>En isquiotibiales hay más casos que en los estudios, pero con {k} lesiones la diferencia
todavía puede ser azar.</p></div><div><h3>Qué se sale</h3><p>{g} de las {k} lesiones de isquiotibiales pasaron de 28 días. En la UEFA lo hacen el 15 %: una racha así
difícilmente es casualidad. Sin la más larga, la media seguiría en {_n(R['i_sin'])} días.</p><p>Contando todas, hay {_n(R['graves'], 1)} lesiones graves (más de 28 días) por 1.000 horas; el metaanálisis de
fútbol profesional da 0,8 y el estudio de Segunda B, 0,4.</p></div></div>
</section>
<section class="pag">{cab("Evolución y qué hacer ahora", "La peor fase fue el inicio de Liga; desde la J12 las bajas están por debajo de la élite.")}
<div><h3>Porcentaje de la plantilla de baja por lesión en cada partido oficial</h3><div class="cm">{col}{lin}</div><div class="ej">{eje}</div></div>
<table><thead><tr><th class="t">Tramo</th><th>Horas</th><th>Lesiones nuevas</th><th>De isquiotibiales</th><th>De baja por partido</th></tr></thead><tbody>{tr}</tbody></table>
<p>Las {k} lesiones de isquiotibiales llegaron entre el 19/08 y el {dt.date.fromisoformat(R['ult']):%d/%m}. Desde entonces van {_n(R['h_sin'])} horas sin ninguna nueva. Con la frecuencia
de la UEFA se esperarían cerca de {_n(R['h_sin'] * 1.24 / 1000)}, así que es buena señal, aunque aún no una prueba.</p>
<h3>Qué sugieren los estudios</h3>
<ol><li><b>Nórdico con todo el grupo, no solo con quien ya se lesionó.</b> En 16 equipos de la UEFA, hacerlo en grupo fue con 12 días de baja por 1.000 horas,
frente a 35 en los que lo hacían de forma individual. Es una asociación, pero va en la línea del metaanálisis: los programas con nórdico reducen estas lesiones a la mitad.</li>
<li><b>Vigilar los dos meses después del alta.</b> El 18 % de las lesiones de isquiotibiales son recaídas y más de dos tercios llegan en ese plazo.
Ahora están dentro: {vent}.</li>
<li><b>Mantener la exposición a más del 95 % de la velocidad máxima.</b> En 36 temporadas de equipos de élite no hubo ninguna lesión de isquiotibiales en partido
cuando esa velocidad se alcanzó en el MD-2. Es un estudio observacional: interesante para probar, no una norma.</li>
<li><b>Cerrar bien el tobillo de Andone.</b> Lleva tres bajas por el mismo edema óseo desde el 02/12. En los estudios, la recaída dura más que la primera lesión.</li>
<li><b>Preparar ya la próxima pretemporada.</b> {R['tramos'][0][3]} de las {k} lesiones de isquiotibiales fueron antes de la J1, con solo el {_n(R['tramos'][0][1] / R['h'] * 100)} % de las horas. Agosto también es el mes con más lesiones
en el estudio inglés.</li>
<li><b>Apuntar cada lesión con más detalle.</b> Si fue en entreno o partido, cómo ocurrió y el grado en la resonancia. Con eso se podrá explicar por qué las bajas son tan largas.</li></ol>
<footer><p><b>Límites.</b> Media temporada de un solo equipo y pocos casos. Las molestias de pocos días, sobre todo en pretemporada, pueden faltar en el registro. Los porteros
no llevan GPS y no cuentan. Las horas no incluyen la readaptación. Bonet, sin diagnóstico, no cuenta como isquiotibial. Una recaída durante la readaptación alarga la misma lesión. No se han encontrado estudios de Primera Federación; el de Segunda B es
de hace 20 años.</p><p><b>Fuentes.</b> {". ".join(FUENTES)}. Graves: López-Valenciano et al., Br J Sports Med 2020. Días por 1.000 horas de UEFA (total), Inglaterra y Segunda B, y media de días de isquiotibiales de la UEFA: calculados con los datos de cada artículo.</p></footer>
</section></body></html>'''


def generar(destino=None):
    R = calcular()
    return R, pdf(pagina(R), destino or os.path.join(C.GPS_DIR, "Informes", f"Lesiones frente a los estudios {R['hoy']:%d-%m-%Y}.pdf"))
