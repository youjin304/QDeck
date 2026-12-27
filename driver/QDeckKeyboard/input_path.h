#pragma once
// Shared by the real driver and the synthetic packet harness.
// Never keep key data. Always pass releases so a key held before ARM can be released.
static VOID Input(PDEVICE_OBJECT device,PKEYBOARD_INPUT_DATA first,
                  PKEYBOARD_INPUT_DATA end,PULONG consumed)
{
    BOARD *b=Board(WdfWdmDeviceGetWdfDeviceHandle(device));
    CONNECT_DATA upper;
    ULONG used=0;
    KeAcquireSpinLockAtDpcLevel(&b->lock);
    upper=b->upper;
    KeReleaseSpinLockFromDpcLevel(&b->lock);
    *consumed=0;
    while (first<end) {
        int active;
        KeAcquireSpinLockAtDpcLevel(&b->lock);
        active=QdLive(&b->lease,KeQueryInterruptTime());
        KeReleaseSpinLockFromDpcLevel(&b->lock);
        if (!active || (first->Flags & KEY_BREAK)) {
            used=0;
            ((PSERVICE_CALLBACK_ROUTINE)upper.ClassService)(upper.ClassDeviceObject,
                first,active ? first+1 : end,&used);
            *consumed+=used;
            if (!active || !used) return;
        } else ++*consumed;
        ++first;
    }
}
