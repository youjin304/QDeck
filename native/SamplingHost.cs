using System;
using System.Globalization;
using System.Management;
using Microsoft.Win32;
using System.Threading;

namespace QDeck.Sampling
{
    internal sealed class SamplingHost : IDisposable
    {
        private readonly SensorLoop loop = new SensorLoop();
        private readonly Chipset chipset = new Chipset();
        private readonly Simulator simulator = new Simulator();
        private readonly bool simulated;
        private readonly int minimum;
        private readonly bool native;
        private readonly string[] reads, writes, zones;
        private FirmwareReader reader;
        private HardwareMonitor monitor;
        private StartupTray tray;
        private int warmupSamples;
        private bool keepPages;

        [System.Runtime.InteropServices.DllImport("kernel32.dll")]
        private static extern IntPtr GetCurrentProcess();
        [System.Runtime.InteropServices.DllImport("kernel32.dll")]
        private static extern bool K32EmptyWorkingSet(IntPtr process);

        // Startup touches driver and JIT pages that steady sampling seldom needs.
        // Do this once, after replying and arming the timer. Never trim per tick.
        private void FinishWarmup()
        {
            if (warmupSamples != 3) return;
            warmupSamples++;
            if (keepPages) return;
            try { K32EmptyWorkingSet(GetCurrentProcess()); }
            catch (EntryPointNotFoundException) { }
        }
        private DisplaySwitch display;

        private SamplingHost(string[] args, int minimumInterval)
        {
            simulated = args[0] == "--sim";
            native = args[0] == "--native";
            minimum = minimumInterval;
            if (!simulated)
            {
                reads = args[2].Split(',');
                writes = args[3].Split(',');
                zones = args[4].Split(',');
            }
        }

        private static string Fields(params object[] values)
        {
            return string.Join(" ", Array.ConvertAll(values, value => Convert.ToString(value, CultureInfo.InvariantCulture)));
        }

        private readonly SamplingCurves curves = new SamplingCurves();

        private string Thermal(Sample frame, string[] args, int required)
        {
            var data = Fields(frame.Cpu, frame.Gpu, frame.CpuFan, frame.GpuFan, frame.SystemFan,
                              frame.Ssd, frame.Board, frame.Bridge);
            if (args.Length == required) return data;
            if (args.Length != required + 1) throw new FormatException();
            return data + " " + curves.Evaluate(args[required], frame);
        }

        private static string Metrics(Sample frame)
        {
            return Fields(frame.CpuMhz, frame.CpuMaxMhz, frame.CpuPower, frame.GpuCoreMhz,
                frame.GpuMemoryMhz, frame.GpuPower, frame.GpuUsage, frame.GpuMemoryUsage,
                frame.GpuMemoryUsed, frame.GpuMemoryTotal, frame.RamUsed, frame.RamTotal,
                frame.RamPercent, frame.Battery, frame.Ac, frame.Zone, frame.Bridge);
        }

        private static byte[] Buffer(string data)
        {
            return data == "-" ? null : Convert.FromBase64String(data);
        }

        private bool Allowed(byte[] packet)
        {
            if (simulated || packet == null || packet.Length != 32)
                return false;
            int group = BitConverter.ToUInt16(packet, 0);
            int code = BitConverter.ToUInt16(packet, 2);
            if (Array.IndexOf(group == 64000 ? reads : writes, code.ToString()) < 0)
                return false;
            uint first = BitConverter.ToUInt32(packet, 4);
            uint second = BitConverter.ToUInt32(packet, 8);
            uint third = BitConverter.ToUInt32(packet, 12);
            for (int index = 16; index < packet.Length; index++)
                if (packet[index] != 0)
                    return false;
            if (group == 64000)
                return second == 0 && third == 0 && (code == 768 ? first == uint.MaxValue :
                    first == 0 && (code == 512 || code == 513 || (native && (code == 518 || code == 519))));
            if (group != 64256)
                return false;
            if (code == 768)
                return first <= 2 && second == 0 && third == 0;
            if (!native)
                return false;
            if (code == 518)
                return first <= 1 && second == 0 && third == 0;
            if (code == 517)
                return (first == 255 && second == 255 && third == 255) ||
                       (first >= 30 && first <= 100 && second >= 30 && second <= 100 &&
                        ((third >= 30 && third <= 100) || third == 255));
            return code == 256 && Array.IndexOf(zones, first.ToString()) >= 0
                && (first == 3 || first == 4 || first == 5 || first == 7 || first == 8)
                && (second >> 24) == 0x12 && third == 0;
        }

        private string Exchange(byte[] packet)
        {
            if (!Allowed(packet))
                throw new InvalidOperationException();
            if (reader == null)
                reader = new FirmwareReader(native ? @"ACPI\PNP0C14\0x1_0" : null);
            using (var item = reader.Find())
            {
                if (item == null)
                    return "-";
                item.SetPropertyValue("BufferBytes", packet);
                if (native)
                    item.Put(new PutOptions { Timeout = TimeSpan.FromSeconds(2) });
                else
                    item.Put();
                byte[] response = reader.Read();
                return response == null ? "-" : Convert.ToBase64String(response);
            }
        }

