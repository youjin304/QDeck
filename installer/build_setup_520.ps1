param([string]$ReleaseDir)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem

$root = Split-Path -Parent $PSScriptRoot
$release = if ($ReleaseDir) { (Resolve-Path -LiteralPath $ReleaseDir).Path } else {
    Join-Path $root 'dist\v5.35.1'
}
$bundle = Join-Path $release 'QDeck'
$build = Join-Path $root 'build\v5.35.1-setup'
$installer = Join-Path $release 'QDeckSetup.exe'
$zip = Join-Path $build 'QDeck.zip'
$script = Join-Path $PSScriptRoot 'setup_520.ps1'

if (!(Test-Path -LiteralPath (Join-Path $bundle 'QDeck.exe') -PathType Leaf)) {
    throw 'Build qdeck_520.spec before building Setup.'
}

New-Item -ItemType Directory -Path $build -Force | Out-Null
$wizard = [IO.File]::ReadAllText($script)
[IO.File]::WriteAllText((Join-Path $build 'setup.ps1'), $wizard, (New-Object Text.UTF8Encoding($true)))

if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
[IO.Compression.ZipFile]::CreateFromDirectory($bundle, $zip, 'Optimal', $false)

$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$bootstrap = Join-Path $PSScriptRoot 'Setup520.cs'
$wizardPath = Join-Path $build 'setup.ps1'
$icon = Join-Path $root 'data\qdeck-shell.ico'
& $csc /nologo /target:winexe /optimize+ /platform:x64 /reference:System.Windows.Forms.dll `
    "/out:$installer" "/win32icon:$icon" "/resource:$zip,QDeck.Payload" `
    "/resource:$wizardPath,QDeck.Wizard" $bootstrap
if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $installer -PathType Leaf)) {
    throw "Setup compiler failed with exit code $LASTEXITCODE."
}
Get-Item -LiteralPath $installer | Select-Object FullName, Length
