using System;
using System.Collections.Generic;

namespace QDeck.Desktop
{
    internal struct Knot
    {
        public readonly double X, Y;
        public Knot(double x, double y) { X = x; Y = y; }
    }

    internal static class FanCurve
    {
        // Points are ordered by temperature. Missing readings have no target.
        internal static double? Evaluate(IList<Knot> curve, double? temperature)
        {
            if (!temperature.HasValue) return null;
            double t = temperature.Value;
            if (Double.IsNaN(t) || Double.IsInfinity(t)) return null;
            if (curve.Count == 0) return 0.0;

            // Match curve_speed even when the final temperature is repeated.
            if (t <= curve[0].X) return curve[0].Y;
            Knot last = curve[curve.Count - 1];
            if (t >= last.X) return last.Y;
            for (int i = 1; i < curve.Count; i++)
            {
                Knot a = curve[i - 1], b = curve[i];
                if (t <= b.X)
                    return a.Y + (b.Y - a.Y) * (t - a.X) / (b.X - a.X);
            }
            return last.Y;
        }
    }
}
