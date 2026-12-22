using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;
using Map = System.Collections.Generic.Dictionary<string, object>;

namespace QDeck.Desktop
{
    internal struct Knot
    {
        public readonly double X, Y;
        public Knot(double x, double y) { X = x; Y = y; }
    }

    internal sealed class FanConfig
    {
        internal const int Custom = 3;
        internal int Mode, Selected;
        internal bool Dirty;
        internal readonly List<Map> Profiles = new List<Map>();
        private readonly Map root, modes;
        private readonly List<Knot>[] curves = new List<Knot>[8];
        private static readonly string[] Chips = { "cpu", "gpu" };
        private static readonly JavaScriptSerializer Json = new JavaScriptSerializer { RecursionLimit = 64 };

        internal static string Folder {
            get { return Path.Combine(Environment.GetEnvironmentVariable("APPDATA") ??
                Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "QDeck"); }
        }
        internal static string Local { get { return Path.Combine(Folder, "Monitor", "config.json"); } }
        internal static string Original()
        {
            string dir = Folder, pointer = Path.Combine(dir, "data_location.txt");
            if (File.Exists(pointer))
            {
                string custom = File.ReadAllText(pointer).Trim();
                if (Directory.Exists(custom)) dir = custom;
            }
            return new[] { Path.Combine(dir, "config", "config.json"),
                Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "config.json"),
                Path.Combine(dir, "config.json") }.FirstOrDefault(File.Exists);
        }
        private static object Get(Map map, string key)
        {
            object value;
            return map != null && map.TryGetValue(key, out value) ? value : null;
        }
        internal static List<Knot> Defaults(int index)
        {
            return DesktopStyle.Curves[index].Select(p => new Knot(p.X, p.Y)).ToList();
        }
        private static double Number(object raw, double low, double high)
        {
            double value;
            if (raw == null || !Double.TryParse(Convert.ToString(raw, CultureInfo.InvariantCulture),
                    NumberStyles.Float, CultureInfo.InvariantCulture, out value) ||
                    Double.IsNaN(value) || Double.IsInfinity(value)) throw new FormatException();
            return Math.Round(Math.Max(low, Math.Min(high, value)), 2);
        }
        private static List<Knot> Clean(object raw, int index)
        {
            var points = new List<Knot>();
            var items = raw as IList;
            if (items == null) return Defaults(index);
            try
            {
                foreach (var item in items)
                {
                    var pair = item as IList;
                    if (pair == null || pair.Count < 2) return Defaults(index);
                    points.Add(new Knot(Number(pair[0], 20, 110), Number(pair[1], 0, 100)));
                }
            }
            catch (FormatException) { return Defaults(index); }
            var merged = new List<Knot>();
            foreach (var p in points.OrderBy(p => p.X))
            {
                if (merged.Count > 0 && p.X - merged.Last().X < .5) merged.RemoveAt(merged.Count-1);
                merged.Add(p);
            }
            return merged.Count < 2 ? Defaults(index) : merged;
        }
        private static double[][] Pairs(List<Knot> list)
        {
            return list.Select(p => new[] { p.X, p.Y }).ToArray();
        }
        internal static FanConfig Read(string path)
        {
            if (path == null) return new FanConfig(new Map());
            if (new FileInfo(path).Length > 2097152) throw new InvalidDataException("配置超过 2 MB。");
            var data = Json.DeserializeObject(File.ReadAllText(path, new UTF8Encoding(false, true))) as Map;
            if (data == null || !(Get(data, "mode_curves") is Map || Get(data, "profiles") is IList))
                throw new InvalidDataException("没有找到 QDeck 曲线或方案。");
            return new FanConfig(data);
        }
        private FanConfig(Map input)
        {
            root = input;
            int version = Convert.ToInt32(Get(root, "version") ?? 1);
            if (version > 6) throw new InvalidDataException("配置版本较新，请升级后再打开。");
            modes = Get(root, "mode_curves") as Map ?? new Map();
            Mode = Math.Max(0, Array.IndexOf(DesktopStyle.Modes, Get(root, "current_mode") as string));
            for (int i = 0; i < curves.Length; i++)
            {
                var mode = Get(modes, DesktopStyle.Modes[i/2]) as Map;
                curves[i] = version < 3 && i < 6 ? Defaults(i) : Clean(Get(mode, Chips[i%2]), i);
            }
            var profiles = Get(root, "profiles") as IList;
            if (profiles != null)
                foreach (var item in profiles.OfType<Map>())
                {
                    string name = Convert.ToString(Get(item, "name"));
                    item["name"] = String.IsNullOrEmpty(name) ? "方案" : ShortName(name);
                    for (int i = 0; i < 2; i++)
                        item[Chips[i]] = Pairs(Clean(Get(item, Chips[i]), 6+i));
                    Profiles.Add(item);
                }
            int selected;
            Int32.TryParse(Convert.ToString(Get(root, "profile_index")), out selected);
            Selected = Math.Max(0, Math.Min(Profiles.Count-1, selected));
        }
        internal static string ShortName(string name)
        {
            int end = 0;
            for (int n = 0; n < 24 && end < name.Length; n++)
                end += Char.IsSurrogatePair(name, end) ? 2 : 1;
            return name.Substring(0, end);
        }
        internal List<Knot> Points(int chip) { return curves[2*Mode + chip]; }
        internal void Replace(int chip, IEnumerable<Knot> points)
        {
            if (Mode != Custom) throw new InvalidOperationException("预设只读");
            curves[6+chip] = points.ToList();
            Dirty = true;
        }
        internal void Edit(int chip, int index, double x, double y, bool remove)
        {
            var list = Points(chip).ToList();
            if (remove && list.Count <= 2) throw new InvalidOperationException("至少保留两个控制点。");
            if (index >= 0) list.RemoveAt(index);
            if (!remove)
            {
                if (index < 0 && list.Count >= 32) throw new InvalidOperationException("最多添加 32 个控制点。");
                if (list.Any(p => Math.Abs(x-p.X) < 2)) throw new InvalidOperationException("温度间隔至少 2 °C。");
                list.Add(new Knot(Number(x, 20, 110), Number(y, 0, 100)));
            }
            Replace(chip, list.OrderBy(p => p.X));
        }
        internal void SaveProfile(string name, int overwrite = -1)
        {
            if (Mode != Custom) throw new InvalidOperationException();
            var profile = overwrite < 0 ? new Map() : Profiles[overwrite];
            profile["name"] = ShortName(name.Trim());
            for (int i = 0; i < 2; i++) profile[Chips[i]] = Pairs(Points(i));
            if (overwrite < 0) Profiles.Add(profile);
            Selected = overwrite < 0 ? Profiles.Count-1 : overwrite;
            Dirty = true;
        }
        internal bool Matches(int index)
        {
            if (Mode != Custom) return false;
            for (int i = 0; i < 2; i++)
                if (!Points(i).SequenceEqual(Clean(Profiles[index][Chips[i]], 6+i))) return false;
            return true;
        }
        internal void Apply(int index)
        {
            Mode = Custom;
            Selected = index;
            for (int i = 0; i < 2; i++) Replace(i, Clean(Profiles[index][Chips[i]], 6+i));
        }
        internal void Write(string path)
        {
            for (int i = 0; i < curves.Length; i++)
            {
                string key = DesktopStyle.Modes[i/2];
                var mode = Get(modes, key) as Map ?? new Map();
                mode[Chips[i%2]] = Pairs(curves[i]);
                modes[key] = mode;
            }
            // Keep the source schema version so the regular app can run its own migrations.
            if (root.Count == 0) root["version"] = 6;
            root["mode_curves"] = modes;
            root["profiles"] = Profiles;
            root["profile_index"] = Selected;
            root["current_mode"] = DesktopStyle.Modes[Mode];
            Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(path)));
            string temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                File.WriteAllText(temp, Json.Serialize(root), new UTF8Encoding(false));
                if (new FileInfo(temp).Length > 2097152) throw new InvalidDataException("配置超过 2 MB。");
                if (File.Exists(path)) File.Replace(temp, path, path+".bak");
                else File.Move(temp, path);
            }
            finally { if (File.Exists(temp)) File.Delete(temp); }
        }
    }
}
