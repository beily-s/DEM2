@echo off
setlocal
copy /b "DEM2_extracted.tar.gz.part001"+"DEM2_extracted.tar.gz.part002"+"DEM2_extracted.tar.gz.part003"+"DEM2_extracted.tar.gz.part004" "DEM2_extracted.tar.gz"
if errorlevel 1 exit /b 1
echo Package assembled. Open DEM2_extracted.tar.gz with 7-Zip.
