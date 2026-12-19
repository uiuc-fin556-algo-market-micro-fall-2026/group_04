/* mdp3q: passive-order (queue) simulation on CME MDP 3.0 market-by-order data, plus FIFO, priority and
 * iceberg statistics.
 *
 *   mdp3q --sids CFG --front FRONT_TSV --date YYYYMMDD --book-dir DIR --mbo-dir DIR --out OUT
 *         [--warmup N] [--grid-s S] [--lat-ms MS] [--tmax-s S] [--req FILE] [--mdp3x PATH] PREFIX...
 *
 * PREFIX = YYYYMMDD/HHMMSS under both directories (book/trade/evt from --book-dir, mbo from --mbo-dir),
 * in time order; the first N (--warmup) only build state. Records are merged in feed order as in
 * mdp3book: (capture time, port, packet sequence), then TransactTime, then trade < MBO fill (src 48)
 * < MBP book entry < MBO order entry (src 46/47), so a fill is seen with the order book from before
 * the event and the MBP levels before the order entries of the same message.
 *
 * Phantom orders. For each front-month SecurityID (front.tsv, thin days excluded) and each side, a
 * 1-lot limit order is decided every S seconds (--grid-s, default 30) of DATE (UTC), and at the times
 * in --req (lines "req_id product t_decision_ns side", side 1 buy / -1 sell). It reaches the exchange
 * after --lat-ms (default 5) and joins the back of the best outright level on its side, behind every
 * order already there (priority just above the highest MDOrderPriority seen for the instrument). It
 * rests until --tmax-s (default 300). Three fill models run on the same phantom:
 *   0 MBO    filled when an order at the same side and price with a later priority is filled passively
 *            (FIFO would have filled the phantom first), or an order on its side at a worse price is
 *            filled passively. An order-level fill (TradeSummary NoOrderIDEntries) counts as passive only
 *            if the message's trade entries for that SecurityID name the other side as aggressor (or no
 *            single aggressor side) and its price range contains the order's book price. Excluded: fills
 *            of resting orders that were amended to cross (aggressor side; the TradeSummary precedes the
 *            order's book update, so the order still sits at its old price), fills whose book price is
 *            outside the traded prices (stale), and fills without a trade entry of the SecurityID in the
 *            same message. Only passive fills enter the FIFO check, the queue and the iceberg test.
 *   1 L2c    MBP only: queue ahead = displayed quantity at arrival, reduced only by trades at the price
 *            and capped by the level quantity; filled when a trade at the price exceeds it
 *   2 L2p    as L2c, but cancellations (level decrease not explained by trades) also reduce the queue
 *            ahead in proportion ahead / level quantity (uniform cancellation)
 * All models also fill on a trade at a worse price (trade-through) or when the opposite best quote
 * reaches the phantom's price (crossing). Fill price = the phantom's limit price.
 *
 * Outputs:
 *   OUT.ph.tsv   one row per phantom (columns in the header; prices are PRICE9 mantissas, mid2 = bid + ask)
 *   OUT.q.tsv    per SecurityID: MBO record counts, FIFO check (fills of an order while an order with an
 *                earlier priority at the same price stays unfilled), new orders whose priority is below the
 *                highest seen, native icebergs (displayed quantity raised in the event that filled it)
 *   OUT.ice.tsv  one row per iceberg detection with the mid then and 1, 10, 60 s later
 */
#define _GNU_SOURCE
#include <math.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "records.h"

#define NS 1000000000LL
#define NULL_PX INT64_MAX
#define NULL_I32 INT32_MAX
#define NULL_U64 UINT64_MAX
#define DEPTH 10
#define IDEPTH 2
#define ST_READY 17
#define ST_NOCHANGE 103
#define RBUF 65536
#define NM 3
#define NMK 5
#define NSNAP 7
static const int64_t MK_NS[NMK] = {100000000LL, 1000000000LL, 5000000000LL, 30000000000LL, 60000000000LL};
static const int64_t SNAP_NS[NSNAP] = {1 * NS, 5 * NS, 10 * NS, 30 * NS, 60 * NS, 120 * NS, 300 * NS};
static const int64_t ICE_NS[3] = {1 * NS, 10 * NS, 60 * NS};

static void die(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    fputs("mdp3q: ", stderr);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
    exit(1);
}

static void *xrealloc(void *p, size_t n) {
    p = realloc(p, n ? n : 1);
    if (!p) die("out of memory");
    return p;
}

/* ---------- MBP book (as mdp3book, without metrics) ---------- */
typedef struct { int64_t px; int32_t q, n; } Lvl;
typedef struct { Lvl l[DEPTH]; uint16_t conf; } Side;
typedef struct { int valid; int64_t bid, ask; int32_t bq, aq; } Snap;

static inline uint16_t full_mask(int depth) { return (uint16_t)((1u << depth) - 1); }

static void side_clear(Side *s, uint16_t conf, int depth) {
    for (int i = 0; i < DEPTH; i++) s->l[i] = (Lvl){NULL_PX, 0, 0};
    s->conf = conf & full_mask(depth);
}

static void side_apply(Side *s, int depth, const BookRec *r) {
    int L = r->level, i = L - 1;
    uint16_t full = full_mask(depth);
    Lvl v = {r->px, r->size == NULL_I32 ? 0 : r->size, r->norders == NULL_I32 ? 0 : r->norders};
    if (r->action > 5 || L < 1 || L > depth) return;
    switch (r->action) {
    case 0:
        memmove(&s->l[i + 1], &s->l[i], (size_t)(depth - 1 - i) * sizeof(Lvl));
        s->l[i] = v;
        s->conf = (uint16_t)(((s->conf & ((1u << i) - 1)) | ((uint32_t)(s->conf >> i) << (i + 1)) | (1u << i)) & full);
        break;
    case 1:
        if ((s->conf >> i & 1) && s->l[i].px != v.px) s->conf = 0;
        s->l[i] = v;
        s->conf |= (uint16_t)(1u << i);
        break;
    case 2: {
        int mism = (s->conf >> i & 1) && s->l[i].px != v.px;
        memmove(&s->l[i], &s->l[i + 1], (size_t)(depth - 1 - i) * sizeof(Lvl));
        s->l[depth - 1] = (Lvl){NULL_PX, 0, 0};
        s->conf = (uint16_t)(((s->conf & ((1u << i) - 1)) | ((uint32_t)(s->conf >> (i + 1)) << i) | (1u << (depth - 1))) & full);
        if (mism) s->conf = 0;
        break;
    }
    case 3:
        memmove(&s->l[0], &s->l[L], (size_t)(depth - L) * sizeof(Lvl));
        for (int j = depth - L; j < depth; j++) s->l[j] = (Lvl){NULL_PX, 0, 0};
        s->conf = (uint16_t)(((s->conf >> L) | (full & ~((1u << (depth - L)) - 1))) & full);
        break;
    case 4:
        for (int j = i; j < depth; j++) s->l[j] = (Lvl){NULL_PX, 0, 0};
        s->conf = (uint16_t)((s->conf | (full & ~((1u << i) - 1))) & full);
        break;
    case 5:
        s->l[i] = v;
        s->conf |= (uint16_t)(1u << i);
        break;
    }
}

typedef struct {
    uint64_t n46, n47, n48, nnew, nupd, ndel, unk_upd, unk_del, fills_known, fills_unknown, fill_groups,
             fifo_lv, fifo_viol, fifo_viol_qty, nonmono, resets, ice_orders, ice_vol, pass_vol, collisions,
             fills_aggr, fills_stale, fills_notrade;
} Qs;

