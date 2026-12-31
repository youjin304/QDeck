param([switch]$Uninstall, [switch]$Update)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.IO.Compression.FileSystem

$version = '5.37.2'
$name = "QDeck $version"
# Reuse the previous install path and registry key for in-place upgrades.
$programs = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Programs'
$defaultRoot = Join-Path $programs 'QDeck 5.20 Preview'
$sourceScript = $PSCommandPath
$payload = Join-Path $PSScriptRoot 'QDeck.zip'
$registry = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\QDeck520Preview'
$startMenu = [Environment]::GetFolderPath('Programs')
$shortcut = Join-Path $startMenu "$name.lnk"
$previousShortcut = Join-Path $startMenu 'QDeck 5.20 Preview.lnk'
$legacyKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\QDeck'
$legacyDefault = Join-Path $programs 'QDeck'
$dataHome = Join-Path $env:APPDATA 'QDeck'

function Get-FullLocalPath([string]$path) {
    if ($path -notmatch '^[a-z]:\\') { return }
    try { [IO.Path]::GetFullPath($path).TrimEnd('\') } catch { }
}

function Test-OverlappingPaths([string]$first, [string]$second) {
    $first = Get-FullLocalPath $first
    $second = Get-FullLocalPath $second
    return ($first -and $second -and ($first -eq $second -or
        $first.StartsWith($second + '\', [StringComparison]::OrdinalIgnoreCase) -or
        $second.StartsWith($first + '\', [StringComparison]::OrdinalIgnoreCase)))
}

function Test-PlainPath([string]$path, [bool]$directory) {
    $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
    if (!$item -or $item.PSIsContainer -ne $directory) { return $false }
    while ($item) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { return $false }
        $item = if ($item.PSIsContainer) { $item.Parent } else { $item.Directory }
    }
    return $true
}

function Set-InstallLocation([string]$path) {
    $destination = Get-FullLocalPath $path
    if (!$destination -or !(Split-Path -Parent $destination) -or
        (Test-OverlappingPaths $destination $dataHome)) {
        throw '请选择有效的本地程序安装目录。'
    }
    $pointer = Join-Path $dataHome 'data_location.txt'
    if ((Test-Path -LiteralPath $pointer -PathType Leaf) -and
        (Test-OverlappingPaths $destination (Get-Content -LiteralPath $pointer -Encoding UTF8 -TotalCount 1))) {
        throw '程序安装目录不能和 QDeck 数据目录重叠。'
    }
    $script:root = $destination
    $script:exe = Join-Path $destination 'QDeck.exe'
    $script:script = Join-Path $destination 'Uninstall.ps1'
}

$registeredRoot = (Get-ItemProperty -LiteralPath $registry -ErrorAction SilentlyContinue).InstallLocation
if ($Uninstall) {
    Set-InstallLocation $PSScriptRoot
} elseif (Get-FullLocalPath $registeredRoot) {
    Set-InstallLocation $registeredRoot
} else {
    Set-InstallLocation $defaultRoot
}

function Get-LegacyInstall {
    $record = Get-ItemProperty -LiteralPath $legacyKey -ErrorAction SilentlyContinue
    $registered = if ($record.DisplayName -eq 'QDeck') { Get-FullLocalPath $record.InstallLocation }
    $pointer = Join-Path $dataHome 'data_location.txt'
    $dataLocation = if (Test-Path -LiteralPath $pointer -PathType Leaf) {
        (Get-Content -LiteralPath $pointer -TotalCount 1 -Encoding UTF8 -ErrorAction SilentlyContinue)
    }
    foreach ($directory in @($registered, $legacyDefault) | Where-Object { $_ } | Select-Object -Unique) {
        if ((Test-OverlappingPaths $directory $root) -or (Test-OverlappingPaths $directory $dataHome) -or
            (Test-OverlappingPaths $directory $dataLocation)) { continue }
        if (!(Test-PlainPath $directory $true)) { continue }
        $program = Join-Path $directory 'QDeck.exe'
        if (!(Test-PlainPath $program $false)) { continue }
        $vbs = Join-Path $directory 'uninstall.vbs'
        $ps1 = Join-Path $directory 'uninstall.ps1'
        $present = if (Test-PlainPath $vbs $false) {
            $body = Get-Content -LiteralPath $vbs -Raw -ErrorAction SilentlyContinue
            $body -and $body.Contains('Uninstall QDeck?') -and $body.Contains('CurrentVersion\Uninstall\QDeck\')
        }
        if (!$present -and (Test-PlainPath $ps1 $false)) {
            $body = Get-Content -LiteralPath $ps1 -Raw -ErrorAction SilentlyContinue
            $present = $body -and $body.Contains('CurrentVersion\Uninstall\QDeck') -and $body.Contains('function Do-Uninstall')
        }
        if ($present) {
            $version = if ($directory -eq $registered -and $record.DisplayVersion -match '^5\.\d+$') {
                ' ' + $record.DisplayVersion
            }
            return [pscustomobject]@{ Path = $directory; Program = $program; Label = "QDeck 旧版$version" }
        }
    }
}

function Read-QDeckTask {
    $queryErrors = @()
    $task = Get-ScheduledTask -TaskPath '\' -TaskName 'QDeck' -ErrorAction SilentlyContinue -ErrorVariable queryErrors
    if ($queryErrors | Where-Object { $_.FullyQualifiedErrorId -notlike 'CmdletizationQuery_NotFound*' }) {
        throw '无法读取 QDeck 开机自启任务。'
    }
    return $task
}

function Remove-InstallationTask([string]$program) {
    $task = Read-QDeckTask
    $actions = @($task.Actions)
    if (!$task -or $actions.Count -ne 1) { return }
    $command = [Environment]::ExpandEnvironmentVariables(([string]$actions[0].Execute).Trim().Trim('"'))
    if ((Get-FullLocalPath $command) -ne $program) { return }

    $user = ([string]$task.Principal.UserId).Trim()
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    if ($user -ne $identity.User.Value -and $user -ne $identity.Name) {
        try {
            $sid = ([Security.Principal.NTAccount]$user).Translate([Security.Principal.SecurityIdentifier])
        } catch { throw '无法确认 QDeck 自启任务的账户。' }
        if ($sid.Value -ne $identity.User.Value) { throw 'QDeck 自启任务由另一个 Windows 账户运行。' }
    }
    Unregister-ScheduledTask -InputObject $task -Confirm:$false -ErrorAction Stop
    if (Read-QDeckTask) { throw '无法确认已移除 QDeck 开机自启任务。' }
}

function Remove-LaunchEntries($installation) {
    $problems = [Collections.Generic.List[string]]::new()
    try { Remove-InstallationTask $installation.Program } catch { $problems.Add("开机自启任务：$($_.Exception.Message)") }
    try {
        $runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
        $command = if (Test-Path -LiteralPath $runKey -ErrorAction Stop) {
            (Get-ItemProperty -LiteralPath $runKey -ErrorAction Stop).QDeck
        }
        $quotedProgram = [regex]::Escape('"' + $installation.Program + '"')
        if ($command -and ($command -eq $installation.Program -or $command -match ('^' + $quotedProgram + '(?:\s|$)'))) {
            Remove-ItemProperty -LiteralPath $runKey -Name QDeck
            if ((Get-ItemProperty -LiteralPath $runKey -ErrorAction Stop).QDeck -eq $command) {
                throw '登录启动项仍在。'
            }
        }
    } catch { $problems.Add('登录启动项') }
    foreach ($folder in 'Desktop', 'Programs', 'Startup') {
        try {
            $location = [Environment]::GetFolderPath($folder)
            if (!$location) { continue }
            $linkPath = Join-Path $location 'QDeck.lnk'
            if (!(Test-PlainPath $linkPath $false)) { continue }
            $shell = New-Object -ComObject WScript.Shell
            $link = $shell.CreateShortcut($linkPath)
            if ((Get-FullLocalPath $link.TargetPath) -eq $installation.Program) {
                Remove-Item -LiteralPath $linkPath -Force
            }
        } catch { $problems.Add("$folder 快捷方式") }
    }
    try {
        $startup = [Environment]::GetFolderPath('Startup')
        if ($startup) {
            $startupVbs = Join-Path $startup 'QDeck.vbs'
            if (Test-PlainPath $startupVbs $false) {
                $body = Get-Content -LiteralPath $startupVbs -Raw
                if ($body -match '(?im)^sh\.Run\s+Chr\(34\)\s*&\s*"([^"]+)"\s*&\s*Chr\(34\),\s*0,\s*False\s*$' -and
                    (Get-FullLocalPath $Matches[1]) -and
                    (Get-FullLocalPath $Matches[1]) -in @($installation.Program, $installation.ShortProgram)) {
                    Remove-Item -LiteralPath $startupVbs -Force
                }
            }
        }
    } catch { $problems.Add('旧版启动脚本') }
    return $problems.ToArray()
}

function Remove-LegacyEntries($legacy) {
    $problems = [Collections.Generic.List[string]]::new()
    foreach ($problem in (Remove-LaunchEntries $legacy)) { $problems.Add($problem) }
    try {
        $record = Get-ItemProperty -LiteralPath $legacyKey -ErrorAction SilentlyContinue
        if ($record.DisplayName -eq 'QDeck' -and (Get-FullLocalPath $record.InstallLocation) -eq $legacy.Path) {
            Remove-Item -LiteralPath $legacyKey
        }
    } catch { $problems.Add('Windows 卸载登记') }
    return $problems.ToArray()
}

function Remove-LegacyInstall($legacy) {
    foreach ($process in Get-Process -Name QDeck -ErrorAction SilentlyContinue) {
        if (!$process.Path -or (Get-FullLocalPath $process.Path) -eq $legacy.Program) {
            throw '请先从托盘正常退出旧版 QDeck，再试一次。'
        }
    }
    Assert-AppStopped $legacy.Path '旧版 QDeck'
    $shortProgram = $null
    try {
        $filesystem = New-Object -ComObject Scripting.FileSystemObject
        $shortProgram = Get-FullLocalPath ($filesystem.GetFile($legacy.Program).ShortPath)
    } catch { }
    $legacy | Add-Member -NotePropertyName ShortProgram -NotePropertyValue $shortProgram -Force
    $files = @('QDeck.exe', 'uninstall.vbs', 'uninstall.ps1', 'qdeck-install-files.txt', 'ec-probe.exe',
        'clipr.dll', 'NLog.dll', 'StagWare.BiosInfo.dll', 'StagWare.FanControl.dll',
        'StagWare.FanControl.Configurations.dll', 'StagWare.Settings.dll', 'System.IO.Abstractions.dll',
        'Plugins\StagWare.Hardware.dll', 'Plugins\StagWare.Hardware.LPC.dll', 'Plugins\StagWare.Plugins.ECWindows.dll')
    $stage = Join-Path $legacy.Path ('.qdeck-remove-' + [Guid]::NewGuid().ToString('N'))
    Assert-InstallDirectory $stage $legacy.Path
    New-Item -ItemType Directory -Path $stage | Out-Null
    $moved = [Collections.Generic.List[object]]::new()
    try {
        foreach ($name in $files) {
            $file = Join-Path $legacy.Path $name
            if (!(Test-PlainPath $file $false)) { continue }
            $backup = Join-Path $stage ([IO.Path]::GetFileName($file))
            Move-Item -LiteralPath $file -Destination $backup
            $moved.Add(@{ File = $file; Backup = $backup })
        }
        if (!$moved.Count -or $moved[0].File -ne $legacy.Program) { throw '旧版文件已变更，请重新打开安装程序。' }
    } catch {
        foreach ($item in $moved) { Move-Item -LiteralPath $item.Backup -Destination $item.File }
        [IO.Directory]::Delete($stage)
        throw
    }
    $problems = @(Remove-LegacyEntries $legacy)
    try {
        foreach ($item in $moved) { Remove-Item -LiteralPath $item.Backup -Force }
        [IO.Directory]::Delete($stage)
    } catch { $problems += $stage }
    foreach ($directory in @((Join-Path $legacy.Path 'Plugins'), $legacy.Path)) {
        if (Test-PlainPath $directory $true) {
            try { [IO.Directory]::Delete($directory) } catch [IO.IOException] { }
        }
    }
    return $problems
}

function Assert-InstallDirectory([string]$path, [string]$parent) {
    $full = [IO.Path]::GetFullPath($path)
    if ((Split-Path -Parent $full) -ne [IO.Path]::GetFullPath($parent)) {
        throw '安装目录超出预期范围。'
    }
    $item = Get-Item -LiteralPath $full -Force -ErrorAction SilentlyContinue
    if ($item -and (!$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
        throw '安装目录不可用。'
    }
    for ($ancestor = $parent; $ancestor; $ancestor = Split-Path -Parent $ancestor) {
        if ((Test-Path -LiteralPath $ancestor) -and !(Test-PlainPath $ancestor $true)) {
            throw '安装目录的上级路径不可用。'
        }
    }
}

function Assert-AppStopped([string]$directory, [string]$appName = 'QDeck') {
    $program = Join-Path $directory 'QDeck.exe'
    if (Test-Path -LiteralPath $program -PathType Leaf) {
        try {
            $file = [IO.File]::Open($program, 'Open', 'Read', 'None')
            $file.Dispose()
        } catch {
            throw "请先从托盘退出 $appName。"
        }
    }
}

function Install-Bundle([string]$zip, [string]$destination, [string]$uninstaller) {
    $parent = Split-Path -Parent $destination
    $stage = Join-Path $parent ('.qdeck-stage-' + [Guid]::NewGuid().ToString('N'))
    $backup = Join-Path $parent ('.qdeck-backup-' + [Guid]::NewGuid().ToString('N'))
    foreach ($path in @($destination, $stage, $backup)) { Assert-InstallDirectory $path $parent }
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
    Assert-AppStopped $destination
    try {
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $stage)
        if (!(Test-Path -LiteralPath (Join-Path $stage 'QDeck.exe') -PathType Leaf) -or
            !(Test-Path -LiteralPath (Join-Path $stage '_internal\Qt6Widgets.dll') -PathType Leaf)) {
            throw '安装包缺少运行文件。'
        }
        Copy-Item -LiteralPath $uninstaller -Destination (Join-Path $stage 'Uninstall.ps1')
        if (Test-Path -LiteralPath $destination) {
            if (!(Test-CurrentInstall) -and (Get-ChildItem -LiteralPath $destination -Force | Select-Object -First 1)) {
                throw '请选择空文件夹或当前 QDeck 安装目录。'
            }
            Assert-InstallFilesReady $destination
            Move-Item -LiteralPath $destination -Destination $backup
        }
        try {
            Move-Item -LiteralPath $stage -Destination $destination
        } catch {
            if (Test-Path -LiteralPath $backup) {
                Move-Item -LiteralPath $backup -Destination $destination
            }
            throw
        }
    } finally {
        if (Test-Path -LiteralPath $stage) {
            Remove-Item -LiteralPath $stage -Recurse -Force
        }
    }
    if (Test-Path -LiteralPath $backup) {
        Remove-Item -LiteralPath $backup -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Show-Message([string]$message, $icon = 'Information') {
    [void][Windows.Forms.MessageBox]::Show($message, $name, 'OK', $icon)
}

function Test-CurrentInstall {
    if (!(Test-PlainPath $script $false)) { return $false }
    try {
        $body = Get-Content -LiteralPath $script -Raw
        return $body.StartsWith('param([switch]$Uninstall') -and $body.Contains('\Uninstall\QDeck520Preview')
    } catch { return $false }
}

function Assert-InstallFilesReady([string]$directory) {
    foreach ($item in Get-ChildItem -LiteralPath $directory -Recurse -Force) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "安装目录内存在重解析点。`r`n$($item.FullName)"
        }
        if ($item.PSIsContainer) { continue }
        try {
            $handle = [IO.File]::Open($item.FullName, 'Open', 'Read', 'None')
            $handle.Dispose()
        } catch {
            throw "无法访问安装文件。请先退出 QDeck 和正在使用该文件的程序，再重试。`r`n$($item.FullName)"
        }
    }
}

function Remove-PreviousShortcut {
    if (!(Test-PlainPath $previousShortcut $false)) { return }
    try {
        $oldLink = (New-Object -ComObject WScript.Shell).CreateShortcut($previousShortcut)
        if ($oldLink.TargetPath -eq $exe) {
            Remove-Item -LiteralPath $previousShortcut -Force -ErrorAction SilentlyContinue
        }
    } catch { }
}

function Install-SelectedBundle([bool]$upgrading) {
    $oldRecord = Get-ItemProperty -LiteralPath $registry -ErrorAction SilentlyContinue
    Install-Bundle $payload $root $sourceScript
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($shortcut)
    $link.TargetPath = $exe
    $link.WorkingDirectory = $root
    $link.Save()
    New-Item -Path $registry -Force | Out-Null
    $settings = @{
        DisplayName = $name
        DisplayVersion = $version
        DisplayIcon = $exe
        InstallLocation = $root
        UninstallString = ('powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $script + '" -Uninstall')
    }
    foreach ($key in $settings.Keys) { Set-ItemProperty -Path $registry -Name $key -Value $settings[$key] }
    Remove-PreviousShortcut
    if ($upgrading -and (Get-FullLocalPath $oldRecord.InstallLocation) -eq $root -and
        $oldRecord.DisplayName -match '^QDeck \d+(\.\d+)+$' -and $oldRecord.DisplayName -ne $name) {
        $oldLink = Join-Path $startMenu "$($oldRecord.DisplayName).lnk"
        if ((Test-PlainPath $oldLink $false) -and
            (Get-FullLocalPath ($shell.CreateShortcut($oldLink).TargetPath)) -eq $exe) {
            Remove-Item -LiteralPath $oldLink -Force -ErrorAction SilentlyContinue
        }
    }
    if (!$upgrading) {
        try { Remove-InstallationTask $exe } catch {
            Show-Message ("安装完成，但同目录的旧开机自启任务未能清理。`r`n" + $_.Exception.Message) 'Warning'
        }
    }
}

function Open-InstalledQDeck {
    try {
        Start-Process -FilePath $exe -WorkingDirectory $root
    } catch {
        Show-Message '安装完成。请从开始菜单打开 QDeck。' 'Information'
    }
}

function Remove-VersionShortcuts([string]$program, [string]$menu) {
    if (!$menu -or !(Test-Path -LiteralPath $menu -PathType Container)) { return }
    foreach ($file in Get-ChildItem -LiteralPath $menu -Filter 'QDeck *.lnk' -File -Force -ErrorAction Stop) {
        if ($file.Name -notmatch '^QDeck (?:5\.20 Preview|\d+(?:\.\d+)+)\.lnk$') { continue }
        if (!(Test-PlainPath $file.FullName $false)) { continue }
        $link = (New-Object -ComObject WScript.Shell).CreateShortcut($file.FullName)
        if ((Get-FullLocalPath $link.TargetPath) -ne $program) { continue }
        Remove-Item -LiteralPath $file.FullName -Force -ErrorAction Stop
        if (Test-Path -LiteralPath $file.FullName -ErrorAction Stop) { throw $file.FullName }
    }
}

function Remove-InstallRecord([string]$location) {
    if (!(Test-Path -LiteralPath $registry -ErrorAction Stop)) { return }
    $record = Get-ItemProperty -LiteralPath $registry -ErrorAction Stop
    if ((Get-FullLocalPath $record.InstallLocation) -ne $location) { return }
    if ($record.DisplayName -notmatch '^QDeck (?:5\.20 Preview|\d+(?:\.\d+)+)$') {
        throw '无法确认卸载项的产品名称，已保留。'
    }
    if (Get-ChildItem -LiteralPath $registry -ErrorAction Stop | Select-Object -First 1) {
        throw '卸载项包含未知子项，已保留。'
    }
    Remove-Item -LiteralPath $registry -Force -ErrorAction Stop
    if (Test-Path -LiteralPath $registry -ErrorAction Stop) { throw '卸载登记仍在。' }
}

function Remove-CurrentEntries {
    $installation = [pscustomobject]@{ Program = $exe; ShortProgram = '' }
    foreach ($problem in (Remove-LaunchEntries $installation)) { $problem }
    try { Remove-VersionShortcuts $exe $startMenu } catch { "开始菜单快捷方式：$($_.Exception.Message)" }
    try { Remove-InstallRecord $root } catch { "Windows 卸载登记：$($_.Exception.Message)" }
}

function Invoke-KeyboardSetup([string]$directory, [ValidateSet('--manage','--remove')] [string]$mode) {
    $helper = Join-Path $directory '_internal\data\QDeck.KeyboardSetup.exe'
    if (!(Test-PlainPath $helper $false)) { throw '缺少键盘驱动管理组件，请先修复 QDeck。' }
    $manager = Start-Process -FilePath $helper -ArgumentList $mode -WorkingDirectory $directory -PassThru -Wait
    return $manager.ExitCode
}

function Invoke-CurrentUninstall([Windows.Forms.IWin32Window]$owner = $null) {
    $script:cleanupPending = $false
    if (!(Test-CurrentInstall)) { return $false }
    $confirm = [Windows.Forms.MessageBox]::Show(
        $owner, "卸载以下目录中的 QDeck？`r`n$root`r`n`r`n将清理此安装的启动项、快捷方式和卸载登记。保留配置、主题、日志及系统设置。", $name, 'YesNo', 'Question', 'Button2')
    if ($confirm -ne 'Yes') { return $false }
    try {
        $parent = Split-Path -Parent $root
        $retired = Join-Path $parent ('.qdeck-uninstall-' + [Guid]::NewGuid().ToString('N'))
        Assert-InstallDirectory $root $parent
        Assert-InstallDirectory $retired $parent
        if (!(Test-CurrentInstall)) { throw '安装目录已变更。' }
        Assert-AppStopped $root
        Assert-InstallFilesReady $root
        if (Test-Path -LiteralPath 'HKLM:\SOFTWARE\QDeckKeyboard') {
            $choice = [Windows.Forms.MessageBox]::Show($owner,
                "同时移除 QDeck 管理的键盘驱动？选择「否」保留共享驱动。移除可能需要重启，再次运行卸载程序即可完成。", $name, 'YesNoCancel', 'Question', 'Button3')
            if ($choice -eq 'Cancel') { return $false }
            if ($choice -eq 'Yes') {
                $result = Invoke-KeyboardSetup $root '--remove'
                if ($result -eq 3010) {
                    Show-Message '驱动解除挂载已提交。请重启 Windows 后再次卸载，现保留 QDeck 以便完成清理。' 'Information'
                    return $false
                }
                if ($result -ne 0) { return $false }
                Assert-AppStopped $root
                Assert-InstallFilesReady $root
            }
        }
        [IO.Directory]::Move($root, $retired)
        $pending = @(Remove-CurrentEntries)
        try {
            Remove-Item -LiteralPath $retired -Recurse -Force
        } catch {
            $pending += "以下目录还有文件待清理：`r`n$retired"
        }
        if ($pending.Count) {
            $script:cleanupPending = $true
            Show-Message ("程序已移除，以下项目仍需清理。`r`n" + ($pending -join "`r`n")) 'Warning'
        } else {
            Show-Message 'QDeck 已卸载。'
        }
        return $true
    } catch {
        Show-Message ('卸载失败。' + [Environment]::NewLine + $_.Exception.Message) 'Error'
        return $false
    }
}

if ($Uninstall) {
    if ($PSScriptRoot -ne $root) {
        Show-Message '卸载脚本不在安装目录。' 'Error'
        exit 1
    }
    [void](Invoke-CurrentUninstall)
    exit
}

if (!(Test-Path -LiteralPath $payload -PathType Leaf)) {
    Show-Message '安装包缺少 QDeck.zip。' 'Error'
    exit 1
}

if ($Update) {
    try {
        $record = Get-ItemProperty -LiteralPath $registry -ErrorAction Stop
        if (!(Test-CurrentInstall) -or (Get-FullLocalPath $record.InstallLocation) -ne $root -or
            [version]$version -le [version]$record.DisplayVersion) {
            throw '没有找到可原地升级的旧版 QDeck。'
        }
        Install-SelectedBundle $true
        Open-InstalledQDeck
    } catch {
        Show-Message ("更新未完成。`r`n" + $_.Exception.Message) 'Error'
        exit 1
    }
    exit
}

[Windows.Forms.Application]::EnableVisualStyles()
$window = New-Object Windows.Forms.Form
$window.Text = 'QDeck 安装程序'
$window.StartPosition = 'CenterScreen'
$window.FormBorderStyle = 'FixedDialog'
$window.MaximizeBox = $false
$window.MinimizeBox = $false
$window.ClientSize = New-Object Drawing.Size(540, 359)
$window.Font = New-Object Drawing.Font('Microsoft YaHei UI', 9)
$window.BackColor = [Drawing.Color]::FromArgb(234, 240, 247)

$header = New-Object Windows.Forms.Label
$header.Text = $name
$header.TextAlign = 'MiddleLeft'
$header.Padding = New-Object Windows.Forms.Padding(18, 0, 0, 0)
$header.Font = [Drawing.Font]::new('Microsoft YaHei UI', [single]16, [Drawing.FontStyle]::Bold)
$header.BackColor = [Drawing.Color]::FromArgb(28, 60, 116)
$header.ForeColor = [Drawing.Color]::White
$header.Dock = 'Top'
$header.Height = 66
$window.Controls.Add($header)

$detail = New-Object Windows.Forms.Label
$detail.Text = "程序安装位置`r`n$root"
$detail.SetBounds(20, 88, 390, 60)
$window.Controls.Add($detail)

$browse = New-Object Windows.Forms.Button
$browse.Text = '更改位置…'
$browse.SetBounds(420, 99, 100, 30)
$window.Controls.Add($browse)

$status = New-Object Windows.Forms.Label
$keyboardOption = New-Object Windows.Forms.CheckBox
$keyboardOption.Text = '安装后打开键盘驱动管理（可选，FACEIT 禁止该驱动）'
$keyboardOption.SetBounds(20, 218, 505, 30)
$keyboardOption.Checked = $false
$window.Controls.Add($keyboardOption)
$status.SetBounds(20, 261, 500, 29)
$window.Controls.Add($status)

$legacyLabel = New-Object Windows.Forms.Label
$legacyLabel.SetBounds(20, 152, 500, 23)
$window.Controls.Add($legacyLabel)

$legacyPath = New-Object Windows.Forms.TextBox
$legacyPath.ReadOnly = $true
$legacyPath.SetBounds(20, 178, 500, 26)
$window.Controls.Add($legacyPath)

$remove = New-Object Windows.Forms.Button
$remove.Text = '移除旧版…'
$remove.SetBounds(20, 307, 110, 32)
$window.Controls.Add($remove)

$uninstallButton = New-Object Windows.Forms.Button
$uninstallButton.Text = '卸载 QDeck…'
$uninstallButton.SetBounds(140, 307, 110, 32)
$window.Controls.Add($uninstallButton)

function Update-LegacyPanel {
    $script:legacyInstall = Get-LegacyInstall
    $remove.Enabled = [bool]$script:legacyInstall
    $legacyPath.Visible = [bool]$script:legacyInstall
    if ($script:legacyInstall) {
        $legacyLabel.Text = "检测到 $($script:legacyInstall.Label)"
        $legacyPath.Text = $script:legacyInstall.Path
    } else {
        $legacyLabel.Text = '未找到可识别的旧版安装。'
        $legacyPath.Clear()
    }
}

$cancel = New-Object Windows.Forms.Button
$cancel.Text = '关闭'
$cancel.SetBounds(422, 307, 97, 32)
$cancel.Add_Click({ $window.Close() })
$window.Controls.Add($cancel)
$window.CancelButton = $cancel

$install = New-Object Windows.Forms.Button
$install.SetBounds(315, 307, 97, 32)
$window.Controls.Add($install)
$window.AcceptButton = $install

function Update-InstallStatus {
    $uninstallButton.Enabled = Test-CurrentInstall
    if ($uninstallButton.Enabled) {
        $install.Text = '更新 / 修复'
        $status.Text = '已检测到安装版。可直接卸载，保留配置、主题及日志。'
    } else {
        $install.Text = '安装'
        $status.Text = '当前目录未检测到安装版。便携版不登记 Windows 卸载项。'
    }
}
Update-InstallStatus

$browse.Add_Click({
    $picker = New-Object Windows.Forms.FolderBrowserDialog
    try {
        $picker.Description = '选择 QDeck 的程序安装文件夹。'
        $picker.SelectedPath = $root
        if ($picker.ShowDialog($window) -eq 'OK') {
            Set-InstallLocation $picker.SelectedPath
            $detail.Text = "程序安装位置`r`n$root"
            $install.Enabled = $true
            Update-InstallStatus
            Update-LegacyPanel
        }
    } catch {
        Show-Message $_.Exception.Message 'Warning'
    } finally {
        $picker.Dispose()
    }
})

$uninstallButton.Add_Click({
    if (Invoke-CurrentUninstall $window) {
        $status.Text = if ($script:cleanupPending) { '程序已移除，部分项目仍需清理。' } else { 'QDeck 已卸载，个人数据已保留。' }
        $install.Enabled = $true
        $install.Text = '安装'
        $cancel.Text = '关闭'
    }
    $uninstallButton.Enabled = Test-CurrentInstall
})

$remove.Add_Click({
    $legacy = Get-LegacyInstall
    if (!$legacy -or $legacy.Path -ne $script:legacyInstall.Path) {
        Update-LegacyPanel
        return
    }
    $confirm = [Windows.Forms.MessageBox]::Show($window,
        "移除这个旧版安装？`r`n`r`n$($legacy.Path)`r`n`r`n配置、日志和其他文件会保留。",
        $name, 'YesNo', 'Question', 'Button2')
    if ($confirm -ne 'Yes') { return }
    $status.Text = '正在移除旧版…'
    $status.Refresh()
    try {
        $problems = @(Remove-LegacyInstall $legacy)
        $status.Text = '旧版程序已移除。'
        if ($problems.Count) { Show-Message ("以下项目未能清理：`r`n" + ($problems -join "`r`n")) 'Warning' }
    } catch {
        $status.Text = '旧版移除未完成。'
        Show-Message $_.Exception.Message 'Warning'
    } finally {
        Update-LegacyPanel
    }
})

$install.Add_Click({
    $install.Enabled = $false
    $cancel.Enabled = $false
    $status.Text = '正在安装…'
    $status.Refresh()
    try {
        Install-SelectedBundle (Test-CurrentInstall)
        if ($keyboardOption.Checked) {
            try {
                $status.Text = '主程序已安装，正在打开键盘驱动管理…'
                $status.Refresh()
                [void](Invoke-KeyboardSetup $root '--manage')
            } catch { Show-Message '主程序已安装。稍后可在「外设 → 键盘管理」中打开键盘驱动。' 'Warning' }
        }
        $window.Close()
        Open-InstalledQDeck
    } catch {
        $status.Text = '安装未完成。'
        Show-Message $_.Exception.Message 'Error'
        $install.Enabled = $true
    } finally {
        $cancel.Enabled = $true
        $uninstallButton.Enabled = Test-CurrentInstall
    }
})
Update-LegacyPanel
[void]$window.ShowDialog()
