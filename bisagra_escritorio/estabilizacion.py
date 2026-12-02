"""Análisis recuperables, observación sin escritura y entregas parciales congeladas."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json,os,shutil,time,threading,inspect,uuid,copy
import cv2,numpy as np
from bisagra.entrada_salida import guardar_json_atomico as _guardar_json_atomico,digest,huella_archivo,inventario,destino_seguro,inventario_fuente
from bisagra.proceso import cargar_calibracion,calibrar,registros
from bisagra.segmentacion import segmentar_registros
from .revision import ruta_analisis,aplicar_decisiones

def guardar_json_atomico(ruta,datos):
    """Tolera bloqueos breves de lectores al reemplazar metadatos en Windows."""
    for retraso in (0,.01,.03,.1,.2):
        if retraso:time.sleep(retraso)
        try:return _guardar_json_atomico(ruta,datos)
        except PermissionError:
            if retraso==.2:raise

class Control(threading.Event):
    def __init__(self):super().__init__();self.pause_requested=threading.Event()

def signature():
    from . import motor
    files=Path(__file__).parent.parent/'bisagra'
    return digest({'core':{p.name:huella_archivo(p) for p in files.glob('*.py')},
                   'frame':inspect.getsource(motor.analizar_fotograma),'read':inspect.getsource(motor.leer_verificado),
                   'prepared_read':inspect.getsource(motor.leer_preparado)})

def huella_codigo():
    carpetas=[Path(__file__).parent,Path(__file__).parent.parent/'bisagra']
    return digest({str(p.resolve()):huella_archivo(p) for carpeta in carpetas for p in carpeta.glob('*.py')})

def leer_filas(run,cache=None):
    cache=cache if cache is not None else {};resultado=[]
    for ruta in sorted(Path(run).glob('batch_*.json')):
        marca=ruta.stat().st_mtime_ns;clave=str(ruta)
        if clave not in cache or cache[clave][0]!=marca:
            cache[clave]=(marca,json.loads(ruta.read_text(encoding='utf-8')))
        resultado.extend(cache[clave][1])
    return sorted(resultado,key=lambda r:r['ordinal'])

def abrir_estado(job,cache=None):
    run=ruta_analisis(job);especificacion=json.loads((run/'run.json').read_text(encoding='utf-8'))
    rows=leer_filas(run,cache);p=run/'progress.json'
    estado=leer_progreso(p)
    previsualizacion_disponibles=False;previsualizacion_ruta=run.parent/'preview.json'
    if previsualizacion_ruta.exists() and (run.parent/'comparison.mp4').exists():
        previsualizacion=json.loads(previsualizacion_ruta.read_text(encoding='utf-8'))
        previsualizacion_disponibles=previsualizacion.get('layout')==3 and previsualizacion.get('run_hash')==especificacion['run_hash'] and previsualizacion.get('frames')==len(rows) and bool(estado.get('complete'))
        decisions=run/'review_decisions.json'
        previsualizacion_disponibles=previsualizacion_disponibles and previsualizacion.get('review_digest')==(huella_archivo(decisions) if decisions.exists() else None)
    efectiva=aplicar_decisiones(run,especificacion,rows)
    # Temporal warnings must be visible while paused, not only after the final join.
    visible=[];anterior=None;anterior_ordinal=None
    for fila in efectiva:
        if anterior_ordinal is not None and fila['ordinal']!=anterior_ordinal+1:anterior=None
        anterior_ordinal=fila['ordinal']
        if fila.get('status')=='accepted' and fila.get('matrix') is not None:
            desplazamiento=np.asarray(fila['matrix'])[:2,2];dimensiones=fila.get('metadata',{}).get('analysis_shape',[1,1])
            limite=especificacion['calibration']['profile']['settings']['temporal_jump_warning_fraction']*np.hypot(*dimensiones)
            if anterior is not None and np.linalg.norm(desplazamiento-anterior)>limite and 'large_physical_jump_verify_segment' not in fila.get('warnings',[]):
                fila=copy.deepcopy(fila);fila.setdefault('warnings',[]).append('large_physical_jump_verify_segment')
            anterior=desplazamiento
        visible.append(fila)
    efectiva=visible
    segmentos=segmentar_registros(efectiva,especificacion['calibration']['profile']['settings'])['segments'] if efectiva else []
    return {'job':str(run.parent),'run':str(run),'spec':especificacion,'rows':efectiva,'raw_rows':rows,'segments':segmentos,
            'fps':especificacion.get('execution',{}).get('preview_fps',18),'progress':estado,
            'complete':bool(estado.get('complete')),'paused':estado.get('state')=='paused',
            'preview_available':previsualizacion_disponibles}

def ranges(rows):
    grupos=[]
    for fila in sorted(rows,key=lambda r:r['ordinal']):
        if not grupos or fila['ordinal']!=grupos[-1][-1]['ordinal']+1:grupos.append([])
        grupos[-1].append(fila)
    return grupos


def leer_progreso(ruta):
    # Es un resumen regenerable; los bloques confirmados son la fuente del avance.
    try:
        estado=json.loads(Path(ruta).read_text(encoding='utf-8'))
        return estado if isinstance(estado,dict) else {}
    except (FileNotFoundError,ValueError):return {}

def snapshot(job,destination,group_index=0):
    estado=abrir_estado(job);grupos=ranges(estado['raw_rows'])
    if not grupos:raise ValueError('Todavía no hay bloques guardados para exportar.')
    selected=grupos[group_index];especificacion=estado['spec'];salida=destino_seguro(destination,especificacion['source_root'])
    if salida.exists():raise FileExistsError('El avance necesita una carpeta nueva.')
    salida.mkdir(parents=True);run=salida/'analysis';run.mkdir()
    shutil.copytree(Path(estado['job'])/'calibration',salida/'calibration')
    congelado={**especificacion,'selection':{'start':selected[0]['ordinal'],'count':len(selected),'step':1},
        'snapshot':{'parent_run_hash':especificacion['run_hash'],'parent_job':estado['job'],
                    'parent_selected':estado['progress'].get('selected',especificacion['selection']['count']),
                    'partial_delivery':not estado['complete'],'first_file':selected[0]['source']['name'],'last_file':selected[-1]['source']['name']}}
    congelado.pop('run_hash',None);congelado['run_hash']=digest(congelado);guardar_json_atomico(run/'run.json',congelado)
    for i in range(0,len(selected),32):guardar_json_atomico(run/f'batch_{i//32:06d}.json',selected[i:i+32])
    guardar_json_atomico(run/'progress.json',{'complete':True,'state':'snapshot','processed':len(selected),'selected':len(selected)})
    # Carry decisions only for these frames, rebinding the frozen subset's run hash.
    p=Path(estado['run'])/'review_decisions.json'
    if p.exists():
        decisions=json.loads(p.read_text(encoding='utf-8'));nombres={r['source']['name'] for r in selected}
        decisions['history']=[d for d in decisions['history'] if d['frame'] in nombres];decisions['run_hash']=congelado['run_hash']
        guardar_json_atomico(run/'review_decisions.json',decisions)
    return str(salida)

@contextmanager
def bloqueo_escritura(run):
    # El sistema libera este cerrojo incluso si el proceso termina abruptamente.
    # El archivo permanece para que dos procesos nunca bloqueen archivos distintos.
    with (Path(run)/'.writer.guard').open('a+b') as guardia:
        if guardia.seek(0,2)==0:guardia.write(b'0');guardia.flush()
        guardia.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(guardia.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(guardia,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError('Otro proceso está analizando este trabajo. Páusalo o ciérralo antes de reanudar.') from error
        ruta=Path(run)/'.writer.lock';identificador=uuid.uuid4().hex
        try:
            if ruta.exists():
                try:propietario=json.loads(ruta.read_text(encoding='utf-8'))['pid']
                except (ValueError,KeyError,TypeError) as error:
                    raise ValueError('No se puede verificar el bloqueo anterior del análisis. Conserva los archivos y revisa .writer.lock antes de continuar.') from error
                if proceso_activo(propietario):
                    raise ValueError('El proceso del análisis anterior sigue activo. Páusalo o ciérralo antes de reanudar.')
                ruta.unlink()
            with ruta.open('x',encoding='utf-8') as f:json.dump({'pid':os.getpid(),'token':identificador},f)
            try:yield
            finally:
                if ruta.exists() and json.loads(ruta.read_text()).get('token')==identificador:ruta.unlink()
        finally:
            guardia.seek(0)
            if os.name=='nt':msvcrt.locking(guardia.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(guardia,fcntl.LOCK_UN)


def proceso_activo(pid):
    """Solo permite recuperar un bloqueo cuando se confirma que su proceso terminó."""
    if type(pid) is not int or pid<=0:raise ValueError('El bloqueo contiene un identificador de proceso inválido.')
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        sistema=ctypes.WinDLL('kernel32',use_last_error=True)
        sistema.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];sistema.OpenProcess.restype=wintypes.HANDLE
        sistema.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];sistema.WaitForSingleObject.restype=wintypes.DWORD
        sistema.CloseHandle.argtypes=[wintypes.HANDLE];sistema.CloseHandle.restype=wintypes.BOOL
        proceso=sistema.OpenProcess(0x00100000,False,pid)
        if not proceso:
            if ctypes.get_last_error()==87:return False
            raise ValueError('No se pudo comprobar si el proceso anterior terminó. Cierra la otra instancia antes de reanudar.')
        try:
            estado=sistema.WaitForSingleObject(proceso,0)
            if estado not in (0,258):raise ValueError('No se pudo comprobar el estado del proceso anterior.')
            return estado==258
        finally:sistema.CloseHandle(proceso)
    try:os.kill(pid,0)
    except ProcessLookupError:return False
    except PermissionError:return True
    return True


def validar_medidas_guardadas(run,especificacion,files):
    inicio=especificacion['selection']['start'];fin=inicio+especificacion['selection']['count'];vistos=set()
    for ruta in sorted(Path(run).glob('batch_*.json')):
        try:
            filas=json.loads(ruta.read_text(encoding='utf-8'))
            if not isinstance(filas,list):raise ValueError('El bloque no es una lista de medidas.')
            for fila in filas:
                indice=fila['ordinal']
                if type(indice) is not int or not inicio<=indice<fin or indice in vistos:raise ValueError('Índice repetido o fuera del tramo.')
                if fila['source']!=files[indice]:raise ValueError('La medida no corresponde al original guardado.')
                if fila['status'] not in ('accepted','review'):raise ValueError('Estado de medida inválido.')
                if fila['status']=='accepted':
                    for clave in ('matrix','matrix_source_to_reference_original'):
                        matriz=np.asarray(fila[clave],dtype=float)
                        if matriz.shape!=(3,3) or not np.isfinite(matriz).all():raise ValueError('Matriz de corrección inválida.')
                vistos.add(indice)
        except (ValueError,KeyError,TypeError,IndexError) as error:
            raise ValueError(f'El bloque {ruta.name} contiene medidas dañadas o incompatibles. Se conservó sin modificar; revísalo antes de reanudar.') from error

def iniciar_trabajo(proposal,selected,output,workers,fps,hw,progress,cancel,make_preview=True,live_preview=False):
    from . import motor
    motor.comprobar_cancelacion(cancel);output=destino_seguro(output,proposal['root'])
    if output.exists():raise FileExistsError('Cada análisis necesita una carpeta nueva.')
    referencias=[proposal['proposals'][i]['anchor'] for i in selected]
    if not referencias:raise ValueError('Selecciona al menos una referencia fiable.')
    files=inventario_fuente({'source_root':proposal['root'],'source_files':proposal['files']})
    if proposal['start']<0 or proposal['count']<1 or proposal['start']+proposal['count']>len(files):raise ValueError('El tramo debe estar dentro de la secuencia.')
    output.mkdir(parents=True);ref=proposal['reference_index'];motor.leer_verificado(proposal['root'],files[ref])
    perfil={'film_format':proposal['format'],'anchors':referencias,'settings':{'model':'physical-auto'},'preparacion_imagen':proposal.get('preparacion_imagen')}
    if proposal.get('reference_selection') is not None:
        perfil['preparacion_referencias']=proposal['reference_selection']
    calibrar(Path(proposal['root'])/files[ref]['name'],perfil,output/'calibration')
    cal,_,_,_=cargar_calibracion(output/'calibration');run=output/'analysis';run.mkdir()
    especificacion={'engine_version':'bisagra-0.1','session_schema':2,'source_root':proposal['root'],'source_files':files,'source_inventory_digest':digest(files),'source_inventory_count':len(files),
          'selection':{'start':proposal['start'],'count':proposal['count'],'step':1},'calibration':cal,
          'estimation_signature':signature(),'engine_code_digest':huella_codigo(),'execution':{'workers':workers,'hardware':hw,'preview_fps':fps,'preview_enabled':make_preview,
          'live_preview_enabled':live_preview,'reference_index':ref,'order':'reference block, toward start, toward end; independent fixed-reference estimates'}}
    especificacion['run_hash']=digest(especificacion);guardar_json_atomico(run/'run.json',especificacion)
    guardar_json_atomico(run/'progress.json',{'processed':0,'selected':proposal['count'],'complete':False,'state':'running'})
    return continuar_trabajo(output,workers,progress,cancel)

def continuar_en_copia(job,destination,workers,progress,cancel,pause_on_copy=False):
    """Duplica un análisis del motor actual sin escribir sobre el origen."""
    estado=abrir_estado(job);especificacion=estado['spec'];fuente=Path(estado['job']);salida=destino_seguro(destination,especificacion['source_root'])
    if salida.exists():raise FileExistsError('La continuación necesita una carpeta nueva.')
    inventario_fuente(especificacion)
    if especificacion.get('estimation_signature')!=signature():raise ValueError('Cambió el motor de estimación. Crea otro análisis; no se mezclan versiones.')
    salida.mkdir(parents=True);shutil.copytree(fuente/'calibration',salida/'calibration');run=salida/'analysis';run.mkdir()
    padre=especificacion['run_hash'];especificacion={**especificacion,'session_schema':2,'estimation_signature':signature(),'resumed_parent_run_hash':padre,'resumed_parent_job':str(fuente),
        'resumed_parent_code_digest':especificacion.get('engine_code_digest'),'engine_code_digest':huella_codigo()}
    especificacion.pop('run_hash',None);especificacion['run_hash']=digest(especificacion);guardar_json_atomico(run/'run.json',especificacion)
    inicio=especificacion['selection']['start'];grupos={}
    for fila in estado['raw_rows']:grupos.setdefault((fila['ordinal']-inicio)//32,[]).append(fila)
    for block,rows in grupos.items():guardar_json_atomico(run/f'batch_{block:06d}.json',rows)
    for nombre in ('preview_parts','preview_parts_color'):
        if (fuente/nombre).exists():shutil.copytree(fuente/nombre,salida/nombre)
    decisions=fuente/'analysis'/'review_decisions.json'
    if decisions.exists():
        datos=json.loads(decisions.read_text(encoding='utf-8'));datos['run_hash']=especificacion['run_hash'];guardar_json_atomico(run/'review_decisions.json',datos)
    guardar_json_atomico(run/'progress.json',{**estado['progress'],'processed':len(estado['raw_rows']),'selected':estado['progress'].get('selected',especificacion['selection']['count']),'complete':False,'state':'paused'})
    if pause_on_copy:return abrir_estado(salida)
    return continuar_trabajo(salida,workers,progress,cancel)

def continuar_trabajo(job,workers,progress,cancel):
    with bloqueo_escritura(ruta_analisis(job)):
        return _continuar_trabajo(job,workers,progress,cancel)


def _continuar_trabajo(job,workers,progress,cancel):
    from . import motor,previsualizacion
    from .exportacion import command
    cv2.setNumThreads(1);run=ruta_analisis(job);output=run.parent
    especificacion=json.loads((run/'run.json').read_text(encoding='utf-8'))
    if especificacion.get('estimation_signature')!=signature():raise ValueError('Cambió el motor: no se puede continuar mezclando estimaciones. Conserva este trabajo y crea otro análisis con el motor actual.')
    raiz=especificacion['source_root'];files=inventario_fuente(especificacion)
    cal,perfil,reference,plantillas=cargar_calibracion(output/'calibration')
    from bisagra.detectores import preparar_referencia
    cal={**cal,'_prepared_anchors':[preparar_referencia(t,a) for a,t in zip(cal['anchors'],plantillas)]}
    inicio,cantidad=especificacion['selection']['start'],especificacion['selection']['count'];ref=especificacion['execution']['reference_index'];fps=especificacion['execution']['preview_fps']
    hw=especificacion['execution']['hardware'];make_preview=especificacion['execution'].get('preview_enabled',True)
    live_preview=especificacion['execution'].get('live_preview_enabled',False)
    validar_medidas_guardadas(run,especificacion,files)
    aplicar_decisiones(run,especificacion,leer_filas(run))
    # Solo descarta escrituras sin confirmar; los bloques JSON guardados se conservan.
    temporales=[run/'progress.json.tmp',run/'segments.json.tmp',output/'comparison.writing.mp4']
    temporales.extend(run.glob('batch_*.json.tmp'))
    temporales.extend((output/'preview_parts_color').glob('*.writing.mp4'))
    for temporal in temporales:temporal.unlink(missing_ok=True)
    medidos={r['ordinal']:r for r in leer_filas(run)};partes=output/'preview_parts_color';partes.mkdir(exist_ok=True)
    anterior_estado=leer_progreso(run/'progress.json')
    transcurrido_antes=anterior_estado.get('elapsed_seconds',0);instante=time.perf_counter();terminado_antes=len(medidos);estado='running';hilo_tiempos={};encode_seconds=0.;codificar_trabajos=[]
    previsualizacion_failed=threading.Event();previsualizacion_errors=list(anterior_estado.get('preview_errors',[]));ultima_vista=0.
    if previsualizacion_errors:previsualizacion_failed.set()
    def checkpoint(status):
        transcurrido=time.perf_counter()-instante;cadencia=(len(medidos)-terminado_antes)/max(.001,transcurrido)
        guardar_json_atomico(run/'progress.json',{'state':status,'complete':status=='complete','processed':len(medidos),'selected':cantidad,
            'accepted':sum(r['status']=='accepted' for r in medidos.values()),'elapsed_seconds':transcurrido_antes+transcurrido,
            'frames_per_second':cadencia,'eta_seconds':(cantidad-len(medidos))/cadencia if cadencia>0 else None,'workers':workers,
            'thread_stage_seconds':hilo_tiempos,'encoding_seconds':encode_seconds,'preview_enabled':make_preview,
            'preview_state':'failed' if previsualizacion_failed.is_set() else ('enabled' if make_preview else 'disabled'),'preview_errors':previsualizacion_errors})
    def encode(block,pending):
        parte=partes/f'{block:06d}.mp4';temporal=partes/f'{block:06d}.writing.mp4';video=None;t=time.perf_counter()
        try:
            if previsualizacion_failed.is_set():return 0.
            video=motor.Video(temporal,pending[0][1].shape,fps,hw,cancel=cancel)
            for _,par in pending:motor.comprobar_cancelacion(cancel);video.write(par)
            video.close();video=None;os.replace(temporal,parte)
        except InterruptedError:raise
        except Exception as error:
            previsualizacion_failed.set();previsualizacion_errors.append({'block':block,'encoder':hw['encoder'],'error':str(error)})
        finally:
            if video:video.close(abort=True)
            temporal.unlink(missing_ok=True)
        return time.perf_counter()-t
    def recoger_resultado():
        nonlocal encode_seconds
        encode_seconds+=codificar_trabajos.pop(0).result()
    checkpoint('running')
    conteo=getattr(cancel,'frame_count_callback',None)
    if conteo:conteo(len(medidos),cantidad)
    try:
        with ThreadPoolExecutor(max_workers=workers) as grupo_tareas,ThreadPoolExecutor(max_workers=1) as grupo_video:
            for block,indices in motor.bloques_referencia(inicio,cantidad,ref):
                motor.comprobar_cancelacion(cancel)
                if len(codificar_trabajos)>=2:recoger_resultado()
                parte=partes/f'{block:06d}.mp4';tiene_parte=parte.exists() and all(i in medidos for i in indices)
                if tiene_parte and make_preview and not previsualizacion_failed.is_set():
                    # Interrupted legacy runs can leave a file without a finalized MP4 header.
                    try:
                        comprobacion=json.loads(command([shutil.which('ffprobe'),'-v','error','-count_frames','-select_streams','v:0','-show_entries','stream=nb_read_frames,width,height','-of','json',str(parte)],cancel,15))
                        flujo=comprobacion['streams'][0]
                        alto=round(reference.shape[0]*720/reference.shape[1]/2)*2+36
                        tiene_parte=int(flujo['nb_read_frames'])==len(indices) and flujo['width']==1440 and flujo['height']==alto
                    except (ValueError,RuntimeError,KeyError,IndexError):tiene_parte=False
                faltante=[i for i in indices if i not in medidos]
                pending=[]
                trabajos=((raiz,files[i],i,cal,perfil,reference,plantillas,cancel,live_preview or (make_preview and not previsualizacion_failed.is_set())) for i in faltante)
                for fila,par in grupo_tareas.map(motor.analizar_fotograma,trabajos,buffersize=workers*2):
                    motor.comprobar_cancelacion(cancel);medidos[fila['ordinal']]=fila
                    if conteo:conteo(len(medidos),cantidad)
                    for nombre,segundos in fila.get('timings',{}).items():hilo_tiempos[nombre]=hilo_tiempos.get(nombre,0)+segundos
                    if par is not None:
                        pending.append((fila,par))
                        if live_preview:
                            from .previsualizacion import guardar_par
                            # Disposable preview errors never invalidate estabilización.
                            try:guardar_par(output,fila,par)
                            except OSError:pass
                        mostrar=getattr(cancel,'preview_callback',None);ahora=time.monotonic()
                        if mostrar and ahora-ultima_vista>=.5:
                            mostrar({'job':str(output),'row':fila,'image':par});ultima_vista=ahora
                    progress(len(medidos)/cantidad*95,f'{len(medidos):,}/{cantidad:,} medidos · {workers} tareas')
                    if getattr(cancel,'pause_requested',None) is not None and cancel.pause_requested.is_set():break
                bloque=sorted((medidos[i] for i in indices if i in medidos),key=lambda r:r['ordinal'])
                guardar_json_atomico(run/f'batch_{block:06d}.json',bloque)
                if getattr(cancel,'pause_requested',None) is not None and cancel.pause_requested.is_set():
                    while codificar_trabajos:recoger_resultado()
                    estado='paused';checkpoint(estado);return abrir_estado(output)
                if make_preview and not previsualizacion_failed.is_set() and not tiene_parte:
                    generado={r['ordinal'] for r,_ in pending}
                    for i in indices:
                        if i not in generado:
                            motor.comprobar_cancelacion(cancel)
                            pending.append((medidos[i],previsualizacion.par_original(raiz,medidos[i],reference.shape)))
                    pending.sort(key=lambda item:item[0]['ordinal']);codificar_trabajos.append(grupo_video.submit(encode,block,pending))
                checkpoint('running')
                if getattr(cancel,'pause_requested',None) is not None and cancel.pause_requested.is_set():
                    while codificar_trabajos:recoger_resultado()
                    estado='paused';checkpoint(estado);return abrir_estado(output)
            while codificar_trabajos:recoger_resultado()
        rows=sorted(medidos.values(),key=lambda r:r['ordinal']);anterior=None
        for fila in rows:
            if fila['status']=='accepted':
                desplazamiento=np.asarray(fila['matrix'])[:2,2]
                if anterior is not None and np.linalg.norm(desplazamiento-anterior)>perfil['settings']['temporal_jump_warning_fraction']*np.hypot(*reference.shape):
                    if 'large_physical_jump_verify_segment' not in fila['warnings']:fila['warnings'].append('large_physical_jump_verify_segment')
                anterior=desplazamiento
        for i in range(0,len(rows),32):guardar_json_atomico(run/f'batch_{i//32:06d}.json',rows[i:i+32])
        if make_preview and not previsualizacion_failed.is_set():
            concatenacion=partes/'concat.txt';concatenacion.write_text(''.join(f"file '{k:06d}.mp4'\nduration {min(32,cantidad-k*32)/fps:.12f}\n" for k in range((cantidad+31)//32)),encoding='utf-8')
            temporal=output/'comparison.writing.mp4';progress(97,'Uniendo los bloques de comparación…')
            try:
                command([hw['ffmpeg'],'-v','error','-nostdin','-y','-f','concat','-safe','1','-i',str(concatenacion),'-c','copy','-movflags','+faststart',str(temporal)],cancel,3600)
                os.replace(temporal,output/'comparison.mp4')
                guardar_json_atomico(output/'preview.json',{'layout':3,'fps':fps,'frames':len(rows),'encoder':hw['encoder'],'run_hash':especificacion['run_hash']})
            except InterruptedError:raise
            except Exception as error:
                previsualizacion_failed.set();previsualizacion_errors.append({'stage':'join','error':str(error)});temporal.unlink(missing_ok=True)
        guardar_json_atomico(run/'segments.json',segmentar_registros(rows,perfil['settings']))
        estado='complete';checkpoint(estado);progress(100,'Análisis terminado; comparación pendiente por fallo del codificador.' if previsualizacion_failed.is_set() else 'Análisis terminado; resultados guardados.')
        if make_preview and not previsualizacion_failed.is_set():
            for p in partes.iterdir():p.unlink()
            partes.rmdir()
        return abrir_estado(output)
    except InterruptedError:estado='stopped';raise
    except Exception:estado='failed';raise
    finally:
        if estado not in ('complete','paused'):
            # Preserve only durable rows; a mid-block cancellation is recomputed on resume.
            medidos={r['ordinal']:r for r in leer_filas(run)};checkpoint(estado)

def preparar_video(job,encoder,progress,cancel):
    """Explicit retry of the diagnostic video; never calls the estimator."""
    from . import motor,previsualizacion
    from .exportacion import ruta_verificada
    estado=abrir_estado(job);run=Path(estado['run']);salida=run.parent;especificacion=estado['spec'];rows=estado['rows']
    decisions=run/'review_decisions.json';revision_digest=huella_archivo(decisions) if decisions.exists() else None
    if not estado['complete'] or not rows:raise ValueError('Congela un avance continuo o termina el análisis antes de preparar su vídeo.')
    if len(ranges(rows))!=1:raise ValueError('Elige un avance continuo; no se concatenan huecos como si estuvieran medidos.')
    if encoder not in ('libx264','h264_nvenc'):raise ValueError('Selecciona CPU o NVENC explícitamente.')
    hw={**especificacion.get('execution',{}).get('hardware',{}),'ffmpeg':shutil.which('ffmpeg'),'encoder':encoder}
    fps=estado['fps'];dimensiones=especificacion['calibration']['reference_meta']['analysis_shape'];ancho=especificacion['calibration']['profile']['settings']['max_width']
    temporal=salida/('comparison-'+uuid.uuid4().hex+'.writing.mp4');video=None
    with bloqueo_escritura(run):
        try:
            for i,fila in enumerate(rows):
                motor.comprobar_cancelacion(cancel);ruta_verificada(especificacion['source_root'],fila);par=previsualizacion.par_guardado(salida,fila)
                if par is None:
                    par=previsualizacion.par_original(especificacion['source_root'],fila,dimensiones)
                if video is None:video=motor.Video(temporal,par.shape,fps,hw,cancel=cancel)
                video.write(par);progress(round((i+1)/len(rows)*98),f'Comparación {encoder}: {i+1}/{len(rows)} · matrices reutilizadas')
            video.close();video=None
            from .exportacion import command
            comprobacion=json.loads(command([shutil.which('ffprobe'),'-v','error','-count_frames','-show_streams','-of','json',str(temporal)],cancel))['streams'][0]
            from fractions import Fraction
            if int(comprobacion['nb_read_frames'])!=len(rows) or Fraction(comprobacion['avg_frame_rate'])!=Fraction(str(fps)):raise ValueError('La comparación no conserva cadencia/cantidad de cuadros.')
            if (huella_archivo(decisions) if decisions.exists() else None)!=revision_digest:
                raise ValueError('Las revisiones cambiaron al preparar el vídeo. Vuelve a prepararlo para incluirlas.')
            os.replace(temporal,salida/'comparison.mp4');guardar_json_atomico(salida/'preview.json',{'layout':3,'fps':fps,'frames':len(rows),'encoder':encoder,'run_hash':especificacion['run_hash'],'review_digest':revision_digest})
            progreso_estado=estado['progress'];progreso_estado.update(preview_state='ready',preview_errors=[]);guardar_json_atomico(run/'progress.json',progreso_estado)
            progress(100,'Comparación preparada sin repetir la estimación.');return abrir_estado(salida)
        finally:
            if video:video.close(abort=True)
            temporal.unlink(missing_ok=True)
