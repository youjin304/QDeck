using System;
using System.IO;
using System.Threading;
using QDeck.Fans;

// The model retains a plausible data byte even while the output is not ready.
sealed class ReplayLink : IFanLink
{
    public bool Locked, Contended, Busy, Stale, CanResync = true;
    public int ReadyAfter, Enters, Exits, Resyncs, Starts, Polls, OutputPolls, Reads, Sends;
    public byte Data = 55;
    public byte[] Channels { get; set; }
    public string Fail;
    public Action OnStatus;
    public FanChannel Selected;
    bool reading, selected;

    public bool TryEnter()
    {
        if (Locked) throw new InvalidOperationException("recursive access");
        Enters++;
        return Locked = !Contended;
    }

    public void Exit()
    {
        if (!Locked) throw new InvalidOperationException("unowned release");
        Exits++;
        Locked = false;
    }

    public bool TryResynchronize()
    {
        Resyncs++;
        if (!CanResync) return false;
        selected = false;
        return true;
    }

    public LinkStatus ReadStatus()
    {
        Polls++;
        bool ready = Stale || (selected && reading && ++OutputPolls > ReadyAfter);
        var status = Busy ? LinkStatus.InputBusy : LinkStatus.Clear;
        if (ready) status |= LinkStatus.OutputReady;
        if (OnStatus != null) OnStatus();
        return Fail == "status" ? LinkStatus.Error : status;
    }

    public bool TryStart(bool writing)
    {
        Starts++;
        reading = !writing;
        selected = false;
        OutputPolls = 0;
        return Fail != "start";
    }

    public bool TrySelect(FanChannel channel)
    {
        selected = true;
        Selected = channel;
        return Fail != "select";
    }

    public bool TryReceive(out byte value)
    {
        Reads++;
        value = Channels == null ? Data : Channels[(int)Selected];
        selected = false;
        if (Fail == "disconnect") throw new IOException();
        return Fail != "receive";
    }

    public bool TrySend(byte value)
    {
        Sends++;
        Data = value;  // Applied even if the reply is lost.
        if (Channels != null) Channels[(int)Selected] = value;
        selected = false;
        if (Fail == "lost") throw new TimeoutException();
        return Fail != "send";
    }
}
