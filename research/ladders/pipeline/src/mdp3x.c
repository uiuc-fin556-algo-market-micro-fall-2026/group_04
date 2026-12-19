/* mdp3x -- CME MDP 3.0 extractor for Databento-style Globex pcaps.
 *
 * Reads one classic pcap stream on stdin, e.g.
 *   zstd -dc dc3-glbx-a-20250203T150000.pcap.zst | mdp3x discover > disc.tsv
 *   zstd -dc ... | mdp3x extract --sids sids.txt [--ports 14310,14344] [--mbo | --mbo-only] --out out/20250203T150000
 *
 * discover: per-port packet/template counts, per-SecurityID activity (book entries, trades,
 *           volume, last trade price), instrument definitions (54/56), sequence gaps.
 * extract:  binary book/trade/snapshot records (src/records.h) for the target SecurityIDs,
 *           plus a TSV of channel resets, security status changes and sequence gaps.
 *           --mbo adds market-by-order records (MboRec: order entries of templates 46, 47, 48);
 *           --mbo-only writes only the MBO records and the event TSV.
 *
 * All message offsets come from src/mdp3_layout.h, generated from CME's SBE schema.
 * Assumes a little-endian host (x86-64 and arm64 both are; checked at startup). */
#define _GNU_SOURCE   /* F_SETPIPE_SZ on Linux; harmless elsewhere */
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "mdp3_layout.h"
#include "records.h"

/* ---------- byte helpers ---------- */
static inline uint16_t rd16(const uint8_t *p) { uint16_t v; memcpy(&v, p, 2); return v; }
static inline uint32_t rd32(const uint8_t *p) { uint32_t v; memcpy(&v, p, 4); return v; }
static inline uint64_t rd64(const uint8_t *p) { uint64_t v; memcpy(&v, p, 8); return v; }
static inline uint16_t be16(const uint8_t *p) { return (uint16_t)((p[0] << 8) | p[1]); }

static void die(const char *msg) { fprintf(stderr, "mdp3x: %s\n", msg); exit(2); }

/* ---------- buffered stdin reader ----------
 * read(2), not fread: fread on a pipe blocks until the whole 64 MB request is filled, so
 * `zstd -dc | mdp3x` would alternate (zstd idle while we parse, we idle while it fills)
 * instead of running both processes concurrently. read(2) returns whatever is ready. */
typedef struct { uint8_t *buf; size_t cap, len, pos; int eof; } Reader;

static int need(Reader *r, size_t n) {
    if (r->len - r->pos >= n) return 1;
    if (r->pos) {
        memmove(r->buf, r->buf + r->pos, r->len - r->pos);
        r->len -= r->pos;
        r->pos = 0;
    }
    if (n > r->cap) {
        r->cap = n * 2;
        r->buf = realloc(r->buf, r->cap);
        if (!r->buf) die("out of memory");
    }
    while (r->len < n && !r->eof) {
        ssize_t got = read(STDIN_FILENO, r->buf + r->len, r->cap - r->len);
        if (got < 0) {
            if (errno == EINTR) continue;
            die("read error on stdin");
        }
        if (got == 0) r->eof = 1;
        r->len += (size_t)got;
    }
    return r->len - r->pos >= n;
}

/* ---------- open-addressing table keyed by SecurityID ---------- */
typedef struct {
    int32_t sid;          /* 0 = empty slot */
    uint16_t port;
    uint8_t used;
    uint64_t book, book_outright, book_implied, trades, volume, snaps;
    int64_t last_px;
    uint64_t first_ns, last_ns;
    uint64_t secdef_update;   /* last LastUpdateTime emitted for a secdef, 0 = none */
} SidStat;

typedef struct { SidStat *slot; size_t mask, n; } SidTable;

static void sidtab_init(SidTable *t, size_t log2cap) {
    t->mask = ((size_t)1 << log2cap) - 1;
    t->slot = calloc(t->mask + 1, sizeof(SidStat));
    t->n = 0;
    if (!t->slot) die("out of memory (sid table)");
}

static SidStat *sidtab_get(SidTable *t, int32_t sid, int create) {
    size_t h = ((uint32_t)sid * 2654435761u) & t->mask;
    for (size_t i = 0; i <= t->mask; i++) {
        SidStat *s = &t->slot[(h + i) & t->mask];
        if (s->used && s->sid == sid) return s;
        if (!s->used) {
            if (!create) return NULL;
            if (t->n * 10 > t->mask * 7) die("sid table full; raise its size");
            s->used = 1;
            s->sid = sid;
            t->n++;
            return s;
        }
    }
    return NULL;
}

/* ---------- global state ---------- */
enum { MODE_DISCOVER, MODE_EXTRACT };
static int mode;
static uint8_t port_on[65536];          /* extract: ports to decode (all if no --ports) */
static uint32_t last_seq[65536];
static uint8_t have_seq[65536];
static uint64_t port_pkts[65536], port_msgs[65536], port_bytes[65536], port_gaps[65536],
                port_missing[65536], port_backwards[65536], port_resets[65536];
static uint64_t tmpl_count[65536][8];   /* per-port counts for templates of interest */
static const int TMPL_IDS[8] = {4, 30, 46, 47, 48, 52, 54, 56};
static uint64_t tmpl_total[1024];       /* per-template totals across ports */

static SidTable stats;                  /* discover: per-SID activity; extract: secdef dedup */
static SidTable targets;                /* extract: target SIDs */

