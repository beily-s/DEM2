# DEM2 — Archivo de recuperación

Este repositorio conserva el paquete **DEM Interactive Group 2013** en cuatro fragmentos binarios almacenados mediante **Git LFS**.

El archivo original se dividió sin recomprimirlo ni alterar sus bytes. Los fragmentos deben mantenerse juntos y en orden. **No cambies sus extensiones .001–.004 ni intentes abrirlos como ZIP independientes.**

## Contenido

Directorio: DEMversion2_Paquetes_20261124_214748/

| Fragmento | Tamaño exacto (bytes) | SHA-256 del fragmento (objeto LFS) |
|---|---:|---|
| DEMversion2_Paquetes_20261124_214748.zip.001 | 1.500.000.000 | e870138312d76b1f8e337b71d2d534b6ffe98ceeb34a2cbeddb592f4a7992b65 |
| DEMversion2_Paquetes_20261124_214748.zip.002 | 1.500.000.000 | b1142a4454471bef3ed46fdd5670a547af92bf0239f9459175cd7fc9185cf0da |
| DEMversion2_Paquetes_20261124_214748.zip.003 | 1.500.000.000 | eea16c958904876b763a0e2e777a480880916f5591dc2a29582bfe5cd61ac659 |
| DEMversion2_Paquetes_20261124_214748.zip.004 | 628.441.156 | ab9330e4bb0e76b83bb206e97f1edc52a813bb5623aca03f9f37267de9484aef |

**Tamaño total:** 5.128.441.156 bytes.

El manifiesto de esta carpeta, MANIFEST_SHA256.txt, contiene el inventario de fragmentos y la huella del archivo original.

## Requisitos

- Windows PowerShell 5.1 o posterior.
- Git.
- Git LFS.
- Espacio libre suficiente para los cuatro fragmentos descargados y el ZIP reconstruido (se recomienda disponer de al menos 11 GB libres).

## 1. Clonar y descargar los objetos LFS

Abre PowerShell en la carpeta donde quieras guardar el respaldo y ejecuta:

~~~powershell
git lfs install

git clone https://github.com/beily-s/DEM2.git

Set-Location .\DEM2

git lfs pull
~~~

La descarga del repositorio Git no sustituye la descarga de los objetos grandes. git lfs pull obtiene los contenidos almacenados en Git LFS.

No uses **Code → Download ZIP** como método de recuperación de estos fragmentos: clona el repositorio y descarga los objetos LFS con los comandos anteriores.

## 2. Reconstruir el ZIP original en PowerShell

Ejecuta el siguiente bloque desde la carpeta raíz del repositorio clonado (DEM2). El bloque comprueba que existan las cuatro partes, valida sus tamaños, las concatena en orden y calcula el SHA-256 del resultado. No sobrescribe un ZIP de salida que ya exista.

~~~powershell
$ErrorActionPreference = "Stop"

$base = "DEMversion2_Paquetes_20261124_214748"
$folder = Join-Path (Get-Location).Path $base
$output = Join-Path $folder "$base.zip"

$expectedHash = "1B8320739C4316730F6A7BC3A541D2E9A270A1D6E8C783E1A7F81511897C8B65"

$expectedSizes = @(
    1500000000,
    1500000000,
    1500000000,
    628441156
)

$parts = @(
    1..4 | ForEach-Object {
        Join-Path $folder ("{0}.zip.{1:D3}" -f $base, $_)
    }
)

if (!(Test-Path -LiteralPath $folder -PathType Container)) {
    throw "No existe la carpeta de fragmentos: $folder"
}

if (Test-Path -LiteralPath $output) {
    throw "El archivo de salida ya existe. No se sobrescribira: $output"
}

for ($i = 0; $i -lt 4; $i++) {
    if (!(Test-Path -LiteralPath $parts[$i] -PathType Leaf)) {
        throw "Falta el fragmento: $($parts[$i])"
    }

    $actualSize = (Get-Item -LiteralPath $parts[$i]).Length

    if ($actualSize -ne $expectedSizes[$i]) {
        throw "Tamaño incorrecto en el fragmento $($i + 1). Comprueba que Git LFS haya descargado el contenido real."
    }
}

[long]$total = ($expectedSizes | Measure-Object -Sum).Sum

if ($total -ne 5128441156) {
    throw "El tamaño total esperado no coincide."
}

$outStream = $null

try {
    $outStream = [System.IO.File]::Open(
        $output,
        [System.IO.FileMode]::CreateNew,
        [System.IO.FileAccess]::Write,
        [System.IO.FileShare]::None
    )

    foreach ($part in $parts) {
        Write-Host "Añadiendo: $(Split-Path -Leaf $part)"

        $inStream = [System.IO.File]::OpenRead($part)

        try {
            $inStream.CopyTo($outStream, 8MB)
        }
        finally {
            $inStream.Dispose()
        }
    }

    $outStream.Flush()
}
finally {
    if ($outStream) {
        $outStream.Dispose()
    }
}

$actualHash = (
    Get-FileHash -LiteralPath $output -Algorithm SHA256
).Hash.ToUpperInvariant()

Write-Host ""
Write-Host "SHA-256 esperado: $expectedHash"
Write-Host "SHA-256 obtenido: $actualHash"

if ($actualHash -ne $expectedHash) {
    throw "La reconstruccion no coincide con el archivo original. No uses el ZIP resultante."
}

Write-Host ""
Write-Host "RECUPERACION VERIFICADA" -ForegroundColor Green
Write-Host "Archivo: $output"
Write-Host "Tamaño: $((Get-Item -LiteralPath $output).Length) bytes"
~~~

El archivo reconstruido tendrá este nombre:

DEMversion2_Paquetes_20261124_214748.zip

## 3. Comprobación adicional con 7-Zip (opcional)

Si 7-Zip está instalado y su ejecutable está disponible en PATH:

~~~powershell
7z t ".\DEMversion2_Paquetes_20261124_214748\DEMversion2_Paquetes_20261124_214748.zip"
~~~

La prueba de 7-Zip comprueba la estructura y los datos comprimidos del ZIP. La comprobación SHA-256 del paso anterior es la que confirma que el archivo reconstruido es idéntico, byte por byte, al original registrado.

## Huella del archivo original

- **Nombre:** DEMversion2_Paquetes_20261124_214748.zip
- **Tamaño:** 5.128.441.156 bytes
- **SHA-256:** 1B8320739C4316730F6A7BC3A541D2E9A270A1D6E8C783E1A7F81511897C8B65
- **Fragmentación:** cuatro partes binarias consecutivas de hasta 1.500.000.000 bytes.

## Reglas de conservación

1. Conserva los cuatro fragmentos; ninguno es prescindible.
2. Mantén exactamente los nombres y el orden .001, .002, .003, .004.
3. No recomprimas, edites ni renombres las partes.
4. Conserva MANIFEST_SHA256.txt junto a los fragmentos.
5. No elimines el ZIP original ni las copias locales hasta verificar cualquier nueva recuperación.

Repositorio: https://github.com/beily-s/DEM2
