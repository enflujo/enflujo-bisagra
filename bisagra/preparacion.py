"""Preparación explícita de intensidad; no cambia geometría ni originales."""
import math
import cv2
import numpy as np


def validar_preparacion(ajustes=None):
    ajustes={} if ajustes is None else ajustes
    if not isinstance(ajustes,dict) or set(ajustes)-{'suavizado','contraste_local'}:
        raise ValueError('Preparación de imagen desconocida.')
    salida={'suavizado':ajustes.get('suavizado',0),'contraste_local':ajustes.get('contraste_local',0)}
    for clave,limite in [('suavizado',2),('contraste_local',3)]:
        valor=salida[clave]
        if isinstance(valor,bool) or not isinstance(valor,(int,float)) or not math.isfinite(valor) or not 0<=valor<=limite:
            raise ValueError('Preparación de imagen inválida: '+clave)
    return salida


def preparar_imagen(imagen,ajustes=None):
    ajustes=validar_preparacion(ajustes)
    if not any(ajustes.values()):return imagen
    salida=np.ascontiguousarray(imagen,dtype=np.float32)
    if ajustes['suavizado']:
        salida=cv2.GaussianBlur(salida,(0,0),ajustes['suavizado'])
    if ajustes['contraste_local']:
        # CLAHE works on integer intensities. The resulting 8-bit levels are
        # explicit analysis data, not an increase in the original's precision.
        niveles=np.uint8(np.round(np.clip(salida,0,1)*255))
        salida=cv2.createCLAHE(clipLimit=ajustes['contraste_local'],tileGridSize=(8,8)).apply(niveles).astype(np.float32)/255
    return salida
