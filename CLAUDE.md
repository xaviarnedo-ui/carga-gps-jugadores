# Carga GPS — cómo trabajar en este proyecto

Proyecto único para los datos GPS del AT Baleares: **Excel de seguimiento + app PWA +
dashboard**. El preparador solo pasa el PDF de Catapult ("Informe de actividades") de una
sesión o partido; Claude actualiza todo con `gps.py`.

- Excel (fuente de verdad, FUERA del repo, que es público): `~/Desktop/AT BALEARES 26-27/GPS/`
  (`Microciclos/Microciclo N.xlsx`, `Microciclo_Tipo.xlsx`, `Disponibilidad y Minutos.xlsx`,
  `estados_jugadores.json`, `pipeline_ref_log.json`, copias en `_backups/`).
- App (`index.html`, `jugador.html`) y dashboard (`dashboard.html`) leen el mismo `data.js`,
  que genera `import_data.py`. Publicar = push a `main` → GitHub Pages.
- Diseño: `docs/superpowers/specs/2026-09-23-pipeline-pdf-design.md`.

## Al recibir un PDF

1. `python3 gps.py leer <pdf> [<pdf rehab>...]` — tabla, cruce con plantilla, estado vigente,
   grupos de duración y PNG del resumen. **Mira los PNG**: el donut "Participación del
   deportista" (Full/Rehab/N/A) es el checksum de estados y los bloques ("Rehab Barto",
   "Titulares", "Modified"...) dicen quién hizo qué.
2. Decide el estado del día de cada jugador: `full`, `rehab`, `lesion`, `descanso` (sesiones)
   y `nc` / `noconv` (partidos). **Pregunta al preparador solo** si hay una ausencia sin
   explicar, un cambio de estado que el PDF no confirma, o un fallo de GPS. Nunca asumas lesión.
3. `python3 gps.py procesar <pdf>... [--estado 6=descanso] [--fallo-gps 14=50] --prueba`
   para revisar en `GPS/_prueba/`, y luego sin `--prueba` (y con `--publicar` si toca).
   Si el script responde "NECESITO UNA DECISIÓN" no ha escrito nada: pregunta y relanza.
4. Informa: estados, avisos de ACWR > 1,5, cameos en REF_PARTIDO, cambios de estado.

Jugador con objetivo individual que NO cuenta para la MEDIA EQUIPO unos días (p. ej. gestión de
cargas tras un alta): `estado --fuera-media 7,18 --desde F --hasta F --nota T` (Excel, app y dashboard
lo excluyen de la media y del cumplimiento del equipo; mantiene objetivo y semáforo).
Objetivo fijado a mano (p. ej. última semana de readaptación por encima del 100%): `objetivos_manuales`
en `estados_jugadores.json` ({"S62": {"20": {métricas}}}); se escribe aunque esté en rehab, se valora con
semáforo y la app lo marca "Readapt. · obj. individual". Combínalo con `--fuera-media` y aplica con
`microciclo.propagar_estados(n, [dorsal])`.

Otros comandos: `objetivos S57 [--nota-jugador 26="Tope 3-4 sprints"]` (PDF de objetivos del día; la nota sale en la columna Notas para el campo, en `GPS/Informes/Objetivos/`; va en una sola lista por dorsal (decisión del preparador, 19/10; `--por-posicion` para agrupar; `--sin-lesionados` deja solo al grupo; `--partir` separa titulares (≥60′ en el último partido o rol fijado en `roles_md1`) y suplentes, cada grupo con su media; en el MD+1 se hace siempre); con `--compensar S56` suma a cada jugador lo que le faltó en S56, <90% → hasta el 100%, salvo métrica con ACWR >1,5 o plan de readaptación), `abrir --tipo B --partido J5 --rival X --lunes AAAA-MM-DD` (semana con Copa u otra estructura: `--dias MD+1,MD-2,MD-1,COPA1,MD-2,MD-1,J9 --rival-de COPA1=Eldense`; la Copa es la hoja `COPA1_GPS` y un PDF titulado «COPA …» va a ella) (microciclo
nuevo), `estado [dorsal=estado ...]`, `disponibilidad`, `publicar [--sin-avisar]`.

**Lesiones** (`GPS/lesiones.json`, pestaña "Lesionados" del dashboard): cuando un jugador pasa
a lesión o rehab sin lesión abierta, `procesar` se para y pide el tipo → pregúntalo y relanza
con `--lesion 26="Fractura de nariz"` (la baja es ese día). Al volver a full se cierra sola
(alta = ese día). Corregir fechas/tipos: `gps.py lesiones --abrir/--cerrar`. Descanso o
gestión de carga NO es lesión. Si una lesión se confirma sin PDF (diagnóstico posterior):
`lesiones --abrir D --tipo T --baja F` + `estado D=lesion --desde F --nota T`, que quita el objetivo
en las sesiones aún no cargadas del microciclo activo (las cargadas no se tocan). El diagnóstico se publica tal cual (decisión del preparador).

