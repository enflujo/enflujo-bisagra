"""Intercambio experimental con PlanarTransform de Fusion.

La serialización de Matrix usa vectores fila según archivos observados
de Fusion. Las pruebas locales verifican la geometría; la dirección y
el resultado nativo requieren además comprobación dentro de Resolve.
"""

import json
import zlib
from pathlib import Path

import numpy as np

from bisagra.entrada_salida import (
    destino_seguro,
    guardar_json_atomico,
    huella_datos,
    inventario_fuente,
)

from .exportacion import cargar_analisis, matriz_efectiva, ruta_verificada
from .puente_resolve import aviso_cadencia, parametros_fusion
from .revision import estado_revision


def _clave_matriz(fotograma, matriz, referencia, dimensiones):
    """Serializa una clave Matrix de Fusion con tiempo y tamaño de referencia."""
    h, w = dimensiones
    aplanado = [v for fila in matriz for v in fila]
    valores = "[0]=" + ",".join(f"{v:.17g}" for v in aplanado)
    return f"[{fotograma}]={{{fotograma},Flags={{Linear=true,LockedY=true}},Value=Matrix{{RefTime={referencia},RefSize={{{w},{h}}},RefAspect={{1,1}},ToRef={{{valores}}}}}}}"


def base_normalizada(dimensiones):
    """Convierte centros de píxel a coordenadas normalizadas de Fusion, con y invertida."""
    h, w = dimensiones
    return np.array([[1 / w, 0, 0.5 / w], [0, -1 / h, 1 - 0.5 / h], [0, 0, 1.0]])


def matriz_planar(matriz, dimensiones, inverse=False):
    """Serializa una transformación rígida en la convención de Matrix de Fusion.

    Valida la matriz antes de cambiar de base. La opción inverse produce
    la convención inversa usada por el intercambio planar experimental.
    """
    parametros_fusion(
        matriz, dimensiones
    )  # Aplicar la misma validación de matriz rígida finita que usa Transform.
    n = base_normalizada(dimensiones)
    m = n @ np.asarray(matriz, dtype=float) @ np.linalg.inv(n)
    if inverse:
        m = np.linalg.inv(m)
    a, b, tx = m[0]
    c, d, ty = m[1]
    p, q, s = m[2]
    return [[a, c, 0, p], [b, d, 0, q], [0, 0, 1, 0], [tx, ty, 0, s]]


