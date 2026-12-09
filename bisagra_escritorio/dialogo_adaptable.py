"""Prueba optativa y separada del estimador de geometría física."""

import time
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from . import estabilizacion
from .dialogo_exportar_video import Tarea
from .ensayo_adaptable import ejecutar


class DialogoAdaptable(QDialog):
    """Configura un ensayo independiente sobre un intervalo del trabajo guardado."""

    def __init__(self, trabajo, ordinal=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Probar estabilización adaptable · experimental")
        self.resize(660, 470)
        self.job = trabajo
        self.tarea = None
        self.resultado = None
        estado = estabilizacion.abrir_estado(trabajo)
        filas = estado["rows"]
        if not filas:
            raise ValueError("Abre un estabilización con fotogramas medidos.")
        if estado["spec"].get("adaptive_estimator") or estado["spec"].get("experimental_estimator"):
            raise ValueError(
                "Abre la estabilización habitual para comparar; no se encadenan resultados experimentales."
            )
        self.primero = filas[0]["ordinal"]
        self.ultimo = filas[-1]["ordinal"]
        layout = QVBoxLayout(self)
        ayuda = QLabel(
            "Prueba el giro a partir de referencias físicas completas o parciales, con o sin overscan. "
            "Adapta el contraste y comprueba la geometría disponible. Si no hay evidencia suficiente, conserva la estabilización anterior. "
            "Las decisiones de revisión se conservan. El resultado se guarda en una copia independiente."
        )
        ayuda.setWordWrap(True)
        layout.addWidget(ayuda)
        anclas = estado["spec"]["calibration"]["anchors"]
        parciales = sum(bool(a.get("partial_calibration") or a.get("clipped_side")) for a in anclas)
        info = QLabel(
            f"{Path(estado['spec']['source_root']).name} · {len(anclas)} referencias ({parciales} parciales) · {len(filas):,} cuadros medidos"
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        form = QFormLayout()
        layout.addLayout(form)
        self.inicio = QSpinBox()
        self.inicio.setRange(self.primero, self.ultimo)
        self.inicio.setValue(
            max(
                self.primero,
                min((ordinal if ordinal is not None else self.primero) - 25, self.ultimo),
            )
        )
        self.cantidad = QSpinBox()
        self.cantidad.setRange(1, self.ultimo - self.inicio.value() + 1)
        self.cantidad.setValue(min(51, self.cantidad.maximum()))
        self.inicio.valueChanged.connect(lambda i: self.cantidad.setMaximum(self.ultimo - i + 1))
        form.addRow("Inicio (índice desde 0)", self.inicio)
        form.addRow("Cantidad de fotogramas", self.cantidad)
        self.todo = QCheckBox("Probar todo el intervalo medido")
        form.addRow(self.todo)
        self.todo.toggled.connect(
            lambda checked: (
                self.inicio.setEnabled(not checked),
                self.cantidad.setEnabled(not checked),
            )
        )
        self.salida = QLineEdit(
            str(
                Path(trabajo).resolve().parent
                / f"adaptable-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 1000000}"
            )
        )
        elegir = QPushButton("Elegir ubicación…")
        elegir.clicked.connect(self.elegir)
        destino = QHBoxLayout()
        destino.addWidget(self.salida)
        destino.addWidget(elegir)
        form.addRow("Carpeta nueva", destino)
        self.video = QCheckBox("Preparar vídeo para reproducción fluida")
        self.video.setChecked(True)
        form.addRow(self.video)
        self.estado = QLabel(
            "Puedes empezar por un tramo corto. Se guardan las medidas y los motivos para conservar el resultado anterior."
        )
        self.estado.setWordWrap(True)
        layout.addWidget(self.estado)
        self.progreso = QProgressBar()
        layout.addWidget(self.progreso)
        botones = QHBoxLayout()
        layout.addLayout(botones)
        self.empezar = QPushButton("Generar comparación")
        self.empezar.clicked.connect(self.generar)
        botones.addWidget(self.empezar)
        self.abrir = QPushButton("Abrir resultado")
        self.abrir.setEnabled(False)
        self.abrir.clicked.connect(self.accept)
        botones.addWidget(self.abrir)
        self.cancelar = QPushButton("Cerrar")
        self.cancelar.clicked.connect(self.cerrar)
        botones.addWidget(self.cancelar)
        self.controles = [
            self.inicio,
            self.cantidad,
            self.todo,
            self.salida,
            elegir,
            self.video,
            self.empezar,
        ]

    def elegir(self):
        padre = QFileDialog.getExistingDirectory(
            self, "Carpeta donde guardar la nueva comparación", str(Path(self.salida.text()).parent)
        )
        if padre:
            self.salida.setText(str(Path(padre) / Path(self.salida.text()).name))

    def generar(self):
        """Valida intervalo y destino y ejecuta el ensayo con progreso y cancelación."""
        inicio = self.primero if self.todo.isChecked() else self.inicio.value()
        cantidad = (
            self.ultimo - self.primero + 1 if self.todo.isChecked() else self.cantidad.value()
        )
        destino = self.salida.text()
        video = self.video.isChecked()
        for c in self.controles:
            c.setEnabled(False)
        self.cancelar.setText("Detener")
        self.progreso.setValue(0)
        self.tarea = Tarea(lambda p, c: ejecutar(self.job, destino, inicio, cantidad, p, c, video))
        self.tarea.progreso.connect(
            lambda n, t: (self.progreso.setValue(n), self.estado.setText(t))
        )
        self.tarea.terminada.connect(self.terminado)
        self.tarea.fallida.connect(lambda t: self.estado.setText("Ensayo detenido: " + t))
        self.tarea.finished.connect(self.libre)
        self.tarea.start()

    def terminado(self, resultado):
        self.resultado = resultado
        s = resultado["summary"]
        self.estado.setText(
            f"Comparación guardada: {s['frames']} cuadros; giro estimado en {s['applied']}; "
            f"resultado anterior conservado en {s['frames'] - s['applied']}.\nProyecto: {resultado['project']}\n"
            "El resumen y las medidas se guardan junto al proyecto para comparar materiales."
        )

    def libre(self):
        self.cancelar.setText("Cerrar")
        self.abrir.setEnabled(self.resultado is not None)
        # Conservar los destinos fallidos o cancelados para diagnóstico. Al reintentar
        # usar un destino nuevo para no sobrescribir un ensayo incompleto.
        if self.resultado is None:
            for c in self.controles:
                c.setEnabled(True)
            self.inicio.setEnabled(not self.todo.isChecked())
            self.cantidad.setEnabled(not self.todo.isChecked())
            self.salida.setText(
                str(
                    Path(self.salida.text()).with_name(
                        Path(self.salida.text()).name + "-" + str(time.time_ns() % 1000000)
                    )
                )
            )

    def cerrar(self):
        if self.tarea and self.tarea.isRunning():
            self.tarea.cancelacion.set()
            self.estado.setText("Deteniendo el ensayo…")
            return
        self.reject()

    def reject(self):
        if self.tarea and self.tarea.isRunning():
            self.cerrar()
            return
        super().reject()

    def closeEvent(self, event):
        if self.tarea and self.tarea.isRunning():
            self.cerrar()
            event.ignore()
            return
        super().closeEvent(event)
