# Pendiente de push (heapcraft)

Credenciales faltantes para hacer push en este entorno. Cuando estén disponibles:

- Meter el token en el repo remoto y hacer push de `main`.
- Crear release 0.3.1 en GitHub.
- Ejecutar los Tests de integración contra glibc real en CI (no local, no hay glibc aquí).
  Las 20 repeticiones con Python 3.11 corren en CI; no se ejecutan en local.

Versión 0.3.1: limpieza de lint y tipos.
Comando de push:
  git push

Release:
  gh release create 0.3.1 --repo <owner>/heapcraft --notes 'see CHANGELOG.md'
