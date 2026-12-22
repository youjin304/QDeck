using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using QDeck.Sampling;

[assembly: AssemblyTitle("QDeck 温控监控 · 模拟版")]
[assembly: AssemblyVersion("5.36.5.0")]

namespace QDeck.Desktop
{
    internal static class Program
    {
        [DllImport("user32.dll")] private static extern bool SetProcessDPIAware();

        [STAThread]
        private static int Main(string[] args)
        {
            bool tray = false;
            foreach (var arg in args)
            {
                if (arg == "--tray") tray = true;
                else if (arg != "--sim") return 2;
            }
            SetProcessDPIAware();
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var window = new MonitorWindow())
            {
                window.Start(tray);
                Application.Run();
            }
            return 0;
        }
    }

    internal sealed class Reading
    {
        public DateTime Time;
        public Sample Data;
    }

    public sealed partial class MonitorWindow : Form
    {
        private const int Interval = 5000;
        private const int Capacity = 40 * 60000 / Interval;
        private readonly Queue<Reading> readings = new Queue<Reading>(Capacity);
        private readonly ManualResetEvent stop = new ManualResetEvent(false);
        private ContextMenuStrip menu;
        private Thread sampler;
        private StartupTray tray;
        private volatile bool overviewVisible;
        private bool closing, failed;
        private Reading current;
        public int SampleCount { get { return readings.Count; } }
        public bool HasTray { get { return tray != null && tray.Visible; } }

        public MonitorWindow()
        {
            Text = "QDeck 5.36.5  ·  温控监控  ·  模拟版";
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            StartPosition = FormStartPosition.CenterScreen;
        }

        private void ShowMenu()
        {
            if (menu == null) menu = CreateMenu();
            menu.Show(Cursor.Position);
        }

        private ContextMenuStrip CreateMenu()
        {
            var menu = new ContextMenuStrip();
            menu.Items.Add("温控概览", null, delegate { Reveal(false); });
            menu.Items.Add("风扇曲线", null, delegate { Reveal(false, true); });
            menu.Items.Add("温控历史", null, delegate { Reveal(true); });
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("退出", null, delegate { Close(); });
            return menu;
        }

        public void Start(bool startHidden)
        {
            if (sampler != null) throw new InvalidOperationException();
            // Create the message target before either background thread starts.
            IntPtr handle = Handle;
            tray = new StartupTray(null, TrayAction, Icon.Handle);
            if (!HasTray || !startHidden) Reveal(false);
            sampler = new Thread(Collect) { Name = "QDeck monitor", IsBackground = true };
            sampler.Start();
        }

        private void Post(Action action)
        {
            try { BeginInvoke(action); }
            catch (InvalidOperationException) { /* Window was closed while the worker finished. */ }
        }

        private void TrayAction(string action)
        {
            Post(delegate {
                if (closing) return;
                if (action == "menu") ShowMenu();
                else if (Visible && WindowState != FormWindowState.Minimized && HasTray) Hide();
                else Reveal(history, fans);
            });
        }

        public void Reveal(bool showHistory, bool showFans = false)
        {
            if (overview == null) BuildView();
            SelectPage(showHistory, showFans);
            Show();
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            Activate();
        }

        protected override void OnResize(EventArgs args)
        {
            base.OnResize(args);
            if (WindowState == FormWindowState.Minimized && HasTray) Hide();
            overviewVisible = Visible && !history && !fans && WindowState != FormWindowState.Minimized;
        }

        protected override void OnVisibleChanged(EventArgs args)
        {
            base.OnVisibleChanged(args);
            overviewVisible = Visible && !history && !fans && WindowState != FormWindowState.Minimized;
        }

        private void Collect()
        {
            var thermal = new Simulator();
            using (var loop = new SensorLoop())
            {
                while (!stop.WaitOne(0))
                {
                    try
                    {
                        // Same simulator and system metrics as the regular --sim host.
                        var temperatures = thermal.Read();
                        var sample = loop.Collect(true, !overviewVisible);
                        sample.Cpu = temperatures.Cpu;
                        sample.Gpu = temperatures.Gpu;
                        var reading = new Reading { Time = DateTime.Now, Data = sample };
                        Post(delegate { Publish(reading); });
                    }
                    catch (Exception)
                    {
                        Post(delegate { failed = true; if (Visible) Invalidate(); });
                    }
                    if (stop.WaitOne(Interval)) break;
                }
            }
        }

        private void Publish(Reading reading)
        {
            if (closing) return;
            failed = false;
            current = reading;
            if (readings.Count == Capacity) readings.Dequeue();
            readings.Enqueue(reading);
            if (Visible && WindowState != FormWindowState.Minimized) RefreshValues();
        }

        private void Export()
        {
            using (var dialog = new SaveFileDialog {
                FileName = "QDeck-Sim-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".csv",
                Filter = "CSV 文件|*.csv", DefaultExt = "csv" })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                try { SaveCsv(dialog.FileName); }
                catch (Exception e) { MessageBox.Show(this, e.Message, "导出失败"); }
            }
        }

        public void SaveCsv(string path)
        {
            using (var output = new StreamWriter(path, false, new UTF8Encoding(true)))
            {
                output.WriteLine("时间,模拟 CPU (°C),模拟 GPU (°C),CPU (MHz),CPU (W),GPU (MHz),显存 (MHz),GPU (W),内存 (GiB),电量 (%)");
                foreach (var row in readings)
                {
                    var d = row.Data;
                    output.WriteLine(string.Format(CultureInfo.InvariantCulture,
                        "{0:yyyy-MM-dd HH:mm:ss},{1:F1},{2:F1},{3},{4:F1},{5},{6},{7:F1},{8:F2},{9}",
                        row.Time, d.Cpu, d.Gpu, d.CpuMhz, d.CpuPower, d.GpuCoreMhz, d.GpuMemoryMhz,
                        d.GpuPower, d.RamUsed, d.Battery));
                }
            }
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            closing = true;
            stop.Set();
            base.OnFormClosed(e);
            Application.ExitThread();
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing && !IsDisposed)
            {
                closing = true;
                stop.Set();
                if (tray != null) tray.Dispose();
                if (sampler == null || sampler.Join(2000)) stop.Dispose();
                if (menu != null) menu.Dispose();
                if (overview != null) DisposeView();
                if (Icon != null) Icon.Dispose();
            }
            base.Dispose(disposing);
        }
    }
}
