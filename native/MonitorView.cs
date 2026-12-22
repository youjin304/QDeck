using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace QDeck.Desktop
{
    public sealed partial class MonitorWindow
    {
        private bool history, dark;
        private float scale;
        private Font normal, small, headline, metric, number;
        private Button overview, timeline, theme, export;
        private Color ink, muted, accent, surface, ground, line, cpuColor, gpuColor;
        private int Px(float n) { return (int)Math.Round(n * scale); }
        private int WidthUnits { get { return (int)(ClientSize.Width / scale); } }
        private int HeightUnits { get { return (int)(ClientSize.Height / scale); } }

        private Rectangle compactBounds;

        protected override bool ProcessCmdKey(ref Message message, Keys keys)
        {
            if (fans && keys == (Keys.Control | Keys.S) && drag < 0)
            {
                SaveLocal();
                return true;
            }
            if (drag >= 0 && (keys == Keys.Escape || keys == Keys.F11))
            {
                Capture = false;
                return true;
            }
            bool full = FormBorderStyle == FormBorderStyle.None;
            if (keys != Keys.F11 && !(full && keys == Keys.Escape))
                return base.ProcessCmdKey(ref message, keys);
            if (full)
            {
                FormBorderStyle = FormBorderStyle.FixedSingle;
                Bounds = compactBounds;
            }
            else
            {
                compactBounds = Bounds;
                var screen = Screen.FromControl(this);
                FormBorderStyle = FormBorderStyle.None;
                Bounds = screen.Bounds;
            }
            return true;
        }

        private void BuildView()
        {
            using (Graphics g = CreateGraphics()) scale = g.DpiX / 96f;
            AutoScaleMode = AutoScaleMode.None;
            // Paint each opaque section once, with no full-window backing bitmap.
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.Opaque, true);
            ResizeRedraw = true;
            normal = new Font("Microsoft YaHei UI", 10f);
            small = new Font("Microsoft YaHei UI", 9f);
            headline = new Font("Microsoft YaHei UI", 15f, FontStyle.Bold);
            metric = new Font("Segoe UI", 24f, FontStyle.Bold);
            number = new Font("Consolas", 10.5f);
            ClientSize = new Size(Px(974), Px(580));
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            var area = Screen.FromControl(this).WorkingArea;
            Size = new Size(Math.Min(Width, area.Width), Math.Min(Height, area.Height));
            overview = ActionButton(DesktopStyle.Overview, 138, delegate { SelectPage(false); });
            fanPage = ActionButton(DesktopStyle.Fans, 220, delegate { SelectPage(false, true); });
            timeline = ActionButton(DesktopStyle.History, 302, delegate { SelectPage(true); });
            theme = ActionButton("深色", WidthUnits - 100, delegate { ToggleTheme(); });
            theme.Anchor = AnchorStyles.Top | AnchorStyles.Right;
        }

        private Button ActionButton(string text, int x, Action action)
        {
            var button = new Button {
                Text = text, Bounds = new Rectangle(Px(x), Px(15), Px(78), Px(34)),
                Font = normal, FlatStyle = FlatStyle.Flat, Cursor = Cursors.Hand
            };
            button.FlatAppearance.BorderSize = 0;
            button.Click += delegate { action(); };
            Controls.Add(button);
            return button;
        }

        public void ToggleTheme()
        {
            dark = !dark;
            theme.Text = dark ? "浅色" : "深色";
            SelectPage(history, fans);
        }

        private void SelectPage(bool showHistory, bool showFans = false)
        {
            if (drag >= 0) Capture = false;
            history = showHistory;
            fans = showFans && !history;
            UpdateFanButtons();
            overviewVisible = Visible && !history && !fans && WindowState != FormWindowState.Minimized;
            ground = DesktopStyle.Bg(dark);
            surface = DesktopStyle.Card(dark);
            ink = DesktopStyle.Text(dark);
            muted = DesktopStyle.Muted(dark);
            accent = DesktopStyle.Accent(dark);
            line = DesktopStyle.Line(dark);
            cpuColor = DesktopStyle.Cpu(dark);
            gpuColor = DesktopStyle.Gpu(dark);
            BackColor = ground;
            if (history && export == null)
            {
                export = ActionButton("导出 CSV", WidthUnits - 192, delegate { Export(); });
                export.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            }
            foreach (Button button in Controls)
            {
                bool selected = button == (history ? timeline : fans ? fanPage : overview)
                    || (fans && IsFanSelection(button));
                button.BackColor = selected ? accent : surface;
                button.ForeColor = selected ? DesktopStyle.OnAccent(dark) : ink;
                button.FlatAppearance.MouseOverBackColor = selected ? accent : line;
            }
            if (export != null) export.Visible = history;
            Invalidate();
        }

        private void DisposeView()
        {
            foreach (var font in new[] { normal, small, headline, metric, number }) font.Dispose();
        }

        private void RefreshValues()
        {
            // A single paint region avoids expensive GDI+ drawing through a complex clip.
            Invalidate(new Rectangle(0, Px(75), ClientSize.Width, ClientSize.Height - Px(75)));
        }

        private void Surface(Graphics g, int x, int y, int width, int height)
        {
            // Use fast solid fills for the center, smoothing only the corners.
            using (var fill = new SolidBrush(surface))
            {
                g.FillRectangle(fill, Px(x), Px(y+14), Px(x+width)-Px(x), Px(y+height-14)-Px(y+14));
                g.FillRectangle(fill, Px(x+14), Px(y), Px(x+width-14)-Px(x+14), Px(14));
                g.FillRectangle(fill, Px(x+14), Px(y+height-14), Px(x+width-14)-Px(x+14), Px(14));
                g.SmoothingMode = SmoothingMode.AntiAlias;
                int d = Px(28);
                foreach (int a in new int[] {Px(x), Px(x+width)-d})
                    foreach (int b in new int[] {Px(y), Px(y+height)-d})
                        g.FillEllipse(fill, a, b, d, d);
                g.SmoothingMode = SmoothingMode.None;
            }
        }

        private void Label(Graphics g, string text, Font font, Color color, int x, int y, int width,
                           int height = 24, bool right = false)
        {
            TextRenderer.DrawText(g, text, font, new Rectangle(Px(x), Px(y), Px(width), Px(height)), color,
                TextFormatFlags.NoPadding | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix |
                TextFormatFlags.EndEllipsis | TextFormatFlags.SingleLine |
                (right ? TextFormatFlags.Right : TextFormatFlags.Left));
        }

        private void Box(Graphics g, int x, int y, int width, int height, Color color, int radius = 14)
        {
            int d = Px(2 * radius);
            using (var path = new GraphicsPath())
            using (var brush = new SolidBrush(color))
            {
                path.AddArc(Px(x), Px(y), d, d, 180, 90);
                path.AddArc(Px(x + width) - d, Px(y), d, d, 270, 90);
                path.AddArc(Px(x + width) - d, Px(y + height) - d, d, d, 0, 90);
                path.AddArc(Px(x), Px(y + height) - d, d, d, 90, 90);
                path.CloseFigure();
                g.FillPath(brush, path);
            }
        }

        private static string Degrees(double? v)
        {
            return v.HasValue ? v.Value.ToString("F1") + " °C" : "—";
        }

        private void Temperature(Graphics g, int x, int w, string name, Color color, double? temp,
                                 double? frequency, double? power)
        {
            Surface(g, x, 135, w, 148);
            Label(g, name, normal, ink, x+20, 150, w-40);
            Label(g, Degrees(temp), metric, color, x+20, 176, w-40, 52);
            if (!frequency.HasValue && !power.HasValue)
            {
                Label(g, "频率和功耗暂无读数", small, muted, x+20, 241, w-40);
                return;
            }
            string clock = frequency.HasValue ? frequency + " MHz" : "— MHz";
            string watts = power.HasValue ? power.Value.ToString("F1") + " W" : "— W";
            Label(g, clock + "   " + watts, number, muted, x+20, 241, w-40);
        }

        private void MemoryBar(Graphics g, int x, int y, int w, string name, double? used, double? total, Color color)
        {
            Label(g, name, normal, ink, x, y, 48);
            bool valid = used.HasValue && total > 0;
            string value = valid ? string.Format("{0:F1} / {1:F1} GiB", used, total) : "—";
            Label(g, value, number, muted, x+48, y, w-48, 24, true);
            Box(g, x, y+33, w, 6, line, 3);
            if (valid && used > 0)
                Box(g, x, y+33, Math.Max(6, (int)(w*Math.Min(1, used.Value/total.Value))), 6, color, 3);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            if (overview == null) return;
            var g = e.Graphics;
            g.SmoothingMode = SmoothingMode.None;
            int w = WidthUnits, h = HeightUnits;
            using (var background = new SolidBrush(ground))
                g.FillRectangle(background, e.ClipRectangle);
            if (e.ClipRectangle.Top < Px(64))
            {
                using (var brush = new SolidBrush(surface)) g.FillRectangle(brush, 0, 0, ClientSize.Width, Px(64));
                Label(g, "QDeck", headline, ink, 26, 11, 106, 42);
                if (!fans || w > 870) Label(g, "模拟模式", normal, accent, w-304, 20, 94, 24, true);
            }
            var data = current == null || failed ? new Sampling.Sample() : current.Data;
            if (fans)
            {
                PaintFans(g, data, w, h);
                return;
            }
            Label(g, history ? "温控历史" : "温控概览", headline, ink, 26, 78, 230, 42);
            string battery = data.Battery.HasValue ? data.Battery + "%" : "";
            if (data.Ac.HasValue) battery += data.Ac == 1 ? "  已接电源" : "  电池供电";
            Label(g, history ? "最多保留 40 分钟" : battery, normal, muted, w-254, 86, 228, 26, true);
            if (!history)
            {
                int column = (w-76)/3, x = 24 + (column+14)*2;
                Temperature(g, 24, column, "CPU", cpuColor, data.Cpu, data.CpuMhz, data.CpuPower);
                Temperature(g, 38+column, column, "GPU", gpuColor, data.Gpu, data.GpuCoreMhz, data.GpuPower);
                Surface(g, x, 135, w-24-x, 148);
                int bar = w-64-x;
                MemoryBar(g, x+20, 155, bar, "内存", data.RamUsed, data.RamTotal, accent);
                MemoryBar(g, x+20, 219, bar, "显存", data.GpuMemoryUsed / 1073741824.0,
                          data.GpuMemoryTotal / 1073741824.0, gpuColor);
            }
            Plot(g, history ? 135 : 298, w, h-50);
            Label(g, failed ? "采样失败，等待重试" : "模拟温度   ·   每 5 秒采样   ·   未连接 EC",
                  small, muted, 26, h-38, 365);
            string stamp = current == null ? "等待首个样本" : string.Format("{0} 个样本   ·   {1:HH:mm:ss}", readings.Count, current.Time);
            Label(g, stamp, small, muted, w-340, h-38, 314, 24, true);
        }

        private void Plot(Graphics g, int top, int w, int bottom)
        {
            Surface(g, 24, top, w-48, bottom-top);
            int left = 90, right = w-56, y0 = top+57, y1 = bottom-37;
            Label(g, "温度趋势  /  °C", normal, ink, 44, top+14, 170);
            if (history && current != null)
            {
                double cpuMax = 0, gpuMax = 0;
                foreach (var row in readings)
                {
                    cpuMax = Math.Max(cpuMax, row.Data.Cpu.GetValueOrDefault());
                    gpuMax = Math.Max(gpuMax, row.Data.Gpu.GetValueOrDefault());
                }
                Label(g, string.Format("峰值   CPU  {0:F1} °C     GPU  {1:F1} °C", cpuMax, gpuMax),
                      small, muted, 190, top+14, w-410);
            }
            Box(g, right-146, top+22, 16, 6, cpuColor, 3);
            Box(g, right-64, top+22, 16, 6, gpuColor, 3);
            Label(g, "CPU", normal, ink, right-123, top+13, 48);
            Label(g, "GPU", normal, ink, right-41, top+13, 48);
            using (var pen = new Pen(line, scale))
            {
                for (int i = 0; i <= 4; i++)
                {
                    int y = y0 + i*(y1-y0)/4;
                    g.DrawLine(pen, Px(left), Px(y), Px(right), Px(y));
                    Label(g, (100-25*i).ToString(), number, muted, 34, y-12, 42, 24, true);
                }
            }
            if (current == null) return;
            int limit = history ? 2400 : 300;
            double duration = Math.Min(limit, Math.Max(30, (current.Time - readings.Peek().Time).TotalSeconds));
            DateTime start = current.Time.AddSeconds(-duration);
            for (int i = 0; i <= 4; i++)
            {
                int x = left + i*(right-left)/4;
                Label(g, start.AddSeconds(duration*i/4).ToString("HH:mm:ss"), number, muted, x-32, y1+5, 72);
            }
            g.SmoothingMode = SmoothingMode.AntiAlias;
            DrawSeries(g, left, right, y0, y1, start, duration, true);
            DrawSeries(g, left, right, y0, y1, start, duration, false);
        }

        private void DrawSeries(Graphics g, int left, int right, int y0, int y1, DateTime start,
                                double duration, bool cpu)
        {
            Color color = cpu ? cpuColor : gpuColor;
            Point? previous = null;
            double last = -1;
            using (var pen = new Pen(color, 2*scale))
            using (var brush = new SolidBrush(color))
            {
                foreach (var row in readings)
                {
                    double seconds = (row.Time-start).TotalSeconds;
                    if (seconds < 0 || seconds > duration) continue;
                    double? value = cpu ? row.Data.Cpu : row.Data.Gpu;
                    if (!value.HasValue) { previous = null; continue; }
                    var p = new Point(Px(left+(float)(seconds/duration)*(right-left)),
                                      Px(y1-(float)value.Value*(y1-y0)/100));
                    if (previous.HasValue && seconds-last <= 10 && seconds >= last)
                        g.DrawLine(pen, previous.Value, p);
                    last = seconds;
                    previous = p;
                }
                if (previous.HasValue)
                    g.FillEllipse(brush, previous.Value.X-Px(4), previous.Value.Y-Px(4), Px(8), Px(8));
            }
        }
    }
}
