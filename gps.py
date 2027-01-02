#!/usr/bin/env python3
"""Pipeline GPS: PDF de Catapult → Excel de microciclo → Disponibilidad → app + dashboard.

  python3 gps.py leer S47.pdf [Rehab.pdf]            resumen para decidir estados (no escribe nada)
  python3 gps.py procesar S47.pdf [Rehab.pdf] [opciones]
        --estado 6=descanso --estado 26=rehab    estado del día (full/rehab/lesion/descanso/nc/noconv)
        --fallo-gps 14=50                         partido: GPS roto, 50' jugados → estimado desde REF
        --proxy 19=17                             GPS roto: copia los datos del 17 al 19 (dato proxy)
        --proxy 19=media                          GPS roto: le pone la media de los full de la sesión
        --descartar 11                            ignora la fila de ese dorsal del PDF (no son minutos jugados)
        --extra --solo 26 [--ref-duracion 95]     Extra con solo esos dorsales (p. ej. partido con el filial);
                                                  --ref-duracion: cuenta para su REF_PARTIDO con esa duración
        --rol 16=S                                MD+1: titular (T) / suplente (S) si vuelve ese día
        --lesion 26="Fractura de nariz"           tipo de una lesión NUEVA (abre la baja ese día)
        --alias "NOMBRE APELLIDO=dorsal"          nombre del PDF que no cruza con la plantilla
        --extra                                   sesión fuera de calendario (hoja Extra_dd-mm)
        --nota "texto"                            nota adicional en la hoja
        --prueba                                  escribe en GPS/_prueba/, no toca nada real
        --publicar [--sin-avisar]                 import_data + git push (+ aviso a jugadores)
  python3 gps.py abrir --tipo B --partido J5 --rival "Rival" --lunes 2026-09-28
  python3 gps.py abrir --tipo A --partido J9 --rival "Penya" --lunes 2026-10-26 \\
      --dias MD+1,MD-2,MD-1,COPA1,MD-2,MD-1,J9 --rival-de COPA1=Eldense   (semana con Copa)
  python3 gps.py entreno 24 S112 --fecha 2027-01-02  añade un entreno a una semana sin objetivos ya abierta
  python3 gps.py tipo 12 A                            cambia el Tipo de un microciclo y recalcula objetivos
  python3 gps.py estado [4=lesion ...] [--desde F --nota T]  ver / fijar estado vigente (+ ajusta objetivos pendientes)
  python3 gps.py lesiones [--abrir D --tipo T --baja F | --cerrar D --alta F]   registro de lesiones
  python3 gps.py disponibilidad                       regenerar Disponibilidad y Minutos.xlsx
  python3 gps.py objetivos S57                        PDF con los objetivos de la sesión (para el campo)
  python3 gps.py objetivos S57 --compensar S56        ídem + lo que faltó en S56 (extra por jugador)
        --bloque 2=hsr:150,sprint:4 [--nota-bloque T]   + extra a mano (p. ej. ACWR < 0,8)
  python3 gps.py salida 2 --desde AAAA-MM-DD         un jugador deja el equipo (su histórico se conserva)
  python3 gps.py publicar [--sin-avisar] [-m msg]     import_data + git push (+ aviso)
  python3 gps.py comparativa [--hasta 9]              25-26 vs 26-27 en las mismas jornadas (OCR de lo
                                                      que falte de 25-26) → HTML + PDF en GPS/Informes
"""
import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys

from pipeline import config as C
from pipeline import disponibilidad, estados as E, lesiones as L, microciclo, procesar as P

PNG_DIR = os.path.join(C.GPS_DIR, "_prueba", "resumen_png")


def _pares(lista, conv=str):
    out = {}
    for item in lista or []:
        k, v = item.rsplit("=", 1)
        out[k.strip()] = conv(v.strip())
    return out


def _archivar_pdf(ruta, carpeta):
    """El PDF de Catapult ya procesado va a GPS/Sesiones o GPS/Partidos (decisión del preparador,
    22/10). Si ya había uno con ese nombre (PDF actualizado), el viejo va a la Papelera."""
    ruta = os.path.abspath(os.path.expanduser(ruta))
    destino_dir = os.path.join(C.GPS_DIR, carpeta)
    destino = os.path.join(destino_dir, os.path.basename(ruta))
    if os.path.dirname(ruta) == destino_dir or not os.path.exists(ruta):
        return f"  PDF: {os.path.basename(ruta)} ya está en {carpeta}/"
    os.makedirs(destino_dir, exist_ok=True)
    if os.path.exists(destino):
        papelera = os.path.expanduser("~/.Trash")
        viejo = os.path.join(papelera, f"{os.path.splitext(os.path.basename(ruta))[0]} (anterior "
                             f"{dt.datetime.now():%Y%m%d-%H%M%S}).pdf")
        shutil.move(destino, viejo)
    shutil.move(ruta, destino)
    return f"  PDF guardado en GPS/{carpeta}/{os.path.basename(ruta)}"


