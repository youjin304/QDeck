using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Management;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Threading;
using Microsoft.Win32;

namespace QDeck.Sampling
{
    internal sealed class WindowsDisplayIo : IDisplayIo
    {
        private const string PendingKey = @"SOFTWARE\QDeck\PendingDisplayRestart";
        private readonly FirmwareReader reader = new FirmwareReader(@"ACPI\PNP0C14\0x1_0");
        private readonly List<string> devices = new List<string>();
        private readonly Stack<string> changed = new Stack<string>();
        private bool disabling;

        public bool Busy()
        {
            using (var identity = WindowsIdentity.GetCurrent())
                if (!new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator)) return true;
            foreach (string name in new[] { "ControlCenter", "ControlCenterDemo", "ControlCenterDaemon" })
            {
                var found = Process.GetProcessesByName(name);
                foreach (var item in found) item.Dispose();
                if (found.Length > 0) return true;
            }
            return false;
        }

        public bool RestartPending()
        {
            using (var key = Registry.LocalMachine.OpenSubKey(PendingKey))
                return key != null && key.GetValue("Pending") != null;
        }

        public void SetPending(bool pending)
        {
            using (var key = Registry.LocalMachine.CreateSubKey(PendingKey,
                RegistryKeyPermissionCheck.ReadWriteSubTree, RegistryOptions.Volatile))
            {
                if (pending) key.SetValue("Pending", 1, RegistryValueKind.DWord);
                else key.DeleteValue("Pending", false);
            }
        }

        private void Send(int code, int target)
        {
            Thread.Sleep(120);
            byte[] packet = new byte[32];
            packet[1] = (byte)(target == 0 ? 0xFA : 0xFB);
            packet[2] = (byte)(code & 255);
            packet[3] = 2;
            packet[4] = (byte)target;
            using (var instance = reader.Find())
            {
                if (instance == null) throw new IOException();
                instance.SetPropertyValue("BufferBytes", packet);
                instance.Put(new PutOptions { Timeout = TimeSpan.FromSeconds(3) });
            }
        }

        public byte[] Query(int code)
        {
            if (code != 513 && code != 514 && code != 515) throw new ArgumentException();
            Send(code, 0);
            byte[] reply = reader.Read();
            if (reply == null || reply.Length != 32) throw new IOException();
            int group = BitConverter.ToUInt16(reply, 0);
            if (group == 0xFB00 || (group == 0xFA00 && BitConverter.ToUInt16(reply, 2) != code))
                throw new IOException();
            return reply;
        }

        public void Submit(int target)
        {
            if (target < 1 || target > 3) throw new ArgumentException();
            Send(515, target);
        }

