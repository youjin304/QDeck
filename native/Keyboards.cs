using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;

namespace QDeck.Sampling
{
    internal sealed class KeyboardNode
    {
        internal string Id, Group;
        internal bool Internal, Enabled, CanDisable;
    }

    internal static class Keyboards
    {
        private const string ClassId = "{4d36e96b-e325-11ce-bfc1-08002be10318}";
        [StructLayout(LayoutKind.Sequential)]
        private struct Key { public Guid Guid; public uint Id; }
        [DllImport("cfgmgr32.dll", CharSet=CharSet.Unicode)]
        private static extern int CM_Get_Device_ID_List_SizeW(out uint size, string filter, uint flags);
        [DllImport("cfgmgr32.dll", CharSet=CharSet.Unicode)]
        private static extern int CM_Get_Device_ID_ListW(string filter, [Out] char[] list, uint size, uint flags);
        [DllImport("cfgmgr32.dll", CharSet=CharSet.Unicode)]
        internal static extern int CM_Locate_DevNodeW(out uint node, string id, uint flags);
        [DllImport("cfgmgr32.dll", CharSet=CharSet.Unicode)]
        private static extern int CM_Get_Device_IDW(uint node, StringBuilder id, uint size, uint flags);
        [DllImport("cfgmgr32.dll")]
        private static extern int CM_Get_Parent(out uint parent, uint node, uint flags);
        [DllImport("cfgmgr32.dll")]
        private static extern int CM_Get_DevNode_PropertyW(uint node, ref Key key, out uint kind,
            out uint value, ref uint size, uint flags);
        [DllImport("cfgmgr32.dll")]
        private static extern int CM_Get_DevNode_Status(out uint state, out uint problem, uint node, uint flags);

        internal static int State(uint node)
        {
            bool ignored;
            return State(node, out ignored);
        }

        private static int State(uint node, out bool canDisable)
        {
            canDisable = false;
            uint state, problem;
            if (CM_Get_DevNode_Status(out state, out problem, node, 0) != 0) return -1;
            canDisable = (state & 0x2000) != 0; // DN_DISABLEABLE
            if ((state & 0x400) != 0) return problem == 22 ? 0 : -1;
            return (state & 8) != 0 ? 1 : -1;
        }

        private static int Property(uint node, string guid, uint id)
        {
            var key = new Key { Guid = new Guid(guid), Id = id };
            uint size = 4, type, value;
            if (CM_Get_DevNode_PropertyW(node, ref key, out type, out value, ref size, 0) != 0) return -1;
            return size == 1 ? (int)(value & 255) : size == 4 ? (int)value : -1;
        }

        internal static KeyboardNode Identify(string id, IList<string> parents, int local, int policy, int state)
        {
            if (state < 0 || local < 0) return null;
            bool hid = id.StartsWith(@"HID\");
            bool ps2 = id.StartsWith(@"ACPI\PNP03");
            if (!hid && !ps2) return null;
            string parent = parents.FirstOrDefault() ?? "";
            if (local != 0 && policy == 1 && (ps2 || (hid && parent.StartsWith(@"ACPI\"))))
                return new KeyboardNode { Id=id, Group=ps2 ? id : parent, Internal=true, Enabled=state==1 };
            if (!hid || local != 0 || state != 1) return null;
            foreach (string ancestor in parents)
            {
                if (ancestor.StartsWith(@"BTHENUM\") || ancestor.StartsWith(@"BTHLEDEVICE\") ||
                    (ancestor.StartsWith(@"USB\VID_") && !ancestor.Contains("&MI_")))
                    return new KeyboardNode { Id=id, Group=ancestor, Enabled=true };
                if (ancestor.StartsWith(@"USB\ROOT") || ancestor.StartsWith(@"ACPI\")) break;
            }
            return null;
        }

        internal static List<KeyboardNode> Scan()
        {
            const uint flags = 0x300;
            uint size;
            if (CM_Get_Device_ID_List_SizeW(out size, ClassId, flags) != 0 || size > 1000000)
                throw new InvalidOperationException();
            var buffer = new char[Math.Max(1u,size)];
            if (CM_Get_Device_ID_ListW(ClassId, buffer, size, flags) != 0) throw new InvalidOperationException();
            var result = new List<KeyboardNode>();
            foreach (string id in new string(buffer).ToUpperInvariant().Split(new[] {'\0'}, StringSplitOptions.RemoveEmptyEntries))
            {
                uint node;
                if (CM_Locate_DevNodeW(out node, id, 0) != 0) continue;
                int local = Property(node, "8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c", 4);
                int policy = Property(node, "a45c254e-df1c-4efd-8020-67d146a850e0", 33);
                var parents = new List<string>();
                uint current = node;
                for (int i=0; i<5; i++)
                {
                    uint parent;
                    var name = new StringBuilder(256);
                    if (CM_Get_Parent(out parent,current,0)!=0 || CM_Get_Device_IDW(parent,name,256,0)!=0) break;
                    string path = name.ToString().ToUpperInvariant();
                    parents.Add(path);
                    if (path.StartsWith(@"ACPI\") || (path.StartsWith(@"USB\VID_") && !path.Contains("&MI_"))) break;
                    current = parent;
                }
                bool canDisable;
                var item = Identify(id,parents,local,policy,State(node, out canDisable));
                if (item != null)
                {
                    item.CanDisable = canDisable;
                    result.Add(item);
                }
            }
            return result;
        }

        internal static bool Ready(List<KeyboardNode> devices)
        {
            var inside = devices.Where(d => d.Internal);
            return inside.Select(d => d.Group).Distinct().Count()==1 && inside.All(d => d.Enabled && d.CanDisable)
                && devices.Any(d => !d.Internal && d.Enabled);
        }

        internal static string Summary(List<KeyboardNode> devices)
        {
            return String.Join(" ", devices.Where(d=>d.Internal).Select(d=>d.Group).Distinct().Count(),
                devices.Where(d=>!d.Internal).Select(d=>d.Group).Distinct().Count(), Ready(devices) ? "yes" :
                BoardFilter.Matches(devices) && BoardFilter.Installed() ? "filter" :
                devices.Any(d => d.Internal && d.Enabled && !d.CanDisable) ? "unsupported" : "no");
        }
    }
}
