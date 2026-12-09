"""Intercambio con Fusion por índices de fotograma y bloques reanudables."""

import json
import math
import threading
import zlib
from fractions import Fraction
from pathlib import Path

import numpy as np

from bisagra.entrada_salida import (
    destino_seguro,
    guardar_json_atomico,
    huella_datos,
    inventario_fuente,
)

from .exportacion import cargar_analisis, comprobar_cancelacion, matriz_efectiva, ruta_verificada
from .revision import estado_revision


def aviso_cadencia(fps):
    """Genera un aviso Lua que separa la preferencia de FPS de los índices fuente.

    Las claves usan ordinales enteros originales. Frame Format no prueba
    la correspondencia de MediaIn ni modifica los tiempos de las medidas.
    """
    cadencia = Fraction(str(fps))
    return f"""-- Frame-indexed keys: FPS does not rescale these times.
local rateOK,frameFormatRate=pcall(function() return c:GetPrefs("Comp.FrameFormat.Rate") end)
if rateOK and type(frameFormatRate)=="number" and math.abs(frameFormatRate-({cadencia.numerator}/{cadencia.denominator}))>=0.00001 then
    print("bisagra NOTICE: Fusion Frame Format preference="..tostring(frameFormatRate)..", export playback FPS={cadencia}. This preference is not the Resolve timeline rate. Keys stay at original integer frame indices; no FPS conversion is applied.")
end
print("bisagra: verify one source original per composition frame, without speed changes or frame interpolation. Frame Format FPS alone cannot verify that mapping.")
"""


def escribir_optimizacion_angulo(manifest, destino):
    """Genera un ajuste pequeño para quitar animación redundante de un giro constante.

    Exige un manifiesto continuo y una importación por bloques identificada.
    No vuelve a importar la curva ni modifica un giro que varíe entre cuadros.
    """
    datos = json.loads(Path(manifest).read_text(encoding="utf-8"))
    samples = datos["samples"]
    if not samples:
        raise ValueError("No hay cuadros en la exportación.")
    angulo = samples[0]["angle"]
    base = samples[0]["fusion_frame"]
    if not math.isfinite(angulo) or any(s["angle"] != angulo for s in samples):
        raise ValueError("El giro varía; no se elimina su animación.")
    if any(s["fusion_frame"] != base + i for i, s in enumerate(samples)):
        raise ValueError("La exportación tiene huecos.")
    import_id = datos.get("importer", {}).get("id")
    if not import_id or any(c not in "0123456789abcdef" for c in import_id):
        raise ValueError("La exportación no identifica un importador por bloques.")
    ruta = destino_seguro(destino, datos["source_root"])
    if ruta.suffix.lower() != ".lua":
        raise ValueError("Elige un archivo Lua nuevo.")
    if ruta.exists():
        raise FileExistsError("No se sobrescribe una optimización existente.")
    plantilla = Path(__file__).with_name("optimizar_fusion.lua").read_text(encoding="utf-8")
    for clave, valor in {
        "IMPORT_ID": import_id,
        "TOTAL": str(len(samples)),
        "RAIZ": str(base),
        "CONSTANT_ANGLE": f"{angulo:.15g}",
        "LOG_PATH": json.dumps(str(ruta.resolve()) + ".log", ensure_ascii=False),
    }.items():
        plantilla = plantilla.replace("@@" + clave + "@@", valor)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("x", encoding="utf-8") as f:
        f.write(plantilla)
    return {
        "script": str(ruta.resolve()),
        "frames": len(samples),
        "removed_animated_keys": len(samples),
        "constant_angle": angulo,
    }


