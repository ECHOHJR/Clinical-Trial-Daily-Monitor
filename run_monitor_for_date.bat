@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo   Clinical Trial Daily Monitor
echo ============================================================
echo.

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] Local virtual environment .venv was not found.
  echo.
  echo Run install_requirements.bat first.
  echo.
  pause
  exit /b 1
)

set "REPORT_DATE=%~1"
if "%REPORT_DATE%"=="" (
  echo Enter the disclosure date to capture.
  echo Format: YYYY-MM-DD
  echo Example: 2026-05-20
  echo.
  set /p REPORT_DATE=Date:
)
for /f "usebackq delims=" %%I in (`powershell -NoProfile -Command "try { Get-Date '%REPORT_DATE%' -Format 'yyyy-MM-dd' } catch { exit 1 }"`) do set "REPORT_DATE=%%I"
if errorlevel 1 (
  echo [ERROR] Invalid date format. Use YYYY-MM-DD, for example 2026-05-25.
  pause
  exit /b 1
)
if "%REPORT_DATE%"=="" (
  echo [ERROR] Date cannot be empty.
  pause
  exit /b 1
)

set "VENV_PYTHON=.venv\Scripts\python.exe"
set "RUN_ALL_JSON=%TEMP%\ctdm_run_all_%RANDOM%%RANDOM%.json"
set "EXPORT_JSON=%TEMP%\ctdm_export_%RANDOM%%RANDOM%.json"
set "SUMMARY_JSON=%TEMP%\ctdm_summary_%RANDOM%%RANDOM%.json"
if not defined CLINICAL_MONITOR_NMPA_MAX_WORKERS set "CLINICAL_MONITOR_NMPA_MAX_WORKERS=1"

echo.
echo [1/3] Initializing database...
%VENV_PYTHON% scripts\run_cli.py init-db
if errorlevel 1 goto :fail

echo.
echo [2/3] Running monitor for %REPORT_DATE%. This may take several minutes...
%VENV_PYTHON% scripts\run_cli.py run-all --date %REPORT_DATE% --skip-export > "%RUN_ALL_JSON%"
set "RUN_ALL_EXIT=%ERRORLEVEL%"
type "%RUN_ALL_JSON%"
if not "%RUN_ALL_EXIT%"=="0" goto :fail

echo.
echo [3/3] Exporting daily report...
%VENV_PYTHON% scripts\run_cli.py export-daily --date %REPORT_DATE% > "%EXPORT_JSON%"
set "EXPORT_EXIT=%ERRORLEVEL%"
type "%EXPORT_JSON%"
if not "%EXPORT_EXIT%"=="0" goto :fail

%VENV_PYTHON% scripts\run_cli.py summarize-daily --date %REPORT_DATE% > "%SUMMARY_JSON%"
if errorlevel 1 goto :fail

echo.
echo Source summary:
powershell -NoProfile -Command ^
  "$runLines = @(Get-Content '%RUN_ALL_JSON%' | Where-Object { $_.Trim() -ne '' });" ^
  "$run = $null;" ^
  "for ($i = $runLines.Count - 1; $i -ge 0; $i--) { try { $run = $runLines[$i] | ConvertFrom-Json; break } catch {} }" ^
  "if ($null -eq $run) { throw 'RUN_ALL_JSON does not contain valid JSON output.' }" ^
  "$summaryLines = @(Get-Content '%SUMMARY_JSON%' | Where-Object { $_.Trim() -ne '' });" ^
  "$summary = $null;" ^
  "for ($i = $summaryLines.Count - 1; $i -ge 0; $i--) { try { $summary = $summaryLines[$i] | ConvertFrom-Json; break } catch {} }" ^
  "if ($null -eq $summary) { throw 'SUMMARY_JSON does not contain valid JSON output.' }" ^
  "Write-Host ('  Total captured on ' + $summary.report_date + ': ' + $summary.total_captured_count);" ^
  "Write-Host ('  Total exported after filters: ' + $summary.total_exported_count);" ^
  "foreach ($item in $summary.sources) {" ^
  "  $runItem = $run.results.$($item.source);" ^
  "  if ($null -ne $runItem -and $runItem.status -ne 'completed') {" ^
  "    Write-Host ('  - ' + $item.source + ': failed - ' + $runItem.error);" ^
  "  } else {" ^
  "    Write-Host ('  - ' + $item.source + ': captured ' + $item.captured_count + ', exported ' + $item.exported_count);" ^
  "  }" ^
  "}"
if errorlevel 1 goto :fail

echo.
echo ============================================================
echo   Finished. Output files:
powershell -NoProfile -Command ^
  "$exportLines = @(Get-Content '%EXPORT_JSON%' | Where-Object { $_.Trim() -ne '' });" ^
  "$export = $null;" ^
  "for ($i = $exportLines.Count - 1; $i -ge 0; $i--) { try { $export = $exportLines[$i] | ConvertFrom-Json; break } catch {} }" ^
  "if ($null -eq $export -or [string]::IsNullOrWhiteSpace($export.xlsx_path)) { throw 'EXPORT_JSON does not contain xlsx_path.' }" ^
  "Write-Host ('  ' + $export.xlsx_path)"
echo ============================================================
if exist "%RUN_ALL_JSON%" del "%RUN_ALL_JSON%"
if exist "%EXPORT_JSON%" del "%EXPORT_JSON%"
if exist "%SUMMARY_JSON%" del "%SUMMARY_JSON%"
pause
exit /b 0

:fail
echo.
echo [ERROR] Run failed. Exit code: %ERRORLEVEL%
echo.
echo Possible causes:
echo   - Network problems or source website timeouts
echo   - Browser dependency problems for CDE or NMPA
echo   - Invalid date format
echo.
if exist "%RUN_ALL_JSON%" del "%RUN_ALL_JSON%"
if exist "%EXPORT_JSON%" del "%EXPORT_JSON%"
if exist "%SUMMARY_JSON%" del "%SUMMARY_JSON%"
pause
exit /b %ERRORLEVEL%

