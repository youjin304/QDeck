using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Microsoft.Win32;

namespace QDeck.Sampling
{
    // Metadata only. Do not submit protocol queries from the sampling process.
    internal static class Ps2Support
    {
        const string Image="81ED0F6749E8B0E502082FBDA82EF10D803422AECEDC2361DC6CA5B3BE4BFA33";
        internal static string Target(List<KeyboardNode> nodes)
        {
            const string service=@"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\Ps2Kb2Hid";
            if(Keyboards.InspectPs2Stack(nodes)!=Keyboards.Ps2Stack.NoInterceptionDetected ||
               !String.Equals(Registry.GetValue(service,"ImagePath",null) as string,
                 @"\SystemRoot\System32\drivers\aPs2Kb2Hid.sys",StringComparison.OrdinalIgnoreCase) ||
               !BoardFilter.ReviewedFile(Path.Combine(Environment.SystemDirectory,@"drivers\aPs2Kb2Hid.sys"),Image))
                return null;
            var inside=nodes.Where(n=>n.Internal).ToList();
            if(inside.Any(n=>!n.Enabled || !n.Group.StartsWith(@"ACPI\")) ||
               inside.Select(n=>n.Group).Distinct().Count()!=1) return null;
            string id=null;
            foreach(var n in inside) {
                var role=KeyboardUsage.Inspect(n.Id);
                if(role=="special") continue;
                if(role!="typing" || id!=null) return null;
                id=n.Id.Split('\\')[1];
            }
            if(id==null || !id.EndsWith("&COL02")) return null;
            string path=Ps2DescriptorCheck.FindControl();
            return path.ToUpperInvariant().Contains("#"+id.Substring(0,id.Length-6)+"&COL05#") ? path : null;
        }

        internal static string Summary(List<KeyboardNode> nodes)
        {
            var plain=LabSession.Summary(nodes);
            if(!plain.EndsWith(" setup") && !plain.EndsWith(" unsupported")) return plain;
            try {
                string path=Target(nodes);
                if(path!=null) using(Ps2DescriptorCheck.OpenVerified(path))
                    return plain.Substring(0,plain.LastIndexOf(' '))+" oem";
            } catch(Exception) { }
            return plain;
        }
    }
}
