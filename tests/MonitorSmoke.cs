using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Windows.Forms;
using QDeck.Desktop;

// Run against the simulated executable only, never the firmware-capable host.
internal static class MonitorSmoke
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new Exception(message);
    }

    private static void Snapshot(MonitorWindow window, string name)
    {
        using (var image = new Bitmap(window.ClientSize.Width, window.ClientSize.Height))
        {
            using (var whole = new Bitmap(window.Width, window.Height))
            {
                window.DrawToBitmap(whole, new Rectangle(Point.Empty, window.Size));
                var origin = window.PointToScreen(Point.Empty);
                using (var g = Graphics.FromImage(image))
                    g.DrawImageUnscaled(whole, window.Left - origin.X, window.Top - origin.Y);
            }
            image.Save(name + ".png", System.Drawing.Imaging.ImageFormat.Png);
        }
    }

    [STAThread]
    private static int Main()
    {
        try
        {
            var assembly = typeof(MonitorWindow).Assembly;
            foreach (var name in new[] {"FirmwareReader", "SamplingHost", "HardwareMonitor"})
                Check(assembly.GetType("QDeck.Sampling." + name) == null, "Unexpected hardware code");
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var w = new MonitorWindow())
            {
                w.Start(true);
                Console.WriteLine("registered tray: " + w.HasTray);
                Check(w.HasTray || w.Visible, "Hidden without a tray");
                w.Reveal(false);
                var elapsed = Stopwatch.StartNew();
                bool hidden = false, restored = false;
                while (w.SampleCount < 6 && elapsed.Elapsed.TotalSeconds < 36)
                {
                    Application.DoEvents();
                    if (!hidden && w.SampleCount == 1)
                    {
                        w.WindowState = FormWindowState.Minimized;
                        if (!w.HasTray) Check(w.Visible, "Lost window on taskbar");
                        hidden = true;
                    }
                    if (hidden && !restored && w.SampleCount >= 2)
                    {
                        w.Reveal(false);
                        Check(w.Visible && w.WindowState != FormWindowState.Minimized, "Restore failed");
                        restored = true;
                    }
                    System.Threading.Thread.Sleep(25);
                }
                Check(restored && w.SampleCount >= 6, "Missing samples");
                Check(elapsed.Elapsed.TotalSeconds >= 25, "Poll interval too short");
                Snapshot(w, "overview");
                w.ToggleTheme();
                w.Reveal(true);
                Application.DoEvents();
                Snapshot(w, "history");
                w.ClientSize = new Size(770, 520);
                w.Reveal(false);
                Application.DoEvents();
                Snapshot(w, "compact");
                w.SaveCsv("history.csv");
                Check(File.ReadAllLines("history.csv").Length == w.SampleCount + 1, "CSV row count");
                Console.WriteLine("frames: " + w.SampleCount + ", seconds: " + elapsed.Elapsed.TotalSeconds);
                w.Close();
            }
            return 0;
        }
        catch (Exception ex) { Console.Error.WriteLine(ex); return 1; }
    }
}