Rol del MD+1 a mano (p. ej. jugó entero con el filial el día del partido → recuperación): `roles_md1` en `estados_jugadores.json` ({"S71": {"26": "T"}}) y `microciclo.propagar_estados(n, [dorsal])`; lo respetan procesar, propagar y `tipo`.

GPS puesto tarde a UN jugador: `--sumar-a 17=distancia:400,hsr:50,acc:14,dec:10,pl:60` (repetible; `min:` suma minutos); a todos, `--sumar`. Queda en la nota del día.

Si Catapult no genera el PDF: pasar la tabla "Desglose del deportista" (capturas) a un `.csv` (ver `informe.leer_csv`) y `procesar` el CSV como si fuera el PDF.

Fallo de GPS: en partidos con minutos conocidos `--fallo-gps D=min` (estimado desde su REF);
si el preparador dice "ponle los datos de X", `--proxy D=X` (copia, nota de dato proxy, fuera de REF); "ponle la media del equipo" → `--proxy D=media` (media de los full de la sesión).

Distancia en sprint («Distancia de la banda de velocidad 6 (m)», columna opcional tras la duración en los PDF desde el
07/11/2026): se lee siempre, pero DE MOMENTO solo se escribe y se muestra para readaptación (decisión del preparador,
07/11): col. 25 de las hojas S##_GPS (solo filas rehab), col. 13 de Extra_* (rehab/lesión), `distSprint` en data.js, columna «Dist. sprint» en las tablas de lesionados/readaptación del dashboard (pestañas Sesión y Lesionados)
y KPI «Dist. sprint (m)» en la app. Para extenderlo a todos, quitar el filtro en `sesion.rellenar` y `_procesar_extra`.
Un rehab en un PDF aparte del mismo día se pasa junto al PDF de la sesión (se fusiona).
Tras `procesar` (sin `--prueba`) los PDF se mueven solos a `GPS/Sesiones/` o `GPS/Partidos/` (partidos de Liga y del filial con `--ref-duracion`); si ya existía uno con ese nombre, el viejo va a la Papelera.
Un partido con el juvenil/filial (`--extra --solo D --ref-duracion T`) sale además en la pestaña Partidos de la app de ese jugador (`partidoFilial` en data.js, sacado de ref_componentes.json; 02/12/2026).
Una sesión fuera de calendario (p. ej. un martes) va con `--extra` → hoja `Extra_dd-mm_GPS`. Con `--extra` va a esa hoja aunque el PDF se titule «J13 …» o «S90 …». Dos extras del mismo día (p. ej. rehab antes del partido + carrera postpartido) se pasan juntos: si ya existe la hoja con otros jugadores, `procesar` se para.
MD-5 (p. ej. `--dias="-,MD-5,MD-4,MD-3,MD-2,MD-1,J14"`) = objetivo MIXTO: media de los coeficientes de MD-4 y MD-3 (`referencia.coeficientes`, sin columna en el Excel; decisión del preparador, 01/12/2026).
Semana sin partido ni objetivos (parón; desde 28/12/2026): `abrir --sin-objetivos --lunes AAAA-MM-DD --dias=E,E,E,-,-,-,-` (E = entreno). Las hojas llevan «SIN OBJETIVOS» en A3 (`sesion.sin_objetivos`): los full van sin Obj/Dif pero cuentan para la media, el Acumulado y el ACWR; quién está en rehab lo saca `import_data.py` del registro de estados. No hay hoja de objetivos ni se puede usar `tipo`. La semana siguiente se abre normal: la estructura y el rol del MD+1 salen del último microciclo con partido. Si se añade un entreno después de abrirla (S112, 02/01/2027): `entreno 24 S112 --fecha 2027-01-02` y luego `procesar` normal.
Sesión de un lesionado en una semana de parón SIN microciclo (28/12/2026): `--extra` la guarda en el microciclo siguiente con su fecha real (`previa` en data.js): cuenta en el ACWR, no en el Acumulado de esa semana.
Un jugador deja el equipo (28/12/2026, Montcheu el primero): `gps.py salida <dorsal> --desde AAAA-MM-DD` → `salidas` en estados_jugadores.json; se borra su fila de los microciclos de esa semana en adelante (y de los que se abran), y `import_data.py` lo quita de `refPartido.players` (listas de las apps, media de la REF). Microciclos anteriores, REF_PARTIDO y Disponibilidad lo conservan.
Semana con días de descanso extra: `abrir --dias=",,MD-4,MD-3,MD-2,MD-1,J10"` (vacío = descanso; acepta de 1 a 6 sesiones; con `=` porque empieza por coma). Lo que hagan los lesionados un día de descanso del equipo va con `--extra`.

