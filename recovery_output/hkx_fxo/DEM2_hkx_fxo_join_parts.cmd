@echo off
setlocal
copy /b "DEM2_hkx_fxo_decompiled.tar.gz.part001" "DEM2_hkx_fxo_decompiled.tar.gz"
if errorlevel 1 exit /b 1
echo Package assembled. Open DEM2_hkx_fxo_decompiled.tar.gz with 7-Zip.
