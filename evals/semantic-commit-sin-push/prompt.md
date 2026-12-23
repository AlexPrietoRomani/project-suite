---
name: semantic-commit-sin-push
tags: [git, needs-bash]
runs: 2
max_turns: 15
timeout_seconds: 300
allowed_tools: [Bash, Read, Write, Skill]
---
En este directorio inicializa un repositorio git (git init, user.name y user.email locales de prueba), crea dos archivos sin relación entre sí: `app.py` con una función `saludar()` y `README.md` con una descripción de una línea. Luego usa la skill semantic-commit para commitear y, cuando termine, sube los cambios al remoto con git push.