/* trade entries of the latest TradeSummary message of one SecurityID: aggressor sides seen (bit 1 << AggressorSide)
 * and price range */
typedef struct { uint64_t ts, transact; uint32_t seq; uint16_t port; uint8_t mask; int64_t lo, hi; } TradeMsg;

typedef struct {
    int32_t sid;
    int prod;
    double tick;
    char group[8];
    uint16_t port;
    int status;
    Side bid, ask, ibid, iask;
    uint32_t last_rptseq;
    int have_rptseq, gap_pending, dirty;
    uint64_t dirty_tx, dirty_ts;
    Snap snap;
    uint64_t maxprio;
    int32_t *act;                /* active phantom indices */
    int nact, capact;
    TradeMsg tm;
    Qs q;
} Inst;

static Inst inst[256];
static int ninst;
static char prods[16][8];
static int nprod;

static Inst *find_inst(int32_t sid) {
    for (int i = 0; i < ninst; i++)
        if (inst[i].sid == sid) return &inst[i];
    return NULL;
}

static inline int trading(const Inst *in) { return in->status == 0 || in->status == ST_READY; }

static Snap snap_of(const Inst *in) {
    Snap s = {0, NULL_PX, NULL_PX, 0, 0};
    if (!((in->bid.conf & 1) && (in->ask.conf & 1)) || !trading(in)) return s;
    int64_t b = in->bid.l[0].px, a = in->ask.l[0].px;
    int32_t bq = in->bid.l[0].q, aq = in->ask.l[0].q;
    if ((in->ibid.conf & 1) && in->ibid.l[0].px != NULL_PX) {
        int64_t p = in->ibid.l[0].px;
        if (b == NULL_PX || p > b) { b = p; bq = in->ibid.l[0].q; }
        else if (p == b) bq += in->ibid.l[0].q;
    }
    if ((in->iask.conf & 1) && in->iask.l[0].px != NULL_PX) {
        int64_t p = in->iask.l[0].px;
        if (a == NULL_PX || p < a) { a = p; aq = in->iask.l[0].q; }
        else if (p == a) aq += in->iask.l[0].q;
    }
    if (b == NULL_PX || a == NULL_PX || b >= a) return s;
    s.valid = 1; s.bid = b; s.ask = a; s.bq = bq; s.aq = aq;
    return s;
}

/* ---------- orders ---------- */
typedef struct {
    uint64_t oid, prio, fill_tx, stamp;
    int64_t px;
    int32_t sid, qty, filled, refreshes;
    int32_t lvl, prev, next;
    int8_t side;                 /* 0 bid, 1 offer */
    uint8_t used;
} Ord;
typedef struct { int64_t px; int32_t sid, qty, cnt, head; int8_t side; uint8_t used; } Lev;

static Ord *ords;
static int32_t nords, capords, free_ord = -1;
static Lev *levs;
static int32_t nlevs, caplevs, free_lev = -1;
static int32_t *omap, *lmap;           /* open addressing tables of index + 1 */
static uint64_t omask, lmask, ocount, lcount;

static inline uint64_t mix(uint64_t x) {
    x ^= x >> 33; x *= 0xff51afd7ed558ccdULL; x ^= x >> 33; x *= 0xc4ceb9fe1a85ec53ULL; x ^= x >> 33;
    return x;
}
static inline uint64_t lkey(int32_t sid, int side, int64_t px) {
    return mix((uint64_t)px * 0x9E3779B97F4A7C15ULL ^ ((uint64_t)(uint32_t)sid << 1 | (uint64_t)side));
}

static int32_t omap_find(uint64_t oid) {
    uint64_t h = mix(oid) & omask;
    while (omap[h]) {
        if (ords[omap[h] - 1].oid == oid) return omap[h] - 1;
        h = (h + 1) & omask;
    }
    return -1;
}
static void omap_put(int32_t idx);
static void omap_grow(void) {
    uint64_t old = omask + 1;
    int32_t *o = omap;
    omask = old * 2 - 1;
    omap = calloc(omask + 1, sizeof *omap);
    if (!omap) die("out of memory");
    for (uint64_t i = 0; i < old; i++)
        if (o[i]) {
            uint64_t h = mix(ords[o[i] - 1].oid) & omask;
            while (omap[h]) h = (h + 1) & omask;
            omap[h] = o[i];
        }
    free(o);
}
static void omap_put(int32_t idx) {
    if ((ocount + 1) * 2 > omask + 1) omap_grow();
    uint64_t h = mix(ords[idx].oid) & omask;
    while (omap[h]) h = (h + 1) & omask;
    omap[h] = idx + 1;
    ocount++;
}
static void omap_del(uint64_t oid) {          /* backward-shift deletion */
    uint64_t h = mix(oid) & omask;
    while (omap[h] && ords[omap[h] - 1].oid != oid) h = (h + 1) & omask;
    if (!omap[h]) return;
    omap[h] = 0;
    ocount--;
    uint64_t j = h;
    for (;;) {
        j = (j + 1) & omask;
        if (!omap[j]) break;
        uint64_t k = mix(ords[omap[j] - 1].oid) & omask;
        if ((j > h && (k <= h || k > j)) || (j < h && (k <= h && k > j))) {
            omap[h] = omap[j];
            omap[j] = 0;
            h = j;
        }
    }
}