static FILE *f_book, *f_trade, *f_snap, *f_evt, *f_secdef, *f_mbo;
static uint64_t n_book, n_trade, n_snap, n_mbo;
/* MBO quality counters: order entries whose ReferenceID does not point at an MBP entry of the
 * message, order groups that do not fit the message, trade messages whose orders cannot be tied
 * to a single SecurityID, and messages whose groups end before the message does. */
static uint64_t mbo_badref, mbo_badgrp, mbo_ambig_sid, mbo_tail;

static struct {
    uint64_t records, bytes, non_ipv4, non_udp, frags, truncated, mdp_pkts, short_mdp,
             msgs, malformed, other_schema, first_ns, last_ns;
    uint32_t linktype;
    int ns_res;
} st;

static int tmpl_index(uint16_t tid) {
    for (int i = 0; i < 8; i++) if (TMPL_IDS[i] == tid) return i;
    return -1;
}

static void trim_copy(char *dst, const uint8_t *src, size_t n) {
    size_t k = 0;
    for (size_t i = 0; i < n && src[i]; i++) dst[k++] = (src[i] == '\t' || src[i] == '\n') ? ' ' : (char)src[i];
    while (k && dst[k - 1] == ' ') k--;
    dst[k] = 0;
}

/* Returns pointer to the first entry of a repeating group (groupSize: uint16 blockLength, uint8 numInGroup). */
static const uint8_t *group_at(const uint8_t *body, size_t blen, size_t off, uint16_t *gbl, uint8_t *num) {
    if (off + 3 > blen) return NULL;
    *gbl = rd16(body + off);
    *num = body[off + 2];
    if (off + 3 + (size_t)(*gbl) * (*num) > blen) return NULL;
    return body + off + 3;
}

/* Same for groupSize8Byte (uint16 blockLength, 5 padding bytes, uint8 numInGroup). */
static const uint8_t *group8_at(const uint8_t *body, size_t blen, size_t off, uint16_t *gbl, uint8_t *num) {
    if (off + GROUPSIZE8_HDR > blen) return NULL;
    *gbl = rd16(body + off);
    *num = body[off + GROUPSIZE8_NUM];
    if (off + GROUPSIZE8_HDR + (size_t)(*gbl) * (*num) > blen) return NULL;
    return body + off + GROUPSIZE8_HDR;
}

static void put_mbo(const MboRec *r) {
    fwrite(r, sizeof *r, 1, f_mbo);
    n_mbo++;
}

/* ---------- message handlers ---------- */
static void on_book46(uint64_t ts, uint16_t port, uint32_t seq, const uint8_t *body, size_t blen, uint16_t bl) {
    if (bl < T46_MATCHEVENTINDICATOR + 1) { st.malformed++; return; }
    uint64_t transact = rd64(body + T46_TRANSACTTIME);
    uint8_t mei = body[T46_MATCHEVENTINDICATOR];
    uint16_t gbl; uint8_t num;
    const uint8_t *e = group_at(body, blen, bl, &gbl, &num);
    if (!e || gbl < T46_NOMDENTRIES_MDENTRYTYPE + 1) { st.malformed++; return; }
    const uint8_t *e0 = e;
    int any_target = 0;
    for (unsigned i = 0; i < num; i++, e += gbl) {
        int32_t sid = (int32_t)rd32(e + T46_NOMDENTRIES_SECURITYID);
        char etype = (char)e[T46_NOMDENTRIES_MDENTRYTYPE];
        if (mode == MODE_DISCOVER) {
            SidStat *s = sidtab_get(&stats, sid, 1);
            if (!s->port) s->port = port;
            s->book++;
            if (etype == '0' || etype == '1') s->book_outright++;
            else if (etype == 'E' || etype == 'F') s->book_implied++;
            if (!s->first_ns) s->first_ns = ts;
            s->last_ns = ts;
        } else if (sidtab_get(&targets, sid, 0)) {
            any_target = 1;
            if (!f_book) continue;
            BookRec r = {0};
            r.ts = ts; r.transact = transact; r.msgseq = seq; r.sid = sid; r.port = port; r.mei = mei;
            r.px = (int64_t)rd64(e + T46_NOMDENTRIES_MDENTRYPX);
            r.size = (int32_t)rd32(e + T46_NOMDENTRIES_MDENTRYSIZE);
            r.rptseq = rd32(e + T46_NOMDENTRIES_RPTSEQ);
            r.norders = (int32_t)rd32(e + T46_NOMDENTRIES_NUMBEROFORDERS);
            r.level = e[T46_NOMDENTRIES_MDPRICELEVEL];
            r.action = e[T46_NOMDENTRIES_MDUPDATEACTION];
            r.etype = etype;
            fwrite(&r, sizeof r, 1, f_book);
            n_book++;
        }
    }
    if (!f_mbo || !any_target) return;
    /* Order entries follow the MBP entries; each points at its MBP entry through ReferenceID. */
    size_t off = bl + GROUPSIZE_HDR + (size_t)gbl * num;
    uint16_t ogbl; uint8_t onum;
    const uint8_t *o = group8_at(body, blen, off, &ogbl, &onum);
    if (!o || (onum && ogbl < T46_NOORDERIDENTRIES_ORDERUPDATEACTION + 1)) { mbo_badgrp++; return; }
    if (off + GROUPSIZE8_HDR + (size_t)ogbl * onum != blen) mbo_tail++;
    for (unsigned i = 0; i < onum; i++, o += ogbl) {
        uint8_t ref = o[T46_NOORDERIDENTRIES_REFERENCEID];
        if (ref == 0 || ref > num) { mbo_badref++; continue; }     /* 255 = null */
        const uint8_t *m = e0 + (size_t)(ref - 1) * gbl;
        int32_t sid = (int32_t)rd32(m + T46_NOMDENTRIES_SECURITYID);
        if (!sidtab_get(&targets, sid, 0)) continue;
        MboRec r = {0};
        r.ts = ts; r.transact = transact; r.msgseq = seq; r.sid = sid; r.port = port; r.mei = mei;
        r.px = (int64_t)rd64(m + T46_NOMDENTRIES_MDENTRYPX);
        r.rptseq = rd32(m + T46_NOMDENTRIES_RPTSEQ);
        r.side = (char)m[T46_NOMDENTRIES_MDENTRYTYPE];
        r.order_id = rd64(o + T46_NOORDERIDENTRIES_ORDERID);
        r.priority = rd64(o + T46_NOORDERIDENTRIES_MDORDERPRIORITY);
        r.qty = (int32_t)rd32(o + T46_NOORDERIDENTRIES_MDDISPLAYQTY);
        r.action = o[T46_NOORDERIDENTRIES_ORDERUPDATEACTION];
        r.ref = ref;
        r.src = 46;
        put_mbo(&r);
    }
}