def _publicar(mensaje, avisar):
    print(P.importar(avisar=False).strip().splitlines()[0])
    print(P.publicar(mensaje))
    if avisar:
        out = subprocess.run(["python3", "import_data.py", "--solo-avisar"], cwd=C.REPO_DIR,
                             capture_output=True, text=True)
        print(out.stdout.strip() or out.stderr.strip())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("leer")
    a.add_argument("pdfs", nargs="+")
    a = sub.add_parser("procesar")
    a.add_argument("pdfs", nargs="+")
    a.add_argument("--estado", action="append")
    a.add_argument("--fallo-gps", action="append")
    a.add_argument("--rol", action="append")
    a.add_argument("--lesion", action="append")
    a.add_argument("--proxy", action="append")
    a.add_argument("--descartar", type=int, action="append")
    a.add_argument("--solo", type=int, action="append")
    a.add_argument("--ref-duracion", type=float)
    a.add_argument("--alias", action="append")
    a.add_argument("--extra", action="store_true")
    a.add_argument("--nota", default="")
    a.add_argument("--sumar", help="GPS puestos tarde, a todos: min=10,distancia=1000,acc=5,dec=5")
    a.add_argument("--sumar-a", action="append",
                   help="GPS puesto tarde a UN jugador (repetible): 17=distancia:400,hsr:50,acc:14,dec:10,pl:60")
    a.add_argument("--prueba", action="store_true")
    a.add_argument("--publicar", action="store_true")
    a.add_argument("--sin-avisar", action="store_true")
    a = sub.add_parser("abrir")
    a.add_argument("--tipo")
    a.add_argument("--partido")
    a.add_argument("--rival", help="rival del partido de --partido")
    a.add_argument("--sin-objetivos", action="store_true",
                   help="semana sin partido ni objetivos (parón); con --dias=E,E,E,-,-,-,- (E = entreno)")
    a.add_argument("--lunes", required=True)
    a.add_argument("--dias", help="semana distinta, lunes a domingo separados por comas: día (MD+1...), "
                                  "'-' descanso o clave de partido. P. ej. MD+1,MD-2,MD-1,COPA1,MD-2,MD-1,J9")
    a.add_argument("--rival-de", action="append", help="rival de otro partido de la semana: COPA1=Eldense")
    a = sub.add_parser("entreno", help="añade un entreno a una semana sin objetivos ya abierta")
    a.add_argument("n", type=int, help="microciclo")
    a.add_argument("clave", help="S112")
    a.add_argument("--fecha", required=True)
    a = sub.add_parser("tipo")
    a.add_argument("n", type=int)
    a.add_argument("tipo")
    a = sub.add_parser("lesiones")
    a.add_argument("--abrir", type=int)
    a.add_argument("--cerrar", type=int)
    a.add_argument("--tipo")
    a.add_argument("--baja")
    a.add_argument("--alta")
    a = sub.add_parser("salida", help="un jugador deja el equipo")
    a.add_argument("dorsal", type=int)
    a.add_argument("--desde", required=True, help="fecha AAAA-MM-DD")
    a.add_argument("--nota", default="Deja el equipo")
    a = sub.add_parser("estado")
    a.add_argument("cambios", nargs="*")
    a.add_argument("--desde", help="fecha AAAA-MM-DD del cambio (por defecto hoy)")
    a.add_argument("--fuera-media", help="dorsales (7,18) con objetivo individual que no cuentan "
                                         "para la MEDIA EQUIPO entre --desde y --hasta")
    a.add_argument("--hasta", help="fecha AAAA-MM-DD (con --fuera-media)")
    a.add_argument("--nota", default="fijado a mano")
    sub.add_parser("disponibilidad")
    a = sub.add_parser("objetivos")
    a.add_argument("sesion", help="clave de la sesión, p. ej. S57")
    a.add_argument("--compensar", help="sesión anterior (S56): suma lo que faltó en ella")
    a.add_argument("--por-posicion", action="store_true", help="agrupado por posición (por defecto: por dorsal)")
    a.add_argument("--sin-lesionados", action="store_true", help="sin los jugadores en readaptación o lesionados")
    a.add_argument("--bloque", action="append", help="extra a mano: 2=hsr:150,sprint:4 (repetible)")
    a.add_argument("--nota-bloque", help="texto del pie para el bloque (contenido de la tarea)")
    a.add_argument("--partir", action="store_true",
                   help="titulares (≥60' en el último partido) y suplentes por separado (en MD+1 siempre)")
    a.add_argument("--nota-jugador", action="append",
                   help="nota en la columna Notas de un jugador (repetible): 26=\"Tope 3-4 sprints\"")
    sub.add_parser("informe-lesiones", help="PDF de 1 página: lesiones que han costado partidos, por grupo")
    sub.add_parser("lesiones-estudios", help="PDF de 2 páginas: lesiones del equipo frente a la literatura")
    sub.add_parser("exposicion", help="PDF de 3 páginas: horas de entrenamiento, de partido y suma")
    a = sub.add_parser("comparativa")
    a.add_argument("--hasta", type=int, help="última jornada (por defecto, la última jugada)")
    a = sub.add_parser("publicar")
    a.add_argument("--sin-avisar", action="store_true")
    a.add_argument("-m", default="Datos GPS actualizados")
    args = ap.parse_args()

    if args.cmd == "leer":
        print(P.leer(args.pdfs, PNG_DIR))

    elif args.cmd == "procesar":
        est = {int(k): v for k, v in _pares(args.estado).items()}
        malos = {k: v for k, v in est.items() if v not in C.ESTADOS}
        if malos:
            sys.exit(f"Estados no válidos: {malos} (válidos: {', '.join(C.ESTADOS)})")
        try:
            res = P.procesar(args.pdfs, override=est,
                             fallos_gps={int(k): float(v) for k, v in _pares(args.fallo_gps).items()},
                             rol_md1={int(k): v.upper() for k, v in _pares(args.rol).items()},
                             alias={k: int(v) for k, v in _pares(args.alias).items()},
                             proxies={int(k): (P.MEDIA if v.lower() == "media" else int(v))
                                      for k, v in _pares(args.proxy).items()},
                             descartar=args.descartar, solo=args.solo, ref_duracion=args.ref_duracion,
                             tipos_lesion={int(k): v.strip('"') for k, v in _pares(args.lesion).items()},
                             nota=args.nota, extra=args.extra, dry_run=args.prueba,
                             sumar={k.lower(): float(v) for k, v in _pares(args.sumar.split(",") if args.sumar else None).items()},
                             sumar_a={int(d): {k.lower(): float(v) for k, v in (x.split(":") for x in m.split(","))}
                                      for d, m in _pares(args.sumar_a).items()})
        except P.NecesitaDecision as e:
            print("NECESITO UNA DECISIÓN (no se ha escrito nada):\n" + str(e))
            sys.exit(2)
        print(json.dumps(res, ensure_ascii=False, indent=1, default=str))
        if not args.prueba:
            partido = C.is_match_key(res["key"]) or (args.extra and args.ref_duracion)
            for ruta in args.pdfs:
                print(_archivar_pdf(ruta, "Partidos" if partido else "Sesiones"))
            print(P.importar(avisar=False).strip())
            if args.publicar:
                _publicar(f"Datos GPS: {res['key']}", avisar=not args.sin_avisar)

    elif args.cmd == "abrir":
        dias = ([None if x.strip() in ("-", "") else x.strip().upper() for x in args.dias.split(",")]
                if args.dias else None)
        if args.sin_objetivos:
            if not dias or args.tipo or args.partido:
                sys.exit("--sin-objetivos necesita --dias y va sin --tipo ni --partido")
        elif not (args.tipo and args.partido and args.rival):
            sys.exit("abrir necesita --tipo, --partido y --rival (o --sin-objetivos)")
        destino, claves, partidos, roles = microciclo.abrir(
            (args.tipo or "").upper(), (args.partido or "").upper(), args.rival,
            dt.date.fromisoformat(args.lunes), sin_objetivos=args.sin_objetivos,
            dias=dias, rivales={k.upper(): v for k, v in _pares(args.rival_de).items()})
        print(f"Creado {destino}")
        for k, dia, f in claves:
            print(f"  {k} {dia} {f:%a %d/%m}")
        for pk, pf in partidos:
            print(f"  {pk} {pf:%a %d/%m}")
        if not args.sin_objetivos:
            print("  Titulares MD+1:", sorted(d for d, r in roles.items() if r == "T"))
        disponibilidad.generar()

    elif args.cmd == "entreno":
        microciclo.backup([microciclo.ruta_microciclo(args.n)])
        r = microciclo.anadir_entreno(args.n, args.clave.upper(), dt.date.fromisoformat(args.fecha))
        print(f"  {args.clave.upper()} añadida a {r}")
        disponibilidad.generar()

    elif args.cmd == "salida":
        ns = microciclo.salida(args.dorsal, dt.date.fromisoformat(args.desde), args.nota)
        print(f"  {args.dorsal} fuera de la plantilla desde {args.desde} · microciclos cambiados: {ns or 'ninguno'}")

    elif args.cmd == "estado":
        data = E.cargar()
        desde = args.desde or dt.date.today().isoformat()
        if args.fuera_media:
            if not args.hasta:
                sys.exit("--fuera-media necesita --hasta")
            dors = [int(x) for x in args.fuera_media.split(",")]
            fm = data.setdefault("fuera_media", [])
            fm[:] = [x for x in fm if not (x["dorsal"] in dors and x["desde"] == desde)]
            fm.extend({"dorsal": d, "desde": desde, "hasta": args.hasta, "nota": args.nota} for d in dors)
            E.guardar(data)
            n, _ = P.localizar_por_fecha(dt.date.fromisoformat(desde))
            tocadas = microciclo.propagar_estados(n, dors, data)
            print(f"  Fuera de la media {desde}→{args.hasta}: {dors} · Microciclo {n}: {', '.join(tocadas)}")
        cambios = _pares(args.cambios)
        for k, v in cambios.items():
            if v not in E.PERSISTENTES:
                sys.exit(f"Estado vigente solo puede ser {E.PERSISTENTES}")
            E.cambiar(data, int(k), v, desde, args.nota)
        if cambios:
            E.guardar(data)
            n, _ = P.localizar_por_fecha(dt.date.today())
            tocadas = microciclo.propagar_estados(n, [int(k) for k in cambios], data)
            print(f"  Microciclo {n}: objetivos ajustados en {', '.join(tocadas) or 'ninguna sesión'}")
        for d, info in sorted(data["vigente"].items(), key=lambda t: int(t[0])):
            if info["estado"] != C.FULL:
                print(f"  {d:>3} {info['estado']:7} desde {info['desde']}  {info.get('nota', '')}")
        print("  (el resto: full)")

    elif args.cmd == "tipo":
        for key, dia, k in microciclo.cambiar_tipo(args.n, args.tipo.upper()):
            print(f"  {key} {dia}: {k} objetivos recalculados")
        print(P.importar(avisar=False).strip().splitlines()[0])

    elif args.cmd == "lesiones":
        lst = L.cargar()
        if args.abrir:
            L.abrir(lst, args.abrir, args.tipo, args.baja)
            L.guardar(lst)
        elif args.cerrar:
            L.cerrar(lst, args.cerrar, args.alta)
            L.guardar(lst)
        for l in lst:
            print(f"  #{l['dorsal']:<3} {l['tipo']:22} baja {l['baja']}  alta {l['alta'] or 'ABIERTA'}")

    elif args.cmd == "objetivos":
        from pipeline import hoja_objetivos
        bloque = {int(d): {k: float(v) for k, v in (x.split(":") for x in m.split(","))}
                  for d, m in _pares(args.bloque).items()}
        notas = {}
        for item in args.nota_jugador or []:
            d, t = item.split("=", 1)
            notas[int(d)] = t.strip().strip('"')
        print(hoja_objetivos.generar(args.sesion.upper(), args.compensar, not args.por_posicion, args.sin_lesionados,
                                     bloque, args.nota_bloque, notas, args.partir))

    elif args.cmd == "disponibilidad":
        print(disponibilidad.generar())

    elif args.cmd == "informe-lesiones":
        from pipeline import informe_lesiones
        print(informe_lesiones.generar()[1])

    elif args.cmd == "lesiones-estudios":
        from pipeline import lesiones_estudios
        print(lesiones_estudios.generar()[1])

    elif args.cmd == "exposicion":
        from pipeline import exposicion
        print(exposicion.generar()[1])

    elif args.cmd == "comparativa":
        from pipeline import comparativa
        R, html, pdf = comparativa.generar(args.hasta)
        print(comparativa.tabla_texto(R))
        print(f"  HTML: {html}\n  PDF:  {pdf}")

    elif args.cmd == "publicar":
        _publicar(args.m, avisar=not args.sin_avisar)


if __name__ == "__main__":
    main()
