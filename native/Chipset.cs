using System;
using System.Diagnostics;
using System.IO.MemoryMappedFiles;
using System.Text;

namespace QDeck.Sampling
{
    // Optional CSV telemetry. Never open a driver, start HWiNFO or keep its mapping alive.
    internal sealed class Chipset
    {
        private readonly Stopwatch age = new Stopwatch();
        private double? last;
        private int lastIndex = -1;

        internal static bool Valid(double value) { return value > 0 && value < 150; }

        internal static bool Named(string name)
        {
            if (String.IsNullOrEmpty(name)) return false;
            string s = name.Trim().ToUpperInvariant();
            if (s.EndsWith(" TEMPERATURE")) s = s.Substring(0, s.Length - 12);
            else if (s.EndsWith(" TEMP")) s = s.Substring(0, s.Length - 5);
            return s == "PCH" || s == "PCH DIE" || s == "INTEL PCH" || s == "PCH_TEMP" ||
                   s == "CHIPSET" || s == "SOUTHBRIDGE" || s == "南桥" || s == "南桥温度" ||
                   s == "芯片组" || s == "芯片组温度";
        }

        public double? Read()
        {
            if (age.IsRunning && age.Elapsed.TotalSeconds < (last.HasValue ? 4 : 30)) return last;
            last = null;
            try
            {
                using (var file = MemoryMappedFile.OpenExisting(@"Global\HWiNFO_SENS_SM2", MemoryMappedFileRights.Read))
                using (var data = file.CreateViewAccessor(0, 0, MemoryMappedFileAccess.Read))
                    last = ReadShared(data, DateTimeOffset.UtcNow.ToUnixTimeSeconds());
            }
            catch (System.IO.IOException) {}
            catch (UnauthorizedAccessException) {}
            catch (System.Security.SecurityException) {}
            catch (ArgumentException) {}
            age.Restart();
            return last;
        }

        internal double? ReadShared(MemoryMappedViewAccessor data, long now)
        {
            if (data.Capacity < 44 || data.ReadUInt32(0) != 0x53695748) return null;
            long stamp = data.ReadInt64(12);
            if (stamp < now - 30 || stamp > now + 2) return null;
            long start = data.ReadUInt32(32), stride = data.ReadUInt32(36), count = data.ReadUInt32(40);
            if (start < 44 || stride < 308 || count > 8192 || start + stride * count > data.Capacity)
                return null;
            var bytes = new byte[128];
            for (int i = -1; i < count; ++i)
            {
                int index = i < 0 ? lastIndex : i;
                if (index < 0 || index >= count || (i >= 0 && i == lastIndex)) continue;
                long pos = start + stride * index;
                if (data.ReadUInt32(pos) != 1) continue; // SENSOR_TYPE_TEMP
                data.ReadArray(pos + 12, bytes, 0, 128);
                string label = Encoding.ASCII.GetString(bytes).Split('\0')[0];
                if (!Named(label)) continue;
                data.ReadArray(pos + 268, bytes, 0, 16);
                string unit = Encoding.ASCII.GetString(bytes, 0, 16).Split('\0')[0];
                if (!unit.EndsWith("C", StringComparison.Ordinal)) continue;
                double value = data.ReadDouble(pos + 284);
                if (!Valid(value)) continue;
                if (stamp != data.ReadInt64(12) || data.ReadUInt32(0) != 0x53695748) return null;
                lastIndex = index;
                return value;
            }
            lastIndex = -1;
            return null;
        }
    }
}