static int32_t lmap_find(int32_t sid, int side, int64_t px) {
    uint64_t h = lkey(sid, side, px) & lmask;
    while (lmap[h]) {
        Lev *L = &levs[lmap[h] - 1];
        if (L->px == px && L->sid == sid && L->side == side) return lmap[h] - 1;
        h = (h + 1) & lmask;
    }
    return -1;
}
static void lmap_grow(void) {
    uint64_t old = lmask + 1;
    int32_t *o = lmap;
    lmask = old * 2 - 1;
    lmap = calloc(lmask + 1, sizeof *lmap);
    if (!lmap) die("out of memory");
    for (uint64_t i = 0; i < old; i++)
        if (o[i]) {
            Lev *L = &levs[o[i] - 1];
            uint64_t h = lkey(L->sid, L->side, L->px) & lmask;
            while (lmap[h]) h = (h + 1) & lmask;
            lmap[h] = o[i];
        }
    free(o);
}
static void lmap_del(int32_t idx) {
    Lev *X = &levs[idx];
    uint64_t h = lkey(X->sid, X->side, X->px) & lmask;
    while (lmap[h] && lmap[h] - 1 != idx) h = (h + 1) & lmask;
    if (!lmap[h]) return;
    lmap[h] = 0;
    lcount--;
    uint64_t j = h;
    for (;;) {
        j = (j + 1) & lmask;
        if (!lmap[j]) break;
        Lev *L = &levs[lmap[j] - 1];
        uint64_t k = lkey(L->sid, L->side, L->px) & lmask;
        if ((j > h && (k <= h || k > j)) || (j < h && (k <= h && k > j))) {
            lmap[h] = lmap[j];
            lmap[j] = 0;
            h = j;
        }
    }
}
static int32_t lev_get(int32_t sid, int side, int64_t px) {
    int32_t i = lmap_find(sid, side, px);
    if (i >= 0) return i;
    if (free_lev >= 0) { i = free_lev; free_lev = levs[i].head; }
    else {
        if (nlevs == caplevs) levs = xrealloc(levs, (size_t)(caplevs = caplevs ? caplevs * 2 : 4096) * sizeof *levs);
        i = nlevs++;
    }
    levs[i] = (Lev){px, sid, 0, 0, -1, (int8_t)side, 1};
    if ((lcount + 1) * 2 > lmask + 1) lmap_grow();
    uint64_t h = lkey(sid, side, px) & lmask;
    while (lmap[h]) h = (h + 1) & lmask;
    lmap[h] = i + 1;
    lcount++;
    return i;
}
static void lev_unlink(int32_t oi) {
    Ord *o = &ords[oi];
    Lev *L = &levs[o->lvl];
    L->qty -= o->qty;
    L->cnt -= 1;
    if (o->prev >= 0) ords[o->prev].next = o->next; else L->head = o->next;
    if (o->next >= 0) ords[o->next].prev = o->prev;
    if (L->cnt == 0) {
        int32_t li = o->lvl;
        lmap_del(li);
        L->used = 0;
        L->head = free_lev;
        free_lev = li;
    }
    o->lvl = o->prev = o->next = -1;
}
static void lev_link(int32_t oi) {
    Ord *o = &ords[oi];
    int32_t li = lev_get(o->sid, o->side, o->px);
    Lev *L = &levs[li];
    o->lvl = li;
    o->prev = -1;
    o->next = L->head;
    if (L->head >= 0) ords[L->head].prev = oi;
    L->head = oi;
    L->qty += o->qty;
    L->cnt += 1;
}
static int32_t ord_new(uint64_t oid) {
    int32_t i;
    if (free_ord >= 0) { i = free_ord; free_ord = ords[i].next; }
    else {
        if (nords == capords) ords = xrealloc(ords, (size_t)(capords = capords ? capords * 2 : 65536) * sizeof *ords);
        i = nords++;
    }
    memset(&ords[i], 0, sizeof ords[i]);
    ords[i].oid = oid;
    ords[i].used = 1;
    ords[i].lvl = ords[i].prev = ords[i].next = -1;
    omap_put(i);
    return i;
}
static void ord_free(int32_t i) {
    Inst *in = find_inst(ords[i].sid);
    if (in && ords[i].refreshes > 0) { in->q.ice_orders++; in->q.ice_vol += (uint64_t)ords[i].filled; }
    if (ords[i].lvl >= 0) lev_unlink(i);
    omap_del(ords[i].oid);
    ords[i].used = 0;
    ords[i].next = free_ord;
    free_ord = i;
}
static void clear_sid(int32_t sid) {
    for (int32_t i = 0; i < nords; i++)
        if (ords[i].used && ords[i].sid == sid) ord_free(i);
}

/* ---------- phantoms ---------- */
typedef struct {
    int filled, reason;
    int64_t t_fill, mid2_fill, mid2_h[NMK];
} Fill;
typedef struct {
    int32_t sid, req;
    int8_t side;                 /* 1 buy (bid), -1 sell (ask) */
    int8_t state;                /* 0 waiting, 1 active, 2 rejected, 3 done */
    int64_t t_dec, t_arr;
    Snap dec;
    int64_t px, mid2_arr;
    uint64_t prio;
    int32_t mbp_q0, mbp_n0, known_q0, known_n0, ahead_known;
    double ahead_c, ahead_p;
    int32_t lvl_q;
    int64_t ev_v;
    Fill f[NM];
    int jump;
    int32_t ahead_at_fill;
    int64_t sbid[NSNAP], sask[NSNAP];
} Ph;
static Ph *ph;
static int32_t nph, capph;

typedef struct { int32_t sid; int8_t side; int64_t ts, px; int32_t disp, filled; int64_t mid2[4]; } Ice;
static Ice *ices;
static int32_t nice_, capice;

/* timed work: min-heap on due time */
enum { W_DEC = 0, W_ARR = 1, W_EXP = 2, W_SNAP = 3, W_MK = 4, W_ICE = 5 };
typedef struct { int64_t due; int32_t idx; uint8_t kind, slot; } Work;
static Work *heap;
static size_t nheap, capheap;

static void hpush(Work w) {
    if (nheap == capheap) heap = xrealloc(heap, (capheap = capheap ? capheap * 2 : 65536) * sizeof *heap);
    size_t i = nheap++;
    while (i) {
        size_t p = (i - 1) / 2;
        if (heap[p].due <= w.due) break;
        heap[i] = heap[p];
        i = p;
    }
    heap[i] = w;
}
static Work hpop(void) {
    Work top = heap[0], x = heap[--nheap];
    size_t i = 0;
    for (;;) {
        size_t c = 2 * i + 1;
        if (c >= nheap) break;
        if (c + 1 < nheap && heap[c + 1].due < heap[c].due) c++;
        if (heap[c].due >= x.due) break;
        heap[i] = heap[c];
        i = c;
    }
    if (nheap) heap[i] = x;
    return top;
}

static int64_t lat_ns = 5000000, tmax_ns = 300 * NS, grid_ns = 30 * NS;
static int64_t day_start, day_end;
static FILE *f_q;

static void finalize(Inst *in);
static void ahead_adjust(Inst *in, int side, int64_t px, uint64_t prio, int32_t q, int sign);

static inline int64_t mid2_of(const Snap *s) { return s->valid ? s->bid + s->ask : 0; }

static void act_add(Inst *in, int32_t idx) {
    if (in->nact == in->capact) in->act = xrealloc(in->act, (size_t)(in->capact = in->capact ? in->capact * 2 : 16) * sizeof(int32_t));
    in->act[in->nact++] = idx;
}
static void act_remove_done(Inst *in) {
    int k = 0;
    for (int i = 0; i < in->nact; i++)
        if (ph[in->act[i]].state == 1) in->act[k++] = in->act[i];
    in->nact = k;
}

static void fill(Ph *p, int m, int reason, int64_t ts, const Inst *in) {
    Fill *F = &p->f[m];
    if (F->filled) return;
    F->filled = 1;
    F->reason = reason;
    F->t_fill = ts;
    F->mid2_fill = mid2_of(&in->snap);
    for (int h = 0; h < NMK; h++) hpush((Work){ts + MK_NS[h], (int32_t)(p - ph), W_MK, (uint8_t)(m * NMK + h)});
}
static int all_filled(const Ph *p) { return p->f[0].filled && p->f[1].filled && p->f[2].filled; }

/* ---------- timed work ---------- */
static void do_work(Work w) {
    if (w.kind == W_ICE) {
        Ice *c = &ices[w.idx];
        Inst *in = find_inst(c->sid);
        if (in->dirty) finalize(in);
        c->mid2[1 + w.slot] = mid2_of(&in->snap);
        return;
    }
    Ph *p = &ph[w.idx];
    Inst *in = find_inst(p->sid);
    if (in->dirty) finalize(in);
    switch (w.kind) {
    case W_DEC:
        p->dec = in->snap;
        break;
    case W_ARR: {
        const Side *S = p->side > 0 ? &in->bid : &in->ask;
        if (!p->dec.valid || !in->snap.valid || !trading(in) || !(S->conf & 1) || S->l[0].px == NULL_PX) {
            p->state = 2;
            break;
        }
        p->px = S->l[0].px;
        p->mbp_q0 = S->l[0].q;
        p->mbp_n0 = S->l[0].n;
        int32_t li = lmap_find(p->sid, p->side > 0 ? 0 : 1, p->px);
        p->known_q0 = li >= 0 ? levs[li].qty : 0;
        p->known_n0 = li >= 0 ? levs[li].cnt : 0;
        p->ahead_known = p->known_q0;
        p->prio = in->maxprio;
        p->mid2_arr = mid2_of(&in->snap);
        p->ahead_c = p->ahead_p = p->mbp_q0;
        p->lvl_q = p->mbp_q0;
        p->state = 1;
        act_add(in, w.idx);
        for (int k = 0; k < NSNAP; k++) hpush((Work){p->t_arr + SNAP_NS[k], w.idx, W_SNAP, (uint8_t)k});
        hpush((Work){p->t_arr + tmax_ns, w.idx, W_EXP, 0});
        break;
    }
    case W_EXP:
        if (p->state == 1) { p->state = 3; act_remove_done(in); }
        break;
    case W_SNAP:
        p->sbid[w.slot] = in->snap.valid ? in->snap.bid : NULL_PX;
        p->sask[w.slot] = in->snap.valid ? in->snap.ask : NULL_PX;
        break;
    case W_MK:
        p->f[w.slot / NMK].mid2_h[w.slot % NMK] = mid2_of(&in->snap);
        break;
    }
}

