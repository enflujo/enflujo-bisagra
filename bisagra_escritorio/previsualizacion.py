"""Bounded display caches and reduced-resolution rendering; never used to estimate."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading,shutil,uuid
import cv2
import numpy as np
import rawpy
from . import exportacion
from bisagra.entrada_salida import digest


class CacheFotogramas:
    def __init__(self, max_bytes=128*1024*1024):
        self.max_bytes=max_bytes;self.bytes=0;self.items=OrderedDict();self.lock=threading.Lock()
    def get(self,key):
        with self.lock:
            if key not in self.items:return None
            value,size=self.items.pop(key);self.items[key]=(value,size);return value
    def clear(self):
        with self.lock:self.items.clear();self.bytes=0
    def put(self,key,value,size):
        with self.lock:
            if key in self.items:self.bytes-=self.items.pop(key)[1]
            if size>self.max_bytes:return value
            self.items[key]=(value,size);self.bytes+=size
            while self.bytes>self.max_bytes:self.bytes-=self.items.popitem(last=False)[1][1]
        return value


CACHE=CacheFotogramas()
_disk_writes={}

def ruta_par(job,row):
    identidad=digest({'layout':3,'source':row['source'],'matrix':row.get('matrix'),'status':row.get('status')})[:20]
    return Path(job)/'.preview_cache'/f'bisagra_{row["ordinal"]:08d}_{identidad}.jpg'

def guardar_par(job,row,pic,budget=512*1024*1024):
    ruta=ruta_par(job,row);ruta.parent.mkdir(exist_ok=True)
    ok,codificados=cv2.imencode('.jpg',pic,[cv2.IMWRITE_JPEG_QUALITY,85])
    if not ok:return
    temporal=ruta.with_suffix('.writing');temporal.write_bytes(codificados.tobytes());temporal.replace(ruta)
    folder=str(ruta.parent);_disk_writes[folder]=_disk_writes.get(folder,0)+1
    if _disk_writes[folder]%256==1:
        files=sorted(((p.stat().st_mtime_ns,p.stat().st_size,p) for p in ruta.parent.glob('bisagra_*.jpg')))
        total=sum(size for _,size,_ in files)
        for _,size,anterior in files:
            if total<=budget:break
            anterior.unlink(missing_ok=True);total-=size

def par_guardado(job,row):
    # This cache is disposable and must never hide an original that changed.
    ruta=ruta_par(job,row)
    return cv2.imread(str(ruta)) if ruta.exists() else None


def analisis_reducido(root,entry,width,reader):
    # Check the original even on cache hits. A cached image cannot hide replacement.
    ruta=exportacion.ruta_verificada(root,{'source':entry})
    key=('analysis',str(ruta.resolve()),entry['size'],entry['mtime_ns'],width)
    value=CACHE.get(key)
    if value is None:
        value=reader(root,entry,width);CACHE.put(key,value,value[0].nbytes)
    return value


def color(root,row,shape,max_width=1200):
    ruta=exportacion.ruta_verificada(root,row);entry=row['source']
    key=('color-v1',str(ruta.resolve()),entry['size'],entry['mtime_ns'],tuple(shape),max_width)
    guardado=CACHE.get(key)
    if guardado is not None:return guardado
    if ruta.suffix.lower()!='.dng':
        imagen=cv2.imread(str(ruta),cv2.IMREAD_UNCHANGED)
        if imagen is None:raise ValueError('No se puede decodificar el original para el visor.')
        if list(imagen.shape[:2])!=list(shape):raise ValueError('Cambió la geometría del original.')
        if imagen.dtype not in (np.uint8,np.uint16):raise ValueError('Profundidad no admitida para el visor.')
        if imagen.ndim==2:imagen=cv2.cvtColor(imagen,cv2.COLOR_GRAY2BGR)
        elif imagen.shape[2]==4:
            if np.any(imagen[:,:,3]!=np.iinfo(imagen.dtype).max):raise ValueError('La transparencia requiere un lector de máscaras explícito.')
            imagen=imagen[:,:,:3]
        if imagen.shape[2]!=3:raise ValueError('Canales no admitidos para el visor.')
        escala=min(1,max_width/imagen.shape[1])
        pic=cv2.resize(imagen,(max(1,round(imagen.shape[1]*escala)),max(1,round(imagen.shape[0]*escala))),interpolation=cv2.INTER_AREA)
        if pic.dtype==np.uint16:pic=np.uint8(np.round(pic.astype(np.float32)/257))
        exportacion.ruta_verificada(root,row)
        return CACHE.put(key,pic,pic.nbytes)
    with rawpy.imread(str(ruta)) as original:
        if list(original.raw_image_visible.shape)!=list(shape):raise ValueError('Cambió la geometría del original.')
        if original.raw_pattern is None or original.raw_pattern.shape!=(2,2) or original.num_colors!=3 or original.sizes.flip!=0 or original.sizes.pixel_aspect!=1:
            raise ValueError('Previsualización: DNG Bayer sin giro pendiente y píxel cuadrado requerido.')
        rgb=original.postprocess(half_size=True,output_bps=16,gamma=(1,1),no_auto_bright=True,
                           use_camera_wb=True,use_auto_wb=False,output_color=rawpy.ColorSpace.sRGB,user_flip=0)
    exportacion.ruta_verificada(root,row)
    h,w=rgb.shape[:2];escala=min(1,max_width/w)
    rgb=cv2.resize(rgb,(max(1,round(w*escala)),max(1,round(h*escala))),interpolation=cv2.INTER_AREA)
    imagen=rgb.astype(np.float32)/65535
    imagen=np.where(imagen<.018,imagen*4.5,1.099*np.power(imagen,.45)-.099)
    pic=cv2.cvtColor(np.uint8(np.clip(imagen,0,1)*255),cv2.COLOR_RGB2BGR)
    return CACHE.put(key,pic,pic.nbytes)


def vista_original(root,entry,width,reader):
    """Imagen para mirar, con la geometría exacta del análisis y sin sus filtros."""
    g,meta=analisis_reducido(root,entry,width,reader)
    pic=color(root,{'source':entry},meta['original_shape'],g.shape[1])
    # RAW Bayer can round differently at odd sizes; keep annotations and matrices
    # in the analysis pixel-center basis, including its rounded height.
    if pic.shape[:2]!=g.shape:pic=cv2.resize(pic,(g.shape[1],g.shape[0]),interpolation=cv2.INTER_AREA)
    return pic,meta


def par_original(root,row,shape):
    from .motor import par_comparativo
    meta=row['metadata'];alto,ancho=meta['analysis_shape']
    pic=color(root,row,meta['original_shape'],ancho)
    if pic.shape[:2]!=(alto,ancho):pic=cv2.resize(pic,(ancho,alto),interpolation=cv2.INTER_AREA)
    return par_comparativo(pic,row,shape)


def mapa_pixeles(source_shape,dest_shape):
    sy=source_shape[0]/dest_shape[0];sx=source_shape[1]/dest_shape[1]
    return np.array([[sx,0,(sx-1)/2],[0,sy,(sy-1)/2],[0,0,1.]])


def representacion(pic,row,shape,settings,empty_color=(150,45,190)):
    width,alto,_=exportacion.validar_ajustes(settings,shape)
    escala=min(1,1000/width,700/alto);pw=max(1,round(width*escala));ph=max(1,round(alto*escala))
    m=np.linalg.inv(mapa_pixeles((alto,width),(ph,pw)))@exportacion.componer(exportacion.matriz_efectiva(row,settings),shape,settings)@mapa_pixeles(shape,pic.shape[:2])
    imagen=cv2.warpAffine(pic,m[:2],(pw,ph),flags=cv2.INTER_LINEAR)
    mascara=cv2.warpAffine(np.ones(pic.shape[:2],np.uint8),m[:2],(pw,ph),flags=cv2.INTER_NEAREST)
    cw,ch=settings['crop'][2:];mascara[:,int(np.ceil(cw*pw/width)):]=0;mascara[int(np.ceil(ch*ph/alto)):,:]=0
    imagen[mascara==0]=empty_color
    return imagen,float(np.mean(mascara==0))


def color_movimiento(job,root,row,shape,width=800):
    """Disposable color proxies shared by successive framing previews."""
    exportacion.ruta_verificada(root,row)
    folder=Path(job)/'.motion_preview';folder.mkdir(exist_ok=True)
    identidad=digest({'layout':2,'source':row['source'],'shape':shape,'width':width,'reader':'color-v1'})[:24]
    ruta=folder/f'color_{identidad}.jpg'
    pic=cv2.imread(str(ruta)) if ruta.exists() else None
    if pic is not None:return pic
    pic=color(root,row,shape,width);exportacion.ruta_verificada(root,row)
    ok,codificados=cv2.imencode('.jpg',pic,[cv2.IMWRITE_JPEG_QUALITY,92])
    if ok:
        temporal=folder/f'{identidad}-{uuid.uuid4().hex}.writing'
        try:temporal.write_bytes(codificados.tobytes());temporal.replace(ruta)
        finally:temporal.unlink(missing_ok=True)
        key=str(folder);_disk_writes[key]=_disk_writes.get(key,0)+1
        if _disk_writes[key]%64==1:limpiar_vistas_movimiento(folder)
    return pic


def limpiar_vistas_movimiento(folder):
    vistas=sorted(folder.glob('color_*.jpg'),key=lambda p:p.stat().st_mtime_ns)
    total=sum(p.stat().st_size for p in vistas)
    for anterior in vistas:
        if total<=512*1024*1024:break
        try:size=anterior.stat().st_size;anterior.unlink();total-=size
        except OSError:pass


def preparar_movimiento(job,root,rows,shape,settings,progress,cancel):
    """Color viewing copy with final geometry, never an estimation or master export."""
    from .motor import Video
    fps=exportacion.validar_ajustes(settings,shape)[2];ffmpeg=shutil.which('ffmpeg')
    if not ffmpeg:raise ValueError('FFmpeg no está disponible para preparar la vista en movimiento.')
    if not rows:raise ValueError('No hay fotogramas incluidos en el tramo elegido.')
    folder=Path(job)/'.motion_preview';folder.mkdir(exist_ok=True)
    ruta=folder/f'clip_{uuid.uuid4().hex}.mp4';temporal=ruta.with_suffix('.writing.mp4');video=None
    try:
        def prepare(row):
            exportacion.comprobar_cancelacion(cancel);pic=color_movimiento(job,root,row,shape);exportacion.comprobar_cancelacion(cancel)
            return representacion(pic,row,shape,settings,empty_color=(0,0,0))[0]
        # Bounded look-ahead overlaps RAW reads while preserving output order.
        with ThreadPoolExecutor(max_workers=min(4,len(rows))) as grupo_tareas:
            for i,fotograma in enumerate(grupo_tareas.map(prepare,rows,buffersize=4)):
                exportacion.comprobar_cancelacion(cancel)
                # H.264 4:2:0 needs even dimensions; only the viewing copy is padded.
                fotograma=cv2.copyMakeBorder(fotograma,0,fotograma.shape[0]%2,0,fotograma.shape[1]%2,cv2.BORDER_CONSTANT,value=0)
                if video is None:video=Video(temporal,fotograma.shape[:2],str(fps),{'ffmpeg':ffmpeg,'encoder':'libx264'},cancel)
                video.write(fotograma);progress(round((i+1)/len(rows)*100),f'Preparando vista en movimiento: {i+1}/{len(rows)}')
        video.close();video=None;exportacion.comprobar_cancelacion(cancel);temporal.replace(ruta)
        # Bound disposable proxies and old viewing copies without touching analyses.
        limpiar_vistas_movimiento(folder)
        fragmentos=sorted(folder.glob('clip_*.mp4'),key=lambda p:p.stat().st_mtime_ns)
        for anterior in fragmentos[:-3]:
            try:anterior.unlink()
            except OSError:pass
        return {'path':str(ruta.resolve()),'frames':len(rows),'fps':str(fps)}
    finally:
        if video:video.close(abort=True)
        temporal.unlink(missing_ok=True)
        temporal.with_suffix('.log').unlink(missing_ok=True)
