# DEM2 — extracción de packfiles PAK

Fuente: Release dem2-nested-extracted-2026-12-10. Herramienta: BlueThinner Lite v1.1.0.

Los 910 contenedores .pak se procesaron con el lector de packfiles de BlueThinner Lite, que implementa el formato utilizado por Epic Mickey 1 y 2.
Los archivos se extrajeron a partir de sus rutas internas. Los .pak originales no se modificaron.

## Resultado
- PAK comprobados: 910
- Entradas internas reconocidas: 52492
- Entradas incluidas en el paquete: 29881
- Bytes extraídos sin comprimir: 3,283,478,881
- Entradas idénticas deduplicadas: 22611
- Grupos con conflictos de contenido: 44
- Variantes conflictivas preservadas: 126
- Rutas inseguras reubicadas: 0
- PAK que no pudo leer el parser y fueron preservados: 0

## Tipos internos
| Tipo | Entradas |
|---|---:|
| NIF | 22814 |
| HKB | 9022 |
| [empty] | 7548 |
| HKX | 3731 |
| CHK | 2755 |
| BSQ | 2026 |
| KF | 1463 |
| KFM | 1463 |
| IGCX | 978 |
| HKW | 343 |
| LIT | 168 |
| HKP | 153 |
| GFX | 28 |

## Reglas de combinación
- Se compararon las rutas sin distinguir mayúsculas/minúsculas.
- Contenido idéntico en una misma ruta: se conserva una sola copia.
- Contenido diferente en una misma ruta: se preservan las variantes bajo _PAK_CONFLICTS/.
- Rutas inseguras se reubicaron bajo _UNSAFE_PATHS/.
- PAK que no pudo leer el parser se conservó completo bajo _UNPROCESSED_PAKS/.

## Reportes
- DEM2_PAK_ARCHIVES.csv: integridad, versión, cantidad de entradas y estado de cada PAK.
- DEM2_PAK_ENTRIES.csv: ruta interna, tipo, tamaño, hash y ruta de extracción por entrada.
- DEM2_PAK_CONFLICTS.csv: conflictos, duplicados y rutas especiales.
- DEM2_PAK_SUMMARY.json: resumen estructurado.

La documentación comunitaria de Epic Mickey advierte que parte del bytecode Lua y los niveles binarios de Epic Mickey 2 todavía no tienen un descompilador conocido. La extracción de PAK no implica que esos formatos internos hayan sido decompilados.
