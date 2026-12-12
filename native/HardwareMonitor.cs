using System;
using System.Collections.Generic;
using System.Linq;
using LibreHardwareMonitor.Hardware;

namespace QDeck.Sampling
{
    public sealed class HardwareMonitor : IDisposable
    {
        private readonly Computer computer;

        public HardwareMonitor(bool motherboard)
        {
            try { computer = Open(motherboard, true); }
            catch { computer = Open(false, false); }
        }

        private static Computer Open(bool motherboard, bool storage)
        {
            var monitor = new Computer {
                IsCpuEnabled = true, IsGpuEnabled = true,
                IsMotherboardEnabled = motherboard, IsStorageEnabled = storage
            };
            try
            {
                monitor.Open();
                return monitor;
            }
            catch
            {
                monitor.Close();
                throw;
            }
        }

        private static bool Matches(ISensor sensor, string name)
        {
            return sensor.Name.IndexOf(name, StringComparison.OrdinalIgnoreCase) >= 0;
        }

        private static IEnumerable<ISensor> Temperatures(IHardware hardware, bool deep)
        {
            var stack = new Stack<IHardware>();
            stack.Push(hardware);
            for (int count = 0; count < 64 && stack.Count > 0; count++)
            {
                var device = stack.Pop();
                if (device != hardware)
                {
                    // Only refresh the existing Super I/O provider. Do not poll embedded controllers.
                    if (hardware.HardwareType.ToString() != "Storage" &&
                        device.HardwareType.ToString() != "SuperIO") continue;
                    try { device.Update(); }
                    catch (Exception) { continue; }
                }
                foreach (var sensor in device.Sensors)
                    if (sensor.SensorType == SensorType.Temperature && sensor.Value.HasValue)
                        yield return sensor;
                if (deep)
                    foreach (var child in device.SubHardware)
                        stack.Push(child);
            }
        }

        private static double? SelectTemperature(IHardware hardware, bool cpu)
        {
            var sensors = Temperatures(hardware, false).ToArray();
            var names = cpu ? new[] { "Package", "Tctl", "Tdie", "Core Average" }
                            : new[] { "GPU Core", "Core", "Hot Spot", "GPU" };
            foreach (string name in names)
            {
                var found = sensors.FirstOrDefault(sensor => Matches(sensor, name));
                if (found != null)
                    return found.Value;
            }
            if (cpu)
            {
                var core = sensors.Where(sensor => Matches(sensor, "core")).Max(sensor => sensor.Value);
                if (core.HasValue)
                    return core;
            }
            return sensors.Length > 0 ? sensors[0].Value : null;
        }

        public Sample Read()
        {
            var sample = new Sample();
            foreach (var hardware in computer.Hardware)
            {
                try
                {
                    hardware.Update();
                    string kind = hardware.HardwareType.ToString();
                    if (kind == "Cpu")
                        sample.Cpu = SelectTemperature(hardware, true) ?? sample.Cpu;
                    else if (kind.StartsWith("Gpu", StringComparison.OrdinalIgnoreCase))
                        sample.Gpu = SelectTemperature(hardware, false) ?? sample.Gpu;
                    else if (kind == "Storage")
                        sample.Ssd = Temperatures(hardware, true).Max(sensor => sensor.Value) ?? sample.Ssd;
                    else if (kind == "Motherboard" || kind == "Controller")
                    {
                        var sensors = Temperatures(hardware, true).ToArray();
                        foreach (var sensor in sensors)
                        {
                            if (!Chipset.Valid(sensor.Value.Value)) continue;
                            if (Chipset.Named(sensor.Name))
                                sample.Bridge = sample.Bridge ?? sensor.Value;
                            else if (Matches(sensor, "system") || Matches(sensor, "board"))
                                sample.Board = sample.Board ?? sensor.Value;
                        }
                    }
                }
                catch (Exception) { continue; }
            }
            return sample;
        }

        public void Dispose() { computer.Close(); }
    }
}
