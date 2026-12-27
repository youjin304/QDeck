param([string]$Wizard = (Join-Path $PSScriptRoot '..\installer\setup_520.ps1'))
$ErrorActionPreference = 'Stop'
$source = Get-Content -Raw -Encoding UTF8 -LiteralPath $Wizard
$errors = $null
$ast = [Management.Automation.Language.Parser]::ParseInput($source,[ref]$null,[ref]$errors)
if ($errors.Count) { throw $errors[0] }
# Load functions only. No wizard, scheduled tasks, real startup folders or Run keys.
$functions = $ast.FindAll({ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] },$false)
$id = [guid]::NewGuid().ToString('N')
$temp = Join-Path ([IO.Path]::GetTempPath()) "QDeckCleanup-$id"
$base = "Software\QDeckCleanup-$id"
$registry = "HKCU:\$base\Uninstall"
$run = "HKCU:\$base\Run"
$root = Join-Path $temp 'App'
$exe = Join-Path $root 'QDeck.exe'
$startMenu = Join-Path $temp 'Programs'
$other = Join-Path $temp 'Portable\QDeck.exe'
function Assert-Result($ok, $message) { if (!$ok) { throw $message } }
foreach ($fn in $functions) {
    if ($fn.Name -notin @('Get-FullLocalPath','Test-PlainPath','Remove-VersionShortcuts',
        'Remove-InstallRecord','Remove-LaunchEntries','Remove-CurrentEntries','Test-CurrentInstall',
        'Update-InstallStatus')) { continue }
    $body = $fn.Extent.Text
    if ($fn.Name -eq 'Remove-LaunchEntries') {
        $body = $body.Replace('HKCU:\Software\Microsoft\Windows\CurrentVersion\Run',$run)
        $body = $body.Replace('[Environment]::GetFolderPath($folder)','(Join-Path $temp $folder)')
        $body = $body.Replace("[Environment]::GetFolderPath('Startup')","(Join-Path `$temp 'Startup')")
        if ($body.Contains('GetFolderPath') -or $body.Contains('CurrentVersion') -or !$body.Contains($run)) {
            throw 'Test isolation failed'
        }
    }
    . ([scriptblock]::Create($body))
}
function Remove-InstallationTask($program) {
    if ($program -ne $exe) { throw 'Unexpected task' }
    if ($script:failTask) { throw 'Simulated access denied' }
}
function New-TestLink($name,$target) {
    $path = Join-Path $startMenu $name
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
    $link.TargetPath = $target
    $link.Save()
    return $path
}
$sandbox = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey($base,
    [Microsoft.Win32.RegistryKeyPermissionCheck]::ReadWriteSubTree,[Microsoft.Win32.RegistryOptions]::Volatile)
try {
    foreach ($child in 'Run','Uninstall','ThemeEditor') {
        $sandbox.CreateSubKey($child,[Microsoft.Win32.RegistryKeyPermissionCheck]::ReadWriteSubTree,
            [Microsoft.Win32.RegistryOptions]::Volatile).Dispose()
    }
    foreach ($dir in $root,$startMenu,(Split-Path $other)) { [void][IO.Directory]::CreateDirectory($dir) }
    foreach ($path in $exe,$other) { [IO.File]::WriteAllText($path,'fixture') }
    $script = Join-Path $root 'Uninstall.ps1'
    $uninstallButton = [pscustomobject]@{ Enabled = $false }
    $status = [pscustomobject]@{ Text = '' }
    $install = [pscustomobject]@{ Text = '' }
    Update-InstallStatus
    Assert-Result (!$uninstallButton.Enabled) 'Portable folder accepted'
    [IO.File]::WriteAllText($script,$source,[Text.UTF8Encoding]::new($true))
    Update-InstallStatus
    Assert-Result $uninstallButton.Enabled 'Installed folder missed'
    $owned = New-TestLink 'QDeck 5.37.lnk' $exe
    $foreign = New-TestLink 'QDeck 5.36.lnk' $other
    $editor = New-TestLink 'QDeck ThemeEditor.lnk' $exe
    Set-ItemProperty -LiteralPath $registry -Name InstallLocation -Value (Split-Path $other)
    Set-ItemProperty -LiteralPath $registry -Name DisplayName -Value 'QDeck 5.37'
    Set-ItemProperty -LiteralPath $run -Name QDeck -Value $other
    $issues = @(Remove-CurrentEntries)
    Assert-Result (!$issues.Count -and !(Test-Path -LiteralPath $owned)) 'Owned shortcut retained'
    Assert-Result ((Test-Path $foreign) -and (Test-Path $editor)) 'Foreign shortcut removed'
    Assert-Result ((Test-Path $registry) -and ((Get-ItemProperty $run).QDeck -eq $other)) 'Foreign registry entry removed'
    Set-ItemProperty -LiteralPath $registry -Name InstallLocation -Value $root
    Set-ItemProperty -LiteralPath $run -Name QDeck -Value ('"' + $exe + '" --tray')
    $script:failTask = $true
    $issues = @(Remove-CurrentEntries)
    Assert-Result ($issues.Count -eq 1 -and $issues[0].Contains('Simulated access denied')) 'Missing failure report'
    Assert-Result (!(Test-Path $registry) -and !$((Get-ItemProperty $run).QDeck)) 'Owned entry retained'
    Assert-Result (Test-Path "HKCU:\$base\ThemeEditor") 'Editor key removed'
    $script:failTask = $false
    Assert-Result (@(Remove-CurrentEntries).Count -eq 0) 'Repeat cleanup failed'
    'PASS: setup detection, shortcut ownership, Run, uninstall registration, failure reporting, repeat cleanup'
} finally {
    $sandbox.Dispose()
    if ($base -eq "Software\QDeckCleanup-$id" -and $id -match '^[0-9a-f]{32}$') {
        [Microsoft.Win32.Registry]::CurrentUser.DeleteSubKeyTree($base,$false)
    }
    if ([IO.Path]::GetFullPath($temp) -eq (Join-Path ([IO.Path]::GetTempPath()) "QDeckCleanup-$id")) {
        if ([IO.Directory]::Exists($temp)) { [IO.Directory]::Delete($temp,$true) }
    }
}