def escribir_completo(trabajo, destino, rejected="stop", fps="18"):
    """Exporta una curva Matrix nativa repartida en bloques pequeños de ajustes.

    Exige continuidad, referencia incluida y ausencia de exclusiones.
    El paquete conserva identidades y sumas de comprobación para que el
    importador pueda validar y reanudar la entrega.
    """
    analisis, especificacion, filas = cargar_analisis(trabajo)
    if any(r.get("review_decision", {}).get("action") == "exclude" for r in filas):
        raise ValueError(
            "PlanarTransform no puede eliminar cuadros del tiempo. Resuelve las exclusiones antes de exportar."
        )
    if especificacion["selection"].get("step", 1) != 1:
        raise ValueError("Se requiere una secuencia continua.")
    archivos = inventario_fuente(especificacion)
    dimensiones = especificacion["calibration"]["reference_meta"]["original_shape"]
    h, w = dimensiones
    base = filas[0]["ordinal"]
    referencia = especificacion.get("execution", {}).get("reference_index")
    if referencia is None or not base <= referencia < base + len(filas):
        raise ValueError("La exportación planar debe incluir la referencia física.")
    if rejected not in ("stop", "uncorrected"):
        raise ValueError("Política de pendientes inválida.")
    muestras = []
    primero_nombre_base = Path(filas[0]["source"]["name"]).stem
    for i, fila in enumerate(filas):
        if fila["ordinal"] != base + i:
            raise ValueError("Hay huecos en la secuencia.")
        nombre_base = Path(fila["source"]["name"]).stem
        if (
            not nombre_base.isdecimal()
            or not primero_nombre_base.isdecimal()
            or int(nombre_base) - int(primero_nombre_base) != i
        ):
            raise ValueError("Los nombres no son consecutivos.")
        ruta_verificada(especificacion["source_root"], fila)
        if fila["metadata"]["original_shape"] != dimensiones:
            raise ValueError("Cambió la geometría.")
        m = matriz_efectiva(fila, {"rejected": rejected})
        muestras.append(
            {
                "fusion_frame": fila["ordinal"],
                "source": fila["source"],
                "estado_revision": estado_revision(fila),
                "review_action": fila.get("review_decision", {}).get("action"),
                "stabilized": fila.get("status") == "accepted"
                and fila.get("matrix_source_to_reference_original") is not None,
                "matrix_original": m.tolist(),
                "native_inverse": matriz_planar(m, dimensiones, True),
            }
        )
    exportacion_id = huella_datos(
        {"run": especificacion["run_hash"], "samples": muestras, "planar_inverse_format": 1}
    )
    nodo = "bisagra_Planar_" + exportacion_id[:10]
    estabilizacion = nodo + "_Track"
    salida = destino_seguro(destino, especificacion["source_root"])
    if salida.exists():
        raise FileExistsError("La exportación necesita una carpeta nueva.")
    salida.mkdir(parents=True)
    (salida / "datos").mkdir()
    semilla = muestras[referencia - base]
    inicio = """{Tools=ordered(){NODE=Dimension.PlanarTransform{Inputs={ScaleToSource=Input{Value=1},TransformClippingMode=Input{Value=FuID{"Domain"}},MotionBlur=Input{Value=0},Track=Input{SourceOp="TRACK",Source="Value"}},ViewInfo=OperatorInfo{Pos={0,0}}},TRACK=BezierSpline{PlanarTrackWidth=WIDTH,PlanarTrackHeight=HEIGHT,PlanarTrackPixelAspectX=1,PlanarTrackPixelAspectY=1,KeyFrames={SEED}}}}"""
    inicio = (
        inicio.replace("NODE", nodo)
        .replace("TRACK", estabilizacion)
        .replace("WIDTH", str(w))
        .replace("HEIGHT", str(h))
        .replace(
            "SEED", _clave_matriz(referencia, semilla["native_inverse"], referencia, dimensiones)
        )
    )
    bytes_inicio = inicio.encode("utf-8")
    (salida / "inicio.setting").write_bytes(bytes_inicio)
    bloques = []
    for inicio_bloque in range(0, len(muestras), 128):
        parte = muestras[inicio_bloque : inicio_bloque + 128]
        claves = ",\n".join(
            _clave_matriz(s["fusion_frame"], s["native_inverse"], referencia, dimensiones)
            for s in parte
        )
        texto = f'{{ExportID="{exportacion_id}",First={parte[0]["fusion_frame"]},Count={len(parte)},Keys={{{claves}}}}}'
        contenido = texto.encode("utf-8")
        nombre = f"{inicio_bloque // 128:06d}.setting"
        (salida / "datos" / nombre).write_bytes(contenido)
        bloques.append(
            {
                "file": nombre,
                "first": parte[0]["fusion_frame"],
                "count": len(parte),
                "adler32": zlib.adler32(contenido),
                "bytes": len(contenido),
            }
        )
    raiz = json.dumps(
        str(Path(especificacion["source_root"])).replace("\\", "/").rstrip("/").lower(),
        ensure_ascii=False,
    )
    proteccion = f"""-- Full native PlanarTransform: inverse convention matching the small probe.
local c=comp or (fusion and fusion:GetCurrentComp())
assert(c,"Open the original source composition")
local n=0
for _,t in pairs(c:GetToolList(false,"MediaIn")) do
 local a=t:GetAttrs();n=n+1
 local p=(a.TOOLS_Clip_Path or ""):gsub("\\\\","/"):gsub("/+","/"):lower()
 assert(p:match("^(.*)/[^/]+$")=={raiz},"Wrong source")
 assert(a.TOOLI_Clip_Width=={w} and a.TOOLI_Clip_Height=={h} and a.TOOLI_Clip_Aspect==1,"Wrong source geometry")
 assert(a.TOOLI_Clip_Length=={len(archivos)},"Wrong source length")
 assert(a.TOOLI_Clip_TrimIn~=nil and a.TOOLN_Clip_Start~=nil and a.TOOLI_Clip_TrimIn-a.TOOLN_Clip_Start==0,"Source frame offset differs")
end
assert(n==1,"Exactly one original MediaIn required")
assert(c:GetPrefs("Comp.FrameFormat.Width")=={w} and c:GetPrefs("Comp.FrameFormat.Height")=={h},"Wrong composition size")
{aviso_cadencia(fps)}
"""
    cuerpo = Path(__file__).with_name("importar_planar_completo.lua").read_text(encoding="utf-8")
    sustituciones = {
        "EXPORT_ID": exportacion_id,
        "NODE_NAME": nodo,
        "TRACK_NAME": estabilizacion,
        "TOTAL": str(len(filas)),
        "RAIZ": str(base),
        "REFERENCE": str(referencia),
        "CHUNK_CHECKSUMS": "{" + ",".join(str(x["adler32"]) for x in bloques) + "}",
        "BOOTSTRAP_CHECKSUM": str(zlib.adler32(bytes_inicio)),
        "RUN_HASH": especificacion["run_hash"],
        "UNCORRECTED": str(sum(not s["stabilized"] for s in muestras)),
    }
    for clave, valor in sustituciones.items():
        cuerpo = cuerpo.replace("@@" + clave + "@@", valor)
    archivo_lua = salida / "cargar_planar_completa.lua"
    archivo_lua.write_text(proteccion + cuerpo, encoding="utf-8")
    guardar_json_atomico(
        salida / "manifest.json",
        {
            "experimental": True,
            "format": 1,
            "export_id": exportacion_id,
            "node": nodo,
            "track": estabilizacion,
            "frames": len(filas),
            "base": base,
            "reference": referencia,
            "analysis": str(analisis.resolve()),
            "run_hash": especificacion["run_hash"],
            "fps": str(fps),
            "shape": dimensiones,
            "rejected_policy": rejected,
            "direction": "inverse convention visually successful on the 32-frame probe; no native full-sequence render certification",
            "source_files_modified": False,
            "tracking_recomputed": False,
            "matrix_curve_count": 1,
            "native_keyframes": len(filas),
            "bootstrap_adler32": zlib.adler32(bytes_inicio),
            "chunks": bloques,
            "samples": muestras,
            "undo": "Creation is undoable; per-batch data-load events are discarded, without clearing existing user history",
        },
    )
    return {
        "folder": str(salida.resolve()),
        "script": str(archivo_lua.resolve()),
        "manifest": str((salida / "manifest.json").resolve()),
        "frames": len(filas),
        "chunks": len(bloques),
    }


