using System;
using System.Management;

namespace QDeck.Sampling
{
    public sealed class FirmwareReader
    {
        private readonly ManagementScope scope = new ManagementScope(@"root\wmi");
        private readonly SelectQuery query = new SelectQuery("RW_GMWMI");
        private readonly EnumerationOptions options = new EnumerationOptions();
        private readonly string instance;

        public FirmwareReader(string instance)
        {
            this.instance = instance;
            if (instance != null)
                options.Timeout = TimeSpan.FromSeconds(2);
        }

        public ManagementObject Find()
        {
            using (var search = new ManagementObjectSearcher(scope, query, options))
            using (var results = search.Get())
            {
                foreach (ManagementObject item in results)
                {
                    bool accepted = false;
                    try
                    {
                        if (instance != null && !string.Equals(instance, item["InstanceName"] as string,
                                                               StringComparison.OrdinalIgnoreCase))
                            continue;
                        var buffer = item["BufferBytes"] as byte[];
                        accepted = buffer != null && (instance == null || buffer.Length == 32);
                        if (accepted)
                            return item;
                        if (instance == null)
                            return null;
                    }
                    finally
                    {
                        if (!accepted)
                            item.Dispose();
                    }
                }
            }
            return null;
        }

        public byte[] Read()
        {
            using (var item = Find())
                return item == null ? null : (byte[])item["BufferBytes"];
        }
    }
}
