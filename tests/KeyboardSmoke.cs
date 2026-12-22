using System;
using System.Collections.Generic;
using QDeck.Sampling;

internal static class KeyboardSmoke
{
    static void Check(bool ok)
    {
        if (!ok) throw new Exception("keyboard simulation failure");
    }

    static void Main()
    {
        string[] board = { @"ACPI\CBKB0001\1" };
        string[] usb = { @"USB\VID_A&MI_00\1", @"USB\VID_A\1" };
        var first = Keyboards.Identify(@"HID\CBKB0001&COL01\1", board, 255, 1, 1);
        var second = Keyboards.Identify(@"HID\CBKB0001&COL02\1", board, 255, 1, 1);
        var external = Keyboards.Identify(@"HID\VID_A\1", usb, 0, 3, 1);
        var media = Keyboards.Identify(@"HID\VID_A&COL02\1", usb, 0, 3, 1);
        Check(Keyboards.Identify(@"ROOT\VIRTUAL\1", board, 255, 1, 1)==null);
        Check(Keyboards.Identify(@"HID\UNKNOWN\1", usb, -1, 1, 1)==null);
        Check(Keyboards.Identify(@"HID\VID_A\1", usb, 0, 3, 0)==null);
        Check(Keyboards.Identify(@"HID\BT\1", new[]{@"BTHLEDEVICE\A"},0,3,1)!=null);
        var nodes = new List<KeyboardNode>{first,second,external,media};
        Check(BoardFilter.Matches(nodes));
        Check(!BoardFilter.Matches(new List<KeyboardNode>{first,external}));
        Check(!BoardFilter.Matches(new List<KeyboardNode>{first,second}));
        Check(BoardFilter.Collection(@"HID\VEN_CBKB&DEV_0001&Col01"+"\0"+@"HID\CBKB0001&Col01")==1);
        Check(BoardFilter.Collection(@"HID\CBKB0001&Col02")==2);
        Check(BoardFilter.Collection(@"HID\CBKB0001&Col020")==0);
        Check(BoardFilter.Collection(@"HID\VID_3554&PID_FA09")==0);
        Check(BoardFilter.Collection(@"HID\CBKB0001&Col01"+"\0"+@"HID\CBKB0001&Col02")==0);
        Check(Keyboards.Summary(nodes)==(BoardFilter.Installed() ? "1 1 filter" : "1 1 unsupported"));
        first.CanDisable = true;
        Check(!Keyboards.Ready(nodes));
        second.CanDisable = true;
        Check(Keyboards.Summary(nodes)=="1 1 yes");
        var states = new Dictionary<string,int>();
        foreach (var n in nodes) states[n.Id]=1;
        Func<string,int> read = id=>states[id];
        Func<string,bool,bool> change = (id,on)=>{
            Check(id==first.Id || id==second.Id);
            states[id]=on?1:0;
            return true;
        };
        var lease = new KeyboardLease();
        Check(!lease.Acquire(nodes,first.Id,change,read));
        Check(!lease.Acquire(nodes,"other",change,read));
        Check(!lease.Acquire(nodes,external.Id,(id,on)=>id!=second.Id && change(id,on),read));
        Check(states[first.Id]==0 && states[second.Id]==1);
        Check(lease.Restore(change,read));
        Check(lease.Acquire(nodes,external.Id,change,read));
        Check(states[first.Id]==0 && states[second.Id]==0 && states[external.Id]==1);
        states[media.Id]=-1;
        Check(!lease.LostExternal(read));
        states[external.Id]=-1;
        Check(lease.LostExternal(read));
        Check(!lease.Restore((id,on)=>false,read));
        Check(lease.Restore(change,read));
        Check(states[first.Id]==1 && states[second.Id]==1);
        first.Enabled=false;
        Check(!Keyboards.Ready(nodes));
    }
}
