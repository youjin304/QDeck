using System;
using System.Linq;
using System.Runtime.InteropServices;

namespace QDeck.Sampling
{
    public sealed class CpuMetrics : IDisposable
    {
        [StructLayout(LayoutKind.Sequential)]
        private struct Processor
        {
            public uint Number, MaxMhz, CurrentMhz, Limit, MaxIdle, CurrentIdle;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct CounterValue
        {
            public uint Status;
            public double Value;
        }

        [DllImport("kernel32.dll")]
        private static extern uint GetActiveProcessorCount(ushort group);
        [DllImport("powrprof.dll")]
        private static extern int CallNtPowerInformation(int level, IntPtr input, int length,
            [Out] Processor[] processors, int bytes);
        [DllImport("pdh.dll", CharSet = CharSet.Unicode)]
        private static extern int PdhOpenQueryW(string source, IntPtr user, out IntPtr query);
        [DllImport("pdh.dll", CharSet = CharSet.Unicode)]
        private static extern int PdhAddEnglishCounterW(IntPtr query, string path, IntPtr user, out IntPtr counter);
        [DllImport("pdh.dll", CharSet = CharSet.Unicode)]
        private static extern int PdhExpandWildCardPathW(string source, string wildcard, [Out] char[] buffer,
            ref uint length, int flags);
        [DllImport("pdh.dll")]
        private static extern int PdhCollectQueryData(IntPtr query);
        [DllImport("pdh.dll")]
        private static extern int PdhGetFormattedCounterValue(IntPtr counter, uint format, IntPtr type,
            out CounterValue value);
        [DllImport("pdh.dll")]
        private static extern int PdhCloseQuery(IntPtr query);

        private IntPtr query, performance, power;
        private Processor[] processors;
        private int? nominalMhz;
        private int? last;
        private double cap;
        private int spikes;

        public CpuMetrics()
        {
            if (PdhOpenQueryW(null, IntPtr.Zero, out query) != 0)
                return;
            performance = AddCounter(@"\Processor Information(_Total)\% Processor Performance");
            power = AddCounter(PowerPath());
            PdhCollectQueryData(query);
        }

        private IntPtr AddCounter(string path)
        {
            IntPtr counter;
            return path != null && PdhAddEnglishCounterW(query, path, IntPtr.Zero, out counter) == 0
                ? counter : IntPtr.Zero;
        }

        private static string PowerPath()
        {
            const string wildcard = @"\Energy Meter(*)\Power";
            uint size = 0;
            PdhExpandWildCardPathW(null, wildcard, null, ref size, 0);
            if (size == 0 || size > 1048576)
                return null;
            var buffer = new char[size];
            if (PdhExpandWildCardPathW(null, wildcard, buffer, ref size, 0) != 0)
                return null;
            var paths = new string(buffer).Split('\0');
            return paths.FirstOrDefault(path => path.IndexOf("_PKG", StringComparison.OrdinalIgnoreCase) >= 0)
                ?? paths.FirstOrDefault(path => path.IndexOf("_TOTAL", StringComparison.OrdinalIgnoreCase) >= 0);
        }

        private static double? ReadCounter(IntPtr counter)
        {
            CounterValue result;
            if (counter == IntPtr.Zero || PdhGetFormattedCounterValue(counter, 0x200, IntPtr.Zero, out result) != 0
                || result.Status > 1 || double.IsNaN(result.Value))
                return null;
            return result.Value;
        }

        private int? Nominal()
        {
            uint count = GetActiveProcessorCount(ushort.MaxValue);
            if (count == 0 || count > 1024)
                return null;
            if (processors == null || processors.Length != count)
                processors = new Processor[count];
            if (CallNtPowerInformation(11, IntPtr.Zero, 0, processors,
                processors.Length * Marshal.SizeOf(typeof(Processor))) != 0)
                return null;
            uint maximum = processors.Max(item => item.MaxMhz);
            return maximum > 0 ? (int?)maximum : null;
        }

        private int? Frequency(int? nominal, double? percent)
        {
            if (!nominal.HasValue || !percent.HasValue || percent < 5 || percent > 400)
                return null;
            double mhz = nominal.Value * percent.Value / 100;
            if (cap == 0)
                cap = Math.Min(6000, nominal.Value * 2.2);
            if (mhz < 200 || mhz > 8000)
            {
                spikes = 0;
                return last;
            }
            if (mhz > cap)
            {
                if (++spikes < 5)
                    return last;
                cap = Math.Min(8000, mhz * 1.05);
            }
            spikes = 0;
            last = (int)Math.Round(mhz);
            return last;
        }

        public void Read(Sample sample)
        {
            if (!nominalMhz.HasValue)
                nominalMhz = Nominal();
            sample.CpuMaxMhz = nominalMhz;
            if (query == IntPtr.Zero || (performance == IntPtr.Zero && power == IntPtr.Zero)
                || PdhCollectQueryData(query) != 0)
                return;
            sample.CpuMhz = Frequency(sample.CpuMaxMhz, ReadCounter(performance));
            double? watts = ReadCounter(power) / 1000;
            if (watts >= 0 && watts <= 300)
                sample.CpuPower = Math.Round(watts.Value, 1);
        }

        public void Dispose()
        {
            if (query != IntPtr.Zero)
                PdhCloseQuery(query);
            query = IntPtr.Zero;
        }
    }
}