def cargador_datos_estabilizacion(samples, import_id, data_path, constant_angle):
    """Genera el lector Lua de datos numéricos sin una tabla literal gigantesca."""
    base = samples[0]["fusion_frame"]
    cantidad = len(samples)
    cabecera = f"BISAGRA_TRACKING_V1\t{import_id}\t{cantidad}\t{base}\n"
    contenido = (
        cabecera
        + "".join(
            f"{s['fusion_frame']}\t{s['center'][0]:.15g}\t{s['center'][1]:.15g}\t{s['angle']:.15g}\n"
            for s in samples
        )
    ).encode("ascii")
    huella = zlib.adler32(contenido)
    angulo = "nil" if constant_angle is None else f"{constant_angle:.15g}"
    cargador = f"""-- Numeric data is parsed at runtime, not compiled as Lua constants.
local keysX,keysY,keysAngle={{}},{{}},{{}}
local dataConstantAngle={angulo}
local origin=debug.getinfo(1,"S").source
assert(origin:sub(1,1)=="@","Run this importer from its file with dofile")
local directory=assert(origin:sub(2):gsub("\\\\","/"):match("^(.*)/[^/]+$"),"Cannot locate importer folder")
local dataPath=directory.."/"..{json.dumps(Path(data_path).name)}
local dataFile=assert(io.open(dataPath,"rb"),"Missing estabilización data file: "..dataPath..". Keep it beside the Lua.")
local payload=dataFile:read("*a");dataFile:close()
assert(#payload=={len(contenido)},"Tracking data size differs; export again")
local a,b=1,0
for i=1,#payload do a=(a+payload:byte(i))%65521;b=(b+a)%65521 end
assert(a+b*65536=={huella},"Tracking data checksum differs; do not import edited or incomplete data")
local header={json.dumps(cabecera)}
assert(payload:sub(1,#header)==header,"Tracking data belongs to a different export")
local count=0
local function finite(v) return type(v)=="number" and v==v and math.abs(v)<math.huge end
for line in payload:sub(#header+1):gmatch("[^\\n]+") do
 local f,x,y,angle=line:match("^([^\\t]+)\\t([^\\t]+)\\t([^\\t]+)\\t([^\\t]+)$")
 f,x,y,angle=tonumber(f),tonumber(x),tonumber(y),tonumber(angle)
 assert(f=={base}+count and count<{cantidad},"Tracking frame order differs")
 assert(finite(x) and finite(y) and finite(angle),"Non-finite estabilización value at "..tostring(f))
 keysX[f]={{x,Flags={{Linear=true}}}};keysY[f]={{y,Flags={{Linear=true}}}}
 if dataConstantAngle==nil then keysAngle[f]={{angle,Flags={{Linear=true}}}}
 else assert(angle==dataConstantAngle,"Constant Angle differs in estabilización data") end
 count=count+1
end
assert(count=={cantidad},"Tracking data is incomplete")
payload=nil
print("bisagra: verified numeric data for "..count.." frames; starting bounded native import")
"""
    return (
        cargador,
        contenido,
        {
            "file": str(Path(data_path).resolve()),
            "format": "BISAGRA_TRACKING_V1 TSV, parsed at runtime",
            "bytes": len(contenido),
            "adler32": huella,
            "frames": cantidad,
        },
    )


