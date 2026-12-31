using System;
using System.Globalization;
using QDeck.Desktop;

internal static class FanCurveSmoke
{
    private static void Main()
    {
        for (int mode = 0; mode < 4; mode++)
            for (int chip = 0; chip < 2; chip++)
                for (int step = 0; step <= 240; step++)
                {
                    double target = MonitorWindow.CurveSpeed(mode, chip == 1, step / 2.0);
                    Console.WriteLine(target.ToString("R", CultureInfo.InvariantCulture));
                }
    }
}