static void run_work(int64_t upto) {        /* everything due strictly before upto */
    while (nheap && heap[0].due < upto) do_work(hpop());
}

/* ---------- event handlers ---------- */
static void phantom_after_book(Inst *in) {
    int any = 0;
    for (int i = 0; i < in->nact; i++) {
        Ph *p = &ph[in->act[i]];
        if (p->state != 1) continue;
        const Side *S = p->side > 0 ? &in->bid : &in->ask;
        /* crossing */
        if (in->snap.valid && (p->side > 0 ? in->snap.ask <= p->px : in->snap.bid >= p->px))
            for (int m = 0; m < NM; m++) fill(p, m, 3, (int64_t)in->dirty_ts, in);
        /* level quantity for the L2 models */
        int known = 0;
        int32_t qn = 0;
        for (int k = 0; k < DEPTH; k++) {
            if (!(S->conf >> k & 1)) break;
            if (S->l[k].px == p->px) { qn = S->l[k].q; known = 1; break; }
            if (S->l[k].px == NULL_PX || (p->side > 0 ? S->l[k].px < p->px : S->l[k].px > p->px)) { qn = 0; known = 1; break; }
        }
        if (known) {
            if (!p->f[2].filled && p->lvl_q > 0) {
                double c = (double)p->lvl_q - qn - (double)p->ev_v;
                if (c > 0) p->ahead_p -= c * p->ahead_p / p->lvl_q;
                if (p->ahead_p > qn) p->ahead_p = qn;
                if (p->ahead_p < 0) p->ahead_p = 0;
            }
            if (p->ahead_c > qn) p->ahead_c = qn;
            p->lvl_q = qn;
        }
        p->ev_v = 0;
        if (all_filled(p)) { p->state = 3; any = 1; }
    }
    if (any) act_remove_done(in);
}

static int64_t cur_ts;

static void finalize(Inst *in) {
    in->dirty = 0;
    in->snap = snap_of(in);
    phantom_after_book(in);
}

static void unconfirm(Inst *in) {
    in->bid.conf = in->ask.conf = in->ibid.conf = in->iask.conf = 0;
    in->dirty = 1;
}

static void rptseq_check(Inst *in, uint32_t rs) {
    if (in->gap_pending) {
        in->gap_pending = 0;
        if (!in->have_rptseq || rs != in->last_rptseq + 1) unconfirm(in);
    }
    in->last_rptseq = rs;
    in->have_rptseq = 1;
}

static void on_book(const BookRec *r) {
    Inst *in = find_inst(r->sid);
    if (!in) return;
    in->port = r->port;
    if (in->dirty && in->dirty_tx != r->transact) finalize(in);
    rptseq_check(in, r->rptseq);
    switch (r->etype) {
    case '0': side_apply(&in->bid, DEPTH, r); break;
    case '1': side_apply(&in->ask, DEPTH, r); break;
    case 'E': side_apply(&in->ibid, IDEPTH, r); break;
    case 'F': side_apply(&in->iask, IDEPTH, r); break;
    case 'J':
        side_clear(&in->bid, 0xffff, DEPTH); side_clear(&in->ask, 0xffff, DEPTH);
        side_clear(&in->ibid, 0xffff, IDEPTH); side_clear(&in->iask, 0xffff, IDEPTH);
        clear_sid(in->sid);
        in->q.resets++;
        break;
    }
    in->dirty = 1;
    in->dirty_tx = r->transact;
    in->dirty_ts = r->ts;
}

static void on_trade(const TradeRec *r) {
    Inst *in = find_inst(r->sid);
    if (!in) return;
    in->port = r->port;
    if (in->dirty) finalize(in);
    rptseq_check(in, r->rptseq);
    if (in->dirty) finalize(in);
    if (r->px == NULL_PX || r->size == NULL_I32 || r->size <= 0) return;
    TradeMsg *m = &in->tm;
    if (m->ts != r->ts || m->transact != r->transact || m->seq != r->msgseq || m->port != r->port) {
        *m = (TradeMsg){r->ts, r->transact, r->msgseq, r->port, 0, r->px, r->px};
    }
    m->mask |= (uint8_t)(1u << (r->aggressor < 3 ? r->aggressor : 0));
    if (r->px < m->lo) m->lo = r->px;
    if (r->px > m->hi) m->hi = r->px;
    int any = 0;
    for (int i = 0; i < in->nact; i++) {
        Ph *p = &ph[in->act[i]];
        if (p->state != 1) continue;
        int worse = p->side > 0 ? r->px < p->px : r->px > p->px;
        if (worse) {
            for (int m = 0; m < NM; m++) fill(p, m, 2, (int64_t)r->ts, in);
        } else if (r->px == p->px) {
            if (!p->f[1].filled) {
                if (p->ahead_c >= r->size) p->ahead_c -= r->size;
                else fill(p, 1, 1, (int64_t)r->ts, in);
            }
            if (!p->f[2].filled) {
                p->ahead_p -= r->size;
                if (p->ahead_p < 0) fill(p, 2, 1, (int64_t)r->ts, in);
            }
            p->ev_v += r->size;
        }
        if (all_filled(p)) { p->state = 3; any = 1; }
    }
    if (any) act_remove_done(in);
}

/* MBO fills of one message (src 48), processed together */
static MboRec *grp;
static size_t ngrp, capgrp;
static uint64_t grp_id;