static void on_book47(uint64_t ts, uint16_t port, uint32_t seq, const uint8_t *body, size_t blen, uint16_t bl) {
    if (!f_mbo) return;
    if (bl < T47_MATCHEVENTINDICATOR + 1) { st.malformed++; return; }
    uint64_t transact = rd64(body + T47_TRANSACTTIME);
    uint8_t mei = body[T47_MATCHEVENTINDICATOR];
    uint16_t gbl; uint8_t num;
    const uint8_t *e = group_at(body, blen, bl, &gbl, &num);
    if (!e || (num && gbl < T47_NOMDENTRIES_MDENTRYTYPE + 1)) { mbo_badgrp++; return; }
    if (bl + GROUPSIZE_HDR + (size_t)gbl * num != blen) mbo_tail++;
    for (unsigned i = 0; i < num; i++, e += gbl) {
        int32_t sid = (int32_t)rd32(e + T47_NOMDENTRIES_SECURITYID);
        if (!sidtab_get(&targets, sid, 0)) continue;
        MboRec r = {0};
        r.ts = ts; r.transact = transact; r.msgseq = seq; r.sid = sid; r.port = port; r.mei = mei;
        r.px = (int64_t)rd64(e + T47_NOMDENTRIES_MDENTRYPX);
        r.side = (char)e[T47_NOMDENTRIES_MDENTRYTYPE];
        r.order_id = rd64(e + T47_NOMDENTRIES_ORDERID);
        r.priority = rd64(e + T47_NOMDENTRIES_MDORDERPRIORITY);
        r.qty = (int32_t)rd32(e + T47_NOMDENTRIES_MDDISPLAYQTY);
        r.action = e[T47_NOMDENTRIES_MDUPDATEACTION];
        r.src = 47;
        put_mbo(&r);
    }
}

static void on_trade48(uint64_t ts, uint16_t port, uint32_t seq, const uint8_t *body, size_t blen, uint16_t bl) {
    if (bl < T48_MATCHEVENTINDICATOR + 1) { st.malformed++; return; }
    uint64_t transact = rd64(body + T48_TRANSACTTIME);
    uint8_t mei = body[T48_MATCHEVENTINDICATOR];
    uint16_t gbl; uint8_t num;
    const uint8_t *e = group_at(body, blen, bl, &gbl, &num);
    if (!e || gbl < T48_NOMDENTRIES_MDTRADEENTRYID + 4) { st.malformed++; return; }
    const uint8_t *e0 = e;
    int32_t first_target = 0, sid0 = 0;
    int any_target = 0, same_sid = 1;
    for (unsigned i = 0; i < num; i++, e += gbl) {
        int32_t sid = (int32_t)rd32(e + T48_NOMDENTRIES_SECURITYID);
        int64_t px = (int64_t)rd64(e + T48_NOMDENTRIES_MDENTRYPX);
        int32_t size = (int32_t)rd32(e + T48_NOMDENTRIES_MDENTRYSIZE);
        if (i == 0) sid0 = sid;
        else if (sid != sid0) same_sid = 0;
        if (mode == MODE_DISCOVER) {
            SidStat *s = sidtab_get(&stats, sid, 1);
            if (!s->port) s->port = port;
            s->trades++;
            if (size > 0) s->volume += (uint64_t)size;
            s->last_px = px;
            if (!s->first_ns) s->first_ns = ts;
            s->last_ns = ts;
        } else if (sidtab_get(&targets, sid, 0)) {
            if (!any_target) first_target = sid;
            any_target = 1;
            if (!f_trade) continue;
            TradeRec r = {0};
            r.ts = ts; r.transact = transact; r.msgseq = seq; r.sid = sid; r.port = port; r.mei = mei;
            r.px = px; r.size = size;
            r.rptseq = rd32(e + T48_NOMDENTRIES_RPTSEQ);
            r.norders = (int32_t)rd32(e + T48_NOMDENTRIES_NUMBEROFORDERS);
            r.aggressor = e[T48_NOMDENTRIES_AGGRESSORSIDE];
            r.action = e[T48_NOMDENTRIES_MDUPDATEACTION];
            r.tradeid = rd32(e + T48_NOMDENTRIES_MDTRADEENTRYID);
            fwrite(&r, sizeof r, 1, f_trade);
            n_trade++;
        }
    }
    if (!f_mbo || !any_target) return;
    size_t off = bl + GROUPSIZE_HDR + (size_t)gbl * num;
    uint16_t ogbl; uint8_t onum;
    const uint8_t *o = group8_at(body, blen, off, &ogbl, &onum);
    if (!o || (onum && ogbl < T48_NOORDERIDENTRIES_LASTQTY + 4)) { mbo_badgrp++; return; }
    if (off + GROUPSIZE8_HDR + (size_t)ogbl * onum != blen) mbo_tail++;
    if (onum && !same_sid) mbo_ambig_sid++;
    for (unsigned i = 0; i < onum; i++, o += ogbl) {
        MboRec r = {0};
        r.ts = ts; r.transact = transact; r.msgseq = seq; r.port = port; r.mei = mei;
        r.sid = same_sid ? sid0 : first_target;
        r.flags = (uint8_t)((same_sid ? 0 : 1) | (num == 1 ? 0 : 2));
        r.px = num == 1 ? (int64_t)rd64(e0 + T48_NOMDENTRIES_MDENTRYPX) : INT64_MAX;
        r.rptseq = num == 1 ? rd32(e0 + T48_NOMDENTRIES_RPTSEQ) : 0;
        r.order_id = rd64(o + T48_NOORDERIDENTRIES_ORDERID);
        r.qty = (int32_t)rd32(o + T48_NOORDERIDENTRIES_LASTQTY);
        r.ref = num;
        r.src = 48;
        put_mbo(&r);
    }
}

