# DEM2 — decompilación de HKX/HKB y FXO

Fuente: Release dem2-pak-extracted-2026-12-10. Herramienta: BlueThinner Lite v1.1.0.

Se ejecutaron AssetCc2 para HKX/HKB y DXDecompilerCmd para FXO en un runner Windows.
Las entradas originales permanecen sin modificar en la Release de extracción PAK.

## Resultado
- Archivos candidatos: 5529
- Convertidos correctamente: 5330
- Conversiones fallidas: 199
- Bytes originales procesados y verificados: 176,605,052
- Bytes de salida: 1,390,628,908

| Tipo | Candidatos | Convertidos | Fallidos |
|---|---:|---:|---:|
| HKX/HKB | 5060 | 4934 | 126 |
| FXO | 469 | 396 | 73 |

## Herramientas y límites
- HKX/HKB se exportan a XML mediante AssetCc2.
- FXO se descompila a fuente FX/HLSL mediante DXDecompilerCmd.
- Una salida solo se marca como correcta si existe y no está vacía; los XML se validan como XML y los FX como texto UTF-8.
- Los archivos con error permanecen disponibles en la Release binaria original.
- Este proceso no recompila los FXO ni modifica los PAK.

## Reportes
- DEM2_HKX_FXO_INVENTORY.csv: hash del original, herramienta, salida y estado.
- DEM2_HKX_FXO_FAILURES.csv: conversiones fallidas.
- DEM2_HKX_FXO_PREFLIGHT.csv: prueba preliminar de ambos conversores.
