# DEM2 — conversión de formatos estructurados

Fuente: Release dem2-pak-extracted-2026-12-10. Herramienta: BlueThinner Lite v1.1.0.

Se generaron representaciones legibles sin modificar los archivos binarios originales.

## Resultado
- Archivos procesados: 1537
- Conversión/exportación correcta: 1536
- Conversiones fallidas: 1
- Bytes de entrada validados: 41,993,317
- Bytes de salida legible: 581,234,588

## Tipos
| Extensión | Candidatos | Convertidos/exportados | Fallidos |
|---|---:|---:|---:|
| .bin | 1297 | 1297 | 0 |
| .clb | 1 | 0 | 1 |
| .hkw | 203 | 203 | 0 |
| .sub | 36 | 36 | 0 |

## Limitaciones pendientes
- Los scripts Lua de EM2 utilizan bytecode personalizado no documentado; no se ha generado código fuente falso.
- Los archivos HKX/HKB, NIF y FXO requieren conversores especializados y se conservan en la Release PAK.
- Los archivos que fallaron al convertirse permanecen disponibles en su forma binaria original.

## Reporte
- DEM2_STRUCTURED_DECOMPILATION.csv: ruta y hash del original, ruta del sidecar, hash de salida y estado.
- DEM2_STRUCTURED_SUMMARY.json: resumen estructurado.