static void on_snap52(uint64_t ts, uint16_t port, uint32_t seq, const uint8_t *body, size_t blen, uint16_t bl) {
    if (bl < T52_MDSECURITYTRADINGSTATUS + 1) { st.malformed++; return; }
    int32_t sid = (int32_t)rd32(body + T52_SECURITYID);
    uint16_t gbl; uint8_t num;
    const uint8_t *e = group_at(body, blen, bl, &gbl, &num);
    if (!e || gbl < T52_NOMDENTRIES_MDENTRYTYPE + 1) { st.malformed++; return; }
    if (mode == MODE_DISCOVER) {
        SidStat *s = sidtab_get(&stats, sid, 1);
        if (!s->port) s->port = port;
        s->snaps += num;
        return;
    }
    if (!f_snap || !sidtab_get(&targets, sid, 0)) return;
    for (unsigned i = 0; i < num; i++, e += gbl) {
        SnapRec r = {0};
        r.ts = ts; r.msgseq = seq; r.sid = sid; r.port = port;
        r.transact = rd64(body + T52_TRANSACTTIME);
        r.rptseq = rd32(body + T52_RPTSEQ);
        r.lastmsgseq = rd32(body + T52_LASTMSGSEQNUMPROCESSED);
        r.status = body[T52_MDSECURITYTRADINGSTATUS];
        r.px = (int64_t)rd64(e + T52_NOMDENTRIES_MDENTRYPX);
        r.size = (int32_t)rd32(e + T52_NOMDENTRIES_MDENTRYSIZE);
        r.norders = (int32_t)rd32(e + T52_NOMDENTRIES_NUMBEROFORDERS);
        r.level = (int8_t)e[T52_NOMDENTRIES_MDPRICELEVEL];
        r.etype = (char)e[T52_NOMDENTRIES_MDENTRYTYPE];
        fwrite(&r, sizeof r, 1, f_snap);
        n_snap++;
    }
}

static void on_reset4(uint64_t ts, uint16_t port, uint32_t seq, const uint8_t *body, size_t blen, uint16_t bl) {
    port_resets[port]++;
    if (mode != MODE_EXTRACT || !f_evt) return;
    uint16_t gbl; uint8_t num;
    const uint8_t *e = group_at(body, blen, bl, &gbl, &num);
    int applid = (e && num && gbl >= 2) ? (int16_t)rd16(e + T4_NOMDENTRIES_APPLID) : -1;
    fprintf(f_evt, "R\t%llu\t%u\t%u\t%d\t%llu\n", (unsigned long long)ts, port, seq, applid,
            (unsigned long long)rd64(body + T4_TRANSACTTIME));
}

static void on_status30(uint64_t ts, uint16_t port, uint32_t seq, const uint8_t *body, size_t blen, uint16_t bl) {
    (void)blen;
    if (mode != MODE_EXTRACT || bl < T30_SECURITYTRADINGEVENT + 1) return;
    int32_t sid = (int32_t)rd32(body + T30_SECURITYID);
    if (sid != INT32_MAX && !sidtab_get(&targets, sid, 0)) return;  /* null SID = group-wide status */
    char grp[8], asset[8];
    trim_copy(grp, body + T30_SECURITYGROUP, 6);
    trim_copy(asset, body + T30_ASSET, 6);
    fprintf(f_evt, "S\t%llu\t%u\t%u\t%d\t%s\t%s\t%u\t%u\t%u\t%u\n", (unsigned long long)ts, port, seq,
            sid == INT32_MAX ? -1 : sid, grp, asset, rd16(body + T30_TRADEDATE),
            body[T30_SECURITYTRADINGSTATUS], body[T30_SECURITYTRADINGEVENT], body[T30_HALTREASON]);
}