def escribir_completo(
    trabajo, destino, fps="18", rejected="stop", progreso=lambda *a: None, control=None
):
    """Escribe curvas nativas por fotograma con bloques verificables y reanudables.

    Conserva índices fuente y decisiones explícitas; no retemporiza medidas
    rechazadas. El paquete incluye los datos, manifiesto e importador.
    """
    control = control or threading.Event()
    analisis, especificacion, filas = cargar_analisis(trabajo)
    excluidos = [
        r["source"]["name"]
        for r in filas
        if r.get("review_decision", {}).get("action") == "exclude"
    ]
    if excluidos:
        raise ValueError(
            f"Hay {len(excluidos)} cuadros excluidos. Un nodo Transform no puede cortar el tiempo de Resolve. Exporta vídeo para aplicar esos cortes, o cambia esas decisiones a «Conservar sin estabilizar» para mantener sus posiciones temporales en Fusion."
        )
    comprobar_cancelacion(control)
    fuentes = inventario_fuente(especificacion)
    fuente_cantidad = len(fuentes)
    cadencia = Fraction(str(fps))
    if not 0 < cadencia <= 240:
        raise ValueError("Cadencia inválida.")
    if especificacion["selection"].get("step", 1) != 1:
        raise ValueError("Fusion necesita un análisis continuo, sin muestreo espaciado.")
    if rejected not in ("stop", "uncorrected"):
        raise ValueError("Selecciona la política de fotogramas rechazados.")
    dimensiones = especificacion["calibration"]["reference_meta"]["original_shape"]
    samples = []
    primero = filas[0]
    base = primero["ordinal"]
    primero_nombre_base = Path(primero["source"]["name"]).stem
    for i, fila in enumerate(filas):
        comprobar_cancelacion(control)
        if fila["ordinal"] != base + i:
            raise ValueError(
                "El análisis tiene huecos; no se puede conservar la correspondencia por cuadro."
            )
        ruta_verificada(especificacion["source_root"], fila)
        nombre_base = Path(fila["source"]["name"]).stem
        if (
            not primero_nombre_base.isdecimal()
            or not nombre_base.isdecimal()
            or int(nombre_base) - int(primero_nombre_base) != i
        ):
            raise ValueError(
                "La importación Fusion requiere nombres numéricos consecutivos; hay un hueco o un nombre no numérico: "
                + fila["source"]["name"]
            )
        if fila.get("metadata", {}).get("original_shape") != dimensiones:
            raise ValueError("Las dimensiones cambian; separa ese segmento con otra calibración.")
        matriz = matriz_efectiva(fila, {"rejected": rejected})
        samples.append(
            dict(
                fusion_frame=fila["ordinal"],
                source=fila["source"],
                estado_revision=estado_revision(fila),
                review_action=fila.get("review_decision", {}).get("action"),
                stabilized=fila["status"] == "accepted"
                and fila.get("matrix_source_to_reference_original") is not None,
                **parametros_fusion(matriz, dimensiones),
            )
        )
        if i % 128 == 0:
            progreso(
                round((i + 1) / len(filas) * 80),
                f"Preparando matrices para Fusion: {i + 1}/{len(filas)}",
            )
    ruta = destino_seguro(destino, especificacion["source_root"])
    metadatos = ruta.with_suffix(".json")
    if ruta.suffix.lower() != ".lua":
        raise ValueError("Elige un archivo .lua nuevo.")
    data_path = ruta.with_suffix(".estabilizacion.tsv")
    if ruta.exists() or metadatos.exists() or data_path.exists():
        raise FileExistsError("Elige archivos nuevos; no se sobrescribe una exportación Fusion.")
    raiz = json.dumps(
        str(Path(especificacion["source_root"])).replace("\\", "/").rstrip("/").lower(),
        ensure_ascii=False,
    )
    nodo_nombre = (
        "bisagra_"
        + "".join(
            c if c.isalnum() or c == "_" else "_" for c in Path(especificacion["source_root"]).name
        )
        + "_completa"
    )
    constant_angle = (
        samples[0]["angle"] if all(s["angle"] == samples[0]["angle"] for s in samples) else None
    )
    import_id = huella_datos(
        {
            "run_hash": especificacion["run_hash"],
            "samples": samples,
            "importer": 4,
            "constant_angle": constant_angle,
        }
    )
    cargador, contenido, datos_informacion = cargador_datos_estabilizacion(
        samples, import_id, data_path, constant_angle
    )
    # Evitar saltos de tiempo, lectura de curvas completas y operaciones sin límite sobre la bobina.
    archivo_lua = f"""-- bisagra full analysis: {len(filas)} frames, {sum(not s["stabilized"] for s in samples)} explicitly uncorrected.
-- Estimation only: no delivery crop / rotation. Connect this new node manually, replacing the test node.
local c = comp or (fusion and fusion:GetCurrentComp())
assert(c, "Open the Fusion composition of this source first")
local expectedRoot = {raiz}
local function norm(p) return (p:gsub("\\\\", "/"):gsub("/+", "/"):gsub("/$", ""):lower()) end
local media = c:GetToolList(false, "MediaIn")
local n=0
for _, tool in pairs(media) do
    n=n+1
    local a=tool:GetAttrs()
    local clip=norm(a.TOOLS_Clip_Path or "")
    assert(clip:match("^(.*)/[^/]+$")==expectedRoot, "bisagra: WRONG SOURCE: "..clip)
    assert(a.TOOLI_Clip_Width=={dimensiones[1]} and a.TOOLI_Clip_Height=={dimensiones[0]} and a.TOOLI_Clip_Aspect==1, "bisagra: wrong source geometry")
    assert(a.TOOLI_Clip_TrimIn~=nil and a.TOOLN_Clip_Start~=nil and a.TOOLI_Clip_TrimIn-a.TOOLN_Clip_Start==0, "bisagra: source offset differs; use the untrimmed sequence starting at Fusion frame 0")
    assert(a.TOOLI_Clip_Length=={fuente_cantidad}, "bisagra: source length differs. Expected {fuente_cantidad} originals, Resolve reports "..tostring(a.TOOLI_Clip_Length)..". Reload the sequence in Resolve before importing.")
end
assert(n==1, "bisagra: exactly one matching MediaIn required")
assert(c:GetPrefs("Comp.FrameFormat.Width")=={dimensiones[1]} and c:GetPrefs("Comp.FrameFormat.Height")=={dimensiones[0]}, "bisagra: composition must use source resolution")
{aviso_cadencia(cadencia)}
{cargador}
"""
    plantilla = Path(__file__).with_name("importar_fusion.lua").read_text(encoding="utf-8")
    sustituciones = {
        "IMPORT_ID": import_id,
        "TOTAL": str(len(filas)),
        "RAIZ": str(base),
        "LOG_PATH": json.dumps(str(ruta.resolve()) + ".import.log", ensure_ascii=False),
        "NODE_NAME": json.dumps(nodo_nombre + "_" + import_id[:8], ensure_ascii=False),
        "CONSTANT_ANGLE": "nil" if constant_angle is None else f"{constant_angle:.15g}",
        "RUN_HASH": especificacion["run_hash"],
        "UNCORRECTED": str(sum(not s["stabilized"] for s in samples)),
    }
    for clave, valor in sustituciones.items():
        plantilla = plantilla.replace("@@" + clave + "@@", valor)
    archivo_lua += plantilla
    comprobar_cancelacion(control)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    archivo_lua_created = False
    datos_created = False
    try:
        with data_path.open("xb") as f:
            datos_created = True
            f.write(contenido)
        comprobar_cancelacion(control)
        with ruta.open("x", encoding="utf-8") as f:
            archivo_lua_created = True
            f.write(archivo_lua)
        comprobar_cancelacion(control)
        guardar_json_atomico(
            metadatos,
            dict(
                schema=3,
                run_hash=especificacion["run_hash"],
                analysis=str(analisis.resolve()),
                source_root=especificacion["source_root"],
                source_inventory_count=fuente_cantidad,
                fps=str(cadencia),
                shape=dimensiones,
                rejected_policy=rejected,
                samples=samples,
                importer=dict(
                    id=import_id,
                    batch_frames=128,
                    max_blocks_per_run=8,
                    soft_run_budget_seconds=5,
                    data=datos_informacion,
                    animated_channels=["x", "y"] + (["angle"] if constant_angle is None else []),
                    constant_angle=constant_angle,
                    keyframes=len(filas) * (3 if constant_angle is None else 2),
                    motion_blur=False,
                    default="bisagra = dofile(script): one block, disconnected and bypassed until complete",
                    resume="bisagra:run()",
                    verification="evaluate after unlocking; current block endpoints, prior endpoint and first frame; strict mismatch stops checkpoint",
                    log=str(ruta.resolve()) + ".import.log",
                    runtime_status="requires verification in the installed Resolve",
                ),
                timing="integer source ordinals, no FPS conversion; Frame Format rate is diagnostic only; MediaIn speed mapping must be checked in Resolve",
                geometria="source-to-reference estimates only; no delivery crop or rotation; square pixels",
                interpolation="one linear key per integer frame; no temporal smoothing; subframe rendering not validated",
            ),
        )
    except Exception:
        if archivo_lua_created:
            ruta.unlink(missing_ok=True)
        if datos_created:
            data_path.unlink(missing_ok=True)
        raise
    progreso(100, "Importación por bloques para Fusion guardada: " + str(ruta))
    return dict(
        script=str(ruta),
        manifest=str(metadatos),
        data=str(data_path),
        frames=len(filas),
        uncorrected=sum(not s["stabilized"] for s in samples),
    )


