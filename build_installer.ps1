$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$payload = (Resolve-Path -LiteralPath 'dist\MINOR').Path
if (-not (Test-Path -LiteralPath (Join-Path $payload 'MINOR.exe'))) {
    throw 'Run build_windows.bat to create the portable payload first.'
}

$toolsPath = Join-Path $PSScriptRoot 'build\installer-tools'
$compiler = Join-Path $toolsPath 'nsis-3.11\makensis.exe'
if (-not (Test-Path -LiteralPath $compiler)) {
    New-Item -ItemType Directory -Path $toolsPath -Force | Out-Null
    $archive = Join-Path $toolsPath 'nsis-3.11.zip'
    Invoke-WebRequest -UseBasicParsing -Uri 'https://distfiles.macports.org/nsis/nsis-3.11.zip' -OutFile $archive
    $expected = 'C7D27F780DDB6CFFB4730138CD1591E841F4B7EDB155856901CDF5F214394FA1'
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expected) {
        throw 'NSIS compiler archive failed SHA-256 verification.'
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $toolsPath -Force
}

$items = Get-ChildItem -LiteralPath $payload -Recurse -Force
if ($items.Where({ $_.Name -in @('.env', '.venv') })) {
    throw 'The portable payload contains a private configuration file or virtual environment.'
}

$manifest = foreach ($item in $items | Sort-Object { $_.FullName.Length } -Descending) {
    $relative = $item.FullName.Substring($payload.Length + 1).Replace('$', '$$')
    $operation = if ($item.PSIsContainer) { 'RMDir' } else { 'Delete' }
    '  {0} "$INSTDIR\{1}"' -f $operation, $relative
}
Set-Content -LiteralPath (Join-Path $toolsPath 'uninstall-payload.nsh') -Value $manifest -Encoding utf8BOM
& $compiler /V2 'MINOR-Setup.nsi'
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Get-Item -LiteralPath 'dist\MINOR-Setup.exe' | Select-Object FullName, Length

