using System;
using System.Collections.Generic;
using System.Linq;

namespace QDeck.Sampling
{
    internal sealed class KeyboardLease
    {
        private readonly List<string> owned = new List<string>();
        internal string External { get; private set; }
        internal bool HasChanges { get { return owned.Count != 0; } }

        internal bool Acquire(List<KeyboardNode> nodes, string external, Func<string,bool,bool> change,
                              Func<string,int> state)
        {
            if (HasChanges || !Keyboards.Ready(nodes) || !nodes.Any(n=>!n.Internal && n.Id==external))
                return false;
            External = external;
            foreach (var node in nodes.Where(n=>n.Internal))
            {
                if (state(external)!=1 || state(node.Id)!=1 || !change(node.Id,false)) return false;
                owned.Add(node.Id);
                if (state(node.Id)!=0) return false;
            }
            return state(external)==1;
        }

        internal bool LostExternal(Func<string,int> state)
        {
            return External == null || state(External) != 1;
        }

        internal bool Restore(Func<string,bool,bool> change, Func<string,int> state)
        {
            for (int i=owned.Count-1; i>=0; i--)
            {
                string id = owned[i];
                if (state(id)!=1) change(id,true);
                if (state(id)==1) owned.RemoveAt(i);
            }
            return !HasChanges;
        }
    }
}
