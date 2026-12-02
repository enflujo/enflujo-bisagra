"""Inventario y limpieza explícita de archivos generados por la aplicación."""
from pathlib import Path
import json
import os
import shutil
from . import proyecto
from .estabilizacion import bloqueo_escritura

CACHES=('.preview_cache','.motion_preview','preview_parts','preview_parts_color')


def enlace(ruta):
    return ruta.is_symlink() or ruta.is_junction()


def archivos(raiz):
    """No atraviesa enlaces ni puntos de montaje de Windows."""
    raiz=Path(raiz)
    if enlace(raiz):raise ValueError('La carpeta contiene un enlace; no se limpiará automáticamente.')
    for carpeta,directorios,nombres in os.walk(raiz,followlinks=False):
        for nombre in directorios+nombres:
            ruta=Path(carpeta)/nombre
            if enlace(ruta):raise ValueError('La carpeta contiene enlaces; revisa su contenido antes de limpiarla.')
        for nombre in nombres:yield Path(carpeta)/nombre


def especificacion(job):
    job=Path(job).absolute()
    # No acepta una ruta redirigida a otra carpeta por un enlace o una unión.
    if job.resolve()!=job or any(enlace(p) for p in (job,*job.parents)):
        raise ValueError('No se pueden limpiar carpetas enlazadas.')
    run=job/'analysis'/'run.json'
    if not run.is_file() or enlace(job/'analysis') or enlace(run):raise ValueError('No es una carpeta de análisis reconocida.')
    datos=json.loads(run.read_text(encoding='utf-8'))
    if not isinstance(datos.get('calibration'),dict) or not isinstance(datos.get('selection'),dict):
        raise ValueError('El análisis no contiene una configuración válida.')
    fuente=Path(datos['source_root']).resolve()
    if job==fuente or job in fuente.parents or fuente in job.parents:
        raise ValueError('La carpeta del análisis se solapa con los originales. No se limpiará automáticamente.')
    return datos


def inventario(carpetas,proyectos,activo=None):
    enlaces={};candidatos=set();advertencias=[]
    for ruta in proyectos:
        try:
            datos=proyecto.load(ruta);job=datos.get('job')
            if job:
                job=str(Path(job).resolve());enlaces.setdefault(job,[]).append(str(ruta));candidatos.add(job)
        except (OSError,ValueError,KeyError,TypeError):advertencias.append(f'No se pudo leer el proyecto: {ruta}')
    if activo:candidatos.add(str(Path(activo).resolve()))
    for carpeta in carpetas:
        carpeta=Path(carpeta)
        try:
            if (carpeta/'analysis'/'run.json').is_file():candidatos.add(str(carpeta.absolute()))
            if carpeta.is_dir():
                candidatos.update(str(p.absolute()) for p in carpeta.iterdir() if p.is_dir() and not enlace(p) and (p/'analysis'/'run.json').is_file())
        except OSError:advertencias.append(f'No se pudo revisar la carpeta: {carpeta}')
    filas=[]
    for job in sorted(candidatos):
        ruta=Path(job)
        try:
            datos=especificacion(ruta);total=0;cache=0
            for archivo in archivos(ruta):
                peso=archivo.stat().st_size;total+=peso
                if archivo.relative_to(ruta).parts[0] in CACHES:cache+=peso
            progreso=ruta/'analysis'/'progress.json'
            try:estado=json.loads(progreso.read_text(encoding='utf-8'))
            except (OSError,ValueError):estado={}
            filas.append({'ruta':job,'total':total,'cache':cache,'proyectos':enlaces.get(job,[]),
                          'abierto':bool(activo and ruta.resolve()==Path(activo).resolve()),
                          'estado':'Terminado' if estado.get('complete') else 'Incompleto',
                          'fuente':datos['source_root']})
        except (OSError,ValueError,KeyError,TypeError) as error:
            advertencias.append(f'{ruta.name}: {error}')
    return filas,advertencias


def limpiar_cache(job):
    job=Path(job).absolute();especificacion(job)
    with bloqueo_escritura(job/'analysis'):
        destinos=[job/nombre for nombre in CACHES if (job/nombre).exists()]
        # Comprueba todos los destinos antes de empezar a borrar.
        for destino in destinos:list(archivos(destino))
        for destino in destinos:shutil.rmtree(destino)


def eliminar_analisis(job,activo=None):
    job=Path(job).absolute();especificacion(job)
    if activo and job.resolve()==Path(activo).resolve():
        raise ValueError('Este análisis está abierto. Crea o abre otro proyecto antes de eliminarlo.')
    list(archivos(job))
    # El cerrojo protege también frente a otra ventana de la aplicación.
    with bloqueo_escritura(job/'analysis'):
        for entrada in job.iterdir():
            if entrada.name=='analysis':
                for dato in entrada.iterdir():
                    if dato.name not in ('.writer.lock','.writer.guard'):
                        if dato.is_dir():shutil.rmtree(dato)
                        else:dato.unlink()
            elif entrada.is_dir():shutil.rmtree(entrada)
            else:entrada.unlink()
    (job/'analysis'/'.writer.guard').unlink(missing_ok=True)
    (job/'analysis').rmdir();job.rmdir()


def tamano(valor):
    for unidad in ('B','KB','MB','GB','TB'):
        if valor<1024 or unidad=='TB':return f'{valor:.1f} {unidad}'
        valor/=1024
