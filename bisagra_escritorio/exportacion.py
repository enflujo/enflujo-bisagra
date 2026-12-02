"""Original-backed video delivery. Never estimates, interpolates or edits a matrix."""
from pathlib import Path
from fractions import Fraction
from concurrent.futures import ThreadPoolExecutor
import json, os, shutil, subprocess, tempfile, threading, time, uuid
import cv2
import numpy as np
import rawpy
from bisagra.entrada_salida import guardar_json_atomico, destino_seguro, digest
from bisagra.proceso import registros

OCULTO = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
PRESETS = {
    'prores4444': ('Apple ProRes 4444 · candidato a copia matriz, entrada 10 bits', 'prores_ks', 'yuv444p10le', '4', '.mov'),
    'prores422hq': ('Apple ProRes 422 HQ · 10 bits, 4:2:2', 'prores_ks', 'yuv422p10le', '3', '.mov'),
    'h264': ('H.264 · 8 bits, 4:2:0 · CPU', 'libx264', 'yuv420p', None, '.mp4'),
    'h264_nvenc': ('H.264 · 8 bits, 4:2:0 · NVIDIA NVENC', 'h264_nvenc', 'yuv420p', None, '.mp4'),
}
COLOR = ('DNG Bayer → LibRaw AHD, WB de cámara, sin brillo automático, RGB lineal '
         'con primarias sRGB/BT.709, recorte a [0,1] → geometría lineal → OETF BT.709 '
         '→ YCbCr BT.709 limitado. Sin conservación RAW, audio, ICC ni calibración de cámara certificada.')

def comprobar_cancelacion(cancel):
    if cancel.is_set():
        raise InterruptedError('Exportación cancelada. No se publicó un vídeo incompleto.')

def cargar_analisis(job,reviewed=True):
    job = Path(job)
    run = job if (job/'run.json').exists() else job/'analysis'
    especificacion = json.loads((run/'run.json').read_text(encoding='utf-8'))
    progress = json.loads((run/'progress.json').read_text(encoding='utf-8'))
    filas = list(registros(run))
    if not progress.get('complete') or len(filas) != progress['selected'] or not filas:
        raise ValueError('Se requiere un análisis terminado y completo.')
    if reviewed:
        from .revision import aplicar_decisiones
        filas=aplicar_decisiones(run,especificacion,filas)
    return run, especificacion, filas

def ajustes_iniciales(job):
    run, especificacion, filas = cargar_analisis(job)
    h, w = especificacion['calibration']['reference_meta']['original_shape']
    return dict(schema=1, run_hash=especificacion['run_hash'], rotation=0.0, flip_horizontal=False, flip_vertical=False, crop=[0, 0, w, h],
                pad_right=0, pad_bottom=0, fps=str(especificacion.get('execution', {}).get('preview_fps', 18)),
                preset='prores4444', rejected='stop')

def validar_ajustes(settings, shape):
    h, w = shape
    if settings['preset'] not in PRESETS:
        raise ValueError('Selecciona un códec disponible en bisagra.')
    try:
        fps = Fraction(str(settings['fps']))
    except (ValueError, ZeroDivisionError):
        raise ValueError('FPS inválidos. Usa por ejemplo 18, 24 o 24000/1001.')
    if not 0 < fps <= 240:
        raise ValueError('La cadencia debe ser mayor que 0 y como máximo 240 fps.')
    if not np.isfinite(settings['rotation']) or abs(settings['rotation']) > 180:
        raise ValueError('La rotación debe estar entre −180 y 180 grados.')
    if any(type(settings.get(clave,False)) is not bool for clave in ('flip_horizontal','flip_vertical')):
        raise ValueError('Las opciones de inversión deben estar activadas o desactivadas.')
    x, y, cw, ch = settings['crop']
    pr, pb = settings['pad_right'], settings['pad_bottom']
    if any(type(v) is not int for v in [x,y,cw,ch,pr,pb]) or min(x,y,pr,pb) < 0 or min(cw,ch) < 1 or x+cw > w or y+ch > h:
        raise ValueError('El recorte debe estar dentro del lienzo de referencia y tener dimensiones positivas.')
    if max(cw+pr,ch+pb) > 32768:
        raise ValueError('Dimensiones superiores al límite de seguridad 32768. Reduce recorte o bordes.')
    if settings['rejected'] not in ('stop', 'uncorrected'):
        raise ValueError('Elige cómo tratar las estimaciones rechazadas.')
    return cw+pr, ch+pb, fps

