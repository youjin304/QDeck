using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;

namespace QDeck.Sampling
{
    internal sealed class KeyboardNode
    {
        internal string Id, Group, HardwareId;
        internal bool Internal, Enabled, CanDisable;
        internal bool? FilterAttached;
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

        [DllImport("cfgmgr32.dll", CharSet=CharSet.Unicode)]
        private static extern int CM_Get_DevNode_Registry_PropertyW(uint node, uint property,
            out uint type, [Out] byte[] data, ref uint size, uint flags);

        private static string HardwareId(uint node)
        {
            var data = new byte[4096];
            uint size = (uint)data.Length, type;
            // CM_DRP_HARDWAREID is a REG_MULTI_SZ ordered most specific first.
            if (CM_Get_DevNode_Registry_PropertyW(node, 2, out type, data, ref size, 0)!=0 ||
                type!=7 || size>data.Length || size%2!=0) return null;
            return BoardFilter.PrimaryId(Encoding.Unicode.GetString(data, 0, (int)size));
        }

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

        internal static string[] InstanceIds(string deviceClass,bool present)
        {
            uint flags=present ? 0x300u : 0x200u;
            uint size;
            if (CM_Get_Device_ID_List_SizeW(out size, deviceClass, flags) != 0 || size > 1000000)
                throw new InvalidOperationException();
            var buffer = new char[Math.Max(1u,size)];
            if (CM_Get_Device_ID_ListW(deviceClass, buffer, size, flags) != 0) throw new InvalidOperationException();
            return new string(buffer).ToUpperInvariant().Split(new[]{'\0'}, StringSplitOptions.RemoveEmptyEntries);
        }

        internal static List<KeyboardNode> Scan(string deviceClass = ClassId)
        {
            var result = new List<KeyboardNode>();
            foreach (string id in InstanceIds(deviceClass,true))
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
                    item.HardwareId = HardwareId(node);
                    item.FilterAttached = FilterAttached(node);
                    result.Add(item);
                }
            }
            return result;
        }

        [DllImport("cfgmgr32.dll", EntryPoint="CM_Get_DevNode_PropertyW")]
        private static extern int ReadText(uint node, ref Key key, out uint kind,
            [Out] byte[] data, ref uint size, uint flags);

        // DEVPKEY_Device_Stack describes the live stack, even after a
        // registry change that has not taken effect until the next boot.
        private static bool? FilterAttached(uint node)
        {
            var key=new Key { Guid=new Guid("540b947e-8b40-45bc-a8a2-6a0b894cbda2"), Id=14 };
            byte[] data=new byte[4096];
            uint size=(uint)data.Length,type;
            if (ReadText(node,ref key,out type,data,ref size,0)!=0 || type!=0x2012 ||
                size<4 || size>data.Length || size%2!=0) return null;
            var stack=Encoding.Unicode.GetString(data,0,(int)size).Split(new[]{'\0'},StringSplitOptions.RemoveEmptyEntries);
            if (stack.Length==0) return null;
            return stack.Contains(@"\Driver\keyboard",StringComparer.OrdinalIgnoreCase);
        }

        private static string Text(uint node,string guid,uint pid)
        {
            var key=new Key { Guid=new Guid(guid),Id=pid };
            byte[] data=new byte[1024];
            uint size=(uint)data.Length,type;
            if (ReadText(node,ref key,out type,data,ref size,0)!=0 || type!=18 ||
                size<2 || size>data.Length || size%2!=0) return "";
            return Encoding.Unicode.GetString(data,0,(int)size).TrimEnd('\0').Trim();
        }

        private static string Name(string group)
        {
            uint node;
            if (CM_Locate_DevNodeW(out node,group,0)==0) {
                var friendly=Text(node,"a45c254e-df1c-4efd-8020-67d146a850e0",14);
                if (friendly.Length>0) return friendly;
                var product=Text(node,"540b947e-8b40-45bc-a8a2-6a0b894cbda2",4);
                if (product.Length>0) return product;
            }
            return group.Split('\\')[0]+" HID";
        }

        internal static string Identity(IEnumerable<KeyboardNode> nodes)
        {
            var items=nodes.OrderBy(n=>n.Id,StringComparer.Ordinal).ToArray();
            string fields=String.Join("\n",items.Select(n=>n.Group+"\0"+n.Id+"\0"+n.HardwareId));
            using (var sha=System.Security.Cryptography.SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(fields))).Replace("-","");
        }

        internal static bool Accepts(List<KeyboardNode> nodes,string id,string selected)
        {
            var key=nodes.FirstOrDefault(n=>!n.Internal && n.Enabled && n.Id==id);
            return key!=null && (selected==null || selected==Identity(nodes.Where(
                n=>!n.Internal && n.Enabled && n.Group==key.Group)));
        }

        private static string DisplayName(string group)
        {
            var name=Name(group);
            var model=group.Split('\\');
            if (model.Length>1 && model[0]=="USB" && model[1].StartsWith("VID_"))
                name+="  ·  "+model[1].Replace("VID_","").Replace("&PID_",":");
            return name;
        }

        internal static string ExternalNames(List<KeyboardNode> nodes)
        {
            // Mouse siblings are a display hint only. Never use them for authorization.
            var mice = new HashSet<string>();
            try {
                foreach (var mouse in Scan("{4d36e96f-e325-11ce-bfc1-08002be10318}"))
                    if (!mouse.Internal) mice.Add(mouse.Group);
            } catch (InvalidOperationException) { /* device tree changed */ }
            return String.Join(" ",nodes.Where(n=>!n.Internal && n.Enabled).GroupBy(n=>n.Group)
                .OrderBy(g=>g.Key,StringComparer.Ordinal).Select(g=>Identity(g)+":"+
                    (mice.Contains(g.Key) ? "mixed" : g.Key.StartsWith("BTH") ? "bt" : "hid")+":"+
                    Convert.ToBase64String(Encoding.UTF8.GetBytes(DisplayName(g.Key)))));
        }

        internal static bool Ready(List<KeyboardNode> devices)
        {
            var inside = devices.Where(d => d.Internal);
            return inside.Select(d => d.Group).Distinct().Count()==1 && inside.All(d => d.Enabled && d.CanDisable)
                && devices.Any(d => !d.Internal && d.Enabled);
        }

        internal static string Summary(List<KeyboardNode> devices,bool typing=false)
        {
            bool matched=BoardFilter.Matches(devices);
            return String.Join(" ", devices.Where(d=>d.Internal).Select(d=>d.Group).Distinct().Count(),
                devices.Where(d=>!d.Internal).Select(d=>d.Group).Distinct().Count(),
                typing && matched && BoardFilter.Installed() && devices.Any(n=>n.Internal && n.FilterAttached==true) &&
                devices.Where(n=>!n.Internal).All(n=>n.FilterAttached==false) ? "filter" :
                Ready(devices) ? "yes" : matched ? "setup" :
                devices.Any(d => d.Internal && d.Enabled && !d.CanDisable) ? "unsupported" : "no");
        }
    }
}