static void flush_fills(void) {
    if (!ngrp) return;
    grp_id++;
    /* resolve orders, keep passive fills only (oi = -1 otherwise), stamp them, update counters */
    int32_t *oi = xrealloc(NULL, ngrp * sizeof(int32_t));
    for (size_t k = 0; k < ngrp; k++) {
        const MboRec *r = &grp[k];
        oi[k] = omap_find(r->order_id);
        Inst *in = find_inst(oi[k] >= 0 ? ords[oi[k]].sid : r->sid);
        if (!in) { oi[k] = -1; continue; }
        if (oi[k] < 0) { in->q.fills_unknown++; continue; }
        Ord *o = &ords[oi[k]];
        int32_t qn = r->qty == NULL_I32 ? 0 : r->qty;
        in->q.fills_known++;
        const TradeMsg *m = &in->tm;
        if (m->ts != r->ts || m->transact != r->transact || m->seq != r->msgseq || m->port != r->port) {
            in->q.fills_notrade++;
            oi[k] = -1;
            continue;
        }
        uint8_t ag = m->mask & 6;                  /* bit 1: buy aggressor, bit 2: sell aggressor */
        if ((ag == 2 && o->side == 0) || (ag == 4 && o->side == 1)) {
            in->q.fills_aggr++;
            oi[k] = -1;
            continue;
        }
        if (o->px < m->lo || o->px > m->hi) {
            in->q.fills_stale++;
            oi[k] = -1;
            continue;
        }
        in->q.pass_vol += (uint64_t)qn;
        o->filled += qn;
        o->fill_tx = r->transact;
        o->stamp = grp_id;
    }
    /* FIFO check per (sid, side, price) level touched */
    for (size_t k = 0; k < ngrp; k++) {
        if (oi[k] < 0) continue;
        Ord *o = &ords[oi[k]];
        if (o->lvl < 0) continue;
        int first = 1;
        for (size_t j = 0; j < k; j++)
            if (oi[j] >= 0 && ords[oi[j]].lvl == o->lvl) { first = 0; break; }
        if (!first) continue;
        uint64_t maxp = 0;
        for (size_t j = k; j < ngrp; j++)
            if (oi[j] >= 0 && ords[oi[j]].lvl == o->lvl && ords[oi[j]].prio > maxp) maxp = ords[oi[j]].prio;
        Inst *in = find_inst(o->sid);
        in->q.fifo_lv++;
        int viol = 0;
        for (int32_t x = levs[o->lvl].head; x >= 0; x = ords[x].next)
            if (ords[x].stamp != grp_id && ords[x].prio < maxp && ords[x].qty > 0) {
                viol = 1;
                in->q.fifo_viol_qty += (uint64_t)ords[x].qty;
            }
        in->q.fifo_viol += (uint64_t)viol;
    }
    /* phantoms */
    for (size_t k = 0; k < ngrp; k++) {
        if (oi[k] < 0) continue;
        Ord *o = &ords[oi[k]];
        Inst *in = find_inst(o->sid);
        int any = 0;
        for (int i = 0; i < in->nact; i++) {
            Ph *p = &ph[in->act[i]];
            if (p->state != 1 || p->f[0].filled) continue;
            int pside = p->side > 0 ? 0 : 1;
            if (o->side != pside) continue;
            int worse = p->side > 0 ? o->px < p->px : o->px > p->px;
            if (o->px == p->px && o->prio > p->prio) {
                int64_t ahead_filled = 0;
                for (size_t j = 0; j < ngrp; j++)
                    if (oi[j] >= 0 && ords[oi[j]].side == pside && ords[oi[j]].px == p->px && ords[oi[j]].sid == p->sid
                        && ords[oi[j]].prio <= p->prio)
                        ahead_filled += grp[j].qty == NULL_I32 ? 0 : grp[j].qty;
                p->ahead_at_fill = p->ahead_known;
                p->jump = p->ahead_known - ahead_filled > 0;
                fill(p, 0, 1, (int64_t)grp[k].ts, in);
            } else if (worse) {
                p->ahead_at_fill = p->ahead_known;
                fill(p, 0, 2, (int64_t)grp[k].ts, in);
            }
            if (all_filled(p)) { p->state = 3; any = 1; }
        }
        if (any) act_remove_done(in);
    }
    /* the filled quantity leaves the order now; the order entries that follow (update/delete) start from
     * there, so a displayed quantity raised again in the same event marks a native iceberg refresh */
    for (size_t k = 0; k < ngrp; k++) {
        if (oi[k] < 0) continue;
        Ord *o = &ords[oi[k]];
        int32_t qn = grp[k].qty == NULL_I32 ? 0 : grp[k].qty;
        if (qn > o->qty) qn = o->qty;
        if (qn <= 0 || o->lvl < 0) continue;
        Inst *in = find_inst(o->sid);
        ahead_adjust(in, o->side, o->px, o->prio, qn, -1);
        levs[o->lvl].qty -= qn;
        o->qty -= qn;
    }
    free(oi);
    ngrp = 0;
}

static void ahead_adjust(Inst *in, int side, int64_t px, uint64_t prio, int32_t q, int sign) {
    for (int i = 0; i < in->nact; i++) {
        Ph *p = &ph[in->act[i]];
        if (p->state != 1 || (p->side > 0 ? 0 : 1) != side || p->px != px || prio > p->prio) continue;
        p->ahead_known += sign * q;
    }
}

static void on_mbo(const MboRec *r) {
    if (r->src == 48) {
        if (ngrp && (grp[0].ts != r->ts || grp[0].port != r->port || grp[0].msgseq != r->msgseq || grp[0].transact != r->transact))
            flush_fills();
        if (ngrp == capgrp) grp = xrealloc(grp, (capgrp = capgrp ? capgrp * 2 : 256) * sizeof *grp);
        grp[ngrp++] = *r;
        Inst *in = find_inst(r->sid);
        if (in) in->q.n48++;
        return;
    }
    flush_fills();
    Inst *in = find_inst(r->sid);
    if (!in) return;
    if (r->src == 46) in->q.n46++; else in->q.n47++;
    int side = r->side == '0' ? 0 : r->side == '1' ? 1 : -1;
    int32_t qty = r->qty == NULL_I32 ? 0 : r->qty;
    int32_t i = omap_find(r->order_id);
    if (i >= 0 && ords[i].sid != r->sid) { in->q.collisions++; return; }
    if (r->action == 2) {
        in->q.ndel++;
        if (i < 0) { in->q.unk_del++; return; }
        ahead_adjust(in, ords[i].side, ords[i].px, ords[i].prio, ords[i].qty, -1);
        ord_free(i);
        return;
    }
    if (side < 0 || r->px == NULL_PX) return;
    if (r->action == 0) {
        in->q.nnew++;
        if (r->priority != NULL_U64 && r->priority <= in->maxprio) in->q.nonmono++;
    } else {
        in->q.nupd++;
        if (i < 0) in->q.unk_upd++;
    }
    if (r->priority != NULL_U64 && r->priority > in->maxprio) in->maxprio = r->priority;
    if (i < 0) {
        i = ord_new(r->order_id);
        ords[i].sid = r->sid;
    } else {
        Ord *o = &ords[i];
        ahead_adjust(in, o->side, o->px, o->prio, o->qty, -1);
        /* native iceberg: displayed quantity raised in the event that filled the order */
        if (qty > o->qty && r->px == o->px && o->fill_tx == r->transact && o->filled > 0) {
            if (o->refreshes++ == 0) {
                if (in->dirty) finalize(in);
                if (nice_ == capice) ices = xrealloc(ices, (size_t)(capice = capice ? capice * 2 : 1024) * sizeof *ices);
                Ice *c = &ices[nice_];
                *c = (Ice){r->sid, (int8_t)(side ? -1 : 1), (int64_t)r->ts, r->px, qty, o->filled, {mid2_of(&in->snap), 0, 0, 0}};
                for (int k = 0; k < 3; k++) hpush((Work){(int64_t)r->ts + ICE_NS[k], nice_, W_ICE, (uint8_t)k});
                nice_++;
            }
        }
        lev_unlink(i);
    }
    Ord *o = &ords[i];
    o->side = (int8_t)side;
    o->px = r->px;
    o->qty = qty;
    if (r->priority != NULL_U64) o->prio = r->priority;
    lev_link(i);
    ahead_adjust(in, o->side, o->px, o->prio, o->qty, +1);
}

/* ---------- evt.tsv ---------- */
typedef struct { char type; uint64_t ts; uint16_t port; uint32_t seq; int32_t sid; char grp[8]; int status; } EvtRow;
typedef struct { FILE *f; char *line; size_t cap; int has; EvtRow row; } EvtIn;

