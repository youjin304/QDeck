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

    private static void Mouse(MonitorWindow w, string method, int x, int y)
    {
        typeof(MonitorWindow).GetMethod(method, System.Reflection.BindingFlags.Instance |
            System.Reflection.BindingFlags.NonPublic).Invoke(w, new object[] {
                new MouseEventArgs(MouseButtons.Left, 1, x, y, 0) });
    }

    [STAThread]
    private static int Main()
    {
        try
        {
            // A direct invocation must never save to the interactive user's data.
            string isolated = Path.Combine(Path.GetTempPath(), "QDeckSmoke-" + Guid.NewGuid().ToString("N"));
            Environment.SetEnvironmentVariable("APPDATA", isolated);
            Environment.SetEnvironmentVariable("LOCALAPPDATA", isolated);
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
                w.Reveal(false, true);
                Application.DoEvents();
                Snapshot(w, "fans-readonly");
                foreach (Button b in w.Controls)
                    if (b.Text == "模拟跟随" || b.Text == "游戏模式") b.PerformClick();
                Application.DoEvents();
                Snapshot(w, "fans-follow");
                foreach (Button b in w.Controls) if (b.Text == "自定义模式") b.PerformClick();
                Application.DoEvents();
                float scale;
                using (var g = w.CreateGraphics()) scale = g.DpiX / 96f;
                int width = ((int)(w.ClientSize.Width / scale)-64)/2;
                int bottom = (int)(w.ClientSize.Height / scale)-98;
                int x = (int)Math.Round((78 + (width-86)*20.0/90)*scale);
                int y = (int)Math.Round((bottom - (bottom-286)*.26)*scale);
                int delta = (int)Math.Round((bottom-286)*.1*scale);
                Mouse(w, "OnMouseDown", x, y);
                Mouse(w, "OnMouseMove", x, y-delta);
                Mouse(w, "OnMouseUp", x, y);
                Snapshot(w, "fans-custom");
                foreach (Button b in w.Controls) if (b.Text == "保存 *") b.PerformClick();
                string path = Path.Combine(Environment.GetEnvironmentVariable("APPDATA"), "QDeck", "Monitor", "config.json");
                Check(File.ReadAllText(path).Contains("[40,36]"), "Drag did not persist");
                Mouse(w, "OnMouseDown", x, y-delta);
                Mouse(w, "OnMouseMove", x, y);
                w.Capture = false;
                foreach (Button b in w.Controls) if (b.Text == "已保存") b.PerformClick();
                Check(File.ReadAllText(path).Contains("[40,36]"), "Lost capture must cancel drag");
                Check(MonitorWindow.CurveSpeed(0, false, 20) == 22, "CPU low clamp");
                Check(MonitorWindow.CurveSpeed(1, true, 48.5) == 51.5, "GPU interpolation");
                Check(MonitorWindow.CurveSpeed(2, false, 110) == 100, "CPU high clamp");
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
