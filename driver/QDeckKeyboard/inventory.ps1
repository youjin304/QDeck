# Read only. Include secondary and compatible IDs in the collision check.
$ErrorActionPreference = 'Stop'
Add-Type -Path (Join-Path $PSScriptRoot 'KeyboardUsage.cs')
$devices = @(Get-CimInstance Win32_PnPEntity -Property DeviceID,HardwareID,CompatibleID,PNPClass,Service,Present,ConfigManagerErrorCode |
    Where-Object Present)
$boards = @($devices | Where-Object { $_.PNPClass -eq 'Keyboard' -and $_.Service -eq 'kbdhid' })
if (!$boards.Count) { throw 'No HID keyboard.' }
$result = foreach ($board in $boards) {
    $props = Get-PnpDeviceProperty -InstanceId $board.DeviceID -KeyName 'DEVPKEY_Device_InLocalMachineContainer','DEVPKEY_Device_RemovalPolicy','DEVPKEY_Device_Parent'
    $values = @{}
    foreach ($item in $props) {
        if ($item.InstanceId -eq $board.DeviceID) { $values[$item.KeyName] = $item.Data }
    }
    $first = @($board.HardwareID)[0]
    $matchesById = @($devices | Where-Object { $_.HardwareID -contains $first -or $_.CompatibleID -contains $first })
    [pscustomobject]@{
        primary = $first
        role = if ($values.DEVPKEY_Device_InLocalMachineContainer) {
            [QDeck.Sampling.KeyboardUsage]::Inspect($board.DeviceID)
        } else { 'external' }
        parent = $values.DEVPKEY_Device_Parent
        local = $values.DEVPKEY_Device_InLocalMachineContainer
        policy = $values.DEVPKEY_Device_RemovalPolicy
        problem = $board.ConfigManagerErrorCode
        count = $matchesById.Count
    }
}
ConvertTo-Json -InputObject @($result) -Compress