def parametros_fusion(matriz, dimensiones):
    """Convierte una matriz rígida en centro y ángulo según las coordenadas de Fusion."""
    m = np.asarray(matriz, dtype=float)
    h, w = dimensiones
    if m.shape != (3, 3) or not np.isfinite(m).all() or not np.allclose(m[2], [0, 0, 1]):
        raise ValueError("Se requiere una matriz afín finita.")
    a = m[:2, :2]
    if not np.allclose(a.T @ a, np.eye(2), atol=1e-7) or not np.isclose(
        np.linalg.det(a), 1, atol=1e-7
    ):
        raise ValueError(
            "La prueba Fusion solo admite transformaciones rígidas sin escala ni reflexión."
        )
    centro = np.array([(w - 1) / 2, (h - 1) / 2, 1.0])
    desplazamiento = (m @ centro - centro)[:2]
    return dict(
        center=[0.5 + desplazamiento[0] / w, 0.5 - desplazamiento[1] / h],
        pivot=[0.5, 0.5],
        angle=math.degrees(math.atan2(-m[1, 0], m[0, 0])),
        size=1.0,
    )


def escribir_prueba(trabajo, destino, fps="18", start_frame=0):
    """Genera una prueba de tres cuadros para comprobar el intercambio dentro de Fusion."""
    analisis, especificacion, filas = cargar_analisis(trabajo)
    if len(filas) < 3:
        raise ValueError("La prueba necesita tres fotogramas.")
    # La prueba debe conservar la correspondencia y no omitir un cuadro rechazado.
    filas = filas[:3]
    dimensiones = especificacion["calibration"]["reference_meta"]["original_shape"]
    samples = []
    for i, r in enumerate(filas):
        if r["status"] != "accepted" or r.get("matrix_source_to_reference_original") is None:
            raise ValueError(
                "Los tres primeros fotogramas deben tener corrección aceptada. No se rellenan rechazos."
            )
        ruta_verificada(especificacion["source_root"], r)
        if r["metadata"]["original_shape"] != dimensiones or (
            i and r["ordinal"] != filas[i - 1]["ordinal"] + 1
        ):
            raise ValueError(
                "La prueba necesita tres originales consecutivos con dimensiones constantes."
            )
        samples.append(
            dict(
                fusion_frame=start_frame + i,
                ordinal=r["ordinal"],
                source=r["source"],
                matrix=r["matrix_source_to_reference_original"],
                **parametros_fusion(r["matrix_source_to_reference_original"], dimensiones),
            )
        )
    ruta = destino_seguro(destino, especificacion["source_root"])
    metadatos = ruta.with_suffix(".json")
    if ruta.suffix.lower() != ".lua":
        raise ValueError("Selecciona un archivo .lua nuevo.")
    if ruta.exists() or metadatos.exists():
        raise FileExistsError("La prueba necesita archivos nuevos.")

    # SetExpression pertenece a la API de Fusion. Las expresiones de tres cuadros
    # con tiempo entero evitan depender de una sintaxis de curvas no verificada.
    def expression(values):
        expresion = f"{values[-1]:.15g}"
        for muestra, valor in reversed(list(zip(samples[:-1], values[:-1]))):
            expresion = (
                f"iif(time < {muestra['fusion_frame'] + 0.5:.15g}, {valor:.15g}, {expresion})"
            )
        return expresion

    cx = expression([s["center"][0] for s in samples])
    cy = expression([s["center"][1] for s in samples])
    angulo = expression([s["angle"] for s in samples])
    esperado_raiz = str(Path(especificacion["source_root"])).replace("\\", "/").rstrip("/").lower()
    # Las rutas Windows escapadas con JSON también son cadenas entre comillas válidas en Lua.
    raiz_literal = json.dumps(esperado_raiz, ensure_ascii=False)
    nodo_nombre = (
        "bisagra_"
        + "".join(
            ch if ch.isalnum() or ch == "_" else "_"
            for ch in Path(especificacion["source_root"]).name
        )
        + "_3frames"
    )
    archivo_lua = f'''-- bisagra EXPERIMENTAL: validate with three frames before any real conform.
-- No media import, no automatic connections, no project save.
-- Requires full resolution {dimensiones[1]}x{dimensiones[0]}, square pixels, fps {fps}.
-- Fusion frames {start_frame}..{start_frame + 2}; holds endpoint values outside this test span.
local c = comp or (fusion and fusion:GetCurrentComp())
assert(c, "Open a disposable Fusion composition first")
-- Refuse a different film, a scaled input or a mismatched frame offset.
local expectedRoot = {raiz_literal}
local function normalized(path)
    return (path:gsub("\\\\", "/"):gsub("/+", "/"):gsub("/$", ""):lower())
end
local media = c:GetToolList(false, "MediaIn")
local count = 0
for _, tool in pairs(media) do
    count = count + 1
    local a = tool:GetAttrs()
    local clip = normalized(a.TOOLS_Clip_Path or "")
    local folder = clip:match("^(.*)/[^/]+$")
    assert(folder == expectedRoot, "bisagra: WRONG SOURCE. Expected " .. expectedRoot .. "; found " .. clip)
    assert(a.TOOLI_Clip_Width == {dimensiones[1]} and a.TOOLI_Clip_Height == {dimensiones[0]}, "bisagra: source dimensions differ")
    assert(a.TOOLI_Clip_Aspect == 1, "bisagra: square source pixels required")
    assert(a.TOOLI_Clip_TrimIn ~= nil and a.TOOLN_Clip_Start ~= nil, "bisagra: cannot verify source frame offset")
    assert(a.TOOLI_Clip_TrimIn + {start_frame} - a.TOOLN_Clip_Start == {samples[0]["ordinal"]}, "bisagra: source frame offset differs; check trim and composition start")
end
assert(count == 1, "bisagra: this probe requires exactly one matching MediaIn")
c:StartUndo("bisagra three-frame experimental probe")
c:Lock()
local ok, err = pcall(function()
    local xf = c:AddTool("Transform", false, 2, 2)
    assert(xf, "Transform unavailable")
    xf:SetAttrs({{TOOLS_Name = "{nodo_nombre}"}})
    xf.Pivot = {{0.5, 0.5}}
    xf.Size = 1
    xf.Center:SetExpression("Point({cx}, {cy})")
    xf.Angle:SetExpression("{angulo}")
end)
c:Unlock()
c:EndUndo(ok)
if not ok then error(err) end
print("bisagra: connect the source manually, inspect only frames {start_frame}..{start_frame + 2}; runtime compatibility NOT verified")
'''
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("x", encoding="utf-8") as f:
        f.write(archivo_lua)
    try:
        guardar_json_atomico(
            metadatos,
            dict(
                schema=1,
                experimental=True,
                resolve_runtime_verified=False,
                run_hash=especificacion["run_hash"],
                source_root=especificacion["source_root"],
                shape=dimensiones,
                fps=str(fps),
                samples=samples,
                limitations=[
                    "No crop or export rotation; estimation matrices only",
                    "No retime, interpolation, scaling or missing frames",
                    "Coordinate/pivot conversion is mathematically tested; Fusion rendering remains to be measured",
                ],
            ),
        )
    except Exception:
        ruta.unlink()
        raise
    return dict(script=str(ruta), manifest=str(metadatos))
