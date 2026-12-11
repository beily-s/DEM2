# DEM2 — extracción recursiva y combinación de carpetas

Fuente: Release dem2-extracted-2026-12-10; ZIP externo SHA-256 1B8320739C4316730F6A7BC3A541D2E9A270A1D6E8C783E1A7F81511897C8B65.

Se procesaron los ZIP internos después de verificar sus hashes contra el inventario de la primera extracción.
Los archivos se organizaron por carpeta de origen (Audio, Main, Movies y packfiles). Las carpetas envolventes que coincidían exactamente con el nombre de cada ZIP se retiraron para unir las rutas internas.

## Resultado
- ZIP internos verificados: 256
- Archivos internos indexados: 2529
- Archivos incluidos en el paquete combinado: 2529
- Bytes sin comprimir indexados: 6,853,718,363
- Directorios internos: 292
- Contenidos idénticos deduplicados: 0
- Grupos con rutas conflictivas: 0
- Variantes conflictivas preservadas: 0
- Entradas duplicadas preservadas: 0
- Rutas inseguras reubicadas bajo _UNSAFE_PATHS/: 0
- ZIP no procesables preservados íntegramente: 0

## Agrupación
| Carpeta | ZIP | Archivos | Bytes sin comprimir |
|---|---:|---:|---:|
| Audio | 72 | 711 | 1,475,867,961 |
| Main | 87 | 868 | 109,719,190 |
| Movies | 6 | 40 | 1,982,224,588 |
| packfiles | 91 | 910 | 3,285,906,624 |

## Reglas de combinación
- Las rutas se compararon sin distinguir mayúsculas/minúsculas.
- Contenido idéntico en la misma ruta: se conserva una copia.
- Contenido diferente en la misma ruta: cada variante se conserva bajo _VERSION_CONFLICTS/.
- Entradas duplicadas dentro de un ZIP: se conservan bajo _DUPLICATE_ENTRIES/.
- Las rutas inseguras se guardan con un nombre generado bajo _UNSAFE_PATHS/; el nombre original queda en el inventario.
- ZIP cifrados, dañados o parcialmente ilegibles se preservan completos bajo _UNPROCESSED_ARCHIVES/.

## Cómo reconstruir el paquete en Windows
Descarga todas las partes DEM2_nested_organized.tar.gz.partNNN y DEM2_nested_join_parts.cmd en una misma carpeta. Ejecuta el CMD para unirlas y abre DEM2_nested_organized.tar.gz con 7-Zip.

## Reportes
- DEM2_NESTED_INVENTORY.csv: cada entrada, ruta original, ruta organizada y SHA-256.
- DEM2_NESTED_ARCHIVES.csv: inventario de los ZIP internos.
- DEM2_NESTED_CONFLICTS.csv: conflictos, duplicados y rutas especiales.
- DEM2_NESTED_SUMMARY.json: resumen estructurado.

Los fragmentos del ZIP original y los ZIP internos de la primera Release no se modifican.
