using System;
using System.Collections.Generic;
using System.Globalization;
using QDeck.Desktop;

internal static class FanCurveCases
{
    // Each line contains a temperature followed by zero or more X Y pairs.
    private static void Main()
    {
        var culture = CultureInfo.InvariantCulture;
        string line;
        while ((line = Console.ReadLine()) != null)
        {
            string[] fields = line.Split(' ');
            double? temp = fields[0] == "missing" ? (double?)null : Double.Parse(fields[0], culture);
            var points = new List<Knot>();
            for (int i = 1; i < fields.Length; i += 2)
                points.Add(new Knot(Double.Parse(fields[i], culture), Double.Parse(fields[i+1], culture)));
            double? target = FanCurve.Evaluate(points, temp);
            Console.WriteLine(target.HasValue ? target.Value.ToString("R", culture) : "missing");
        }
    }
}
