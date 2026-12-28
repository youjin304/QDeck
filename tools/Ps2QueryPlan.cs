using System;
using System.IO;
using QDeck.Sampling;

// Fixed queries only. This source does not depend on the offline state-changing
// adapter. Sending a query replaces the driver's single cached reply.
internal sealed class Ps2QueryPlan
{
    const ushort Version=0x1000, Rules=0x1101, Gate=0x1401, Classes=0x1403;
    internal delegate int Exchange(byte[] request,byte[] reply);
    private readonly Exchange exchange;
    private int sequence=BitConverter.ToUInt16(Guid.NewGuid().ToByteArray(),0);

    internal Ps2QueryPlan(Exchange exchange) { this.exchange=exchange; }

    internal static bool Allowed(byte[] request)
    {
        if (request==null || request.Length!=Ps2Layout.FeatureCapacity || request[0]!=10 ||
            BitConverter.ToUInt16(request,1)==0) return false;
        for (int i=5;i<request.Length;i++) if (request[i]!=0) return false;
        switch (BitConverter.ToUInt16(request,3)) {
            case Version: case Rules: case Gate: case Classes: return true;
            default: return false;
        }
    }

    private int Read(ushort op)
    {
        sequence=sequence%65535+1;
        var request=new byte[Ps2Layout.FeatureCapacity];
        request[0]=10;
        request[1]=(byte)sequence;
        request[2]=(byte)(sequence>>8);
        request[3]=(byte)op;
        request[4]=(byte)(op>>8);
        if (!Allowed(request)) throw new InvalidDataException("Query refused");
        var reply=new byte[Ps2Layout.FeatureCapacity];
        reply[0]=9;
        int count=exchange(request,reply);
        int size=op==Version ? 2 : op==Classes ? 1 : 4;
        // This exact image reports 12 transferred bytes. Never infer a length
        // from the array capacity or reuse data from a consumed reply.
        if (count!=12 || reply[0]!=9 || reply[1]!=1 ||
            BitConverter.ToUInt16(reply,2)!=sequence || BitConverter.ToUInt16(reply,4)!=op ||
            BitConverter.ToUInt16(reply,6)!=size)
            throw new InvalidDataException("Unconfirmed reply for "+op.ToString("X4")+", bytes="+count);
        if (op==Version) return BitConverter.ToUInt16(reply,8);
        if (size==4 && BitConverter.ToUInt32(reply,8)>255)
            throw new InvalidDataException("Invalid state width");
        return reply[8];
    }

    private int Snapshot()
    {
        int rules=Read(Rules), gate=Read(Gate), classes=Read(Classes);
        return rules | gate<<8 | classes<<16;
    }

    internal string Query(Action<int> versionObserved)
    {
        int version=Read(Version);
        versionObserved(version);
        if (version!=0x0102) throw new InvalidDataException("Unknown version; stopped before state query");
        int first=Snapshot();
        if (first!=Snapshot()) throw new InvalidDataException("Changing state; no stable observation");
        return String.Format("rules={0} gate={1} classes=0x{2:X2} snapshots=2 matched=true",
                             first&255,(first>>8)&255,first>>16);
    }
}