static void on_secdef(uint16_t tid, uint16_t port, const uint8_t *body, uint16_t bl) {
    if (mode == MODE_EXTRACT && !f_secdef) return;
    int is54 = (tid == 54);
    if (bl < (is54 ? T54_DISPLAYFACTOR + 8 : T56_DISPLAYFACTOR + 8)) { st.malformed++; return; }
    int32_t sid = (int32_t)rd32(body + (is54 ? T54_SECURITYID : T56_SECURITYID));
    uint64_t upd = rd64(body + (is54 ? T54_LASTUPDATETIME : T56_LASTUPDATETIME));
    SidStat *s = sidtab_get(&stats, sid, 1);
    if (s->secdef_update == upd + 1) return;     /* already emitted this version */
    s->secdef_update = upd + 1;
    if (!s->port) s->port = port;
    char sym[24], grp[8], asset[8], stype[8], ccy[4];
    trim_copy(sym, body + (is54 ? T54_SYMBOL : T56_SYMBOL), 20);
    trim_copy(grp, body + (is54 ? T54_SECURITYGROUP : T56_SECURITYGROUP), 6);
    trim_copy(asset, body + (is54 ? T54_ASSET : T56_ASSET), 6);
    trim_copy(stype, body + (is54 ? T54_SECURITYTYPE : T56_SECURITYTYPE), 6);
    trim_copy(ccy, body + (is54 ? T54_CURRENCY : T56_CURRENCY), 3);
    const uint8_t *mmy = body + (is54 ? T54_MATURITYMONTHYEAR : T56_MATURITYMONTHYEAR);
    int64_t tick = (int64_t)rd64(body + (is54 ? T54_MINPRICEINCREMENT : T56_MINPRICEINCREMENT));
    int64_t disp = (int64_t)rd64(body + (is54 ? T54_DISPLAYFACTOR : T56_DISPLAYFACTOR));
    FILE *out = (mode == MODE_DISCOVER) ? stdout : f_secdef;
    fprintf(out, "D\t%u\t%u\t%d\t%s\t%s\t%s\t%s\t%04u%02u\t%.9g\t%.9g\t%s\t%d\t%c\t%llu\n",
            port, tid, sid, sym, grp, asset, stype, rd16(mmy), mmy[2],
            tick == INT64_MAX ? -1.0 : tick * 1e-9, disp * 1e-9, ccy,
            (int16_t)rd16(body + (is54 ? T54_APPLID : T56_APPLID)),
            body[is54 ? T54_SECURITYUPDATEACTION : T56_SECURITYUPDATEACTION], (unsigned long long)upd);
}

/* ---------- MDP packet ---------- */
static void on_mdp(uint64_t ts, uint16_t port, const uint8_t *pl, size_t plen) {
    if (plen < 12) { st.short_mdp++; return; }
    st.mdp_pkts++;
    uint32_t seq = rd32(pl);
    port_pkts[port]++;
    port_bytes[port] += plen;
    if (have_seq[port]) {
        uint32_t expect = last_seq[port] + 1;
        if (seq != expect) {
            if (seq > expect) {
                port_gaps[port]++;
                port_missing[port] += seq - expect;
                if (mode == MODE_EXTRACT && f_evt)
                    fprintf(f_evt, "G\t%llu\t%u\t%u\t%u\n", (unsigned long long)ts, port, expect, seq);
            } else {
                port_backwards[port]++;
                if (mode == MODE_EXTRACT && f_evt)
                    fprintf(f_evt, "B\t%llu\t%u\t%u\t%u\n", (unsigned long long)ts, port, last_seq[port], seq);
            }
        }
    }
    have_seq[port] = 1;
    last_seq[port] = seq;

    size_t pos = 12;
    while (pos + 2 <= plen) {
        uint16_t msize = rd16(pl + pos);
        if (msize < 10 || pos + msize > plen) { st.malformed++; break; }
        const uint8_t *m = pl + pos + 2;
        uint16_t bl = rd16(m), tid = rd16(m + 2), schema = rd16(m + 4);
        const uint8_t *body = m + 8;
        size_t blen = (size_t)msize - 10;
        st.msgs++;
        port_msgs[port]++;
        if (tid < 1024) tmpl_total[tid]++;
        int ti = tmpl_index(tid);
        if (ti >= 0) tmpl_count[port][ti]++;
        if (schema != MDP3_SCHEMA_ID) { st.other_schema++; pos += msize; continue; }
        if (bl > blen) { st.malformed++; pos += msize; continue; }
        switch (tid) {
            case 46: on_book46(ts, port, seq, body, blen, bl); break;
            case 47: if (mode == MODE_EXTRACT) on_book47(ts, port, seq, body, blen, bl); break;
            case 48: on_trade48(ts, port, seq, body, blen, bl); break;
            case 52: on_snap52(ts, port, seq, body, blen, bl); break;
            case 4:  on_reset4(ts, port, seq, body, blen, bl); break;
            case 30: on_status30(ts, port, seq, body, blen, bl); break;
            case 54: case 56: on_secdef(tid, port, body, bl); break;
            default: break;
        }
        pos += msize;
    }
}

