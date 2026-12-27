using System;
using System.Runtime.InteropServices;

namespace QDeck.Sampling
{
    // One registration per external candidate before F8. A device instance ID
    // can be reused after reconnect, so the first PnP transition is final.
    internal sealed class ExternalWatch : IDisposable
    {
        private const int MaxId = 200; // MAX_DEVICE_ID_LEN
        [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
        private struct Filter
        {
            public uint size, flags, type, reserved;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst=MaxId)] public string id;
        }
        private delegate uint Callback(IntPtr handle,IntPtr context,uint action,IntPtr data,uint bytes);
        [DllImport("cfgmgr32.dll")]
        private static extern uint CM_Register_Notification(ref Filter filter,IntPtr context,
                                                           Callback callback,out IntPtr handle);
        [DllImport("cfgmgr32.dll")]
        private static extern uint CM_Unregister_Notification(IntPtr handle);

        private readonly Callback callback;
        private readonly string group;
        private readonly string id;
        private IntPtr registration;
        private volatile bool changed;

        internal ExternalWatch(KeyboardNode node)
        {
            group=node.Group;
            id=node.Id;
            callback=OnChange;
        }

        internal bool Register()
        {
            if (registration!=IntPtr.Zero || changed || String.IsNullOrEmpty(id) ||
                id.Length>=MaxId || String.IsNullOrEmpty(group)) return false;
            var filter=new Filter {
                size=(uint)Marshal.SizeOf(typeof(Filter)),
                type=2, // CM_NOTIFY_FILTER_TYPE_DEVICEINSTANCE
                id=id
            };
            IntPtr handle;
            if (CM_Register_Notification(ref filter,IntPtr.Zero,callback,out handle)!=0) return false;
            registration=handle;
            return handle!=IntPtr.Zero;
        }

        private uint OnChange(IntPtr handle,IntPtr context,uint action,IntPtr data,uint bytes)
        {
            // No I/O, blocking or unregistration from a Configuration Manager callback.
            Invalidate();
            return 0;
        }

        internal void Invalidate() { changed=true; }
        internal bool Changed { get { return changed; } }

        internal bool Matches(KeyboardNode node)
        {
            return !changed && node!=null && !node.Internal && node.Enabled &&
                   node.Id==id && node.Group==group;
        }

        public void Dispose()
        {
            Invalidate();
            if (registration==IntPtr.Zero) return;
            if (CM_Unregister_Notification(registration)!=0) {
                // Keep the callback rooted until this short-lived guard exits.
                GCHandle.Alloc(callback);
            }
            registration=IntPtr.Zero;
            GC.KeepAlive(callback);
        }
    }
}
