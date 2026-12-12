using System;
using System.Runtime.InteropServices;

[assembly: DefaultDllImportSearchPaths(DllImportSearchPath.System32)]

namespace QDeck.Sampling
{
    public sealed class GpuMetrics : IDisposable
    {
        [StructLayout(LayoutKind.Sequential)]
        private struct Utilization { public uint Gpu, Memory; }
        [StructLayout(LayoutKind.Sequential)]
        private struct Memory { public ulong Total, Free, Used; }

        [DllImport("nvml.dll")] private static extern int nvmlInit_v2();
        [DllImport("nvml.dll")] private static extern int nvmlInit();
        [DllImport("nvml.dll")] private static extern int nvmlShutdown();
        [DllImport("nvml.dll")] private static extern int nvmlDeviceGetHandleByIndex_v2(uint index, out IntPtr handle);
        [DllImport("nvml.dll")] private static extern int nvmlDeviceGetHandleByIndex(uint index, out IntPtr handle);
        [DllImport("nvml.dll")] private static extern int nvmlDeviceGetClockInfo(IntPtr device, uint clock, out uint value);
        [DllImport("nvml.dll")] private static extern int nvmlDeviceGetPowerUsage(IntPtr device, out uint value);
        [DllImport("nvml.dll")] private static extern int nvmlDeviceGetEnforcedPowerLimit(IntPtr device, out uint value);
        [DllImport("nvml.dll")] private static extern int nvmlDeviceGetTemperature(IntPtr device, uint sensor, out uint value);
        [DllImport("nvml.dll")] private static extern int nvmlDeviceGetUtilizationRates(IntPtr device, out Utilization value);
        [DllImport("nvml.dll")] private static extern int nvmlDeviceGetMemoryInfo(IntPtr device, out Memory value);

        private bool initialized;
        private IntPtr device;
        public bool Available { get { return device != IntPtr.Zero; } }

        public GpuMetrics()
        {
            try
            {
                try { initialized = nvmlInit_v2() == 0; }
                catch (EntryPointNotFoundException) { initialized = nvmlInit() == 0; }
                if (!initialized)
                    return;
                IntPtr handle;
                int status;
                try { status = nvmlDeviceGetHandleByIndex_v2(0, out handle); }
                catch (EntryPointNotFoundException) { status = nvmlDeviceGetHandleByIndex(0, out handle); }
                if (status == 0)
                    device = handle;
            }
            catch (DllNotFoundException) {}
            catch (EntryPointNotFoundException) {}
            catch (BadImageFormatException) {}
        }

        public uint? Clock(uint clock)
        {
            uint value;
            try
            {
                if (Available && nvmlDeviceGetClockInfo(device, clock, out value) == 0)
                    return value;
            }
            catch (EntryPointNotFoundException) {}
            return null;
        }

        public double? Power(bool limit)
        {
            if (!Available)
                return null;
            try
            {
                uint value;
                int status = limit ? nvmlDeviceGetEnforcedPowerLimit(device, out value)
                                   : nvmlDeviceGetPowerUsage(device, out value);
                if (status == 0)
                    return Math.Round(value / 1000.0, 1);
            }
            catch (EntryPointNotFoundException) {}
            return null;
        }

        public uint? Temperature()
        {
            uint value;
            try
            {
                if (Available && nvmlDeviceGetTemperature(device, 0, out value) == 0)
                    return value;
            }
            catch (EntryPointNotFoundException) {}
            return null;
        }

        public void ReadMemory(Sample sample)
        {
            Memory value;
            try
            {
                if (Available && nvmlDeviceGetMemoryInfo(device, out value) == 0)
                {
                    sample.GpuMemoryUsed = value.Used;
                    sample.GpuMemoryTotal = value.Total;
                }
            }
            catch (EntryPointNotFoundException) {}
        }

        public void ReadUsage(Sample sample)
        {
            Utilization value;
            try
            {
                if (Available && nvmlDeviceGetUtilizationRates(device, out value) == 0)
                {
                    sample.GpuUsage = value.Gpu;
                    sample.GpuMemoryUsage = value.Memory;
                }
            }
            catch (EntryPointNotFoundException) {}
        }

        public void Read(Sample sample, bool historyOnly)
        {
            if (!Available)
                return;
            sample.GpuCoreMhz = Clock(0);
            sample.GpuMemoryMhz = Clock(2);
            sample.GpuPower = Power(false);
            // Neither utilization nor VRAM is part of the history/CSV format.
            if (historyOnly)
                return;
            ReadUsage(sample);
            ReadMemory(sample);
        }

        public void Dispose()
        {
            device = IntPtr.Zero;
            if (!initialized)
                return;
            initialized = false;
            try { nvmlShutdown(); }
            catch (EntryPointNotFoundException) {}
        }
    }
}