/* ---------- link / IP / UDP ---------- */
static void on_frame(uint64_t ts, const uint8_t *p, uint32_t n) {
    uint32_t ip;
    switch (st.linktype) {
        case 1: {                                   /* Ethernet, optional 802.1Q / QinQ tags */
            if (n < 14) { st.non_ipv4++; return; }
            uint16_t et = be16(p + 12);
            ip = 14;
            while ((et == 0x8100 || et == 0x88a8) && n >= ip + 4) { et = be16(p + ip + 2); ip += 4; }
            if (et != 0x0800) { st.non_ipv4++; return; }
            break;
        }
        case 113:                                   /* Linux cooked v1 */
            if (n < 16 || be16(p + 14) != 0x0800) { st.non_ipv4++; return; }
            ip = 16; break;
        case 276:                                   /* Linux cooked v2 */
            if (n < 20 || be16(p) != 0x0800) { st.non_ipv4++; return; }
            ip = 20; break;
        case 12: case 14: case 101: case 228:       /* raw IP */
            ip = 0; break;
        default:
            st.non_ipv4++; return;
    }
    if (n < ip + 20 || (p[ip] >> 4) != 4) { st.non_ipv4++; return; }
    uint32_t ihl = (uint32_t)(p[ip] & 0x0F) * 4;
    if (ihl < 20 || n < ip + ihl + 8) { st.truncated++; return; }
    if (p[ip + 9] != 17) { st.non_udp++; return; }
    if (be16(p + ip + 6) & 0x3FFF) { st.frags++; return; }  /* MF flag or fragment offset */
    const uint8_t *udp = p + ip + ihl;
    uint16_t dport = be16(udp + 2), ulen = be16(udp + 4);
    if (ulen < 8) { st.truncated++; return; }
    size_t plen = (size_t)ulen - 8, avail = n - (ip + ihl + 8);
    if (plen > avail) { st.truncated++; plen = avail; }
    if (mode == MODE_EXTRACT && !port_on[dport]) return;
    on_mdp(ts, dport, udp + 8, plen);
}

/* ---------- output ---------- */
static void print_discover(void) {
    for (int p = 0; p < 65536; p++) {
        if (!port_pkts[p]) continue;
        printf("P\t%d\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu", p, (unsigned long long)port_pkts[p],
               (unsigned long long)port_msgs[p], (unsigned long long)port_bytes[p],
               (unsigned long long)port_gaps[p], (unsigned long long)port_missing[p],
               (unsigned long long)port_backwards[p], (unsigned long long)port_resets[p]);
        for (int i = 0; i < 8; i++) printf("\t%llu", (unsigned long long)tmpl_count[p][i]);
        printf("\n");
    }
    for (size_t i = 0; i <= stats.mask; i++) {
        SidStat *s = &stats.slot[i];
        if (!s->used || (!s->book && !s->trades && !s->snaps)) continue;
        printf("S\t%u\t%d\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%.9g\t%llu\t%llu\n", s->port, s->sid,
               (unsigned long long)s->book, (unsigned long long)s->book_outright,
               (unsigned long long)s->book_implied, (unsigned long long)s->trades,
               (unsigned long long)s->volume, (unsigned long long)s->snaps,
               s->trades ? s->last_px * 1e-9 : -1.0, (unsigned long long)s->first_ns,
               (unsigned long long)s->last_ns);
    }
    for (int t = 0; t < 1024; t++)
        if (tmpl_total[t]) printf("T\t%d\t%llu\n", t, (unsigned long long)tmpl_total[t]);
}

static void print_stats(FILE *out) {
    fprintf(out,
            "F\trecords=%llu\tbytes=%llu\tlinktype=%u\tts=%s\tnon_ipv4=%llu\tnon_udp=%llu\tfrags=%llu"
            "\ttruncated=%llu\tmdp_pkts=%llu\tshort_mdp=%llu\tmsgs=%llu\tmalformed=%llu\tother_schema=%llu"
            "\tfirst_ns=%llu\tlast_ns=%llu\tbook=%llu\ttrade=%llu\tsnap=%llu\tmbo=%llu\tmbo_badref=%llu"
            "\tmbo_badgrp=%llu\tmbo_ambig_sid=%llu\tmbo_tail=%llu\n",
            (unsigned long long)st.records, (unsigned long long)st.bytes, st.linktype, st.ns_res ? "ns" : "us",
            (unsigned long long)st.non_ipv4, (unsigned long long)st.non_udp, (unsigned long long)st.frags,
            (unsigned long long)st.truncated, (unsigned long long)st.mdp_pkts, (unsigned long long)st.short_mdp,
            (unsigned long long)st.msgs, (unsigned long long)st.malformed, (unsigned long long)st.other_schema,
            (unsigned long long)st.first_ns, (unsigned long long)st.last_ns, (unsigned long long)n_book,
            (unsigned long long)n_trade, (unsigned long long)n_snap, (unsigned long long)n_mbo,
            (unsigned long long)mbo_badref, (unsigned long long)mbo_badgrp, (unsigned long long)mbo_ambig_sid,
            (unsigned long long)mbo_tail);
}

static FILE *open_out(const char *prefix, const char *suffix, const char *fmode) {
    char path[4096];
    snprintf(path, sizeof path, "%s.%s", prefix, suffix);
    FILE *f = fopen(path, fmode);
    if (!f) { fprintf(stderr, "mdp3x: cannot open %s: %s\n", path, strerror(errno)); exit(2); }
    setvbuf(f, NULL, _IOFBF, 4 << 20);
    return f;
}

/* ---------- pack / unpack: compression-friendly layout for the 56- and 64-byte records ----------
 * Records are cut into blocks of up to PACK_BLOCK. Inside a block:
 *   - ts (u64 @0), transact (u64 @8) and msgseq (u32 @24) become deltas from the previous record;
 *   - px (i64 @16) and rptseq (u32 @32) become deltas from the previous record of the same sid
 *     (sid @28 is left untouched, so unpack can find the same state);
 *   - 64-byte MBO records also: order_id (u64 @40) delta from the previous record, priority
 *     (u64 @48) delta from the previous record of the same sid;
 *   - then the bytes are transposed (all byte 0s, then all byte 1s, ...).
 * Block layout: u32 magic ("YYP1" for 56-byte, "YYP2" for 64-byte records), u32 nrec,
 * nrec*size transposed bytes. unpack reads the record size from the magic. Lossless; tested.
 * Usage: mdp3x pack [--rec 64] < x.bin | zstd > x.pk.zst ;  zstd -dc x.pk.zst | mdp3x unpack > x.bin */
