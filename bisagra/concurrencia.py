"""Iteración ordenada con una cantidad acotada de tareas pendientes."""

from collections import deque


def mapear_acotado(grupo, funcion, elementos, limite):
    """Entrega resultados en orden sin cargar toda la secuencia en memoria.

    Compatible con Python 3.13. Cancela las tareas pendientes al cerrar el
    iterador o si falla una tarea; el propietario conserva el control del pool.
    """
    if limite < 1:
        raise ValueError("El límite de tareas debe ser positivo.")
    pendientes = deque()
    entradas = iter(elementos)
    try:
        for _ in range(limite):
            try:
                elemento = next(entradas)
            except StopIteration:
                break
            pendientes.append(grupo.submit(funcion, elemento))
        while pendientes:
            resultado = pendientes.popleft().result()
            yield resultado
            try:
                elemento = next(entradas)
            except StopIteration:
                continue
            pendientes.append(grupo.submit(funcion, elemento))
    finally:
        for tarea in pendientes:
            tarea.cancel()
