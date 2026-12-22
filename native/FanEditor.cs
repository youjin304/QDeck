using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace QDeck.Desktop
{
    public sealed partial class MonitorWindow
    {
        private Button options, save;
        private int drag = -1, dragChip;
        private Knot startPoint;
        private Point origin;
        private string sourcePath;
        private bool loadFailed;

        private void Error(Exception ex)
        {
            MessageBox.Show(this, ex.Message, "风扇配置", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
        private bool Confirm(string message)
        {
            return MessageBox.Show(this, message, "风扇配置", MessageBoxButtons.YesNo,
                MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
        }
        private void LoadInitialConfig()
        {
            try
            {
                sourcePath = File.Exists(FanConfig.Local) ? FanConfig.Local : FanConfig.Original();
                config = FanConfig.Read(sourcePath);
            }
            catch (Exception ex)
            {
                loadFailed = true;
                config = FanConfig.Read(null);
                Error(new InvalidDataException("配置读取失败，已使用默认曲线。\n" + ex.Message));
            }
        }
        private bool Store()
        {
            if (loadFailed && !Confirm("原配置读取失败。仍将当前设置保存到模拟版副本？")) return false;
            try
            {
                config.Write(FanConfig.Local);
                loadFailed = false;
                config.Dirty = false;
                save.Text = "已保存";
                return true;
            }
            catch (Exception ex) { Error(ex); return false; }
        }
        private void SaveLocal() { Store(); }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (drag >= 0) Capture = false;
            if (config != null && config.Dirty && e.CloseReason == CloseReason.UserClosing)
            {
                var choice = MessageBox.Show(this, "将修改保存到 C# 模拟版副本？原版配置保持不变。",
                    "风扇配置", MessageBoxButtons.YesNoCancel, MessageBoxIcon.Question);
                e.Cancel = choice == DialogResult.Cancel || (choice == DialogResult.Yes && !Store());
            }
            base.OnFormClosing(e);
        }

        private void ImportConfig()
        {
            using (var dialog = new OpenFileDialog { Filter = "QDeck 配置|*.json;*.bak", Title = "读取配置副本" })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                var loaded = FanConfig.Read(dialog.FileName);
                if (config.Dirty && !Confirm("放弃当前未保存的编辑，读取所选配置？")) return;
                config = loaded;
                sourcePath = dialog.FileName;
                config.Dirty = true;
                following = false;
            }
        }
        private void ExportConfig()
        {
            using (var dialog = new SaveFileDialog { Filter = "QDeck 配置|*.json", FileName = "QDeck-custom.json", OverwritePrompt = false,
                    Title = "导出完整配置副本（包含原版其他设置，请勿公开分享）" })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                string path = dialog.FileName;
                if (new[] { sourcePath, FanConfig.Local, FanConfig.Original() }.Any(file =>
                        file != null && String.Equals(Path.GetFullPath(file), Path.GetFullPath(path),
                            StringComparison.OrdinalIgnoreCase)))
                    throw new IOException("请选择新的文件名，避免覆盖已加载的配置。");
                if (File.Exists(path))
                    throw new IOException("请为配置副本选择尚不存在的文件名。");
                config.Write(path);
            }
        }

        private Form Editor(string title, int height)
        {
            var form = new Form { Text = title, Font = normal, StartPosition = FormStartPosition.CenterParent,
                FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false,
                ShowInTaskbar = false, ClientSize = new Size(Px(332), Px(height)), BackColor = ground, ForeColor = ink };
            var ok = new Button { Text = "确定", DialogResult = DialogResult.OK,
                Bounds = new Rectangle(Px(146), Px(height-48), Px(80), Px(32)), BackColor = surface };
            var cancel = new Button { Text = "取消", DialogResult = DialogResult.Cancel,
                Bounds = new Rectangle(Px(234), Px(height-48), Px(80), Px(32)), BackColor = surface };
            form.Controls.AddRange(new Control[] { ok, cancel });
            form.AcceptButton = ok;
            form.CancelButton = cancel;
            return form;
        }
        private void NameProfile(int index, bool copy)
        {
            using (var form = Editor(index < 0 ? "将当前双风扇曲线存为方案" : copy ? "复制方案" : "重命名方案", 116))
            {
                var name = new TextBox { MaxLength = 24, AccessibleName = "方案名称",
                    Text = index < 0 ? "" : (string)config.Profiles[index]["name"] + (copy ? " 副本" : ""),
                    Bounds = new Rectangle(Px(18), Px(20), Px(296), Px(30)), TabIndex = 0 };
                form.Controls.Add(name);
                form.ActiveControl = name;
                name.SelectAll();
                if (form.ShowDialog(this) != DialogResult.OK) return;
                string text = FanConfig.ShortName(name.Text.Trim());
                if (text.Length == 0) throw new InvalidOperationException("请输入方案名称。");
                if (index < 0) config.SaveProfile(text);
                else
                {
                    if (copy)
                    {
                        config.Profiles.Add(new System.Collections.Generic.Dictionary<string,object>(config.Profiles[index]));
                        index = config.Profiles.Count-1;
                    }
                    config.Profiles[index]["name"] = text;
                    config.Selected = index;
                    config.Dirty = true;
                }
            }
        }
        private void Command(ToolStripItemCollection items, string title, Action run)
        {
            items.Add(title, null, delegate {
                try { run(); SelectPage(false, true); }
                catch (Exception ex) { Error(ex); }
            });
        }
        private void OpenOptions()
        {
            var popup = new ContextMenuStrip { Font = normal };
            popup.Closed += delegate { BeginInvoke((Action)popup.Dispose); };
            var items = popup.Items;
            if (preset == FanConfig.Custom)
            {
                Command(items, "新建方案…", delegate { NameProfile(-1, false); });
                Command(items, "复制 CPU 曲线到 GPU", delegate { config.Replace(1, config.Points(0)); });
                Command(items, "恢复自定义默认曲线", delegate {
                    if (!Confirm("重置 CPU 和 GPU 曲线？已保存的方案会保留。")) return;
                    for (int chip = 0; chip < 2; chip++) config.Replace(chip, FanConfig.Defaults(6+chip));
                });
            }
            else Command(items, "复制当前预设到自定义模式", delegate {
                if (!Confirm("用当前预设替换自定义曲线？")) return;
                var cpu = config.Points(0);
                var gpu = config.Points(1);
                config.Mode = FanConfig.Custom;
                config.Replace(0, cpu);
                config.Replace(1, gpu);
            });
            items.Add(new ToolStripSeparator());
            if (config.Profiles.Count == 0) items.Add("暂无已保存方案").Enabled = false;
            for (int i = 0; i < config.Profiles.Count; i++)
            {
                int index = i;
                string name = (string)config.Profiles[i]["name"];
                var entry = new ToolStripMenuItem(name.Replace("&", "&&")) { Checked = config.Matches(i) };
                items.Add(entry);
                var sub = entry.DropDownItems;
                Command(sub, "应用到自定义模式", delegate {
                    if (!config.Dirty || Confirm("用所选方案替换当前未保存的自定义曲线？")) config.Apply(index);
                });
                if (preset == FanConfig.Custom)
                    Command(sub, "用当前曲线更新", delegate {
                        if (Confirm("覆盖方案「"+name+"」的两条曲线？")) config.SaveProfile(name, index);
                    });
                Command(sub, "重命名…", delegate { NameProfile(index, false); });
                Command(sub, "复制…", delegate { NameProfile(index, true); });
                Command(sub, "删除", delegate {
                    if (!Confirm("删除方案「"+name+"」？")) return;
                    config.Profiles.RemoveAt(index);
                    config.Selected = Math.Max(0, Math.Min(config.Profiles.Count-1,
                        config.Selected > index ? config.Selected-1 : config.Selected));
                    config.Dirty = true;
                });
            }
            items.Add(new ToolStripSeparator());
            Command(items, "读取原版配置…", ImportConfig);
            Command(items, "导出配置副本…", ExportConfig);
            popup.Show(options, 0, options.Height);
        }

        private Rectangle Graph(int chip)
        {
            int w = (WidthUnits-64)/2;
            return new Rectangle(78 + chip*(16+w), 286, w-86, Math.Max(1, HeightUnits-384));
        }
        private int Hit(Point mouse, out int chip, out Knot value)
        {
            double x = mouse.X/scale, y = mouse.Y/scale;
            chip = x < WidthUnits/2 ? 0 : 1;
            var r = Graph(chip);
            value = new Knot(Math.Max(20, Math.Min(110, Math.Round(20+90*(x-r.Left)/r.Width))),
                Math.Max(0, Math.Min(100, Math.Round(100*(r.Bottom-y)/r.Height))));
            int found = -1;
            double distance = 121;
            var points = config.Points(chip);
            for (int i = 0; i < points.Count; i++)
            {
                double dx = r.Left+(points[i].X-20)*r.Width/90-x;
                double dy = r.Bottom-points[i].Y*r.Height/100-y;
                if (dx*dx+dy*dy < distance) { distance = dx*dx+dy*dy; found = i; }
            }
            return found;
        }
        private NumericUpDown Field(Form form, string label, int top, int min, int max, double value)
        {
            form.Controls.Add(new Label { Text = label, Bounds = new Rectangle(Px(18), Px(top), Px(126), Px(28)) });
            var box = new NumericUpDown { Minimum = min, Maximum = max, DecimalPlaces = 2,
                Value = (decimal)value, AccessibleName = label,
                Bounds = new Rectangle(Px(148), Px(top), Px(166), Px(28)) };
            form.Controls.Add(box);
            return box;
        }
        private void Precision(int chip, int index, Knot value)
        {
            using (var form = Editor((chip == 0 ? "CPU" : "GPU") + (index < 0 ? " · 添加控制点" : " · 精调控制点"), 162))
            {
                var x = Field(form, "温度 (°C)", 18, 20, 110, value.X);
                var y = Field(form, "转速 (%)", 60, 0, 100, value.Y);
                form.ActiveControl = x;
                if (form.ShowDialog(this) == DialogResult.OK)
                    config.Edit(chip, index, (double)x.Value, (double)y.Value, false);
            }
        }
        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            if (!fans || preset != FanConfig.Custom || drag >= 0) return;
            int chip;
            Knot point;
            int index = Hit(e.Location, out chip, out point);
            try
            {
                if (e.Button == MouseButtons.Right && index >= 0)
                    config.Edit(chip, index, 0, 0, true);
                else if (e.Button == MouseButtons.Left && e.Clicks == 2 &&
                         (index >= 0 || Graph(chip).Contains((int)(e.X/scale), (int)(e.Y/scale))))
                    Precision(chip, index, index < 0 ? point : config.Points(chip)[index]);
                else if (e.Button == MouseButtons.Left && index >= 0)
                {
                    drag = index;
                    dragChip = chip;
                    startPoint = config.Points(chip)[index];
                    origin = e.Location;
                    Capture = true;
                    return;
                }
                else return;
                if (config.Dirty) save.Text = "保存 *";
                RefreshValues();
            }
            catch (InvalidOperationException ex) { Error(ex); }
        }
        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            if (drag < 0) return;
            var list = config.Points(dragChip);
            var r = Graph(dragChip);
            double lo = drag == 0 ? 20 : list[drag-1].X + 2;
            double hi = drag+1 == list.Count ? 110 : list[drag+1].X - 2;
            double x = startPoint.X + Math.Round(90*(e.X-origin.X)/(scale*r.Width));
            double y = startPoint.Y - Math.Round(100*(e.Y-origin.Y)/(scale*r.Height));
            if (x != startPoint.X) x = lo > hi ? startPoint.X : Math.Min(hi, Math.Max(lo, x));
            list[drag] = new Knot(x, Math.Max(0, Math.Min(100, y)));
            Invalidate(new Rectangle(Px(r.Left-52), Px(235), Px(r.Width+82), Px(r.Height+80)));
        }
        protected override void OnMouseUp(MouseEventArgs e)
        {
            if (drag >= 0 && e.Button == MouseButtons.Left)
            {
                Knot end = config.Points(dragChip)[drag];
                if (end.X != startPoint.X || end.Y != startPoint.Y)
                {
                    config.Dirty = true;
                    save.Text = "保存 *";
                }
                drag = -1;
                Capture = false;
                RefreshValues();
            }
            base.OnMouseUp(e);
        }
        protected override void OnMouseCaptureChanged(EventArgs e)
        {
            if (!Capture && drag >= 0)
            {
                config.Points(dragChip)[drag] = startPoint;
                drag = -1;
                RefreshValues();
            }
            base.OnMouseCaptureChanged(e);
        }
    }
}
