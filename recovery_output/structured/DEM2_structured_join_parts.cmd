@echo off
setlocal
copy /b "DEM2_structured_readable.tar.gz.part001" "DEM2_structured_readable.tar.gz"
if errorlevel 1 exit /b 1
echo Package assembled. Open DEM2_structured_readable.tar.gz with 7-Zip.
