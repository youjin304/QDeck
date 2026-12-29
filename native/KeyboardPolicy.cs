using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;

namespace QDeck.Sampling
{
    internal sealed class KeyboardNode
    {
        internal string Id, Group, HardwareId;
        internal bool Internal, Enabled, CanDisable;
        internal bool? FilterAttached;
    }

    // Shared by the Windows guard and the hardware-free session replay.
    internal static partial class Keyboards
    {
        // Only DEVPKEY_Device_Stack metadata. A loaded service and an
        // attached filter are different. Neither tells us the active mask.
        internal enum Ps2Stack { Unknown, InternalFilter, ExternalFilter, NoInterceptionDetected }

        internal static Ps2Stack InspectPs2Stack(List<KeyboardNode> nodes)
        {
            if (nodes==null || !nodes.Any(n=>n.Internal && n.Enabled) ||
                nodes.Any(n=>!n.FilterAttached.HasValue)) return Ps2Stack.Unknown;
            if (nodes.Any(n=>n.Internal && n.FilterAttached==true)) return Ps2Stack.InternalFilter;
            if (nodes.Any(n=>!n.Internal && n.FilterAttached==true)) return Ps2Stack.ExternalFilter;
            return Ps2Stack.NoInterceptionDetected;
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
    }

    internal static class KeyboardTiming
    {
        internal static bool Fresh(long now,long stamp)
        {
            return stamp>=0 && now>=stamp && now-stamp<750;
        }

        // Peer writes can cross a clock tick during a process or shared memory
        // read. Sample time only after both stamps have been captured.
        internal static bool FreshPair(long worker,long guard,Func<long> clock,out long now)
        {
            now=clock();
            return Fresh(now,worker) && Fresh(now,guard);
        }

        internal static bool NextPulse(long now,long previous,long stamp)
        {
            // A delayed UI or suspended guard cannot revive an expired session.
            return stamp>previous && Fresh(now,stamp) && (previous==-1 || Fresh(now,previous));
        }
    }
}