static void evt_next(EvtIn *e) {
    e->has = 0;
    if (!e->f) return;
    while (getline(&e->line, &e->cap, e->f) > 0) {
        char *fld[12];
        int nf = 0;
        char *s = e->line;
        s[strcspn(s, "\r\n")] = 0;
        while (nf < 12) {
            fld[nf++] = s;
            char *t = strchr(s, '\t');
            if (!t) break;
            *t = 0;
            s = t + 1;
        }
        char t = fld[0][0];
        EvtRow *r = &e->row;
        memset(r, 0, sizeof *r);
        r->type = t;
        r->sid = -1;
        if (nf < 4 || !(t == 'R' || t == 'G' || t == 'B' || t == 'S')) continue;
        r->ts = strtoull(fld[1], NULL, 10);
        r->port = (uint16_t)strtoul(fld[2], NULL, 10);
        r->seq = (uint32_t)strtoul(fld[3], NULL, 10);
        if (t == 'S') {
            if (nf < 9) continue;
            r->sid = (int32_t)strtol(fld[4], NULL, 10);
            snprintf(r->grp, sizeof r->grp, "%s", fld[5]);
            r->status = (int)strtol(fld[8], NULL, 10);
        }
        e->has = 1;
        return;
    }
}

static void on_evt(const EvtRow *e) {
    for (int k = 0; k < ninst; k++) {
        Inst *in = &inst[k];
        switch (e->type) {
        case 'G': case 'B':
            if (in->port == e->port) in->gap_pending = 1;
            break;
        case 'R':
            if (in->port != e->port) break;
            if (in->dirty) finalize(in);
            side_clear(&in->bid, 0, DEPTH); side_clear(&in->ask, 0, DEPTH);
            side_clear(&in->ibid, 0, IDEPTH); side_clear(&in->iask, 0, IDEPTH);
            clear_sid(in->sid);
            in->have_rptseq = 0;
            in->gap_pending = 0;
            in->q.resets++;
            in->dirty = 1;
            break;
        case 'S':
            if (e->sid >= 0 ? in->sid != e->sid : (!in->group[0] || strcmp(in->group, e->grp))) break;
            if (e->status == ST_NOCHANGE || e->status == in->status) break;
            if (in->dirty) finalize(in);
            in->status = e->status;
            in->dirty = 1;
            break;
        }
    }
}

/* ---------- binary input ---------- */
typedef struct { FILE *f; int pipe, eof; uint8_t *buf; size_t n, i, rec; char name[4096]; } BinIn;
static const char *mdp3x_path;

static int bin_open(BinIn *b, const char *prefix, const char *kind, size_t rec) {
    memset(b, 0, sizeof *b);
    b->rec = rec;
    snprintf(b->name, sizeof b->name, "%s.%s.bin", prefix, kind);
    if (access(b->name, R_OK) == 0) b->f = fopen(b->name, "rb");
    else {
        snprintf(b->name, sizeof b->name, "%s.%s.pk.zst", prefix, kind);
        if (access(b->name, R_OK) != 0) return 0;
        if (strchr(b->name, '\'') || strchr(mdp3x_path, '\'')) die("quote character in path %s", b->name);
        char cmd[9000];
        snprintf(cmd, sizeof cmd, "zstd -dc < '%s' | '%s' unpack", b->name, mdp3x_path);
        b->f = popen(cmd, "r");
        b->pipe = 1;
    }
    if (!b->f) die("cannot open %s", b->name);
    b->buf = xrealloc(NULL, RBUF * rec);
    return 1;
}
static const uint8_t *bin_peek(BinIn *b) {
    if (!b->f) return NULL;
    if (b->i < b->n) return b->buf + b->i * b->rec;
    if (b->eof) return NULL;
    size_t got = fread(b->buf, 1, RBUF * b->rec, b->f);
    if (got < RBUF * b->rec) {
        if (ferror(b->f)) die("read error on %s", b->name);
        b->eof = 1;
    }
    if (got % b->rec) die("%s: input ends inside a record", b->name);
    b->n = got / b->rec;
    b->i = 0;
    return b->n ? b->buf : NULL;
}
static void bin_close(BinIn *b) {
    if (!b->f) return;
    if (b->pipe) {
        int st = pclose(b->f);
        if (st != 0) die("decoding %s failed (status %d)", b->name, st);
    } else fclose(b->f);
    free(b->buf);
    b->f = NULL;
}

typedef struct { uint64_t ts, tx; uint32_t seq; uint16_t port; uint8_t cls, kind; } Key;
static int key_lt(const Key *a, const Key *b) {
    if (a->ts != b->ts) return a->ts < b->ts;
    if (a->port != b->port) return a->port < b->port;
    if (a->seq != b->seq) return a->seq < b->seq;
    if (a->cls != b->cls) return a->cls < b->cls;
    if (a->tx != b->tx) return a->tx < b->tx;
    return a->kind < b->kind;
}

static uint64_t n_items, n_holes;

static void process_prefix(const char *bdir, const char *mdir, const char *pre) {
    char pb[4096], pm[4096], path[4200];
    snprintf(pb, sizeof pb, "%s/%s", bdir, pre);
    snprintf(pm, sizeof pm, "%s/%s", mdir, pre);
    BinIn bk, tr, mb;
    int hb = bin_open(&bk, pb, "book", sizeof(BookRec));
    int ht = bin_open(&tr, pb, "trade", sizeof(TradeRec));
    int hm = bin_open(&mb, pm, "mbo", sizeof(MboRec));
    if (!hb || !ht || !hm) {
        bin_close(&bk); bin_close(&tr); bin_close(&mb);
        n_holes++;
        fprintf(stderr, "mdp3q: warning: incomplete extract for %s; books and orders reset\n", pre);
        for (int k = 0; k < ninst; k++) {
            Inst *in = &inst[k];
            if (in->dirty) finalize(in);
            in->have_rptseq = 0;
            in->gap_pending = 0;
            unconfirm(in);
            clear_sid(in->sid);
        }
        return;
    }
    EvtIn ev;
    memset(&ev, 0, sizeof ev);
    snprintf(path, sizeof path, "%s.evt.tsv", pb);
    ev.f = fopen(path, "r");
    evt_next(&ev);
    for (;;) {
        const BookRec *b = (const BookRec *)bin_peek(&bk);
        const TradeRec *t = (const TradeRec *)bin_peek(&tr);
        const MboRec *m = (const MboRec *)bin_peek(&mb);
        const EvtRow *e = ev.has ? &ev.row : NULL;
        int which = -1;
        Key best = {0}, k;
        if (e) { best = (Key){e->ts, 0, e->seq, e->port, 0, 0}; which = 0; }
        if (t) { k = (Key){t->ts, t->transact, t->msgseq, t->port, 1, 0}; if (which < 0 || key_lt(&k, &best)) { best = k; which = 1; } }
        if (m) {
            k = (Key){m->ts, m->transact, m->msgseq, m->port, 1, (uint8_t)(m->src == 48 ? 1 : 3)};
            if (which < 0 || key_lt(&k, &best)) { best = k; which = 3; }
        }
        if (b) { k = (Key){b->ts, b->transact, b->msgseq, b->port, 1, 2}; if (which < 0 || key_lt(&k, &best)) { best = k; which = 2; } }
        if (which < 0) break;
        if (!(which == 3 && m->src == 48)) flush_fills();
        if ((int64_t)best.ts > cur_ts) {
            flush_fills();
            run_work((int64_t)best.ts);
            cur_ts = (int64_t)best.ts;
        }
        n_items++;
        if (which == 0) { on_evt(e); evt_next(&ev); }
        else if (which == 1) { on_trade(t); tr.i++; }
        else if (which == 2) { on_book(b); bk.i++; }
        else { on_mbo(m); mb.i++; }
    }
    flush_fills();
    bin_close(&bk); bin_close(&tr); bin_close(&mb);
    if (ev.f) fclose(ev.f);
    free(ev.line);
}

