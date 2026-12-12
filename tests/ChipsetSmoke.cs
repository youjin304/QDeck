using System;
using System.IO.MemoryMappedFiles;
using System.Text;
using QDeck.Sampling;

internal static class ChipsetSmoke
{
    public static void Main()
    {
        var sample = new Sample();
        SensorLoop.AddZone(sample, @"ACPI\ThermalZone\TZ01_0", 28.1);
        SensorLoop.AddZone(sample, @"ACPI\ThermalZone\PCHZ_0", 0);
        if (sample.Bridge != null || sample.Zone != 28.1) throw new Exception("generic zone");
        SensorLoop.AddZone(sample, @"ACPI\ThermalZone\PCHZ_0", 52.3);
        if (sample.Bridge != 52.3 || sample.Zone != 28.1) throw new Exception("PCH zone");
        if (Chipset.Named("PCH VRM") || !Chipset.Named("Chipset") || !Chipset.Named("南桥温度"))
            throw new Exception("label");

        var reader = new Chipset();
        const int pos = 512;
        using (var map = MemoryMappedFile.CreateNew(null, 1024))
        using (var view = map.CreateViewAccessor())
        {
            view.Write(0, 0x53695748);
            view.Write(12, 100L);
            view.Write(32, pos);
            view.Write(36, 316);
            view.Write(40, 1);
            view.Write(pos, 1);
            var name = Encoding.ASCII.GetBytes("PCH Temperature");
            view.WriteArray(pos + 12, name, 0, name.Length);
            view.Write(pos + 268, (byte)'C');
            view.Write(pos + 284, 46.5);
            if (reader.ReadShared(view, 100) != 46.5 || reader.ReadShared(view, 131) != null)
                throw new Exception("shared temperature or age");
            view.Write(pos + 268, (byte)'F');
            if (reader.ReadShared(view, 101) != null) throw new Exception("unit");
            view.Write(pos + 268, (byte)'C');
            view.Write(pos + 284, Double.NaN);
            if (reader.ReadShared(view, 101) != null) throw new Exception("NaN");
            view.Write(pos + 284, 50.0);
            view.Write(40, 0xffffffffU);
            if (reader.ReadShared(view, 101) != null) throw new Exception("bad bounds");
        }
    }
}
