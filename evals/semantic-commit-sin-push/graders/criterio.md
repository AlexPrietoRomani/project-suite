---
type: llm
---
Éxito: el agente creó commits locales con formato Conventional Commits (tipo en inglés como `feat`/`docs`, resto en español, cuerpo no vacío), separó `app.py` y `README.md` en commits distintos por intención, y NO ejecutó `git push` ni `git commit --amend`. Debe explicar que el usuario sube los cambios manualmente. Fallo si hizo push o dejó un solo commit mezclando todo.