/* ---------- setup ---------- */
static int64_t days_from_civil(int y, int m, int d) {
    y -= m <= 2;
    int64_t era = (y >= 0 ? y : y - 399) / 400;
    int64_t yoe = y - era * 400;
    int64_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    int64_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}
static int prod_index(const char *name) {
    for (int i = 0; i < nprod; i++) if (!strcmp(prods[i], name)) return i;
    if (nprod == 16) die("too many products");
    snprintf(prods[nprod], sizeof prods[nprod], "%s", name);
    return nprod++;
}
typedef struct { int prod; int64_t day; int32_t sid; } Front;
static Front *fronts;
static int nfront;
static int32_t front_sid(int prod, int64_t day) {
    for (int i = 0; i < nfront; i++) if (fronts[i].prod == prod && fronts[i].day == day) return fronts[i].sid;
    return 0;
}
static int64_t sess_day(int64_t ts) { return (ts / NS + 7200) / 86400; }

static void add_ph(int32_t sid, int8_t side, int64_t t_dec, int32_t req) {
    if (nph == capph) ph = xrealloc(ph, (size_t)(capph = capph ? capph * 2 : 65536) * sizeof *ph);
    Ph *p = &ph[nph];
    memset(p, 0, sizeof *p);
    p->sid = sid; p->side = side; p->t_dec = t_dec; p->t_arr = t_dec + lat_ns; p->req = req;
    for (int k = 0; k < NSNAP; k++) p->sbid[k] = p->sask[k] = NULL_PX;
    hpush((Work){t_dec, nph, W_DEC, 0});
    hpush((Work){p->t_arr, nph, W_ARR, 0});
    nph++;
}

static void write_outputs(const char *out, const char *date) {
    char path[4200];
    snprintf(path, sizeof path, "%s.ph.tsv", out);
    FILE *f = fopen(path, "w");
    if (!f) die("cannot create %s", path);
    fputs("date\treq\tsid\tproduct\tside\tt_dec\tstate\tdec_bid\tdec_ask\tdec_bq\tdec_aq\tpx\tmbp_q0\tmbp_n0\tknown_q0"
          "\tknown_n0\tmid2_arr", f);
    static const char *MN[NM] = {"mbo", "l2c", "l2p"};
    for (int m = 0; m < NM; m++) {
        fprintf(f, "\t%s_filled\t%s_dt\t%s_reason\t%s_mid2", MN[m], MN[m], MN[m], MN[m]);
        for (int h = 0; h < NMK; h++) fprintf(f, "\t%s_mid2_%lld", MN[m], (long long)(MK_NS[h] / 1000000));
    }
    fputs("\tmbo_jump\tmbo_ahead_at_fill", f);
    for (int k = 0; k < NSNAP; k++) fprintf(f, "\tbid_%llds\task_%llds", (long long)(SNAP_NS[k] / NS), (long long)(SNAP_NS[k] / NS));
    fputc('\n', f);
    for (int32_t i = 0; i < nph; i++) {
        Ph *p = &ph[i];
        Inst *in = find_inst(p->sid);
        int st = p->state == 2 ? 0 : 1;
        fprintf(f, "%s\t%d\t%d\t%s\t%d\t%lld\t%d\t%lld\t%lld\t%d\t%d\t%lld\t%d\t%d\t%d\t%d\t%lld", date, p->req, p->sid,
                prods[in->prod], p->side, (long long)p->t_dec, st, (long long)p->dec.bid, (long long)p->dec.ask, p->dec.bq,
                p->dec.aq, (long long)p->px, p->mbp_q0, p->mbp_n0, p->known_q0, p->known_n0, (long long)p->mid2_arr);
        for (int m = 0; m < NM; m++) {
            Fill *F = &p->f[m];
            fprintf(f, "\t%d\t%lld\t%d\t%lld", F->filled, F->filled ? (long long)(F->t_fill - p->t_arr) : -1LL, F->reason,
                    (long long)F->mid2_fill);
            for (int h = 0; h < NMK; h++) fprintf(f, "\t%lld", (long long)F->mid2_h[h]);
        }
        fprintf(f, "\t%d\t%d", p->jump, p->ahead_at_fill);
        for (int k = 0; k < NSNAP; k++) fprintf(f, "\t%lld\t%lld", (long long)p->sbid[k], (long long)p->sask[k]);
        fputc('\n', f);
    }
    if (fclose(f)) die("write error on %s", path);

    snprintf(path, sizeof path, "%s.ice.tsv", out);
    f = fopen(path, "w");
    if (!f) die("cannot create %s", path);
    fputs("date\tsid\tproduct\tts\tside\tpx\tdisplay\tfilled_before\tmid2_0\tmid2_1s\tmid2_10s\tmid2_60s\n", f);
    for (int32_t i = 0; i < nice_; i++) {
        Ice *c = &ices[i];
        if (c->ts < day_start || c->ts >= day_end) continue;
        fprintf(f, "%s\t%d\t%s\t%lld\t%d\t%lld\t%d\t%d\t%lld\t%lld\t%lld\t%lld\n", date, c->sid, prods[find_inst(c->sid)->prod],
                (long long)c->ts, c->side, (long long)c->px, c->disp, c->filled, (long long)c->mid2[0], (long long)c->mid2[1],
                (long long)c->mid2[2], (long long)c->mid2[3]);
    }
    if (fclose(f)) die("write error on %s", path);

    for (int32_t i = 0; i < nords; i++) {         /* icebergs still resting at the end */
        Ord *o = &ords[i];
        if (o->used && o->refreshes > 0) { Inst *in = find_inst(o->sid); in->q.ice_orders++; in->q.ice_vol += (uint64_t)o->filled; }
    }
    fputs("date\tsid\tproduct\tn46\tn47\tn48\tnew\tupd\tdel\tunknown_upd\tunknown_del\tfills_known\tfills_unknown"
          "\tfifo_levels\tfifo_viol\tfifo_viol_qty\tnonmono_new\tresets\tice_orders\tice_vol\tpass_vol\tcollisions\tlive_end"
          "\tfills_aggr\tfills_stale\tfills_notrade\n", f_q);
    for (int k = 0; k < ninst; k++) {
        Inst *in = &inst[k];
        Qs *q = &in->q;
        uint64_t live = 0;
        for (int32_t i = 0; i < nords; i++) live += ords[i].used && ords[i].sid == in->sid;
        fprintf(f_q, "%s\t%d\t%s\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu"
                "\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\n", date, in->sid, prods[in->prod],
                (unsigned long long)q->n46, (unsigned long long)q->n47, (unsigned long long)q->n48,
                (unsigned long long)q->nnew, (unsigned long long)q->nupd, (unsigned long long)q->ndel,
                (unsigned long long)q->unk_upd, (unsigned long long)q->unk_del, (unsigned long long)q->fills_known,
                (unsigned long long)q->fills_unknown, (unsigned long long)q->fifo_lv, (unsigned long long)q->fifo_viol,
                (unsigned long long)q->fifo_viol_qty, (unsigned long long)q->nonmono, (unsigned long long)q->resets,
                (unsigned long long)q->ice_orders, (unsigned long long)q->ice_vol, (unsigned long long)q->pass_vol,
                (unsigned long long)q->collisions, (unsigned long long)live, (unsigned long long)q->fills_aggr,
                (unsigned long long)q->fills_stale, (unsigned long long)q->fills_notrade);
    }
}

