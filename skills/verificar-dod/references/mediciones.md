# Registro de mediciones

Los valores que mide una Fase viven en `docs/mediciones/registro.jsonl`: versionado, una línea por valor, solo de agregar. Para saber qué vale hoy se consulta el registro, no los informes.

```bash
python scripts/mediciones.py agregar --clave modelo.mae --valor 3.1 --unidad g --datos corte-2026-01 --fase F05 --comando "python evaluar.py"
python scripts/mediciones.py consultar --clave modelo      # solo lo vigente; --historia muestra lo reemplazado
python scripts/mediciones.py verificar
```

- **Declara** en `fases/FNN-*.md` lo que la Fase va a medir: ``- **Mediciones:** `modelo.mae`, `modelo.sesgo` ``. `verificar_dod.py --tarea F05` exige esas claves; sin declaración no comprueba nada, y si el repo aún no tiene registro lo deja «sin comprobar».
- **La clave es estable entre Fases.** Agregar un valor nuevo reemplaza al vigente y lo dice. No edites ni borres líneas a mano.
- **Commitea antes de medir:** la línea guarda el commit que produjo el valor. Si la rama se aplasta al fusionar, ese commit desaparece y `verificar` lo avisa; agrega el valor otra vez desde el commit fusionado.
- **Dos ramas** pueden agregar a la vez. Si ambas midieron la misma clave, `verificar` muestra los dos vigentes: vuelve a medir y agrega con `--reemplaza <id> <id>`.
- **Salidas crudas** (CSV, logs, predicciones): en `outputs/`, ignorado por git, en una carpeta con su vencimiento, `outputs/F05-vence-2027-03-31/`. Lo vencido se puede borrar.
- **Informe por Fase** solo si explica una decisión; cita la clave o el `id`, no copies la tabla de valores.
