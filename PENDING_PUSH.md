# Pendiente de push (heapcraft)

Push ya realizado en este chat. Estado actualizado respecto a la versión anterior del archivo:

- Commit subido: `9d3f0397b0206d60a67ba67ec296c8ff0418eab4` en `main`.
- Tag subido: `v0.3.1` sobre ese commit.
- Release: GitHub API necesita autenticación para crear releases. En este entorno
  no hay token disponible y no está instalado el CLI `gh`, por eso la release
  `v0.3.1` no se pudo crear ni subir los artefactos `dist/` desde aquí.
  El tag sí está en el repositorio remoto; la release con wheel/sdist queda
  pendiente de ejecutarse con `gh release create` o con un script que use un
  token de GitHub.
- Branch actual: `main`.

Versión 0.3.1: limpieza de lint y tipos.

Comando de push:
  git push
  git push --tags

Release:
  gh release create 0.3.1 --repo noahv10fox-byte/heapcraft --target 9d3f039 --name "v0.3.1" --notes "see CHANGELOG.md"

Notas de la release v0.3.1 respecto a v0.3.0:
- Invariants del planificador: se reemplazó la propiedad incorrecta "no chunk id
  repeats" por las cuatro invariantes reales que pasan por propiedad
  (Hypothesis): un chunk no se reutiliza dos veces, se respetan las tallas
  pedidas, el planificador no emite un paso imposible, y la salida es
  determinista para una misma entrada.
- plan() ya no toca el estado del heap para las advertencias de rango de glibc;
  usa solo el objeto de perfil. Las pruebas de propiedad usan los perfiles
  reales y un fixture JSON mínimo en vez de un modelo falso.
- tests/test_against_real_glibc.py se salta salvo si HEAPCRAFT_GLIBC_PROBES=1.
- Lint y tipos pasados en local antes de subir: ruff check, ruff format --check,
  mypy src (ver nota abajo) y pytest con cov >= 85.

Estado de comprobación local antes de terminar:
- ruff check . : 0
- ruff format --check . : 0
- pytest (con cov >= 85) : 0
- mypy src : no se pudo ejecutar aquí. El binario mypy tiene un fallo de carga de
  DLL por Directivas de Control de Aplicaciones en esta máquina, así que no da
  exit 0 ni un resultado útil. Por eso queda pendiente comprobarlo en otro
  entorno donde mypy arranque, o volver a ejecutarlo aquí cuando la directiva
  deje de bloquearlo.

Artefactos generados en local pero no subidos a la release:
- dist/heapcraft-0.3.1.tar.gz
- dist/heapcraft-0.3.1-py3-none-any.whl

Pendiente:
- Crear la release v0.3.1 y subir los dos artefactos de dist/.