        private static string TouchpadState()
        {
            const string path = @"SOFTWARE\Microsoft\Windows\CurrentVersion\PrecisionTouchPad\Status";
            foreach (var root in new[] { Registry.CurrentUser, Registry.LocalMachine })
            {
                try
                {
                    using (var key = root.OpenSubKey(path, false))
                    {
                        if (key == null) continue;
                        object value = key.GetValue("Enabled", null, RegistryValueOptions.DoNotExpandEnvironmentNames);
                        if (value is int) return (int)value == 0 ? "off" : "on";
                    }
                }
                catch (UnauthorizedAccessException) { }
                catch (System.Security.SecurityException) { }
                catch (System.IO.IOException) { }
            }
            return "unknown";
        }

        private static string KeyboardSnapshot()
        {
            var boards = Keyboards.Scan();
            return (Ps2Support.Summary(boards) + " " + Keyboards.ExternalNames(boards)).TrimEnd();
        }

        private string Execute(string[] args)
        {
            switch (args[0])
            {
                case "tray":
                    if (tray != null)
                    {
                        tray.Dispose();
                        tray = null;
                    }
                    if (args[1] == "off")
                        return "";
                    tray = new StartupTray(System.Text.Encoding.UTF8.GetString(Buffer(args[1])));
                    return tray.Visible ? "ready" : tray.Error;
                case "schedule":
                    loop.Schedule(Math.Max(minimum, int.Parse(args[1])));
                    return "";
                case "keyboards":
                    return simulated ? "1 1 yes" : KeyboardSnapshot();
                case "shortcut":
                    if (simulated || args.Length != 3) return "unavailable";
                    return PeripheralShortcuts.Prepare(args[1], int.Parse(args[2]), KeyboardSnapshot);
                case "touchpad":
                    return simulated ? "off" : TouchpadState();
                case "simulate":
                    return Thermal(simulator.Read(), args, 1);
                case "decode":
                    return Thermal(Sample.Decode(Buffer(args[1]), Buffer(args[2])), args, 3);
                case "metrics":
                    if (warmupSamples < 3)
                    {
                        warmupSamples++;
                        keepPages = Array.IndexOf(args, "keep-pages") >= 0;
                    }
                    bool skip = simulated || args[1] != "zone";
                    var sample = loop.Collect(skip, Array.IndexOf(args, "history") >= 0,
                                             Array.IndexOf(args, "no-gpu") >= 0);
                    if (!skip && !sample.Bridge.HasValue)
                        sample.Bridge = chipset.Read();
                    return Metrics(sample);
                case "gpu":
                    var gpu = loop.Gpu;
                    if (!gpu.Available)
                        return "-";
                    if (args[1] == "temperature")
                        return gpu.Temperature().ToString();
                    if (args[1] == "limit")
                        return gpu.Power(true).ToString();
                    return "ready";
            }
            if (simulated)
                throw new InvalidOperationException();
            switch (args[0])
            {
                case "display":
                    if (!native || !Array.Exists(reads, x => x == "513") ||
                        !Array.Exists(reads, x => x == "512")) return "identity";
                    if (display == null) display = new DisplaySwitch(new WindowsDisplayIo());
                    return display.Execute(args);
                case "probe":
                    reader = new FirmwareReader(native ? @"ACPI\PNP0C14\0x1_0" : null);
                    return reader.Read() == null ? "-" : "ready";
                case "exchange":
                    return Exchange(Buffer(args[1]));
                case "zone":
                    return SensorLoop.ThermalZones().Zone.ToString();
                case "open":
                    if (monitor == null)
                        monitor = new HardwareMonitor(args[1] == "board");
                    return "ready";
                case "lhm":
                    return Thermal(monitor.Read(), args, 1);
                case "close":
                    CloseHardware();
                    return "";
                default:
                    throw new InvalidOperationException();
            }
        }

        private void CloseHardware()
        {
            if (monitor != null)
            {
                monitor.Dispose();
                monitor = null;
            }
        }

        public void Dispose()
        {
            if (tray != null)
                tray.Dispose();
            loop.Dispose();
            CloseHardware();
        }

        private static int Main(string[] args)
        {
            int interval;
            if (args.Length == 0 || args.Length != (args[0] == "--sim" ? 2 : 5) || !Console.IsInputRedirected ||
                (args[0] != "--sim" && args[0] != "--native" && args[0] != "--legacy") ||
                !int.TryParse(args[1], out interval) || interval < 500)
                return 2;
            Thread.CurrentThread.CurrentCulture = CultureInfo.InvariantCulture;
            using (var host = new SamplingHost(args, interval))
            {
                string line;
                while ((line = Console.ReadLine()) != null)
                {
                    try
                    {
                        var command = line.Split(' ');
                        Console.WriteLine("ok " + host.Execute(command));
                        if (command[0] == "schedule") host.FinishWarmup();
                    }
                    catch (Exception error) { Console.WriteLine("error " + error.GetType().Name); }
                }
            }
            return 0;
        }
    }
}