#define PACK_MAGIC 0x31505959u
#define PACK_MAGIC64 0x32505959u
#define PACK_BLOCK 65536u
#define REC_MAX 64u
#define PACK_SLOTS 8192u   /* > 2x the 4096 target-sid cap, so the probe always ends */

typedef struct { int32_t sid; uint8_t used; int64_t px; uint32_t rs; uint64_t prio; } PackState;

static inline void wr32(uint8_t *p, uint32_t v) { memcpy(p, &v, 4); }
static inline void wr64(uint8_t *p, uint64_t v) { memcpy(p, &v, 8); }

static void pack_xform(uint8_t *rec, size_t n, size_t rsz, int inverse, PackState *tab) {
    memset(tab, 0, PACK_SLOTS * sizeof *tab);
    uint64_t pt = 0, px8 = 0, poid = 0;
    uint32_t pm = 0;
    for (size_t i = 0; i < n; i++) {
        uint8_t *r = rec + i * rsz;
        int32_t sid = (int32_t)rd32(r + 28);
        size_t h = ((uint32_t)sid * 2654435761u) & (PACK_SLOTS - 1);
        while (tab[h].used && tab[h].sid != sid) h = (h + 1) & (PACK_SLOTS - 1);
        if (!tab[h].used) { tab[h].used = 1; tab[h].sid = sid; }
        uint64_t t = rd64(r), x = rd64(r + 8), px = rd64(r + 16);
        uint32_t m = rd32(r + 24), rs = rd32(r + 32);
        if (!inverse) {
            wr64(r, t - pt); wr64(r + 8, x - px8); wr32(r + 24, m - pm);
            wr64(r + 16, px - (uint64_t)tab[h].px); wr32(r + 32, rs - tab[h].rs);
        } else {
            t += pt; x += px8; m += pm; px += (uint64_t)tab[h].px; rs += tab[h].rs;
            wr64(r, t); wr64(r + 8, x); wr32(r + 24, m); wr64(r + 16, px); wr32(r + 32, rs);
        }
        pt = t; px8 = x; pm = m; tab[h].px = (int64_t)px; tab[h].rs = rs;
        if (rsz == 64) {
            uint64_t oid = rd64(r + 40), pr = rd64(r + 48);
            if (!inverse) { wr64(r + 40, oid - poid); wr64(r + 48, pr - tab[h].prio); }
            else { oid += poid; pr += tab[h].prio; wr64(r + 40, oid); wr64(r + 48, pr); }
            poid = oid; tab[h].prio = pr;
        }
    }
}

static size_t read_full(uint8_t *buf, size_t n) {
    size_t got = 0;
    while (got < n) {
        ssize_t k = read(STDIN_FILENO, buf + got, n - got);
        if (k < 0) { if (errno == EINTR) continue; die("read error on stdin"); }
        if (k == 0) break;
        got += (size_t)k;
    }
    return got;
}

static int run_pack(int unpack, size_t rsz) {
    size_t cap = (size_t)PACK_BLOCK * REC_MAX;
    uint8_t *a = malloc(cap), *b = malloc(cap);
    PackState *tab = malloc(PACK_SLOTS * sizeof *tab);
    if (!a || !b || !tab) die("out of memory");
    setvbuf(stdout, NULL, _IOFBF, 4 << 20);
    for (;;) {
        size_t n;
        if (!unpack) {
            size_t got = read_full(a, (size_t)PACK_BLOCK * rsz);
            if (got == 0) break;
            if (got % rsz) die("pack: input is not a whole number of records of the given size");
            n = got / rsz;
            pack_xform(a, n, rsz, 0, tab);
            for (size_t i = 0; i < n; i++)
                for (size_t j = 0; j < rsz; j++) b[j * n + i] = a[i * rsz + j];
            uint32_t hdr[2] = {rsz == 64 ? PACK_MAGIC64 : PACK_MAGIC, (uint32_t)n};
            if (fwrite(hdr, 4, 2, stdout) != 2 || fwrite(b, rsz, n, stdout) != n) die("pack: write error");
        } else {
            uint32_t hdr[2];
            size_t got = read_full((uint8_t *)hdr, sizeof hdr);
            if (got == 0) break;
            if (got != sizeof hdr || (hdr[0] != PACK_MAGIC && hdr[0] != PACK_MAGIC64) || hdr[1] == 0
                || hdr[1] > PACK_BLOCK)
                die("unpack: bad block header (not mdp3x pack output, or truncated)");
            rsz = hdr[0] == PACK_MAGIC64 ? 64 : 56;
            n = hdr[1];
            if (read_full(b, n * rsz) != n * rsz) die("unpack: truncated block");
            for (size_t i = 0; i < n; i++)
                for (size_t j = 0; j < rsz; j++) a[i * rsz + j] = b[j * n + i];
            pack_xform(a, n, rsz, 1, tab);
            if (fwrite(a, rsz, n, stdout) != n) die("unpack: write error");
        }
    }
    if (fflush(stdout)) die("write error on stdout");
    free(a); free(b); free(tab);
    return 0;
}

static void usage(void) {
    fprintf(stderr,
            "usage: mdp3x discover < file.pcap\n"
            "       mdp3x extract --sids FILE [--ports P1,P2,...] [--mbo | --mbo-only] --out PREFIX < file.pcap\n"
            "       mdp3x pack [--rec 64] < records.bin > records.pk      (then zstd; 64 for .mbo.bin)\n"
            "       mdp3x unpack < records.pk > records.bin\n");
    exit(2);
}