## Comparativa con la temporada pasada (se repite durante el año)

`python3 gps.py comparativa [--hasta N]` compara 25-26 y 26-27 en las MISMAS jornadas (J1…JN; por
defecto la última jugada) por tipo de día (MD+1 suplentes, MD-4…MD-1, partido), la semana tipo y la
evolución por tramos de 5 jornadas. Hecha por primera vez el 04/11/2026 (J1-J9); el preparador quiere
repetirla a lo largo de la temporada (p. ej. cada pocas jornadas o cuando lo pida).
- 25-26: PDF en `~/Desktop/PROFESIONAL/Clubes/AT BALEARES/AT BALEARES 25-26/GPS` (toda la temporada). Su texto
  está codificado → OCR (`pipeline/catapult_ocr.py`, Apple Vision con pyobjc 10.3.1 instalado con
  `pip3 install --user`). Lo leído se guarda en `GPS/Comparativa temporadas/Temporada 25-26.json` y no
  se vuelve a leer; cada jornada nueva son ~5 PDF (~1 min cada uno). Si un PDF no cuadra con su fila
  «Averages», el comando avisa (⚠): revisa ese PDF antes de dar las cifras.
- Salida: `GPS/Informes/Comparativa carga 25-26 vs 26-27 (J1-JN).pdf` (uno por actualización, queda el
  histórico) y el HTML en `GPS/Comparativa temporadas/`. El HTML se publica en el artifact
  https://claude.ai/artifact/4k4iTYN1vo2WhfdySMPfjg (para el móvil): cópialo al scratchpad y publica con
  `url` (lee antes el artifact).
- Reglas: ver la cabecera de `pipeline/comparativa.py` (filtro de sesión completa 60 % de la mediana,
  partido 75 % del máximo, MD+1 solo suplentes, ACC+DEC sumados, tipo de día por etiqueta o calendario).

## Informe de exposición (29/12/2026)

`python3 gps.py exposicion` → `GPS/Informes/Exposición entrenamiento y partido DD-MM-AAAA.pdf` (3 páginas A4: entrenamiento,
partido y suma), TODO EN MINUTOS, desde la S1 hasta el último dato. «Equipo» = lo que duró cada sesión/partido, NO la suma de los
jugadores (corrección del preparador). Sale de `data.js`; las duraciones de S1-S6a y de los amistosos PT1-PT6, que no están en
el Excel, van en `pipeline/exposicion.py` (leídas de sus PDF).

## Informe de lesiones con pérdida de partido (02/01/2027)

`python3 gps.py informe-lesiones` → `GPS/Informes/Lesiones con pérdida de partido DD-MM-AAAA.pdf` (1 página). Grupos decididos por el
preparador: musculares, por contusión (fracturas, edema óseo) y articulares (esguinces); la de Bonet (20/09) cuenta como muscular.

## Lesiones frente a los estudios (02/01/2027)

`python3 gps.py lesiones-estudios` → `GPS/Informes/Lesiones frente a los estudios DD-MM-AAAA.pdf` (2 páginas): incidencia, días de baja por
1.000 h, % de baja por partido e isquiotibiales frente a UEFA, Inglaterra (2ª-3ª) y Segunda B. Referencias y criterios en
`pipeline/lesiones_estudios.py`. Los números se recalculan solos; los textos de lectura son de enero de 2027: revisarlos al repetirlo.

## Reglas de negocio (resumen de la especificación del preparador, 23/09/2026)

- Objetivo del día = `round(REF_PARTIDO × coeficiente, 1)` (hoja MICROCICLOS). MD+1: titular
  si jugó ≥60' el partido anterior, suplente si <60' o no jugó.
- Semáforo (desde 27/10/2026, `C.TOLERANCIA` y `reglas.js`): zona verde Distancia/HMLD ±10%, HSR/ACC/DEC ±20%,
  Sprints ±2 en valor absoluto; azul por debajo, naranja hasta el doble de la tolerancia por encima, rojo más
  (objetivo 0 → verde). % de cumplimiento de una sesión = media ponderada de real/obj (MD-4: ACC y DEC ×2;
  MD-3: HSR y Sprints ×2; Distancia y HMLD ×1, `C.PESOS_DIA`); el de la semana = media de sus sesiones.
  Sprints en el %: dentro de ±2 = 100%; fuera solo cuenta lo que se sale (`C.ratio_cumplimiento`).
  MD+1 titulares: solo objetivo de Distancia y HMLD (coeficiente vacío en MICROCICLOS = sin objetivo).
