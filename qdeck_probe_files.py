"""The local dependencies of the bundled NBFC 1.6.3 command-line tool."""

PROBE_ASSEMBLIES = (
    "nbfc.exe", "clipr.dll", "NLog.dll", "StagWare.BiosInfo.dll", "StagWare.FanControl.dll",
    "StagWare.FanControl.Configurations.dll", "StagWare.Settings.dll", "System.IO.Abstractions.dll",
)
PROBE_PLUGINS = ("StagWare.Hardware.dll", "StagWare.Hardware.LPC.dll", "StagWare.Plugins.ECWindows.dll",
                 "OpenHardwareMonitorLib.dll")