def componer(matrix, shape, settings):
    """Pixel centers: stabilize, rotate, mirror canvas axes, crop. +angle CCW."""
    h, w = shape
    giro = np.eye(3)
    giro[:2] = cv2.getRotationMatrix2D(((w-1)/2, (h-1)/2), settings['rotation'], 1)
    reflejo=np.eye(3)
    if settings.get('flip_horizontal',False):reflejo[0,0]=-1;reflejo[0,2]=w-1
    if settings.get('flip_vertical',False):reflejo[1,1]=-1;reflejo[1,2]=h-1
    recorte = np.eye(3); recorte[:2,2] = -np.array(settings['crop'][:2])
    return recorte @ reflejo @ giro @ np.asarray(matrix, dtype=np.float64)

def matriz_efectiva(row, settings):
    if row.get('review_decision',{}).get('action') in ('keep','exclude'):return np.eye(3)
    if row['status'] == 'accepted' and row.get('matrix_source_to_reference_original') is not None:
        m = np.asarray(row['matrix_source_to_reference_original'], dtype=np.float64)
        if m.shape != (3,3) or not np.isfinite(m).all() or not np.allclose(m[2], [0,0,1]) or abs(np.linalg.det(m[:2,:2])) < 1e-10:
            raise ValueError('Matriz inválida: '+row['source']['name'])
        return m
    if settings['rejected'] == 'uncorrected':
        return np.eye(3)  # Explicit delivery policy; never saved as an accepted estimate.
    raise ValueError('Sin corrección válida: '+row['source']['name']+'. Revisa el análisis o elige explícitamente «Conservar sin estabilizar».')

def ruta_verificada(root, row):
    nombre = row['source']['name']; path = (Path(root)/nombre).resolve()
    if path.parent != Path(root).resolve():
        raise ValueError('Nombre de original fuera de la carpeta de captura.')
    s = path.stat()
    if s.st_size != row['source']['size'] or s.st_mtime_ns != row['source']['mtime_ns']:
        raise ValueError('El original cambió desde el análisis: '+nombre)
    return path

def inspeccionar_dng(path):
    if path.suffix.lower() != '.dng':
        raise ValueError('Esta salida de color requiere DNG Bayer. No se asigna BT.709 a imágenes de perfil desconocido.')
    with rawpy.imread(str(path)) as raw:
        validar_original(raw)
        return dict(shape=list(raw.raw_image_visible.shape), white=int(raw.white_level),
                    black=list(raw.black_level_per_channel), pattern=raw.raw_pattern.tolist(),
                    wb=list(raw.camera_whitebalance), sensor_bits_ceiling=int(raw.white_level).bit_length())

def validar_original(raw):
    if raw.raw_pattern is None or raw.raw_pattern.shape != (2,2) or raw.num_colors != 3 or raw.sizes.flip != 0 or raw.sizes.pixel_aspect != 1:
        raise ValueError('DNG no compatible: se requiere Bayer RGB sin orientación pendiente y píxeles cuadrados.')

