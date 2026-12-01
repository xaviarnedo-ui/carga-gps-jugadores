"""REF_PARTIDO y coeficientes (Microciclo_Tipo.xlsx) + fórmulas de fatiga."""
import re

from . import config as C
from .xlsx import num, r1

# columnas de la hoja MICROCICLOS: B..G
DIAS = ["MD+1S", "MD+1T", "MD-4", "MD-3", "MD-2", "MD-1"]
FILA_METRICA = {"DISTANCIA": "distancia", "HMLD": "hmld", "HSR": "hsr",
                "SPRINT": "sprint", "ACC": "acc", "DEC": "dec"}
FATIGA = 0.90


def coeficientes(wb_tipo):
    """-> {'B': {'MD-4': {'distancia': 0.5, ...}, ...}, ...}"""
    ws = wb_tipo["MICROCICLOS"]
    out, tipo = {}, None
    for r in range(1, ws.max_row + 1):
        a = str(ws.cell(r, 1).value or "").strip().upper()
        m = re.match(r"MICROCICLO TIPO ([A-Z])", a)
        if m:
            tipo = m.group(1)
            out[tipo] = {d: {} for d in DIAS}
        elif tipo and a in FILA_METRICA:
            for j, d in enumerate(DIAS):
                out[tipo][d][FILA_METRICA[a]] = num(ws.cell(r, 2 + j).value)
    # MD-5 = objetivo MIXTO: media de los coeficientes de MD-4 y MD-3 (como el «Mixto» del
    # microciclo 5; decisión del preparador, 01/12/2026). No tiene columna propia en el Excel.
    for t in out.values():
        a, b = t.get("MD-4", {}), t.get("MD-3", {})
        t["MD-5"] = {m: (round((a[m] + b[m]) / 2, 4) if a.get(m) is not None and b.get(m) is not None
                         else None) for m in a}
    return out


def filas_ref(ws):
    """{dorsal: fila} de la hoja REF_PARTIDO."""
    out = {}
    for r in range(1, ws.max_row + 1):
        v = ws.cell(r, 1).value
        if isinstance(v, int) and ws.cell(r, 4).value is not None:
            out[v] = r
    return out


def ref_partido(wb_tipo):
    ws = wb_tipo["REF_PARTIDO"]
    return {d: {m: num(ws.cell(r, 4 + i).value) for i, m in enumerate(C.METRICS)}
            for d, r in filas_ref(ws).items()}


def objetivo(ref_jugador, coef_dia):
    """round(REF × coef, 1) por métrica. None si no hay referencia; coeficiente vacío = sin objetivo
    en esa métrica (p. ej. MD+1 titulares: solo Distancia y HMLD)."""
    if not ref_jugador:
        return None
    return {m: (r1(ref_jugador[m] * coef_dia[m])
                if ref_jugador.get(m) is not None and coef_dia.get(m) is not None else None)
            for m in C.METRICS}


def duracion_partido(minutos_jugadores):
    """Duración real del partido (con descuento) = los minutos del jugador que más jugó."""
    mins = [m for m in minutos_jugadores if m]
    return max(mins) if mins else None


# Desde el 25/09/2026 la extrapolación va a la duración REAL de cada partido (T), no a 95'.
def estimar(real, minutos, duracion):
    """Estimado_T = Real + (T − M) × (Real / M) × 0.90 ; sin extrapolar si M ≥ T."""
    if real is None or not minutos:
        return None
    if minutos >= duracion:
        return real
    return real + (duracion - minutos) * (real / minutos) * FATIGA


def real_desde_ref(ref_valor, minutos, duracion):
    """Inversa: Real_estimado = REF / (1 + 0.90 × (T − M) / M)."""
    if ref_valor is None or not minutos:
        return None
    if minutos >= duracion:
        return ref_valor
    return ref_valor / (1 + FATIGA * (duracion - minutos) / minutos)
