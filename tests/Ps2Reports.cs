using System;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Threading;
using QDeck.Sampling;

// Synthetic, single-slot firmware reply cache. Separate from the decoder.
// The mapping persists the two independent settings across process death.
internal sealed class Ps2Reports
{
    private readonly byte[] slot=new byte[12];
    internal MemoryMappedViewAccessor Map;
    internal string Journal="recovery";
    private byte gate, classes;
    internal byte Gate {
        get { return Map==null ? gate : Map.ReadByte(0); }
        set { if (Map==null) gate=value; else Map.Write(0,value); }
    }
    internal byte Classes {
        get { return Map==null ? classes : Map.ReadByte(1); }
        set { if (Map==null) classes=value; else Map.Write(1,value); }
    }
    internal int Writes, Reads;
    internal int Version=0x0102, Rules, Forward;

    internal static Ps2Transfer Transfer(byte[] reply)
    {
        if (reply==null || reply.Length>Ps2Transfer.Capacity) return default(Ps2Transfer);
        byte[] buffer=new byte[Ps2Transfer.Capacity];
        Array.Copy(reply,buffer,reply.Length);
        // Poison the unused tail so reading capacity as data fails tests.
        for (int i=reply.Length;i<buffer.Length;i++) buffer[i]=0xCC;
        return new Ps2Transfer(buffer,reply.Length,true);
    }

    private void Commit(int op,byte value)
    {
        if (Map!=null && !File.Exists(Journal)) throw new InvalidOperationException("missing intent");
        if (op==0x1400) Gate=value;
        else Classes=value;
        Writes++;
        if (Map==null) return;
        int fault=Map.ReadInt32(4);
        if (op==0x1400 && value==1) {
            if (fault==1) Environment.Exit(42);
            if (fault==3)
                while (Map.ReadInt32(4)==3) Thread.Sleep(20);
        }
        // Exit after a state change but before a reply. A second peer must
        // resume from the observed state even if the first restorer died.
        if (fault==5 && op==0x1402 && value==1) Environment.Exit(43);
        if (fault==6 && op==0x1400 && value==0) Environment.Exit(44);
        if (fault==7 && op==0x1402 && value==0) Environment.Exit(45);
    }

    internal void Submit(byte[] request)
    {
        if (request.Length!=17 || request[0]!=10) throw new InvalidDataException();
        int op=BitConverter.ToUInt16(request,3);
        int count=BitConverter.ToUInt16(request,5);
        int size=4, answer=1;
        if (count!=(op==0x1400 ? 4 : op==0x1402 ? 1 : 0)) return;
        switch (op) {
            case 0x1000: size=2; answer=Version; break;
            case 0x1101: answer=Rules; break;
            case 0x1301: answer=Forward; break;
            case 0x1401: answer=Gate; break;
            case 0x1403: size=1; answer=Classes; break;
            case 0x1400: Commit(op,request[7]); break;
            case 0x1402:
                if (request[7]>63 && request[7]!=255) answer=0;
                else Commit(op,request[7]);
                break;
            default: slot[1]=255; return;
        }
        slot[0]=9;
        slot[1]=1;
        Array.Copy(request,1,slot,2,4);
        slot[6]=(byte)size;
        slot[7]=0;
        Array.Copy(BitConverter.GetBytes(answer),0,slot,8,size);
    }

    internal byte[] Consume()
    {
        Reads++;
        var reply=(byte[])slot.Clone();
        slot[1]=0;
        return reply;
    }

    internal byte[] Exchange(byte[] request)
    {
        int fault=Map==null ? 0 : Map.ReadInt32(4);
        if (fault==9) throw new TimeoutException();
        Submit(request);
        var reply=Consume();
        if (fault==10 || fault==11) Array.Resize(ref reply,fault);
        return reply;
    }
}
