using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;

namespace QDeck.Sampling
{
    // Nothing is overwritten: the three required pre-images are all absent.
    internal sealed class Installation
    {
        internal string Id, Token, Phase;
        internal Installation(string id,string token,string phase)
        {
            Guid value;
            if(id==null || !id.StartsWith(@"HID\",StringComparison.Ordinal) || id.Split('\\').Length!=3 ||
               id.Contains("..") || id.Contains("/") || id.Length>=200 ||
               !Guid.TryParseExact(token,"N",out value) ||
               !new[]{"staging","copied","binding","restart","active","removing"}.Contains(phase))
                throw new InvalidDataException("Invalid driver record");
            Id=id; Token=token; Phase=phase;
        }
    }

    internal interface IKeyboardMachine
    {
        Installation Load();
        void Save(Installation state,bool markBoot);
        void Forget();
        bool SameBoot {get;}
        string Target();
        void Copy(byte[] data);
        void Register(Installation state);
        void Attach(Installation state);
        bool Healthy(Installation state);
        void Detach(Installation state);
        bool Clean(Installation state);
    }

    internal sealed class KeyboardInstall
    {
        readonly IKeyboardMachine machine;
        internal KeyboardInstall(IKeyboardMachine backend) {machine=backend;}

        internal static string Select(List<KeyboardNode> nodes,Func<string,string> usage)
        {
            if(!BoardFilter.Matches(nodes) || nodes.Any(n=>n.FilterAttached!=false)) return null;
            var outside=nodes.FirstOrDefault(n=>!n.Internal && n.Enabled && usage(n.Id)=="typing");
            if(outside==null) return null;
            var targets=LabSession.Targets(nodes,outside.Id,usage);
            return targets!=null && targets.Length==1 ? targets[0] : null;
        }

        void Mark(Installation state,string phase,bool boot=false)
        {
            state.Phase=phase;
            machine.Save(state,boot);
        }

        internal void Install(string approved,byte[] data)
        {
            if(String.IsNullOrEmpty(approved) || machine.Load()!=null || machine.Target()!=approved)
                throw new InvalidOperationException("Device changed");
            var state=new Installation(approved,Guid.NewGuid().ToString("N"),"staging");
            machine.Save(state,true);
            try {
                machine.Copy(data);
                Mark(state,"copied");
                machine.Register(state);
                Mark(state,"binding");
                machine.Attach(state);
                Mark(state,"restart");
            } catch {
                Remove();
                throw;
            }
        }

        // Do not unload a running kernel driver. Complete cleanup after a restart.
        internal bool Remove()
        {
            var state=machine.Load();
            if(state==null) return true;
            if(state.Phase=="staging") {
                // Creation was interrupted. No service or attachment is ours yet.
                if(!machine.Clean(state)) return false;
                machine.Forget();
                return true;
            }
            if(state.Phase!="removing") Mark(state,"removing",true);
            machine.Detach(state);
            if(!machine.Clean(state)) return false;
            machine.Forget();
            return true;
        }

        internal int Recover()
        {
            var state=machine.Load();
            if(state==null) return 0;
            if(state.Phase=="restart" && machine.SameBoot) return 3010;
            if(state.Phase=="active" || state.Phase=="restart") {
                if(machine.Healthy(state)) {
                    if(state.Phase!="active") Mark(state,"active");
                    return 0;
                }
            }
            bool undo=state.Phase!="removing";
            bool complete=Remove();
            return undo ? 10 : complete ? 0 : 3010;
        }
    }
}
