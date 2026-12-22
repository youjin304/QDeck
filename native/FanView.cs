using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace QDeck.Desktop
{
    public sealed partial class MonitorWindow
    {
        private bool fans, following;
        private FanConfig config;
        private int preset { get { return config.Mode; } }
        private Button fanPage, readOnly, follow;
        private Button[] modes;

        private void UpdateFanButtons()
        {
            if (fans && modes == null)
            {
                LoadInitialConfig();
                options = ActionButton("方案 ▾", 402, OpenOptions);
                save = ActionButton("保存", 486, SaveLocal);
                readOnly = ActionButton("只读监控", 24, delegate { following = false; SelectPage(false, true); });
                follow = ActionButton("模拟跟随", 108, delegate { following = true; SelectPage(false, true); });
                modes = new Button[DesktopStyle.Modes.Length];
                for (int i = 0; i < modes.Length; i++)
                {
                    int index = i;
                    modes[i] = ActionButton(DesktopStyle.Modes[i], WidthUnits - 382 + i*84,
                        delegate {
                            if (config.Mode != index) config.Dirty = true;
                            config.Mode = index;
                            SelectPage(false, true);
                        });
                    if (index == FanConfig.Custom) modes[i].Width = Px(106);
                    modes[i].Anchor = AnchorStyles.Top | AnchorStyles.Right;
                    modes[i].Top = Px(85);
                }
                readOnly.Top = follow.Top = Px(85);
            }
            if (modes == null) return;
            options.Visible = save.Visible = fans;
            save.Text = config.Dirty ? "保存 *" : "保存";
            readOnly.Visible = follow.Visible = fans;
            foreach (var b in modes) b.Visible = fans;
        }

        private bool IsFanSelection(Button b)
        {
            return b == (following ? follow : readOnly) || b == modes[preset];
        }

        public static double CurveSpeed(int mode, bool gpu, double temperature)
        {
            if (mode < 0 || mode >= DesktopStyle.Modes.Length)
                throw new ArgumentOutOfRangeException("mode");
            return Evaluate(FanConfig.Defaults(2*mode + (gpu ? 1 : 0)), temperature);
        }

        private static double Evaluate(System.Collections.Generic.List<Knot> curve, double temperature)
        {
            if (temperature <= curve[0].X) return curve[0].Y;
            for (int i = 1; i < curve.Count; i++)
            {
                Knot a = curve[i-1], b = curve[i];
                if (temperature <= b.X)
                    return a.Y + (b.Y-a.Y)*(temperature-a.X)/(b.X-a.X);
            }
            return curve[curve.Count-1].Y;
        }

        private void PaintFans(Graphics g, Sampling.Sample sample, int w, int h)
        {
            int width = (w-64)/2;
            PaintCurve(g, 24, width, h, false, sample.Cpu, cpuColor);
            PaintCurve(g, 40+width, width, h, true, sample.Gpu, gpuColor);
            Label(g, preset == FanConfig.Custom ? "拖动调整  ·  双击添加或精调  ·  右键删除" : "预设只读   ·   切换到自定义模式可编辑",
                  small, muted, 26, h-38, 350);
            Label(g, following ? "模拟跟随   ·   未连接 EC" : "只读监控   ·   未连接 EC",
                  small, muted, w-360, h-38, 334, 24, true);
        }

        private void PaintCurve(Graphics g, int x, int w, int h, bool gpu, double? temp, Color color)
        {
            Surface(g, x, 139, w, h-189);
            Label(g, gpu ? "GPU 风扇" : "CPU 风扇", headline, ink, x+20, 153, 165, 36);
            Label(g, Degrees(temp), normal, muted, x+w-155, 159, 134, 24, true);
            var curve = config.Points(gpu ? 1 : 0);
            string value = following && temp.HasValue ? Evaluate(curve, temp.Value).ToString("F1")+"%" : "—";
            Label(g, value, metric, color, x+20, 191, w-40, 50);
            Label(g, "目标转速  /  %", small, muted, x+20, 244, w-40);
            if (drag >= 0 && dragChip == (gpu ? 1 : 0))
            {
                Knot p = curve[drag];
                Label(g, String.Format("{0} °C  ·  {1}%", p.X, p.Y), normal, color, x+w-210, 242, 188, 24, true);
            }
            Rectangle graph = Graph(gpu ? 1 : 0);
            int left = graph.Left, right = graph.Right, top = graph.Top, bottom = graph.Bottom;
            Func<double,int> axisX = t => left+(int)Math.Round((right-left)*(t-20)/90);
            Func<double,int> axisY = v => bottom-(int)Math.Round((bottom-top)*v/100);
            using (var grid = new Pen(line))
            {
                for (int i = 0; i <= 100; i += 25)
                {
                    int y = axisY(i);
                    Label(g, i.ToString(), small, muted, x+8, y-12, 35, 24, true);
                    g.DrawLine(grid, Px(left), Px(y), Px(right), Px(y));
                }
                for (int i = 20; i <= 110; i += 15)
                    Label(g, i == 110 ? "110°C" : i.ToString(), small, muted, axisX(i)-13, bottom+9, 44);
            }
            using (var pen = new Pen(color, Px(2)))
            using (var brush = new SolidBrush(color))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                int ax = left, ay = axisY(Evaluate(curve, 20));
                foreach (Knot p in curve)
                {
                    int bx = axisX(p.X), by = axisY(p.Y);
                    g.DrawLine(pen, Px(ax), Px(ay), Px(bx), Px(by));
                    int radius = preset == FanConfig.Custom ? 5 : 3;
                    g.FillEllipse(brush, Px(bx-radius), Px(by-radius), Px(radius*2), Px(radius*2));
                    ax = bx;
                    ay = by;
                }
                g.DrawLine(pen, Px(ax), Px(ay), Px(right), Px(ay));
                if (following && temp.HasValue)
                {
                    int tx = axisX(Math.Max(20, Math.Min(110, temp.Value)));
                    int ty = axisY(Evaluate(curve, temp.Value));
                    pen.DashStyle = DashStyle.Dot;
                    g.DrawLine(pen, Px(tx), Px(bottom), Px(tx), Px(ty));
                    g.FillEllipse(brush, Px(tx-6), Px(ty-6), Px(12), Px(12));
                }
                g.SmoothingMode = SmoothingMode.None;
            }
        }
    }
}