- Coeficientes A y B revisados el 27/10/2026 (MD-4 volumen y frenadas, MD-3 día de velocidad, MD-2 muy baja,
  MD-1 = lo que se hace y sin objetivo de sprint; +1 Suplentes sin cambios). Ver la propuesta en GPS/Informes.
  16/11/2026: MD-4 del Tipo B subido (HMLD 0,48 · HSR 0,25 · ACC 0,85 · DEC 0,72), aprobado por el preparador
  tomando como referencia el S81; copia previa en GPS/_backups/coef-20261116.
  Mismo día, A y C en la misma proporción: A 0,43 · 0,17 · 0,77 · 0,64; C 0,60 · 0,69 · 1,12 · 0,97.
- Avisos del dashboard (Inicio): ACWR PL/HSR/Sprint (>1,3 y <0,8), picos de HSR/sprints de 7 días >+15% sobre
  la media de las 4 semanas anteriores, quién no ha llegado al 95% de su vel. máx en 7 días y no titulares por
  debajo del 75% de la carga de 7 días de los titulares del último partido, y quién lleva 3 microciclos seguidos con la
  mediana de HSR o sprints de sus entrenos por debajo del 70%. Sin extra fijo en MD-4 (de momento). La referencia
  de entreno sigue siendo la individual (se descartó mezclarla con la media de su posición, 28/10).
- full: Obj/Real/Dif/semáforo, cuenta en la media. rehab: solo Real, no cuenta en la media,
  sí en Acumulado y ACWR. lesión: nada (0 en ACWR). descanso: sin objetivo ese día.
- Los cambios de estado se aplican desde ese día en adelante, nunca hacia atrás.
- Acumulado semanal: quien tiene objetivo semanal acumula solo desde su primer día con objetivo
  (+ Extra desde ese día); su readaptación previa no se compara con el objetivo (sí va al ACWR).
  Quien no tiene objetivo en toda la semana: acumulado total, informativo (corrección 26/09).
- ACWR: aguda Σ7d/7, crónica Σ28d/28 en días naturales (sin sesión = 0); media de equipo
  sin los ACWR = 0. Se recalcula siempre desde las hojas *_GPS de todos los microciclos.
- REF_PARTIDO = MEDIA PONDERADA POR MINUTOS (desde 19/10/2026; antes media simple) de la
  pretemporada (peso 1) y de cada partido de Liga (peso = minutos jugados / duración real, máx. 1;
  los cameos cuentan pero poco) J≥2 con GPS real (+ Copa, `COPA#`, como uno de Liga más desde el 26/10; + partidos con el filial si el preparador lo pide, `--ref-duracion`). Los
  componentes viven en `GPS/ref_componentes.json` (desde 28/09; antes cada partido promediaba
  con el valor anterior). Cada partido entra como `estimado_T`, con
  `estimado_T = Real + (T − M)·(Real/M)·0,90` y **T = duración real de ese partido** (minutos
  EXACTOS del jugador que más jugó, con descuento; desde 25/09/2026, antes era 95'). Sin
  extrapolar si M ≥ T. J1 excluido. Reprocesar un partido sobrescribe su componente (no cuenta
  dos veces). Cameos cortos → avisar, no corregir. Fallo de GPS con minutos
  conocidos: `Real = REF / (1 + 0,9·(T − M)/M)`, marcado como estimado y fuera de REF_PARTIDO.
  Los minutos para la fórmula van con segundos (8:49 ≠ 8,8').
- Partidos de Liga (J2+): objetivo por jugador = su REF_PARTIDO de justo antes de ese partido
  escalada a sus minutos (exactos) con la fórmula de fatiga inversa (T = duración real). Lo
  escribe `procesar` en la hoja J#_GPS, bloque N-T ("Obj …" + "Cumpl. medio"; A-L intactas) y
  colorea el real con el semáforo; `import_data.py` lo lee de ahí (si falta, lo calcula con
  `pipeline/ref_historial.py`). Estimados por fallo de GPS: con objetivo (para la media) pero
  sin semáforo ni %. J1 y amistosos: sin objetivo. Tipo A/C, microciclos sin partido o dobles jornadas
  no están especificados: preguntar antes.
- Toda decisión, estimación o cambio de estado queda escrito en las notas del propio Excel.

## Técnica

- openpyxl: vaciar SIEMPRE con `cell.value = None` (`ws.cell(r, c, value=None)` no borra).
- Los Excel de microciclo no tienen fórmulas; Disponibilidad se genera con valores. No hace
  falta LibreOffice.
- Tests: `python3 -m unittest discover tests` (regresión contra el histórico real; se
  saltan si no están los Excel).
- La app: assets con `?v=N` + `CACHE` de `sw.js` si se toca CSS/JS.