        public bool EncryptionOff()
        {
            try {
                string drive = Path.GetPathRoot(Environment.SystemDirectory).Substring(0, 2);
                using (var search = new ManagementObjectSearcher(
                    @"root\CIMV2\Security\MicrosoftVolumeEncryption",
                    "SELECT * FROM Win32_EncryptableVolume WHERE DriveLetter='" + drive + "'"))
                using (var volumes = search.Get())
                {
                    if (volumes.Count != 1) return false;
                    foreach (ManagementObject volume in volumes)
                    using (volume)
                    using (var result = volume.InvokeMethod("GetProtectionStatus", null, null))
                        return result["ReturnValue"] is uint && (uint)result["ReturnValue"] == 0
                            && result["ProtectionStatus"] is uint && (uint)result["ProtectionStatus"] == 0;
                }
            }
            catch (ManagementException) { }
            catch (UnauthorizedAccessException) { }
            return false;
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        struct Adapter
        {
            public int Size;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string Name;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string Description;
            public int Flags;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string Id;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string Key;
        }
        [DllImport("user32.dll", CharSet=CharSet.Unicode)]
        static extern bool EnumDisplayDevices(string device, int index, ref Adapter adapter, int flags);

        static bool HasIndependentOutput()
        {
            var adapter = new Adapter { Size = Marshal.SizeOf(typeof(Adapter)) };
            bool active = false;
            for (int i = 0; EnumDisplayDevices(null, i, ref adapter, 0); i++)
            {
                if ((adapter.Flags & 1) == 0) continue;
                if (!adapter.Id.StartsWith(@"PCI\VEN_8086&", StringComparison.OrdinalIgnoreCase)
                    && !adapter.Id.StartsWith(@"PCI\VEN_1002&", StringComparison.OrdinalIgnoreCase)) return false;
                active = true;
            }
            return active;
        }

        // Shared PCI device/subsystem pairs in the three OEM VGA tables.
        static readonly string[] Pairs = {
            "1F9D1483", "25201490", "25A21482", "25A01481", "28201505", "28A01506",
            "28A11507", "27571508", "27A01504", "28A01517", "28A11518", "25AC1519",
            "28201516", "28A01521", "28A11522", "27171503", "28201520", "25AD1529"
        };

        internal static bool Supported(string id)
        {
            return Pairs.Any(pair => String.Equals(id, @"PCI\VEN_10DE&DEV_" + pair.Substring(0,4)
                + "&SUBSYS_" + pair.Substring(4) + "152D&REV_A1", StringComparison.OrdinalIgnoreCase));
        }

        static int Status(ManagementObject item)
        {
            item.Get();
            return item["ConfigManagerErrorCode"] is uint ? (int)(uint)item["ConfigManagerErrorCode"] : -1;
        }

        public bool PrepareDrivers(bool disable)
        {
            devices.Clear();
            changed.Clear();
            disabling = disable;
            if (disable && !HasIndependentOutput()) return false;
            string gpu = null, framework = null;
            using (var query = new ManagementObjectSearcher(
                @"SELECT * FROM Win32_PnPEntity WHERE PNPClass='Display' OR DeviceID LIKE 'ACPI\\NVDA0820%'"))
            using (var rows = query.Get())
            foreach (ManagementObject row in rows)
            using (row)
            {
                var ids = row["HardwareID"] as string[];
                if (ids == null) continue;
                if (ids.Any(Supported)) {
                    if (gpu != null || !String.Equals((string)row["PNPClass"], "Display", StringComparison.OrdinalIgnoreCase))
                        return false;
                    gpu = row.Path.Path;
                }
                else if (ids.Contains(@"ACPI\VEN_NVDA&DEV_0820", StringComparer.OrdinalIgnoreCase)) {
                    if (framework != null) return false;
                    framework = row.Path.Path;
                }
            }
            if (gpu == null || framework == null) return false;
            devices.Add(gpu);
            devices.Add(framework);
            foreach (var path in devices)
            using (var item = new ManagementObject(path))
                if (Status(item) != (disable ? 0 : 22)) return false;
            return true;
        }

        static bool SetDevice(ManagementObject item, bool disable)
        {
            using (var result = item.InvokeMethod(disable ? "Disable" : "Enable", null, null))
            {
                if (!(result["ReturnValue"] is uint) || (uint)result["ReturnValue"] != 0
                    || Object.Equals(result["rebootNeeded"], true)) return false;
            }
            Thread.Sleep(1000);
            return Status(item) == (disable ? 22 : 0);
        }

        public bool ChangeDrivers(bool disable)
        {
            if (devices.Count != 2 || disabling != disable || (disable && !HasIndependentOutput())) return false;
            foreach (var path in devices)
            using (var item = new ManagementObject(path))
            {
                if (Status(item) != (disable ? 0 : 22)) return false;
                changed.Push(path);
                if (!SetDevice(item, disable)) return false;
            }
            return true;
        }

        public bool UndoDrivers()
        {
            bool ok = true;
            while (changed.Count > 0) {
                string path = changed.Pop();
                try {
                    using (var item = new ManagementObject(path)) {
                        if (Status(item) == (disabling ? 0 : 22)) continue;
                        if (!disabling && !HasIndependentOutput()) { ok = false; continue; }
                        if (!SetDevice(item, !disabling)) ok = false;
                    }
                }
                catch (Exception) { ok = false; }
            }
            return ok;
        }
    }
}