def leer_lineal(path, shape):
    if path.suffix.lower()!='.dng':raise ValueError('Esta salida de color requiere DNG Bayer. No se asigna BT.709 a imágenes de perfil desconocido.')
    with rawpy.imread(str(path)) as raw:
        validar_original(raw)
        if list(raw.raw_image_visible.shape)!=list(shape):
            raise ValueError('El DNG cambió de dimensiones; requiere otra calibración: '+path.name)
        rgb = raw.postprocess(output_bps=16, gamma=(1,1), no_auto_bright=True,
                              use_camera_wb=True, use_auto_wb=False, output_color=rawpy.ColorSpace.sRGB,
                              user_flip=0, demosaic_algorithm=rawpy.DemosaicAlgorithm.AHD)
    if list(rgb.shape[:2]) != list(shape):
        raise ValueError('El revelado no conserva las dimensiones analizadas.')
    image=cv2.cvtColor(rgb,cv2.COLOR_RGB2BGR).astype(np.float32);image/=65535
    return image

def cantidad_tareas_imagen(shape,width,height):
    """Bound RAW buffers as well as CPU use; leave room for Qt and the encoder."""
    tareas=min(4,max(1,(os.cpu_count() or 1)//4))
    try:
        if os.name=='nt':
            import ctypes
            class MemoryStatus(ctypes.Structure):
                _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(clave,ctypes.c_ulonglong) for clave in ('total_phys','avail_phys','total_page','avail_page','total_virtual','avail_virtual','avail_extended')]
            estado=MemoryStatus();estado.length=ctypes.sizeof(estado)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(estado)):raise OSError('Memory status unavailable')
            disponibles=estado.avail_phys
        else:disponibles=os.sysconf('SC_AVPHYS_PAGES')*os.sysconf('SC_PAGE_SIZE')
        estimado=shape[0]*shape[1]*32+width*height*24
        tareas=min(tareas,max(1,int(disponibles*.35//estimado)))
    except (OSError,ValueError,AttributeError):tareas=min(tareas,2)
    return tareas

def dibujar_imagen(root, row, shape, settings, previsualizacion=False, linear=None):
    width, height, _ = validar_ajustes(settings, shape)
    path = ruta_verificada(root, row)
    image = leer_lineal(path, shape) if linear is None else linear
    ruta_verificada(root, row)
    m = componer(matriz_efectiva(row, settings), shape, settings)
    # Padding is empty, even if source pixels exist beyond the chosen crop.
    cw,ch = settings['crop'][2:]
    image = cv2.warpAffine(image, m[:2], (cw,ch), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_CONSTANT)
    np.clip(image,0,1,out=image)
    inferior=image<.018;lineal_parte=image[inferior]*4.5
    np.power(image,.45,out=image);image*=1.099;image-=.099;image[inferior]=lineal_parte
    if previsualizacion:
        if height!=ch or width!=cw:image=cv2.copyMakeBorder(image,0,height-ch,0,width-cw,cv2.BORDER_CONSTANT,value=0)
        escala = min(1,1000/width,700/height)
        pw,ph = max(1,round(width*escala)),max(1,round(height*escala))
        image = cv2.resize(image,(pw,ph),interpolation=cv2.INTER_AREA)
        # Mask uses the same transform; magenta marks uncovered image / explicit padding.
        sm = np.diag([pw/width,ph/height,1.]) @ m
        mascara = cv2.warpAffine(np.ones(shape,np.uint8),sm[:2],(pw,ph),flags=cv2.INTER_NEAREST)
        mascara[:,int(np.ceil(cw*pw/width)):]=0;mascara[int(np.ceil(ch*ph/height)):,:]=0
        pic = np.uint8(np.clip(image,0,1)*255)
        pic[mascara==0] = (150,45,190)
        return pic, float(np.mean(mascara==0))
    np.clip(image,0,1,out=image);image*=65535;np.rint(image,out=image)
    image=image.astype('<u2')
    if height!=ch or width!=cw:image=cv2.copyMakeBorder(image,0,height-ch,0,width-cw,cv2.BORDER_CONSTANT,value=0)
    return np.ascontiguousarray(image)

def argumentos_codec(settings):
    _, codificador, pixeles, perfil, _ = PRESETS[settings['preset']]
    args = ['-c:v',codificador,'-threads','8','-pix_fmt','+'+pixeles]
    if perfil is not None:
        args += ['-profile:v',perfil,'-alpha_bits','0',
                 '-bsf:v','prores_metadata=color_primaries=bt709:color_trc=bt709:colorspace=bt709']
    elif codificador == 'h264_nvenc':
        args += ['-preset','p4','-cq','18']
    else:
        args += ['-preset','medium','-crf','18']
    return args

def argumentos_salida(settings):
    pixeles = PRESETS[settings['preset']][2]
    return ['-vf',f'scale=in_range=full:out_range=tv:out_color_matrix=bt709:flags=accurate_rnd+full_chroma_int,format={pixeles},setsar=1,setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709',
            *argumentos_codec(settings),'-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709','-color_range','tv',
            '-movflags','+faststart+write_colr','-an']

def command(cmd, cancel, timeout=120):
    """No shell, no pipe deadlocks, cancellable including probing / decode."""
    comprobar_cancelacion(cancel)
    with tempfile.TemporaryFile() as salida, tempfile.TemporaryFile() as err:
        p = subprocess.Popen(cmd,stdout=salida,stderr=err,creationflags=OCULTO)
        instante = time.monotonic()
        try:
            while p.poll() is None:
                comprobar_cancelacion(cancel)
                if time.monotonic()-instante > timeout:
                    raise RuntimeError('Tiempo agotado al verificar el codificador o el archivo.')
                cancel.wait(.05)
            salida.seek(0);err.seek(0)
            resultado = salida.read();error = err.read().decode(errors='replace')
            if p.returncode:
                raise ValueError(error[-3000:] or 'FFmpeg no pudo completar la operación.')
            return resultado
        finally:
            if p.poll() is None:
                p.kill();p.wait()

def finalizar_codificador(p, cancel, progress):
    """Wait for encoder drain and MOV/MP4 faststart, with no size-dependent deadline."""
    instante = time.monotonic()
    siguiente_aviso = 0.
    while True:
        comprobar_cancelacion(cancel)
        if p.poll() is not None:
            break
        transcurrido = time.monotonic()-instante
        if transcurrido >= siguiente_aviso:
            progress(90, f'Finalizando archivo de vídeo · {int(transcurrido)} s · puede tardar varios minutos según el tamaño y el disco…')
            siguiente_aviso = transcurrido+1
        cancel.wait(.05)
    if p.returncode:
        raise RuntimeError('Falló el codificador.')
    return time.monotonic()-instante


def preflight(job, settings, progress=lambda *a:None, cancel=None):
    cancel = cancel or threading.Event();comprobar_cancelacion(cancel)
    run, especificacion, filas = cargar_analisis(job)
    shape = especificacion['calibration']['reference_meta']['original_shape']
    width,height,fps = validar_ajustes(settings,shape)
    if settings.get('run_hash') != especificacion['run_hash']:
        raise ValueError('Los ajustes pertenecen a otro análisis.')
    if especificacion['selection'].get('step',1) != 1:
        raise ValueError('El análisis tiene muestreo espaciado. Analiza un intervalo continuo para exportar con cadencia completa.')
    ffmpeg,ffprobe = shutil.which('ffmpeg'),shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        raise ValueError('FFmpeg y FFprobe deben estar disponibles en PATH.')
    for i,row in enumerate(filas):
        if i and row['ordinal'] != filas[i-1]['ordinal']+1:raise ValueError('Faltan fotogramas consecutivos en el análisis.')
        if row.get('review_decision',{}).get('action')=='exclude':continue
        comprobar_cancelacion(cancel);matriz_efectiva(row,settings)
        path = ruta_verificada(especificacion['source_root'],row)
        if path.suffix.lower() != '.dng' or row.get('metadata',{}).get('original_shape') != shape:
            raise ValueError('La secuencia necesita DNG Bayer con dimensiones constantes.')
    from .revision import filas_entrega
    incluidos=filas_entrega(filas)
    if not incluidos:raise ValueError('Todos los fotogramas están excluidos de la entrega.')
    fuente = inspeccionar_dng(ruta_verificada(especificacion['source_root'],incluidos[0]))
    if fuente['shape'] != shape:
        raise ValueError('Las dimensiones del DNG y del análisis no coinciden.')
    progress(0,f'Comprobando codificador a {width} × {height}, {fps} fps…')
    # The installed encoder decides admissibility. No blanket even-dimension rule.
    with tempfile.TemporaryDirectory(prefix='bisagra-codec-') as temporal:
        muestra = Path(temporal)/('probe'+PRESETS[settings['preset']][4])
        cmd = [ffmpeg,'-v','error','-nostdin','-f','lavfi','-i',f'nullsrc=s={width}x{height}:r={fps},format=bgr48le',
               '-frames:v','1',*argumentos_salida(settings),str(muestra)]
        try:
            command(cmd,cancel)
            comprobacion = verify(muestra,settings,width,height,1,ffmpeg,ffprobe,cancel)
        except ValueError as exc:
            pixeles = PRESETS[settings['preset']][2]
            codificador = PRESETS[settings['preset']][1]
            if 'Unknown encoder' in str(exc) or 'Encoder not found' in str(exc):
                raise ValueError(f'FFmpeg no dispone de {codificador}. Selecciona otro codificador o instala una compilación que lo incluya.\n'+str(exc))
            sugerencia = ''
            if 'not divisible by 2' in str(exc):
                sugerencia = f' Para esta salida prueba añadir {width%2} px al borde derecho y {height%2} px al inferior, o recortar esos píxeles.'
            raise ValueError(f'No es válida la combinación {width} × {height}, {pixeles}, {fps} fps. '
                             'Ajusta el recorte, añade un borde derecho/inferior o selecciona otro codificador explícitamente.'+sugerencia+'\n'+str(exc))
    return dict(width=width,height=height,fps=str(fps),frames=len(incluidos),excluded=len(filas)-len(incluidos),source=fuente,
                color=COLOR,probe=comprobacion,encoder=PRESETS[settings['preset']][1],
                encoder_input_bits=8 if settings['preset'].startswith('h264') else 10,
                master_certified=False,ffmpeg_version=command([ffmpeg,'-version'],cancel).decode().splitlines()[0])

def verify(path, settings, width, height, frames, ffmpeg, ffprobe, cancel):
    datos = json.loads(command([ffprobe,'-v','error','-select_streams','v:0',
        '-show_streams','-show_format','-of','json',str(path)],cancel,86400))
    if len(datos.get('streams',[])) != 1:
        raise ValueError('No hay una única pista de vídeo verificable.')
    s = datos['streams'][0]
    esperado_codec = 'h264' if settings['preset'].startswith('h264') else 'prores'
    permitidos = {'prores4444':('yuv444p12le','yuv444p10le'), 'prores422hq':('yuv422p10le',),
               'h264':('yuv420p',),'h264_nvenc':('yuv420p',)}
    if (s['width'],s['height']) != (width,height) or s['codec_name'] != esperado_codec or s['pix_fmt'] not in permitidos[settings['preset']]:
        raise ValueError('El archivo no conserva resolución, códec o submuestreo solicitados.')
    if not settings['preset'].startswith('h264') and s.get('profile') != {'prores4444':'4444','prores422hq':'HQ'}[settings['preset']]:
        raise ValueError('El perfil ProRes no coincide.')
    if Fraction(s['avg_frame_rate']) != Fraction(str(settings['fps'])):
        raise ValueError('La cantidad de fotogramas o la cadencia no coincide.')
    if s.get('sample_aspect_ratio') != '1:1' or any(s.get(k) != v for k,v in
            {'color_space':'bt709','color_transfer':'bt709','color_primaries':'bt709','color_range':'tv'}.items()):
        raise ValueError('Los metadatos de píxel o color no coinciden con BT.709 limitado.')
    decodificados=command([ffmpeg,'-v','error','-nostdin','-xerror','-err_detect','explode','-progress','pipe:1','-nostats','-i',str(path),'-map','0:v:0','-fps_mode','passthrough','-f','null','-'],cancel,86400).decode()
    conteos=[int(linea.split('=',1)[1]) for linea in decodificados.splitlines() if linea.startswith('frame=')]
    if not conteos or conteos[-1]!=frames:raise ValueError('La cantidad de fotogramas decodificados no coincide.')
    s['nb_read_frames']=conteos[-1];datos['decoded_frames_verified']=conteos[-1]
    return datos

def exportar_video(job, destination, settings, progress=lambda *a:None, cancel=None):
    exportacion_instante=time.perf_counter()
    cancel = cancel or threading.Event()
    run,especificacion,filas = cargar_analisis(job)
    destination = destino_seguro(destination,especificacion['source_root'])
    adjunto = destination.with_suffix(destination.suffix+'.json')
    if destination.suffix.lower() != PRESETS[settings['preset']][4]:
        raise ValueError('La extensión debe ser '+PRESETS[settings['preset']][4])
    if destination.exists() or adjunto.exists():
        raise FileExistsError('Elige un archivo nuevo; no se sobrescriben exportaciones.')
    comprobacion_instante=time.perf_counter();informe = preflight(job,settings,progress,cancel);comprobacion_segundos=time.perf_counter()-comprobacion_instante
    todos_filas=filas
    from .revision import filas_entrega
    filas=filas_entrega(filas)
    destination.parent.mkdir(parents=True,exist_ok=True)
    temporal = destination.with_name('.'+destination.stem+'.'+uuid.uuid4().hex+'.partial'+destination.suffix)
    registro = temporal.with_suffix(temporal.suffix+'.log')
    ffmpeg,ffprobe = shutil.which('ffmpeg'),shutil.which('ffprobe')
    cmd = [ffmpeg,'-v','error','-f','rawvideo','-pixel_format','bgr48le','-video_size',f'{informe["width"]}x{informe["height"]}',
           '-framerate',informe['fps'],'-i','pipe:0',*argumentos_salida(settings),str(temporal)]
    shape = especificacion['calibration']['reference_meta']['original_shape']
    tareas=min(len(filas),cantidad_tareas_imagen(shape,informe['width'],informe['height']))
    rendimiento={'render_workers':tareas,'preflight_seconds':comprobacion_segundos,'render_thread_seconds':0.,'pipe_write_seconds':0.}
    detener = threading.Event();p = None
    def watch():
        while not detener.wait(.05):
            if cancel.is_set() and p is not None and p.poll() is None:
                p.kill();return
    try:
        with registro.open('wb') as err:
            p = subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=err,creationflags=OCULTO)
            observador = threading.Thread(target=watch,daemon=True);observador.start()
            try:
                abortar=threading.Event();generacion_instante=time.perf_counter()
                def prepare(row):
                    comprobar_cancelacion(cancel);comprobar_cancelacion(abortar);instante=time.perf_counter()
                    image=dibujar_imagen(especificacion['source_root'],row,shape,settings)
                    comprobar_cancelacion(cancel);comprobar_cancelacion(abortar);return image,time.perf_counter()-instante
                grupo_tareas=ThreadPoolExecutor(max_workers=tareas)
                try:
                    for i,(image,segundos) in enumerate(grupo_tareas.map(prepare,filas,buffersize=tareas)):
                        comprobar_cancelacion(cancel);rendimiento['render_thread_seconds']+=segundos
                        instante=time.perf_counter();p.stdin.write(memoryview(image).cast('B'));rendimiento['pipe_write_seconds']+=time.perf_counter()-instante
                        transcurrido=time.perf_counter()-generacion_instante;fps=(i+1)/max(.001,transcurrido)
                        progress(round((i+1)/len(filas)*90),f'Exportando originales: {i+1}/{len(filas)} · {fps:.2f} fps · {tareas} tareas · aprox. {(len(filas)-i-1)/fps/60:.1f} min restantes')
                finally:abortar.set();grupo_tareas.shutdown(wait=True,cancel_futures=True)
                rendimiento['render_and_pipe_seconds']=time.perf_counter()-generacion_instante
                p.stdin.close()
                rendimiento['encoder_finalize_seconds']=finalizar_codificador(p,cancel,progress)
            finally:
                if p.poll() is None:p.kill();p.wait()
                if not p.stdin.closed:
                    try:p.stdin.close()
                    except BrokenPipeError:pass
                detener.set();observador.join(timeout=2)
        comprobar_cancelacion(cancel);progress(92,'Verificando FFprobe y decodificación completa…')
        verificacion_instante=time.perf_counter();comprobacion = verify(temporal,settings,informe['width'],informe['height'],len(filas),ffmpeg,ffprobe,cancel)
        rendimiento['verify_seconds']=time.perf_counter()-verificacion_instante;rendimiento['total_seconds']=time.perf_counter()-exportacion_instante
        rendimiento['overall_frames_per_second']=len(filas)/max(.001,rendimiento['total_seconds'])
        manifiesto = dict(schema=1,run_hash=especificacion['run_hash'],analysis=str(run.resolve()),settings=settings,
            preflight=informe,verification=comprobacion,performance=rendimiento,decode_test='all frames; single FFmpeg decode with -xerror -err_detect explode and verified frame count',
            geometria='crop @ canvas_axis_mirrors @ rotation_about_reference_pixel_center @ source_to_reference; one Lanczos4 resampling; black padding',
            source_mapping=[dict(output_index=i,ordinal=r['ordinal'],source=r['source'],
                stabilized=r['status']=='accepted' and r.get('matrix_source_to_reference_original') is not None,
                review_decision=r.get('review_decision')) for i,r in enumerate(filas)],
            excluded=[dict(source=r['source'],ordinal=r['ordinal'],decision=r['review_decision']) for r in todos_filas if r.get('review_decision',{}).get('action')=='exclude'],
            effective_depth_note='prores_ks receives 10-bit YUV; a 12-bit decoded 4444 container does not restore sensor precision',
            command=cmd,settings_digest=digest(settings))
        comprobar_cancelacion(cancel)
        # Windows rename fails if another export has claimed this destination meanwhile.
        os.rename(temporal,destination)
        try:guardar_json_atomico(adjunto,manifiesto)
        except Exception:
            destination.unlink();raise
        progress(100,'Exportación verificada: '+str(destination))
        return dict(file=str(destination),manifest=str(adjunto),informe=informe)
    except Exception as exc:
        comprobar_cancelacion(cancel)
        detalle = registro.read_text(errors='replace')[-2500:] if registro.exists() else ''
        raise RuntimeError(str(exc)+ ('\n'+detalle if detalle else '')) from exc
    finally:
        temporal.unlink(missing_ok=True);registro.unlink(missing_ok=True)

def guardar_ajustes(job, settings):
    run,especificacion,_ = cargar_analisis(job)
    validar_ajustes(settings,especificacion['calibration']['reference_meta']['original_shape'])
    if settings['run_hash'] != especificacion['run_hash']:raise ValueError('Ajustes de otro análisis.')
    guardar_json_atomico(ruta_ajustes(run),settings)

def ruta_ajustes(run):
    return (run.parent if run.name=='analysis' else run)/'export_settings.json'

def cargar_ajustes(job):
    base = ajustes_iniciales(job);run,_,_ = cargar_analisis(job)
    path = ruta_ajustes(run)
    if path.exists():
        guardado = json.loads(path.read_text(encoding='utf-8'))
        if guardado.get('run_hash') != base['run_hash']:raise ValueError('Ajustes guardados de otro análisis.')
        base.update(guardado)
    return base
