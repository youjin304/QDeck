// Pure policy. The caller serializes transitions and supplies interrupt time (100 ns).
#pragma once
typedef unsigned long long QD_TIME;
typedef struct {
    const void *owner;
    QD_TIME opened, until;
    int armed;
} QD_LEASE;

#define QD_TTL 15000000ULL

static void QdRelease(QD_LEASE *s)
{
    s->owner = 0;
    s->opened = s->until = 0;
    s->armed = 0;
}

static int QdOpen(QD_LEASE *s, const void *owner, QD_TIME now)
{
    if (!owner || s->owner || now > ~0ULL - QD_TTL) return 0;
    s->owner = owner;
    s->opened = now;
    s->until = now + QD_TTL;
    s->armed = 0;
    return 1;
}

static int QdLive(QD_LEASE *s, QD_TIME now)
{
    if (!s->owner || now < s->opened || now >= s->until) {
        QdRelease(s);
        return 0;
    }
    return s->armed;
}

// One-shot watchdog. A queued callback may belong to an earlier owner or
// deadline. Always evaluate the current lease under the board lock.
static __inline QD_TIME QdWatchdog(QD_LEASE *s, QD_TIME now)
{
    return QdLive(s, now) ? s->until - now : 0;
}

// ARM exactly once per file. A late renewal cannot revive an expired file.
static int QdPulse(QD_LEASE *s, const void *owner, QD_TIME now, int arm)
{
    if (!owner || owner != s->owner) return 0;
    (void)QdLive(s, now);
    if (!s->owner || arm == s->armed || now > ~0ULL - QD_TTL) {
        QdRelease(s);
        return 0;
    }
    s->armed = 1;
    s->until = now + QD_TTL;
    return 1;
}

static void QdClose(QD_LEASE *s, const void *owner)
{
    if (owner == s->owner) QdRelease(s);
}
