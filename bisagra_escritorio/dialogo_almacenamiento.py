"""Control del espacio ocupado por análisis y vistas regenerables."""

from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from . import almacenamiento, preferencias, previsualizacion


class DialogoAlmacenamiento(QDialog):
    """Panel de inventario y limpieza explícita de trabajos y cachés generadas."""

    def __init__(self, ventana, trabajos, proyectos):
        super().__init__(ventana)
        self.setWindowTitle("Almacenamiento y caché")
        self.resize(1060, 650)
        self.activo = ventana.trabajo_activo
        self.trabajador = None
        self.filas = []
        self._mensaje_operacion = ""
        self._inventario_inicial = True
        self.carpetas = set(
            preferencias.lista("carpetas_trabajo") + [str(trabajos), ventana.salida.text()]
        )
        if self.activo:
            self.carpetas.add(str(Path(self.activo).parent))
        self.proyectos = set(preferencias.lista("proyectos_recientes"))
        self.directorios_proyectos = {
            Path(proyectos),
            *(Path(p).parent for p in self.proyectos),
            *(Path(p) for p in preferencias.lista("carpetas_proyectos")),
        }
        if ventana._ruta_proyecto:
            self.proyectos.add(ventana._ruta_proyecto)
            self.directorios_proyectos.add(Path(ventana._ruta_proyecto).parent)
        columna = QVBoxLayout(self)
        texto = QLabel(
            "Los análisis guardan medidas y revisiones aunque no hayas guardado un proyecto. "
            "La caché contiene vistas y videos temporales que se pueden regenerar. "
            "Limpiar caché conserva las medidas; eliminar un análisis borra toda su carpeta, incluidos los archivos exportados dentro de ella."
        )
        texto.setWordWrap(True)
        columna.addWidget(texto)
        fila = QHBoxLayout()
        self.actualizar = QPushButton("Actualizar")
        self.actualizar.clicked.connect(self.escanear)
        self.agregar = QPushButton("Revisar otra carpeta…")
        self.agregar.clicked.connect(self.agregar_carpeta)
        self.seleccionar_todos = QPushButton("Seleccionar todos")
        self.seleccionar_todos.clicked.connect(lambda: self.tabla.selectAll())
        self.quitar_seleccion = QPushButton("Quitar selección")
        self.quitar_seleccion.clicked.connect(lambda: self.tabla.clearSelection())
        fila.addWidget(self.actualizar)
        fila.addWidget(self.agregar)
        fila.addStretch()
        fila.addWidget(self.seleccionar_todos)
        fila.addWidget(self.quitar_seleccion)
        columna.addLayout(fila)
        self.tabla = QTableWidget(0, 6)
        self.tabla.setHorizontalHeaderLabels(
            ["Análisis", "Estado", "Proyecto encontrado", "Total", "Caché", "Ubicación"]
        )
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tabla.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tabla.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tabla.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.tabla.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.tabla.itemSelectionChanged.connect(self.habilitar)
        columna.addWidget(self.tabla, 1)
        self.resumen = QLabel()
        self.resumen.setWordWrap(True)
        columna.addWidget(self.resumen)
        self.seleccion = QLabel()
        self.seleccion.setWordWrap(True)
        columna.addWidget(self.seleccion)
        self.alcance = QLabel()
        self.alcance.setWordWrap(True)
        columna.addWidget(self.alcance)
        self.estado = QLabel()
        self.estado.setWordWrap(True)
        columna.addWidget(self.estado)
        acciones = QHBoxLayout()
        self.abrir = QPushButton("Abrir carpeta")
        self.abrir.clicked.connect(self.abrir_carpeta)
        self.limpiar = QPushButton("Limpiar caché de la selección")
        self.limpiar.clicked.connect(self.limpiar_seleccion)
        self.eliminar = QPushButton("Eliminar análisis seleccionados…")
        self.eliminar.clicked.connect(self.eliminar_seleccion)
        self.cerrar = QPushButton("Cerrar")
        self.cerrar.clicked.connect(self.accept)
        for boton in (self.abrir, self.limpiar, self.eliminar, self.cerrar):
            acciones.addWidget(boton)
        columna.addLayout(acciones)
        self.escanear()

    def ocupado(self):
        return bool(self.trabajador and self.trabajador.isRunning())

    def seleccionados(self):
        """Devuelve las filas seleccionadas en orden de tabla."""
        return [
            self.filas[i.row()]
            for i in sorted(self.tabla.selectionModel().selectedRows(), key=lambda i: i.row())
            if i.row() < len(self.filas)
        ]

    def habilitar(self):
        ocupado = self.ocupado()
        filas = self.seleccionados()
        for boton in (self.actualizar, self.agregar, self.cerrar):
            boton.setEnabled(not ocupado)
        self.seleccionar_todos.setEnabled(bool(self.filas) and not ocupado)
        self.quitar_seleccion.setEnabled(bool(filas) and not ocupado)
        self.tabla.setEnabled(not ocupado)
        self.abrir.setEnabled(len(filas) == 1 and not ocupado)
        self.limpiar.setEnabled(any(f["cache"] for f in filas) and not ocupado)
        self.eliminar.setEnabled(any(not f["abierto"] for f in filas) and not ocupado)
        abiertos = sum(f["abierto"] for f in filas)
        self.eliminar.setToolTip(
            "El análisis abierto se omitirá de la eliminación." if abiertos else ""
        )
        self.seleccion.setText(
            f"Selección: {len(filas)} análisis · Total: {almacenamiento.tamano(sum(f['total'] for f in filas))} · Caché: {almacenamiento.tamano(sum(f['cache'] for f in filas))}"
            + (" · El análisis abierto no se eliminará." if abiertos else "")
        )

    def ejecutar(self, funcion, hecho):
        from .aplicacion import Trabajador

        self._refrescar = False
        self.trabajador = Trabajador(lambda p, c: funcion())
        self.trabajador.terminada.connect(hecho)
        self.trabajador.fallida.connect(lambda error: self.estado.setText(error))
        self.trabajador.finished.connect(self.tarea_terminada)
        self.trabajador.start()
        self.habilitar()

    def tarea_terminada(self):
        self.habilitar()
        if self._refrescar:
            self.escanear()

    def escanear(self):
        """Actualiza el inventario en segundo plano conservando la selección por ruta."""
        if self.ocupado():
            return
        self._seleccion_previa = {f["ruta"] for f in self.seleccionados()}
        self.estado.setText("Calculando el espacio ocupado…")
        self.alcance.setText(
            "Carpetas de trabajo revisadas: "
            + " · ".join(sorted(self.carpetas))
            + "\nLos enlaces se buscan en las carpetas de proyectos conocidas. Un proyecto guardado en otro lugar puede no aparecer aquí."
        )

        def consultar():
            rutas = set(self.proyectos)
            for carpeta in self.directorios_proyectos:
                rutas.update(str(p) for p in carpeta.glob("*.bisagra"))
            return almacenamiento.inventario(self.carpetas, rutas, self.activo)

        self.ejecutar(consultar, self.mostrar)

    def mostrar(self, resultado):
        self.tabla.blockSignals(True)
        self.tabla.clearSelection()
        self.filas, avisos = resultado
        self.tabla.setRowCount(len(self.filas))
        for i, fila in enumerate(self.filas):
            proyectos = ", ".join(Path(p).stem for p in fila["proyectos"]) or "No encontrado"
            if fila["abierto"]:
                proyectos += " · Abierto"
            valores = [
                Path(fila["ruta"]).name,
                fila["estado"],
                proyectos,
                almacenamiento.tamano(fila["total"]),
                almacenamiento.tamano(fila["cache"]),
                fila["ruta"],
            ]
            for j, valor in enumerate(valores):
                item = QTableWidgetItem(valor)
                item.setToolTip("\n".join(fila["proyectos"]) if j == 2 else valor)
                self.tabla.setItem(i, j, item)
            if fila["ruta"] in self._seleccion_previa:
                self.tabla.selectionModel().select(
                    self.tabla.model().index(i, 0),
                    QItemSelectionModel.Select | QItemSelectionModel.Rows,
                )
        self.resumen.setText(
            f"{len(self.filas)} análisis · Total: {almacenamiento.tamano(sum(f['total'] for f in self.filas))} · Caché regenerable: {almacenamiento.tamano(sum(f['cache'] for f in self.filas))}"
        )
        mensaje = self._mensaje_operacion
        self._mensaje_operacion = ""
        self.estado.setText(
            "\n".join(([mensaje] if mensaje else []) + avisos)
            or "Selecciona uno o varios análisis (Ctrl o Mayús), o pulsa Seleccionar todos."
        )
        if self.filas and self._inventario_inicial:
            self.tabla.selectRow(0)
        self._inventario_inicial = False
        self.tabla.blockSignals(False)
        self.habilitar()

    def agregar_carpeta(self):
        ruta = QFileDialog.getExistingDirectory(self, "Carpeta de trabajos o de un análisis")
        if ruta:
            self.carpetas.add(ruta)
            preferencias.recordar_carpeta(ruta)
            self.escanear()

    def abrir_carpeta(self):
        filas = self.seleccionados()
        if len(filas) == 1:
            QDesktopServices.openUrl(QUrl.fromLocalFile(filas[0]["ruta"]))

    def limpieza_terminada(self, resultado):
        previsualizacion.CACHE.clear()
        hechos, errores, omitidos = resultado
        self._mensaje_operacion = f"Operación completada en {hechos} análisis."
        if omitidos:
            self._mensaje_operacion += f" Omitidos: {omitidos} (análisis abierto)."
        if errores:
            self._mensaje_operacion += "\nNo se pudo completar en:\n" + "\n".join(errores)
        self._refrescar = True

    def aplicar_seleccion(self, filas, funcion, omitidos=0):
        def aplicar():
            hechos = 0
            errores = []
            for fila in filas:
                try:
                    funcion(fila["ruta"])
                    hechos += 1
                except Exception as error:
                    errores.append(f"{fila['ruta']}: {error}")
            return hechos, errores, omitidos

        self.ejecutar(aplicar, self.limpieza_terminada)

    def limpiar_seleccion(self):
        """Solicita limpieza de las cachés seleccionadas y refresca el inventario."""
        if self.ocupado():
            return
        filas = [f for f in self.seleccionados() if f["cache"]]
        if not filas:
            return
        self.estado.setText("Eliminando vistas regenerables…")
        self.aplicar_seleccion(filas, almacenamiento.limpiar_cache)

    def eliminar_seleccion(self):
        """Resume los trabajos elegidos y exige confirmación antes de eliminarlos."""
        if self.ocupado():
            return
        seleccion = self.seleccionados()
        filas = [f for f in seleccion if not f["abierto"]]
        if not filas:
            return
        omitidos = len(seleccion) - len(filas)
        texto = f"Se eliminarán permanentemente {len(filas)} análisis ({almacenamiento.tamano(sum(f['total'] for f in filas))})."
        if omitidos:
            texto += f"\nSe omitirá el análisis abierto ({omitidos})."
        detalle = "\n\n".join(
            f["ruta"]
            + "\nProyectos enlazados: "
            + (", ".join(f["proyectos"]) or "No encontrados en las carpetas revisadas.")
            for f in filas
        )
        aviso = QMessageBox(
            QMessageBox.Warning,
            "Eliminar análisis seleccionados",
            texto,
            QMessageBox.Yes | QMessageBox.No,
            self,
        )
        aviso.setDefaultButton(QMessageBox.No)
        aviso.setInformativeText(
            "Perderás las medidas, revisiones, vistas y exportaciones guardadas dentro de sus carpetas. Los originales externos y los proyectos externos se conservan; los proyectos enlazados perderán esas medidas. Puede haber enlaces desde proyectos fuera de las carpetas revisadas. Abre los detalles para consultar la lista completa."
        )
        aviso.setDetailedText(detalle)
        if aviso.exec() != QMessageBox.Yes:
            return
        self.estado.setText("Eliminando los análisis seleccionados…")
        self.aplicar_seleccion(
            filas, lambda ruta: almacenamiento.eliminar_analisis(ruta, self.activo), omitidos
        )

    def closeEvent(self, event):
        if self.ocupado():
            event.ignore()
        else:
            super().closeEvent(event)

    def reject(self):
        if not self.ocupado():
            super().reject()