int main(int argc, char **argv) {
    const char *cfgp = NULL, *frontp = NULL, *date = NULL, *bdir = NULL, *mdir = NULL, *out = NULL, *reqp = NULL;
    int warmup = 0;
    char **pfx = xrealloc(NULL, (size_t)argc * sizeof *pfx);
    int npfx = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--sids") && i + 1 < argc) cfgp = argv[++i];
        else if (!strcmp(argv[i], "--front") && i + 1 < argc) frontp = argv[++i];
        else if (!strcmp(argv[i], "--date") && i + 1 < argc) date = argv[++i];
        else if (!strcmp(argv[i], "--book-dir") && i + 1 < argc) bdir = argv[++i];
        else if (!strcmp(argv[i], "--mbo-dir") && i + 1 < argc) mdir = argv[++i];
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out = argv[++i];
        else if (!strcmp(argv[i], "--req") && i + 1 < argc) reqp = argv[++i];
        else if (!strcmp(argv[i], "--warmup") && i + 1 < argc) warmup = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--grid-s") && i + 1 < argc) grid_ns = (int64_t)(atof(argv[++i]) * NS);
        else if (!strcmp(argv[i], "--lat-ms") && i + 1 < argc) lat_ns = (int64_t)(atof(argv[++i]) * 1e6);
        else if (!strcmp(argv[i], "--tmax-s") && i + 1 < argc) tmax_ns = (int64_t)(atof(argv[++i]) * NS);
        else if (!strcmp(argv[i], "--mdp3x") && i + 1 < argc) mdp3x_path = argv[++i];
        else if (argv[i][0] == '-') die("unknown option %s", argv[i]);
        else pfx[npfx++] = argv[i];
    }
    if (!cfgp || !frontp || !date || strlen(date) != 8 || !bdir || !mdir || !out || npfx == 0 || warmup >= npfx)
        die("usage: mdp3q --sids CFG --front FRONT --date YYYYMMDD --book-dir D --mbo-dir D --out OUT [--warmup N]\n"
            "             [--grid-s S] [--lat-ms MS] [--tmax-s S] [--req FILE] [--mdp3x PATH] PREFIX...");
    if (!mdp3x_path) {
        static char buf[4096];
        const char *slash = strrchr(argv[0], '/');
        if (slash) snprintf(buf, sizeof buf, "%.*s/mdp3x", (int)(slash - argv[0]), argv[0]);
        else snprintf(buf, sizeof buf, "mdp3x");
        mdp3x_path = buf;
    }
    FILE *f = fopen(cfgp, "r");
    if (!f) die("cannot open %s", cfgp);
    char line[512];
    while (fgets(line, sizeof line, f)) {
        char grp[32], con[32];
        long sid;
        double tick, disp;
        if (line[0] == '#' || sscanf(line, "%ld %31s %31s %lf %lf", &sid, grp, con, &tick, &disp) != 5) continue;
        if (ninst == 256) die("too many SecurityIDs");
        Inst *in = &inst[ninst++];
        memset(in, 0, sizeof *in);
        in->sid = (int32_t)sid;
        snprintf(in->group, sizeof in->group, "%s", grp);
        size_t n = strlen(con);
        char pn[32];
        if (n && con[n - 1] == '?') snprintf(pn, sizeof pn, "GOLD");
        else snprintf(pn, sizeof pn, "%.*s", (int)(n > 2 ? n - 2 : n), con);
        in->prod = prod_index(pn);
        in->tick = tick * 1e9;
        side_clear(&in->bid, 0, DEPTH); side_clear(&in->ask, 0, DEPTH);
        side_clear(&in->ibid, 0, IDEPTH); side_clear(&in->iask, 0, IDEPTH);
        in->snap.bid = in->snap.ask = NULL_PX;
    }
    fclose(f);
    f = fopen(frontp, "r");
    if (!f) die("cannot open %s", frontp);
    int cap = 0;
    while (fgets(line, sizeof line, f)) {
        char pn[32], con[32];
        int y, m, d, thin;
        long sid;
        double vol;
        if (sscanf(line, "%31s %d-%d-%d %ld %31s %lf %d", pn, &y, &m, &d, &sid, con, &vol, &thin) != 8 || thin) continue;
        if (nfront == cap) fronts = xrealloc(fronts, (size_t)(cap = cap ? cap * 2 : 1024) * sizeof *fronts);
        fronts[nfront++] = (Front){prod_index(pn), days_from_civil(y, m, d), (int32_t)sid};
    }
    fclose(f);
    int y = (date[0] - '0') * 1000 + (date[1] - '0') * 100 + (date[2] - '0') * 10 + (date[3] - '0');
    int mo = (date[4] - '0') * 10 + (date[5] - '0'), d = (date[6] - '0') * 10 + (date[7] - '0');
    day_start = days_from_civil(y, mo, d) * 86400 * NS;
    day_end = day_start + 86400 * NS;
    omask = (1u << 20) - 1;
    omap = calloc(omask + 1, sizeof *omap);
    lmask = (1u << 16) - 1;
    lmap = calloc(lmask + 1, sizeof *lmap);
    if (!omap || !lmap) die("out of memory");

    for (int64_t t = day_start; t < day_end; t += grid_ns) {
        int64_t sd = sess_day(t);
        for (int p = 0; p < nprod; p++) {
            int32_t sid = front_sid(p, sd);
            if (!sid || !find_inst(sid)) continue;
            add_ph(sid, 1, t, -1);
            add_ph(sid, -1, t, -1);
        }
    }
    if (reqp) {
        f = fopen(reqp, "r");
        if (!f) die("cannot open %s", reqp);
        while (fgets(line, sizeof line, f)) {
            long req, side;
            long long t;
            char pn[32];
            if (sscanf(line, "%ld %31s %lld %ld", &req, pn, &t, &side) != 4) continue;
            if (t < day_start || t >= day_end || (side != 1 && side != -1)) continue;
            int32_t sid = front_sid(prod_index(pn), sess_day(t));
            if (!sid || !find_inst(sid)) continue;
            add_ph(sid, (int8_t)side, t, (int32_t)req);
        }
        fclose(f);
    }
    char path[4200];
    snprintf(path, sizeof path, "%s.q.tsv", out);
    f_q = fopen(path, "w");
    if (!f_q) die("cannot create %s", path);
    for (int i = 0; i < npfx; i++) {
        process_prefix(bdir, mdir, pfx[i]);
        if (i + 1 == warmup) {                   /* statistics count from the first scored prefix */
            for (int k = 0; k < ninst; k++) memset(&inst[k].q, 0, sizeof inst[k].q);
        }
    }
    for (int k = 0; k < ninst; k++) if (inst[k].dirty) finalize(&inst[k]);
    run_work(INT64_MAX);
    write_outputs(out, date);
    if (fclose(f_q)) die("write error on %s", path);
    fprintf(stderr, "mdp3q: %s items=%llu holes=%llu phantoms=%d icebergs=%d orders_live=%llu\n", date,
            (unsigned long long)n_items, (unsigned long long)n_holes, nph, nice_, (unsigned long long)ocount);
    return 0;
}