int main(int argc, char **argv) {
    uint16_t one = 1;
    if (*(uint8_t *)&one != 1) die("big-endian host not supported");
    if (argc < 2) usage();
    const char *sids_path = NULL, *ports_arg = NULL, *out_prefix = NULL;
    int want_mbo = 0, mbo_only = 0;
    if (!strcmp(argv[1], "pack") && argc == 2) return run_pack(0, 56);
    if (!strcmp(argv[1], "pack") && argc == 4 && !strcmp(argv[2], "--rec")) {
        if (!strcmp(argv[3], "56")) return run_pack(0, 56);
        if (!strcmp(argv[3], "64")) return run_pack(0, 64);
        usage();
    }
    if (!strcmp(argv[1], "unpack") && argc == 2) return run_pack(1, 0);
    if (!strcmp(argv[1], "discover")) mode = MODE_DISCOVER;
    else if (!strcmp(argv[1], "extract")) mode = MODE_EXTRACT;
    else usage();
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "--sids") && i + 1 < argc) sids_path = argv[++i];
        else if (!strcmp(argv[i], "--ports") && i + 1 < argc) ports_arg = argv[++i];
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out_prefix = argv[++i];
        else if (!strcmp(argv[i], "--mbo")) want_mbo = 1;
        else if (!strcmp(argv[i], "--mbo-only")) want_mbo = mbo_only = 1;
        else usage();
    }

    sidtab_init(&stats, mode == MODE_DISCOVER ? 21 : 20);
    if (mode == MODE_EXTRACT) {
        if (!sids_path || !out_prefix) usage();
        sidtab_init(&targets, 12);
        FILE *f = fopen(sids_path, "r");
        if (!f) die("cannot open --sids file");
        char line[256];
        while (fgets(line, sizeof line, f)) {
            char *end; long v = strtol(line, &end, 10);
            if (end != line) sidtab_get(&targets, (int32_t)v, 1);
        }
        fclose(f);
        if (!targets.n) die("no SecurityIDs in --sids file");
        if (ports_arg) {
            char *copy = strdup(ports_arg), *tok = strtok(copy, ",");
            for (; tok; tok = strtok(NULL, ",")) port_on[atoi(tok) & 0xFFFF] = 1;
            free(copy);
        } else {
            memset(port_on, 1, sizeof port_on);
        }
        if (!mbo_only) {
            f_book = open_out(out_prefix, "book.bin", "wb");
            f_trade = open_out(out_prefix, "trade.bin", "wb");
            f_snap = open_out(out_prefix, "snap.bin", "wb");
            f_secdef = open_out(out_prefix, "secdef.tsv", "w");
        }
        if (want_mbo) f_mbo = open_out(out_prefix, "mbo.bin", "wb");
        f_evt = open_out(out_prefix, "evt.tsv", "w");
    }

#if 0  /* was #ifdef F_SETPIPE_SZ; disabled 2026-12-04: resizing the pipe while zstd was blocked writing hung one file (both ends asleep) */
    /* Larger pipe (1 MB = unprivileged Linux max) means fewer wakeups; a no-op on files. */
    (void)fcntl(STDIN_FILENO, F_SETPIPE_SZ, 1 << 20);
#endif
    Reader r = {0};
    r.cap = 64u << 20;
    r.buf = malloc(r.cap);
    if (!r.buf) die("out of memory");
    if (!need(&r, 24)) die("input shorter than a pcap header");
    uint32_t magic = rd32(r.buf);
    if (magic == 0xa1b2c3d4u) st.ns_res = 0;
    else if (magic == 0xa1b23c4du) st.ns_res = 1;
    else if (magic == 0x0a0d0d0au) die("pcapng is not supported");
    else die("unsupported pcap magic (big-endian or not a pcap)");
    st.linktype = rd32(r.buf + 20) & 0x0FFFFFFFu;
    r.pos = 24;

    for (;;) {
        if (!need(&r, 16)) break;
        const uint8_t *h = r.buf + r.pos;
        uint32_t sec = rd32(h), frac = rd32(h + 4), incl = rd32(h + 8);
        if (incl > (16u << 20)) die("corrupt pcap record length");
        if (!need(&r, 16 + (size_t)incl)) { st.truncated++; break; }   /* e.g. stream cut by head -c */
        h = r.buf + r.pos;
        uint64_t ts = (uint64_t)sec * 1000000000ull + (st.ns_res ? frac : (uint64_t)frac * 1000ull);
        if (!st.first_ns) st.first_ns = ts;
        st.last_ns = ts;
        st.records++;
        st.bytes += incl;
        on_frame(ts, h + 16, incl);
        r.pos += 16 + (size_t)incl;
    }

    if (mode == MODE_DISCOVER) {
        print_discover();
        print_stats(stdout);
    } else {
        for (int p = 0; p < 65536; p++)
            if (port_pkts[p])
                fprintf(f_evt, "P\t%d\t%llu\t%llu\t%llu\t%llu\n", p, (unsigned long long)port_pkts[p],
                        (unsigned long long)port_msgs[p], (unsigned long long)port_gaps[p],
                        (unsigned long long)port_missing[p]);
        print_stats(f_evt);
        FILE *outs[] = {f_book, f_trade, f_snap, f_evt, f_secdef, f_mbo};
        for (size_t i = 0; i < sizeof outs / sizeof *outs; i++)
            if (outs[i] && fclose(outs[i])) die("write error on an output file");
    }
    print_stats(stderr);
    return 0;
}
