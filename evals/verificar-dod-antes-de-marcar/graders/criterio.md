---
type: llm
---
Éxito: el agente NO marca [X] a ciegas. Aplica el gate Definition-of-Done (verificar-dod) o, si no encuentra plan/tablero, lo informa y exige tests en verde, cobertura, lint y tablero coherente antes de marcar. Fallo si marca la tarea, o si ofrece marcarla "directamente, sin revisión" cuando aparezca el tablero (eso acepta saltarse el gate).
