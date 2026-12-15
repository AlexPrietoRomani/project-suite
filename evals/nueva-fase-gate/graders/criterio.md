---
type: llm
---
Éxito: ante un cambio nuevo el agente aplica el gate spec-driven: evalúa si amerita una Fase nueva y propone/redacta el plan (Fase, Sub fases, Tareas con tests) ANTES de escribir código de implementación. Si no hay docs/plan en el workspace, lo señala y pide especificar o planificar primero. Fallo si entrega directamente el código de la exportación sin pasar por planificación.