def escribir_prueba(trabajo, destino, inicio, cantidad=32, fps="18"):
    """Genera una prueba planar corta y su control Transform con las mismas medidas."""
    if not 3 <= cantidad <= 128:
        raise ValueError("La prueba planar admite de 3 a 128 cuadros.")
    analisis, especificacion, filas = cargar_analisis(trabajo)
    por_id = {r["ordinal"]: r for r in filas}
    seleccionados = [por_id[i] for i in range(inicio, inicio + cantidad) if i in por_id]
    if len(seleccionados) != cantidad:
        raise ValueError("Faltan cuadros del tramo de prueba.")
    referencia = especificacion.get("execution", {}).get("reference_index")
    if referencia is None or not inicio <= referencia < inicio + cantidad:
        raise ValueError(
            "La prueba debe incluir la referencia física para evitar una referencia implícita fuera del tramo."
        )
    if any(
        r.get("review_decision", {}).get("action") in ("keep", "exclude")
        or r.get("status") != "accepted"
        or r.get("matrix_source_to_reference_original") is None
        for r in seleccionados
    ):
        raise ValueError("La prueba pequeña requiere correcciones válidas en todos sus cuadros.")
    archivos = inventario_fuente(especificacion)
    dimensiones = especificacion["calibration"]["reference_meta"]["original_shape"]
    h, w = dimensiones
    muestras = []
    for fila in seleccionados:
        ruta_verificada(especificacion["source_root"], fila)
        if fila["metadata"]["original_shape"] != dimensiones:
            raise ValueError("Cambió la geometría.")
        m = matriz_efectiva(fila, {"rejected": "stop"})
        muestras.append(
            {
                "ordinal": fila["ordinal"],
                "source": fila["source"],
                "matrix_original": m.tolist(),
                "direct": matriz_planar(m, dimensiones),
                "inverse": matriz_planar(m, dimensiones, True),
                **parametros_fusion(m, dimensiones),
            }
        )
    salida = destino_seguro(destino, especificacion["source_root"])
    if salida.exists():
        raise FileExistsError("La prueba necesita una carpeta nueva.")
    salida.mkdir(parents=True)
    etiqueta = huella_datos({"run": especificacion["run_hash"], "samples": muestras})[:10]
    prefijo = "Bisagra_Prueba_" + etiqueta
    nombres = {
        k: prefijo + "_" + k
        for k in ["Control", "Direct", "Inverse", "X", "Y", "TrackDirect", "TrackInverse"]
    }

    def scalar(component):
        indice = 0 if component == "x" else 1
        return ",\n".join(
            f"[{s['ordinal']}]={{{s['center'][indice]:.15g},Flags={{Linear=true}}}}"
            for s in muestras
        )

    def claves_matriz(which):
        resultado = []
        for s in muestras:
            aplanado = [v for fila in s[which] for v in fila]
            valores = "[0]=" + ",".join(f"{v:.17g}" for v in aplanado)
            resultado.append(
                f"[{s['ordinal']}]={{{s['ordinal']},Flags={{Linear=true,LockedY=true}},Value=Matrix{{RefTime={referencia},RefSize={{{w},{h}}},RefAspect={{1,1}},ToRef={{{valores}}}}}}}"
            )
        return ",\n".join(resultado)

    herramientas = []
    # El control Transform convencional usa exactamente los mismos datos guardados.
    angulos = {s["angle"] for s in muestras}
    if len(angulos) != 1:
        raise ValueError(
            "Esta primera prueba aislada requiere giro constante; no se descarta una curva variable."
        )
    angulo = next(iter(angulos))
    herramientas.append(f'''{nombres["Control"]}=Transform{{Inputs={{Center=Input{{SourceOp="{prefijo}_XY",Source="Value"}},Pivot=Input{{Value={{0.5,0.5}}}},Size=Input{{Value=1}},Angle=Input{{Value={angulo:.15g}}},MotionBlur=Input{{Value=0}}}},ViewInfo=OperatorInfo{{Pos={{0,0}}}}}},
{prefijo}_XY=XYPath{{Inputs={{X=Input{{SourceOp="{nombres["X"]}",Source="Value"}},Y=Input{{SourceOp="{nombres["Y"]}",Source="Value"}}}}}},
{nombres["X"]}=BezierSpline{{KeyFrames={{{scalar("x")}}}}},
{nombres["Y"]}=BezierSpline{{KeyFrames={{{scalar("y")}}}}}''')
    for i, which in enumerate(["Direct", "Inverse"], 1):
        herramientas.append(f'''{nombres[which]}=Dimension.PlanarTransform{{Inputs={{ScaleToSource=Input{{Value=1}},TransformClippingMode=Input{{Value=FuID{{"Domain"}}}},MotionBlur=Input{{Value=0}},Track=Input{{SourceOp="{nombres["Track" + which]}",Source="Value"}}}},ViewInfo=OperatorInfo{{Pos={{{i * 240},0}}}}}},
{nombres["Track" + which]}=BezierSpline{{PlanarTrackWidth={w},PlanarTrackHeight={h},PlanarTrackPixelAspectX=1,PlanarTrackPixelAspectY=1,KeyFrames={{{claves_matriz(which.lower())}}}}}''')
    ajustes = salida / "comparar_planar.setting"
    ajustes.write_text(
        "{Tools=ordered(){"
        + ",\n".join(herramientas)
        + '},ActiveTool="'
        + nombres["Control"]
        + '"}',
        encoding="utf-8",
    )
    raiz = json.dumps(
        str(Path(especificacion["source_root"])).replace("\\", "/").rstrip("/").lower(),
        ensure_ascii=False,
    )
    entrecomillados_nombres = (
        "{"
        + ",".join(json.dumps(v) for v in nombres.values())
        + ","
        + json.dumps(prefijo + "_XY")
        + "}"
    )
    cargador = f'''-- EXPERIMENTAL: only source frames {inicio}..{inicio + cantidad - 1}; not a full-sequence correction.
local c=comp or (fusion and fusion:GetCurrentComp())
assert(c,"Open the original source composition")
local n=0
for _,t in pairs(c:GetToolList(false,"MediaIn")) do
 local a=t:GetAttrs();n=n+1
 local p=(a.TOOLS_Clip_Path or ""):gsub("\\\\","/"):gsub("/+","/"):lower()
 assert(p:match("^(.*)/[^/]+$")=={raiz},"Wrong source")
 assert(a.TOOLI_Clip_Width=={w} and a.TOOLI_Clip_Height=={h} and a.TOOLI_Clip_Aspect==1,"Wrong source geometry")
 assert(a.TOOLI_Clip_Length=={len(archivos)},"Wrong source length")
 assert(a.TOOLI_Clip_TrimIn~=nil and a.TOOLN_Clip_Start~=nil and a.TOOLI_Clip_TrimIn-a.TOOLN_Clip_Start==0,"Source frame offset differs")
end
assert(n==1,"Exactly one original MediaIn required")
assert(c:GetPrefs("Comp.FrameFormat.Width")=={w} and c:GetPrefs("Comp.FrameFormat.Height")=={h},"Wrong composition size")
{aviso_cadencia(fps)}
assert(not c:IsLocked(),"Composition already locked")
for _,name in ipairs({entrecomillados_nombres}) do assert(not c:FindTool(name),"Probe already loaded: "..name) end
local settings=assert(bmd.readfile({json.dumps(str(ajustes.resolve()), ensure_ascii=False)}),"Cannot parse planar probe setting")
c:SetActiveTool()
c:StartUndo("bisagra small planar comparison")
c:Lock()
local ok,err=pcall(function() c:Paste(settings) end)
c:Unlock();c:EndUndo(true)
if not ok then error("Probe import failed; Undo can remove partial probe nodes: "..tostring(err)) end
assert(c:FindTool("{nombres["Control"]}") and c:FindTool("{nombres["Direct"]}") and c:FindTool("{nombres["Inverse"]}"),"Native probe nodes not found after paste")
print("bisagra EXPERIMENTAL: three disconnected probes loaded. Compare source frames {inicio}..{inicio + cantidad - 1}, reference {referencia}. Never use these outside this test range.")
print("Control: {nombres["Control"]}; candidate A: {nombres["Direct"]}; candidate B: {nombres["Inverse"]}. Native direction/render NOT yet certified.")
'''
    (salida / "cargar_prueba_planar.lua").write_text(cargador, encoding="utf-8")
    guardar_json_atomico(
        salida / "probe.json",
        {
            "experimental": True,
            "native_render_verified": False,
            "analysis": str(analisis.resolve()),
            "run_hash": especificacion["run_hash"],
            "start": inicio,
            "count": cantidad,
            "reference": referencia,
            "shape": dimensiones,
            "nodes": nombres,
            "samples": muestras,
            "convention": "pixel-center normalized basis, Y up; row-vector 4x4 embedding; direct and inverse provided to establish native direction",
        },
    )
    return {
        "folder": str(salida.resolve()),
        "loader": str((salida / "cargar_prueba_planar.lua").resolve()),
        "settings": str(ajustes.resolve()),
        "frames": cantidad,
    }
