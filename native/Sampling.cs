using System;
using System.Diagnostics;
using System.Management;
using System.Runtime.InteropServices;
using System.Threading;

namespace QDeck.Sampling
{
    public sealed class Sample
    {
        public double? Cpu, Gpu, Ssd, Board, Bridge, Zone;
        public int? CpuFan, GpuFan, SystemFan;
        public int? CpuMhz, CpuMaxMhz;
        public double? CpuPower, GpuPower;
        public uint? GpuCoreMhz, GpuMemoryMhz, GpuUsage, GpuMemoryUsage;
        public ulong? GpuMemoryUsed, GpuMemoryTotal;
        public double? RamUsed, RamTotal, RamPercent;
        public int? Battery, Ac;

        private static int? Value(byte[] bytes, int offset, uint limit)
        {
            uint value = BitConverter.ToUInt32(bytes, offset);
            return value > 0 && value < limit ? (int?)value : null;
        }

        public static Sample Decode(byte[] bytes, byte[] system)
        {
            var frame = new Sample();
            if (bytes == null || bytes.Length < 24)
                return frame;
            frame.Cpu = Value(bytes, 4, 150);
            frame.Gpu = Value(bytes, 8, 150);
            frame.CpuFan = Value(bytes, 12, 20000);
            frame.GpuFan = Value(bytes, 16, 20000);
            if (system != null && system.Length == 32)
            {
                int rpm = BitConverter.ToUInt16(system, 8);
                if (rpm < 20000)
                    frame.SystemFan = rpm;
            }
            return frame;
        }
    }

    public sealed class Simulator
    {
        private double phase;

        public Sample Read()
        {
            phase += 0.4;
            return new Sample {
                Cpu = Math.Round(46 + 26 * Math.Sin(phase / 7) + 4 * Math.Sin(phase / 1.3), 1),
                Gpu = Math.Round(44 + 24 * Math.Sin(phase / 9 + 1.2) + 3 * Math.Sin(phase / 1.7), 1)
            };
        }
    }

    public sealed class SensorLoop : IDisposable
    {
        [StructLayout(LayoutKind.Sequential)]
        private struct Memory
        {
            public uint Length, Load;
            public ulong Total, Available, Page, PageFree, Virtual, VirtualFree, Extended;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct Power
        {
            public byte Ac, Flags, Percent, Saver;
            public uint Remaining, Full;
        }

        [DllImport("kernel32.dll")]
        private static extern bool GlobalMemoryStatusEx(ref Memory memory);
        [DllImport("kernel32.dll")]
        private static extern bool GetSystemPowerStatus(out Power power);

        private readonly object scheduleLock = new object();
        private Thread timer;
        private int nextDelay = Timeout.Infinite;
        private bool stopping;
        private CpuMetrics cpu;
        private GpuMetrics gpu;
        private readonly Stopwatch zoneAge = new Stopwatch();
        private double? zone;

        public static double? ThermalZone()
        {
            try
            {
                using (var search = new ManagementObjectSearcher(@"root\wmi",
                    "SELECT CurrentTemperature FROM MSAcpi_ThermalZoneTemperature"))
                using (var results = search.Get())
                {
                    foreach (ManagementObject item in results)
                        using (item)
                            return Math.Round(Convert.ToDouble(item["CurrentTemperature"]) / 10 - 273.15, 1);
                }
            }
            catch (Exception) {}
            return null;
        }

        private void SystemMetrics(Sample sample, bool skipZone)
        {
            var memory = new Memory { Length = (uint)Marshal.SizeOf(typeof(Memory)) };
            if (GlobalMemoryStatusEx(ref memory) && memory.Total > 0 && memory.Available <= memory.Total)
            {
                sample.RamUsed = (memory.Total - memory.Available) / 1073741824.0;
                sample.RamTotal = memory.Total / 1073741824.0;
                sample.RamPercent = 100 * sample.RamUsed / sample.RamTotal;
            }
            Power power;
            if (GetSystemPowerStatus(out power) && (power.Flags == 255 || (power.Flags & 128) == 0))
            {
                if (power.Percent <= 100)
                    sample.Battery = power.Percent;
                if (power.Ac <= 1)
                    sample.Ac = power.Ac;
            }
            if (!skipZone)
            {
                if (!zoneAge.IsRunning || zoneAge.Elapsed.TotalSeconds >= 300)
                {
                    zone = ThermalZone();
                    zoneAge.Restart();
                }
                sample.Zone = zone;
            }
        }

        public void Schedule(int interval)
        {
            lock (scheduleLock)
            {
                nextDelay = interval;
                if (timer == null)
                {
                    timer = new Thread(WaitForSample) { IsBackground = true, Name = "sampling-clock" };
                    timer.Start();
                }
                else
                    Monitor.Pulse(scheduleLock);
            }
        }

        // Sleep between samples without waking the thread pool. A new delay
        // is armed only when the controller has finished its safety checks.
        private void WaitForSample()
        {
            lock (scheduleLock)
            {
                while (!stopping)
                {
                    if (Monitor.Wait(scheduleLock, nextDelay))
                        continue;
                    nextDelay = Timeout.Infinite;
                    try { Console.WriteLine("tick"); }
                    catch (System.IO.IOException) { return; }
                }
            }
        }

        public Sample Collect(bool skipZone, bool historyOnly)
        {
            var sample = new Sample();
            try
            {
                if (cpu == null)
                    cpu = new CpuMetrics();
                cpu.Read(sample);
            }
            catch (Exception) {}
            try
            {
                if (gpu == null)
                    gpu = new GpuMetrics();
                gpu.Read(sample, historyOnly);
            }
            catch (Exception) {}
            SystemMetrics(sample, skipZone);
            return sample;
        }

        public void Dispose()
        {
            lock (scheduleLock)
            {
                stopping = true;
                Monitor.Pulse(scheduleLock);
            }
            if (timer != null)
                timer.Join();
            if (cpu != null)
                cpu.Dispose();
            if (gpu != null)
                gpu.Dispose();
        }
    }
}
