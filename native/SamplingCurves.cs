using System;
using System.Globalization;
using QDeck.Desktop;

namespace QDeck.Sampling
{
    // First use or edit carries @revision:cpu.gpu. Later frames reference that
    // exact revision. Cache parsed points only, never temperatures or targets.
    internal sealed class SamplingCurves
    {
        private long revision;
        private string tag;
        private Knot[] cpu, gpu;

        private static Knot[] Parse(string encoded)
        {
            // Each knot is two little-endian IEEE 754 doubles. Cleaned user
            // curves span 20..110 C with at least 0.5 C between points.
            if (encoded.Length > 5464) throw new FormatException();
            byte[] bytes = Convert.FromBase64String(encoded);
            if (bytes.Length == 0 || bytes.Length % 16 != 0 || bytes.Length > 256 * 16)
                throw new FormatException();
            var points = new Knot[bytes.Length / 16];
            for (int i = 0; i < points.Length; ++i)
            {
                double x = BitConverter.ToDouble(bytes, 16 * i);
                double y = BitConverter.ToDouble(bytes, 16 * i + 8);
                if (!(x >= 20 && x <= 110 && y >= 0 && y <= 100) ||
                    (i > 0 && x < points[i - 1].X))
                    throw new FormatException();
                points[i] = new Knot(x, y);
            }
            return points;
        }

        internal string Evaluate(string request, Sample frame)
        {
            if (request != tag)
            {
                int colon = request.IndexOf(':');
                int split = request.IndexOf('.');
                long next;
                if (colon < 2 || split <= colon || request[0] != '@' ||
                    !long.TryParse(request.Substring(1, colon - 1), NumberStyles.None,
                                   CultureInfo.InvariantCulture, out next) || next <= revision)
                    throw new FormatException();
                // Validate both arrays before replacing either side.
                var nextCpu = Parse(request.Substring(colon + 1, split - colon - 1));
                var nextGpu = Parse(request.Substring(split + 1));
                cpu = nextCpu;
                gpu = nextGpu;
                revision = next;
                tag = request.Substring(0, colon);
            }
            double? first = FanCurve.Evaluate(cpu, frame.Cpu);
            double? second = FanCurve.Evaluate(gpu, frame.Gpu);
            if (!first.HasValue || !second.HasValue) return "- - " + tag;
            return first.Value.ToString("G17", CultureInfo.InvariantCulture) + " " +
                   second.Value.ToString("G17", CultureInfo.InvariantCulture) + " " + tag;
        }
    }
}
