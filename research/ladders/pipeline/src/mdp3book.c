/* mdp3book: rebuild CME MDP 3.0 market-by-price books from `mdp3x extract` output and compute
 * liquidity metrics per SecurityID.
 *
 *   mdp3book --sids FILE --out OUT [--warmup N] [--tail N] [--grid-ms MS] [--trace SID]
 *            [--mdp3x PATH] PREFIX...
 *
 * FILE has one SecurityID per line, optionally followed by its SecurityGroup (e.g. "5002 ES"):
 * group-wide SecurityStatus messages carry only the group, so without it a SID follows only
 * instrument-level status messages. `mdp3x extract` reads the same file and ignores the group.
 *
 * Each PREFIX is one 10-minute extract, e.g. extract2/20250303/141000, given in time order. For
 * each prefix it reads PREFIX.book.bin or PREFIX.book.pk.zst (decoded with `zstd -dc | mdp3x
 * unpack`), the same for trade, and PREFIX.evt.tsv (R channel reset, G/B sequence gap, S trading
 * status). Book state carries over from one prefix to the next. The first N (--warmup) prefixes
 * only build state, and the last N (--tail) prefixes only resolve post-trade horizons; metrics
 * cover the time between them, in 5-minute buckets aligned to the first metric prefix.
 *
 * Book model: outright depth 10 and implied depth 2 per side, updated by MDUpdateAction on
 * MDPriceLevel. There is no snapshot feed in the capture, so each level carries a "confirmed" bit:
 * set when an update tells us the level's content (or that it is empty), shifted with the levels,
 * and cleared for every level after a packet gap that hid an update for this instrument, a channel
 * reset, or a missing extract. A quote counts only when best bid and offer are confirmed, so the
 * cold start and every gap heal themselves as the exchange touches the levels.
 *
 * Event order: records are merged by (capture time, port, packet sequence), then TransactTime,
 * and a TradeSummary sorts before the book update of the same event, so each trade sees the quote
 * from before it. Book changes are applied per event (same TransactTime) before the quote is read.
 *
 * Output:
 *   OUT.bkt.tsv   one row per SecurityID per 5-minute bucket (columns in the header)
 *   OUT.qc.tsv    per-SecurityID counters that check the book rebuild
 *   OUT.grid.zst  with --grid-ms: GridRec (records.h) per SecurityID per slot with activity
 *   OUT.ev.zst    with --events: EvRec (records.h) per SecurityID per event that changes the best
 *                 quote or trades, over the whole run (warm-up and tail included, for look-back and
 *                 look-ahead); events are written in processing order
 *   stdout        with --trace SID: the book of SID after every event
 */
#define _GNU_SOURCE
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>

#include "records.h"

#define NS 1000000000ull
#define NULL_PX INT64_MAX
#define NULL_I32 INT32_MAX
#define DEPTH 10
#define IDEPTH 2
#define BUCKET_S 300
#define BUCKET_NS ((uint64_t)BUCKET_S * NS)
#define FILE_S 600
#define NH 3
#define ST_READY 17       /* SecurityTradingStatus: ReadyToTrade */
#define ST_NOCHANGE 103
#define REC 56
#define RBUF 65536
static const int HORIZON_S[NH] = {1, 5, 60};

static void die(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    fputs("mdp3book: ", stderr);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
    exit(1);
}

static void *xcalloc(size_t n, size_t sz) {
    void *p = calloc(n ? n : 1, sz);
    if (!p) die("out of memory");
    return p;
}

/* ---------- book ---------- */
typedef struct { int64_t px; int32_t q, n; } Lvl;
typedef struct { Lvl l[DEPTH]; uint16_t conf; } Side;   /* conf bit i: level i+1 matches the exchange */

typedef struct {
    int known;            /* best outright bid and offer levels are confirmed */
    int valid;            /* known, both sides quoted, bid < offer, and the instrument is trading */
    int crossed;          /* known and trading but bid >= offer */
    int64_t bid, ask;     /* best of outright and implied */
    int32_t bq, aq;
    int d5ok;             /* valid and outright levels 1-5 confirmed on both sides */
    int64_t d5b, d5a;
} Snap;

typedef struct { uint64_t due; double px, mid0; int32_t q, b; int8_t d; } Pend;
typedef struct { Pend *v; size_t cap, head, n; } Ring;

typedef struct {
    double trading_s, valid_s, unconf_s, spread, rspread, bq, aq, imb, d5_s, bd5, ad5;
    double mo, mh, ml, mc, rv, vwap_num, q_es, es, qh[NH], rs[NH], pi[NH];
    uint64_t n_upd, n_l1chg, n_trd, vol, buy, sell, n_rv;
    int64_t ofi;
    int has_mid;
} Acc;

typedef struct {
    uint64_t book, trade, act[6], bad_action, bad_level, bad_etype, empty_book, chg_mismatch,
             del_mismatch, new_order, crossed, gap_events, gap_hits, resets, holes, rptseq_back,
             unresolved;
} Qc;

typedef struct {
    int32_t sid;
    uint16_t port;
    char group[8];
    int status;                       /* last SecurityTradingStatus seen, 0 = none yet */
    Side bid, ask, ibid, iask;
    uint32_t last_rptseq;
    int have_rptseq, gap_pending;
    int dirty;                        /* book changed since the quote was last read */
    uint64_t dirty_ts, dirty_tx;
    uint32_t pend_upd;
    Snap snap;                        /* quote in force since last_ts */
    uint64_t last_ts;
    double rv_prev;                   /* last 1-second sampled mid, 0 = none */
    Ring pend[NH];
    int64_t slot;
    int slot_act;
    int32_t g_ofi, g_svol, g_vol;
    uint32_t g_nupd;
    uint16_t g_ntr;
    /* --events: trades of the pending event, OFI of levels 1-5 since the last emitted event */
    int e_has;
    uint64_t e_ts, e_tx;
    int64_t e_lastpx, e_ofi5;
    int32_t e_svol, e_vol;
    uint32_t e_ntr, e_nord, e_nlev;
    int p5ok;                         /* p5px/p5q hold confirmed outright levels 1-5 of both sides */
    int64_t p5px[2][5];
    int32_t p5q[2][5];
    Acc *acc;
    Qc qc;
} Inst;

static Inst *inst;
static int ninst;
static int *sid_tab;                  /* open addressing: index + 1 */
static uint32_t sid_mask;
static uint64_t emit_start, emit_end, run_end;
static int64_t nbkt;
static uint64_t grid_ns;
static FILE *f_grid, *f_ev;
static int32_t trace_sid = INT32_MIN;
static const char *mdp3x_path;
static struct { uint64_t files, holes, ts_back, evt[4], items; } g;

static Inst *find_inst(int32_t sid) {
    uint32_t h = ((uint32_t)sid * 2654435761u) & sid_mask;
    while (sid_tab[h]) {
        Inst *in = &inst[sid_tab[h] - 1];
        if (in->sid == sid) return in;
        h = (h + 1) & sid_mask;
    }
    return NULL;
}

static inline uint16_t full_mask(int depth) { return (uint16_t)((1u << depth) - 1); }
static inline int better(int is_bid, int64_t a, int64_t b) { return is_bid ? a > b : a < b; }

static void side_clear(Side *s, int depth, uint16_t conf) {
    for (int i = 0; i < DEPTH; i++) { s->l[i].px = NULL_PX; s->l[i].q = 0; s->l[i].n = 0; }
    s->conf = conf & full_mask(depth);
}

static void side_apply(Inst *in, Side *s, int depth, int is_bid, const BookRec *r) {
    int L = r->level, i = L - 1;
    uint16_t full = full_mask(depth);
    Lvl v = {r->px, r->size == NULL_I32 ? 0 : r->size, r->norders == NULL_I32 ? 0 : r->norders};
    if (r->action > 5) { in->qc.bad_action++; return; }
    in->qc.act[r->action]++;
    if (L < 1 || L > depth) { in->qc.bad_level++; return; }
    switch (r->action) {
    case 0:   /* New: insert at L, push the levels below down one */
        if (i > 0 && (s->conf >> (i - 1) & 1) && s->l[i - 1].px != NULL_PX && !better(is_bid, s->l[i - 1].px, v.px))
            in->qc.new_order++;
        if ((s->conf >> i & 1) && s->l[i].px != NULL_PX && !better(is_bid, v.px, s->l[i].px))
            in->qc.new_order++;
        memmove(&s->l[i + 1], &s->l[i], (size_t)(depth - 1 - i) * sizeof(Lvl));
        s->l[i] = v;
        s->conf = (uint16_t)(((s->conf & ((1u << i) - 1)) | ((uint32_t)(s->conf >> i) << (i + 1)) | (1u << i)) & full);
        break;
    case 1:   /* Change: new size at an unchanged price */
        if ((s->conf >> i & 1) && s->l[i].px != v.px) {
            in->qc.chg_mismatch++;
            s->conf = 0;                       /* the levels are misaligned: trust only this one */
        }
        s->l[i] = v;
        s->conf |= (uint16_t)(1u << i);
        break;
    case 2: { /* Delete: remove level L, shift the levels below up; the exchange refills the bottom */
        int mism = (s->conf >> i & 1) && s->l[i].px != v.px;
        if (mism) in->qc.del_mismatch++;
        memmove(&s->l[i], &s->l[i + 1], (size_t)(depth - 1 - i) * sizeof(Lvl));
        s->l[depth - 1] = (Lvl){NULL_PX, 0, 0};
        s->conf = (uint16_t)(((s->conf & ((1u << i) - 1)) | ((uint32_t)(s->conf >> (i + 1)) << i) | (1u << (depth - 1))) & full);
        if (mism) s->conf = 0;
        break;
    }
    case 3:   /* DeleteThru: remove levels 1..L, shift the rest up */
        memmove(&s->l[0], &s->l[L], (size_t)(depth - L) * sizeof(Lvl));
        for (int j = depth - L; j < depth; j++) s->l[j] = (Lvl){NULL_PX, 0, 0};
        s->conf = (uint16_t)(((s->conf >> L) | (full & ~((1u << (depth - L)) - 1))) & full);
        break;
    case 4:   /* DeleteFrom: remove levels L..depth */
        for (int j = i; j < depth; j++) s->l[j] = (Lvl){NULL_PX, 0, 0};
        s->conf = (uint16_t)((s->conf | (full & ~((1u << i) - 1))) & full);
        break;
    case 5:   /* Overlay: replace level L */
        s->l[i] = v;
        s->conf |= (uint16_t)(1u << i);
        break;
    }
}

static inline int trading(const Inst *in) { return in->status == 0 || in->status == ST_READY; }
static inline double snap_mid(const Snap *s) { return ((double)s->bid + (double)s->ask) * 0.5e-9; }

static Snap snap_of(const Inst *in) {
    Snap s;
    memset(&s, 0, sizeof s);
    s.bid = s.ask = NULL_PX;
    s.known = (in->bid.conf & 1) && (in->ask.conf & 1);
    if (!s.known || !trading(in)) return s;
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
    if (b == NULL_PX || a == NULL_PX) return s;
    if (b >= a) { s.crossed = 1; return s; }
    s.valid = 1;
    s.bid = b; s.ask = a; s.bq = bq; s.aq = aq;
    if ((in->bid.conf & 0x1f) == 0x1f && (in->ask.conf & 0x1f) == 0x1f) {
        s.d5ok = 1;
        for (int i = 0; i < 5; i++) {
            if (in->bid.l[i].px != NULL_PX) s.d5b += in->bid.l[i].q;
            if (in->ask.l[i].px != NULL_PX) s.d5a += in->ask.l[i].q;
        }
    }
    return s;
}

/* ---------- metrics ---------- */
static inline int64_t bkt(uint64_t t) {
    return (t >= emit_start && t < emit_end) ? (int64_t)((t - emit_start) / BUCKET_NS) : -1;
}

static void ohlc(Acc *A, double m) {
    if (!A->has_mid) { A->mo = A->mh = A->ml = m; A->has_mid = 1; }
    if (m > A->mh) A->mh = m;
    if (m < A->ml) A->ml = m;
    A->mc = m;
}

static void ring_push(Ring *r, Pend p) {
    if (r->n == r->cap) {
        size_t cap = r->cap ? r->cap * 2 : 1024;
        Pend *v = xcalloc(cap, sizeof *v);
        for (size_t k = 0; k < r->n; k++) v[k] = r->v[(r->head + k) % r->cap];
        free(r->v);
        r->v = v; r->cap = cap; r->head = 0;
    }
    r->v[(r->head + r->n) % r->cap] = p;
    r->n++;
}

static void resolve(Inst *in, int h, const Pend *p, const Snap *s) {
    if (!s->valid) { in->qc.unresolved++; return; }
    double m1 = snap_mid(s);
    Acc *A = &in->acc[p->b];
    A->qh[h] += p->q;
    A->rs[h] += p->q * 2.0 * p->d * (p->px - m1) / p->mid0 * 1e4;
    A->pi[h] += p->q * 2.0 * p->d * (m1 - p->mid0) / p->mid0 * 1e4;
}

static void sample(Inst *in, uint64_t sb, const Snap *s) {
    if (!s->valid) { in->rv_prev = 0; return; }
    double m = snap_mid(s);
    if (in->rv_prev > 0) {
        double r = log(m / in->rv_prev);
        Acc *A = &in->acc[bkt(sb)];
        A->rv += r * r;
        A->n_rv++;
    }
    in->rv_prev = m;
}

/* Account for the quote in force over [last_ts, t1). */
static void integrate(Inst *in, uint64_t t1) {
    uint64_t t0 = in->last_ts;
    if (t1 <= t0) return;
    in->last_ts = t1;
    if (!t0) return;
    const Snap *s = &in->snap;
    for (int h = 0; h < NH; h++) {
        Ring *r = &in->pend[h];
        while (r->n && r->v[r->head].due < t1) {
            resolve(in, h, &r->v[r->head], s);
            r->head = (r->head + 1) % r->cap;
            r->n--;
        }
    }
    uint64_t lo = t0 > emit_start ? t0 : emit_start, hi = t1 < emit_end ? t1 : emit_end;
    if (lo >= hi) return;
    for (uint64_t sb = (lo + NS - 1) / NS * NS; sb < hi; sb += NS) sample(in, sb, s);
    int tr = trading(in);
    double mid = s->valid ? snap_mid(s) : 0;
    for (uint64_t a = lo; a < hi;) {
        int64_t b = (int64_t)((a - emit_start) / BUCKET_NS);
        uint64_t e = emit_start + (uint64_t)(b + 1) * BUCKET_NS;
        if (e > hi) e = hi;
        double dt = (double)(e - a) * 1e-9;
        Acc *A = &in->acc[b];
        if (tr) {
            A->trading_s += dt;
            if (!s->known) A->unconf_s += dt;
        }
        if (s->valid) {
            double spr = (double)(s->ask - s->bid) * 1e-9;
            A->valid_s += dt;
            A->spread += dt * spr;
            A->rspread += dt * spr / mid * 1e4;
            A->bq += dt * s->bq;
            A->aq += dt * s->aq;
            if (s->bq + s->aq > 0) A->imb += dt * (double)(s->bq - s->aq) / (double)(s->bq + s->aq);
            ohlc(A, mid);
        }
        if (s->d5ok) {
            A->d5_s += dt;
            A->bd5 += dt * (double)s->d5b;
            A->ad5 += dt * (double)s->d5a;
        }
        a = e;
    }
}

static void grid_emit(Inst *in) {
    GridRec r;
    memset(&r, 0, sizeof r);
    r.t = in->slot * (int64_t)grid_ns;
    r.sid = in->sid;
    r.valid = (uint8_t)in->snap.valid;
    r.bid = in->snap.valid ? in->snap.bid : NULL_PX;
    r.ask = in->snap.valid ? in->snap.ask : NULL_PX;
    r.bq = in->snap.bq; r.aq = in->snap.aq;
    r.ofi = in->g_ofi; r.svol = in->g_svol; r.vol = in->g_vol;
    r.nupd = in->g_nupd; r.ntr = in->g_ntr;
    if (fwrite(&r, sizeof r, 1, f_grid) != 1) die("write error on grid output");
}

/* Close the grid slot if t falls in a later one. */
static void grid_roll(Inst *in, uint64_t t) {
    if (!f_grid) return;
    int64_t slot = (int64_t)(t / grid_ns);
    if (slot == in->slot) return;
    if (in->slot_act) grid_emit(in);
    in->slot = slot;
    in->slot_act = 0;
    in->g_ofi = in->g_svol = in->g_vol = 0;
    in->g_nupd = 0;
    in->g_ntr = 0;
}

static void trace_side(const char *name, const Side *s, int depth, uint64_t ts) {
    printf("T\t%llu\t%s\t%03x\t", (unsigned long long)ts, name, s->conf);
    for (int i = 0; i < depth; i++) {
        if (i) putchar(' ');
        if (s->l[i].px == NULL_PX) putchar('_');
        else printf("%lld:%d", (long long)s->l[i].px, s->l[i].q);
    }
    putchar('\n');
}

/* ---------- --events ---------- */
static void ev_write(Inst *in, uint64_t ts, uint64_t tx, const Snap *s, int32_t ofi1) {
    EvRec r;
    memset(&r, 0, sizeof r);
    r.ts = ts; r.tx = tx; r.sid = in->sid;
    r.valid = (uint8_t)s->valid;
    r.bid = s->valid ? s->bid : NULL_PX;
    r.ask = s->valid ? s->ask : NULL_PX;
    r.bq = s->valid ? s->bq : 0;
    r.aq = s->valid ? s->aq : 0;
    r.ofi1 = ofi1;
    r.ofi5 = (int32_t)(in->e_ofi5 > INT32_MAX ? INT32_MAX : in->e_ofi5 < -INT32_MAX ? -INT32_MAX : in->e_ofi5);
    in->e_ofi5 = 0;
    if (in->e_has) {
        r.svol = in->e_svol; r.vol = in->e_vol;
        r.ntr = (uint16_t)(in->e_ntr > 65535 ? 65535 : in->e_ntr);
        r.nord = (uint16_t)(in->e_nord > 65535 ? 65535 : in->e_nord);
        r.nlev = (uint8_t)(in->e_nlev > 255 ? 255 : in->e_nlev);
    }
    in->e_has = 0;
    in->e_svol = in->e_vol = 0;
    in->e_ntr = in->e_nord = in->e_nlev = 0;
    if (s->valid) {
        r.bd5 = s->d5ok ? (int32_t)s->d5b : 0;
        r.ad5 = s->d5ok ? (int32_t)s->d5a : 0;
        if ((in->bid.conf & 1) && in->bid.l[0].px != NULL_PX) r.bn = (uint16_t)(in->bid.l[0].n > 65535 ? 65535 : in->bid.l[0].n);
        if ((in->ask.conf & 1) && in->ask.l[0].px != NULL_PX) r.an = (uint16_t)(in->ask.l[0].n > 65535 ? 65535 : in->ask.l[0].n);
    }
    if (fwrite(&r, sizeof r, 1, f_ev) != 1) die("write error on events output");
}

/* Per-level OFI over outright levels 1-5 (an empty bid level counts as price -inf, an empty offer
 * level as +inf); 0 unless both this and the previous state have levels 1-5 confirmed. */
static int64_t ofi5_step(Inst *in) {
    int ok = trading(in) && (in->bid.conf & 0x1f) == 0x1f && (in->ask.conf & 0x1f) == 0x1f;
    int64_t e = 0;
    int64_t px[2][5];
    int32_t q[2][5];
    for (int i = 0; i < 5; i++) {
        px[0][i] = in->bid.l[i].px == NULL_PX ? INT64_MIN : in->bid.l[i].px;
        q[0][i] = in->bid.l[i].px == NULL_PX ? 0 : in->bid.l[i].q;
        px[1][i] = in->ask.l[i].px;                       /* NULL_PX = INT64_MAX = +inf */
        q[1][i] = in->ask.l[i].px == NULL_PX ? 0 : in->ask.l[i].q;
    }
    if (ok && in->p5ok)
        for (int i = 0; i < 5; i++) {
            int64_t pb = in->p5px[0][i], nb = px[0][i], pa = in->p5px[1][i], na = px[1][i];
            e += (nb >= pb ? q[0][i] : 0) - (nb <= pb ? in->p5q[0][i] : 0)
               - (na <= pa ? q[1][i] : 0) + (na >= pa ? in->p5q[1][i] : 0);
        }
    in->p5ok = ok;
    memcpy(in->p5px, px, sizeof px);
    memcpy(in->p5q, q, sizeof q);
    return e;
}

/* The book changes of one event are complete: read the new quote. */
static void finalize(Inst *in) {
    uint64_t t = in->dirty_ts;
    in->dirty = 0;
    Snap n = snap_of(in);
    integrate(in, t);
    grid_roll(in, t);
    const Snap *o = &in->snap;
    int changed = n.valid != o->valid || n.bid != o->bid || n.ask != o->ask || n.bq != o->bq || n.aq != o->aq;
    int64_t e = 0;
    if (o->valid && n.valid)
        e = (n.bid >= o->bid ? n.bq : 0) - (n.bid <= o->bid ? o->bq : 0)
          - (n.ask <= o->ask ? n.aq : 0) + (n.ask >= o->ask ? o->aq : 0);
    if (n.crossed) in->qc.crossed++;
    int64_t b = bkt(t);
    if (b >= 0) {
        Acc *A = &in->acc[b];
        A->n_l1chg += (uint64_t)changed;
        A->ofi += e;
        if (n.valid) ohlc(A, snap_mid(&n));
        if (f_grid) {
            in->g_ofi += (int32_t)e;
            in->g_nupd += in->pend_upd;
            if (changed || in->pend_upd) in->slot_act = 1;
        }
    }
    in->pend_upd = 0;
    if (f_ev) {
        int64_t step = ofi5_step(in);
        if (in->e_has && in->e_tx != in->dirty_tx)        /* trades without a book change of their own */
            ev_write(in, in->e_ts, in->e_tx, o, 0);
        in->e_ofi5 += step;
        if (changed || in->e_has) ev_write(in, t, in->dirty_tx, &n, (int32_t)e);
    }
    in->snap = n;
    if (in->sid == trace_sid) {
        trace_side("B", &in->bid, DEPTH, t);
        trace_side("A", &in->ask, DEPTH, t);
        trace_side("b", &in->ibid, IDEPTH, t);
        trace_side("a", &in->iask, IDEPTH, t);
    }
}

static void mark_dirty(Inst *in, uint64_t ts, uint64_t tx) {
    in->dirty = 1;
    in->dirty_ts = ts;
    in->dirty_tx = tx;
}

static void unconfirm(Inst *in, uint64_t ts, uint64_t tx) {
    in->bid.conf = in->ask.conf = in->ibid.conf = in->iask.conf = 0;
    mark_dirty(in, ts, tx);
}

/* RptSeq counts every message for the instrument; after a packet gap, a jump other than +1 means
 * the gap hid something for this instrument. */
static void rptseq_check(Inst *in, uint32_t rs, uint64_t ts, uint64_t tx) {
    if (in->gap_pending) {
        in->gap_pending = 0;
        if (!in->have_rptseq || rs != in->last_rptseq + 1) {
            in->qc.gap_hits++;
            unconfirm(in, ts, tx);
        }
    }
    if (in->have_rptseq && rs <= in->last_rptseq) in->qc.rptseq_back++;
    in->last_rptseq = rs;
    in->have_rptseq = 1;
}

static void on_book(const BookRec *r) {
    Inst *in = find_inst(r->sid);
    if (!in) return;
    in->qc.book++;
    in->port = r->port;
    if (in->dirty && in->dirty_tx != r->transact) finalize(in);
    rptseq_check(in, r->rptseq, r->ts, r->transact);
    switch (r->etype) {
    case '0': side_apply(in, &in->bid, DEPTH, 1, r); break;
    case '1': side_apply(in, &in->ask, DEPTH, 0, r); break;
    case 'E': side_apply(in, &in->ibid, IDEPTH, 1, r); break;
    case 'F': side_apply(in, &in->iask, IDEPTH, 0, r); break;
    case 'J':
        in->qc.empty_book++;
        side_clear(&in->bid, DEPTH, 0xffff);
        side_clear(&in->ask, DEPTH, 0xffff);
        side_clear(&in->ibid, IDEPTH, 0xffff);
        side_clear(&in->iask, IDEPTH, 0xffff);
        break;
    default: in->qc.bad_etype++; break;
    }
    mark_dirty(in, r->ts, r->transact);
    int64_t b = bkt(r->ts);
    if (b >= 0) in->acc[b].n_upd++;
    in->pend_upd++;
}

static void on_trade(const TradeRec *r) {
    Inst *in = find_inst(r->sid);
    if (!in) return;
    in->qc.trade++;
    in->port = r->port;
    if (in->dirty) finalize(in);
    rptseq_check(in, r->rptseq, r->ts, r->transact);
    if (in->dirty) finalize(in);
    if (r->px == NULL_PX || r->size == NULL_I32 || r->size <= 0) return;
    if (f_ev) {
        int d = r->aggressor == 1 ? 1 : r->aggressor == 2 ? -1 : 0;
        if (in->e_has && in->e_tx != r->transact) ev_write(in, in->e_ts, in->e_tx, &in->snap, 0);
        if (!in->e_has) in->e_lastpx = NULL_PX;
        in->e_has = 1;
        in->e_ts = r->ts; in->e_tx = r->transact;
        in->e_vol += r->size;
        in->e_svol += d * r->size;
        in->e_ntr++;
        if (r->norders != NULL_I32 && r->norders > 0) in->e_nord += (uint32_t)r->norders;
        if (r->px != in->e_lastpx) in->e_nlev++;
        in->e_lastpx = r->px;
    }
    integrate(in, r->ts);
    grid_roll(in, r->ts);
    int64_t b = bkt(r->ts);
    if (b < 0) return;
    int d = r->aggressor == 1 ? 1 : r->aggressor == 2 ? -1 : 0;
    double p = (double)r->px * 1e-9;
    Acc *A = &in->acc[b];
    A->n_trd++;
    A->vol += (uint64_t)r->size;
    if (d > 0) A->buy += (uint64_t)r->size;
    else if (d < 0) A->sell += (uint64_t)r->size;
    A->vwap_num += p * r->size;
    const Snap *s = &in->snap;
    if (d && s->valid) {
        double m0 = snap_mid(s);
        A->q_es += r->size;
        A->es += r->size * 2.0 * d * (p - m0) / m0 * 1e4;
        for (int h = 0; h < NH; h++)
            ring_push(&in->pend[h], (Pend){r->ts + (uint64_t)HORIZON_S[h] * NS, p, m0, r->size, (int32_t)b, (int8_t)d});
    }
    if (f_grid) {
        in->g_vol += r->size;
        in->g_svol += d * r->size;
        in->g_ntr++;
        in->slot_act = 1;
    }
}

/* ---------- events (evt.tsv) ---------- */
typedef struct {
    char type;
    uint64_t ts;
    uint16_t port;
    uint32_t seq;
    int32_t sid;
    char grp[8];
    int status;
} EvtRow;

static void on_evt(const EvtRow *e) {
    for (int k = 0; k < ninst; k++) {
        Inst *in = &inst[k];
        switch (e->type) {
        case 'G': case 'B':
            if (in->port != e->port) break;
            in->gap_pending = 1;
            in->qc.gap_events++;
            break;
        case 'R':
            if (in->port != e->port) break;
            if (in->dirty) finalize(in);
            side_clear(&in->bid, DEPTH, 0);
            side_clear(&in->ask, DEPTH, 0);
            side_clear(&in->ibid, IDEPTH, 0);
            side_clear(&in->iask, IDEPTH, 0);
            in->have_rptseq = 0;
            in->gap_pending = 0;
            in->qc.resets++;
            mark_dirty(in, e->ts, 0);
            break;
        case 'S':
            if (e->sid >= 0 ? in->sid != e->sid : (!in->group[0] || strcmp(in->group, e->grp))) break;
            if (e->sid >= 0 && e->grp[0]) memcpy(in->group, e->grp, sizeof in->group);
            if (e->status == ST_NOCHANGE || e->status == in->status) break;
            if (in->dirty) finalize(in);
            integrate(in, e->ts);
            in->status = e->status;
            mark_dirty(in, e->ts, 0);
            break;
        }
    }
}

typedef struct { FILE *f; char *line; size_t cap; int has; EvtRow row; } EvtIn;

static int split_tabs(char *s, char **fld, int max) {
    int n = 0;
    s[strcspn(s, "\r\n")] = 0;
    while (n < max) {
        fld[n++] = s;
        char *t = strchr(s, '\t');
        if (!t) break;
        *t = 0;
        s = t + 1;
    }
    return n;
}

static void evt_next(EvtIn *e) {
    e->has = 0;
    if (!e->f) return;
    while (getline(&e->line, &e->cap, e->f) > 0) {
        char *f[12];
        int nf = split_tabs(e->line, f, 12);
        char t = f[0][0];
        EvtRow *r = &e->row;
        memset(r, 0, sizeof *r);
        r->type = t;
        r->sid = -1;
        if (nf >= 4 && (t == 'R' || t == 'G' || t == 'B' || t == 'S')) {
            r->ts = strtoull(f[1], NULL, 10);
            r->port = (uint16_t)strtoul(f[2], NULL, 10);
            r->seq = (uint32_t)strtoul(f[3], NULL, 10);
        } else continue;
        if (t == 'G' || t == 'B') {           /* G ts port expected got; B ts port last got */
            if (nf < 5) continue;
            r->seq = (uint32_t)strtoul(f[4], NULL, 10);
        } else if (t == 'S') {                /* S ts port seq sid group asset tradedate status event halt */
            if (nf < 9) continue;
            r->sid = (int32_t)strtol(f[4], NULL, 10);
            snprintf(r->grp, sizeof r->grp, "%s", f[5]);
            r->status = (int)strtol(f[8], NULL, 10);
        }
        g.evt[t == 'R' ? 0 : t == 'G' ? 1 : t == 'B' ? 2 : 3]++;
        e->has = 1;
        return;
    }
}

/* ---------- binary record input ---------- */
typedef struct { FILE *f; int pipe, eof; uint8_t *buf; size_t n, i; char name[4096]; } BinIn;

static int bin_open(BinIn *b, const char *prefix, const char *kind) {
    memset(b, 0, sizeof *b);
    snprintf(b->name, sizeof b->name, "%s.%s.bin", prefix, kind);
    if (access(b->name, R_OK) == 0) {
        b->f = fopen(b->name, "rb");
    } else {
        snprintf(b->name, sizeof b->name, "%s.%s.pk.zst", prefix, kind);
        if (access(b->name, R_OK) != 0) return 0;
        if (strchr(b->name, '\'') || strchr(mdp3x_path, '\'')) die("quote character in path %s", b->name);
        char cmd[9000];
        snprintf(cmd, sizeof cmd, "zstd -dc < '%s' | '%s' unpack", b->name, mdp3x_path);
        b->f = popen(cmd, "r");
        b->pipe = 1;
    }
    if (!b->f) die("cannot open %s", b->name);
    b->buf = xcalloc(RBUF, REC);
    return 1;
}

static const uint8_t *bin_peek(BinIn *b) {
    if (b->i < b->n) return b->buf + b->i * REC;
    if (b->eof) return NULL;
    size_t got = fread(b->buf, 1, (size_t)RBUF * REC, b->f);
    if (got < (size_t)RBUF * REC) {
        if (ferror(b->f)) die("read error on %s", b->name);
        b->eof = 1;
    }
    if (got % REC) die("%s: input ends inside a record", b->name);
    b->n = got / REC;
    b->i = 0;
    return b->n ? b->buf : NULL;
}

static void bin_close(BinIn *b) {
    if (b->pipe) {
        int st = pclose(b->f);
        if (st != 0) die("decoding %s failed (status %d)", b->name, st);
    } else {
        fclose(b->f);
    }
    free(b->buf);
}

/* ---------- driver ---------- */
static int64_t days_from_civil(int y, int m, int d) {
    y -= m <= 2;
    int64_t era = (y >= 0 ? y : y - 399) / 400;
    int64_t yoe = y - era * 400;
    int64_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    int64_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

/* PREFIX ends in YYYYMMDD/HHMMSS (UTC start of the 10-minute file). */
static uint64_t prefix_ns(const char *p) {
    size_t n = strlen(p);
    int v[14];
    if (n < 15 || p[n - 7] != '/') die("prefix %s does not end in YYYYMMDD/HHMMSS", p);
    for (int k = 0; k < 14; k++) {
        char c = p[n - 15 + k + (k >= 8)];
        if (c < '0' || c > '9') die("prefix %s does not end in YYYYMMDD/HHMMSS", p);
        v[k] = c - '0';
    }
    int y = v[0] * 1000 + v[1] * 100 + v[2] * 10 + v[3], mo = v[4] * 10 + v[5], d = v[6] * 10 + v[7];
    int H = v[8] * 10 + v[9], M = v[10] * 10 + v[11], S = v[12] * 10 + v[13];
    return (uint64_t)(days_from_civil(y, mo, d) * 86400 + H * 3600 + M * 60 + S) * NS;
}

static int file_exists(const char *prefix, const char *suffix) {
    char path[4096];
    snprintf(path, sizeof path, "%s%s", prefix, suffix);
    return access(path, F_OK) == 0;
}

typedef struct { uint64_t ts, tx; uint32_t seq; uint16_t port; uint8_t cls, kind; } Key;

static int key_lt(const Key *a, const Key *b) {
    if (a->ts != b->ts) return a->ts < b->ts;
    if (a->port != b->port) return a->port < b->port;
    if (a->seq != b->seq) return a->seq < b->seq;
    if (a->cls != b->cls) return a->cls < b->cls;     /* events before records of the same packet */
    if (a->tx != b->tx) return a->tx < b->tx;
    return a->kind < b->kind;                         /* trade before the book update of its event */
}

static void process_prefix(const char *p) {
    uint64_t t0 = prefix_ns(p);
    BinIn bk, tr;
    int hole = file_exists(p, ".err") && !file_exists(p, ".done");
    int hb = !hole && bin_open(&bk, p, "book");
    int ht = !hole && bin_open(&tr, p, "trade");
    g.files++;
    if (!hb || !ht) {
        if (hb) bin_close(&bk);
        if (ht) bin_close(&tr);
        g.holes++;
        fprintf(stderr, "mdp3book: warning: no complete extract for %s; books marked unknown\n", p);
        for (int k = 0; k < ninst; k++) {
            Inst *in = &inst[k];
            if (in->dirty) finalize(in);
            in->qc.holes++;
            in->have_rptseq = 0;
            in->gap_pending = 0;
            unconfirm(in, t0, 0);
        }
        return;
    }
    EvtIn ev;
    memset(&ev, 0, sizeof ev);
    char path[4096];
    snprintf(path, sizeof path, "%s.evt.tsv", p);
    ev.f = fopen(path, "r");
    evt_next(&ev);
    uint64_t last = 0;
    for (;;) {
        const BookRec *b = (const BookRec *)bin_peek(&bk);
        const TradeRec *t = (const TradeRec *)bin_peek(&tr);
        const EvtRow *e = ev.has ? &ev.row : NULL;
        int which = -1;
        Key best = {0}, k;
        if (e) { best = (Key){e->ts, 0, e->seq, e->port, 0, 0}; which = 0; }
        if (t) {
            k = (Key){t->ts, t->transact, t->msgseq, t->port, 1, 0};
            if (which < 0 || key_lt(&k, &best)) { best = k; which = 1; }
        }
        if (b) {
            k = (Key){b->ts, b->transact, b->msgseq, b->port, 1, 1};
            if (which < 0 || key_lt(&k, &best)) { best = k; which = 2; }
        }
        if (which < 0) break;
        if (best.ts < last) g.ts_back++;
        else last = best.ts;
        g.items++;
        if (which == 0) { on_evt(e); evt_next(&ev); }
        else if (which == 1) { on_trade(t); tr.i++; }
        else { on_book(b); bk.i++; }
    }
    bin_close(&bk);
    bin_close(&tr);
    if (ev.f) fclose(ev.f);
    free(ev.line);
}

static void put(FILE *f, double num, double den) {
    if (den > 0) fprintf(f, "\t%.10g", num / den);
    else fputs("\tnan", f);
}

static void write_outputs(const char *out) {
    char path[4096];
    snprintf(path, sizeof path, "%s.bkt.tsv", out);
    FILE *f = fopen(path, "w");
    if (!f) die("cannot create %s", path);
    fputs("t\tsid\ttrading_s\tvalid_s\tunconf_s\tspread\trspread_bps\tbq1\taq1\timb1\td5_s\tbd5\tad5"
          "\tmid_o\tmid_h\tmid_l\tmid_c\trv1s\tn_rv\tn_upd\tn_l1chg\tofi1\tn_trd\tvol\tbuy_vol\tsell_vol\tvwap"
          "\tq_es\tes_bps", f);
    for (int h = 0; h < NH; h++) fprintf(f, "\tq_h%d\trs%d_bps\tpi%d_bps", HORIZON_S[h], HORIZON_S[h], HORIZON_S[h]);
    fputc('\n', f);
    for (int k = 0; k < ninst; k++) {
        Inst *in = &inst[k];
        for (int64_t b = 0; b < nbkt; b++) {
            Acc *A = &in->acc[b];
            if (!(A->trading_s > 0 || A->n_upd || A->n_trd)) continue;
            fprintf(f, "%llu\t%d\t%.3f\t%.3f\t%.3f", (unsigned long long)(emit_start / NS + (uint64_t)b * BUCKET_S),
                    in->sid, A->trading_s, A->valid_s, A->unconf_s);
            put(f, A->spread, A->valid_s);
            put(f, A->rspread, A->valid_s);
            put(f, A->bq, A->valid_s);
            put(f, A->aq, A->valid_s);
            put(f, A->imb, A->valid_s);
            fprintf(f, "\t%.3f", A->d5_s);
            put(f, A->bd5, A->d5_s);
            put(f, A->ad5, A->d5_s);
            double one = A->has_mid ? 1 : 0;
            put(f, A->mo, one); put(f, A->mh, one); put(f, A->ml, one); put(f, A->mc, one);
            fprintf(f, "\t%.10g\t%llu\t%llu\t%llu\t%lld\t%llu\t%llu\t%llu\t%llu", A->rv, (unsigned long long)A->n_rv,
                    (unsigned long long)A->n_upd, (unsigned long long)A->n_l1chg, (long long)A->ofi,
                    (unsigned long long)A->n_trd, (unsigned long long)A->vol, (unsigned long long)A->buy,
                    (unsigned long long)A->sell);
            put(f, A->vwap_num, (double)A->vol);
            fprintf(f, "\t%.0f", A->q_es);
            put(f, A->es, A->q_es);
            for (int h = 0; h < NH; h++) {
                fprintf(f, "\t%.0f", A->qh[h]);
                put(f, A->rs[h], A->qh[h]);
                put(f, A->pi[h], A->qh[h]);
            }
            fputc('\n', f);
        }
    }
    if (fclose(f)) die("write error on %s", path);

    snprintf(path, sizeof path, "%s.qc.tsv", out);
    f = fopen(path, "w");
    if (!f) die("cannot create %s", path);
    fputs("sid\tport\tgroup\tstatus\tbook\ttrade\tnew\tchange\tdelete\tdelete_thru\tdelete_from\toverlay"
          "\tempty_book\tbad_action\tbad_level\tbad_etype\tchg_mismatch\tdel_mismatch\tnew_order\tcrossed"
          "\tgap_events\tgap_hits\tresets\tholes\trptseq_back\tunresolved\tconf_bid\tconf_ask\n", f);
    for (int k = 0; k < ninst; k++) {
        Inst *in = &inst[k];
        Qc *q = &in->qc;
        fprintf(f, "%d\t%u\t%s\t%d", in->sid, in->port, in->group[0] ? in->group : "-", in->status);
        uint64_t v[] = {q->book, q->trade, q->act[0], q->act[1], q->act[2], q->act[3], q->act[4], q->act[5],
                        q->empty_book, q->bad_action, q->bad_level, q->bad_etype, q->chg_mismatch,
                        q->del_mismatch, q->new_order, q->crossed, q->gap_events, q->gap_hits, q->resets,
                        q->holes, q->rptseq_back, q->unresolved};
        for (size_t j = 0; j < sizeof v / sizeof v[0]; j++) fprintf(f, "\t%llu", (unsigned long long)v[j]);
        fprintf(f, "\t%03x\t%03x\n", in->bid.conf, in->ask.conf);
    }
    if (fclose(f)) die("write error on %s", path);
}

static void usage(void) {
    fputs("usage: mdp3book --sids FILE --out OUT [--warmup N] [--tail N] [--grid-ms MS] [--events]\n"
          "                [--trace SID] [--mdp3x PATH] PREFIX...\n"
          "  PREFIX   extract file prefix ending in YYYYMMDD/HHMMSS, in time order\n"
          "  --warmup first N prefixes only build the book (default 0)\n"
          "  --tail   last N prefixes only resolve post-trade horizons (default 0)\n"
          "  --grid-ms write OUT.grid.zst with one GridRec per SecurityID per MS-millisecond slot\n"
          "  --events write OUT.ev.zst with one EvRec per SecurityID per quote-changing or trading event\n"
          "  --trace  print the book of SID after every event to stdout\n"
          "  --mdp3x  path of mdp3x for decoding .pk.zst (default: next to this program)\n", stderr);
    exit(2);
}

int main(int argc, char **argv) {
    const char *sids_path = NULL, *out = NULL;
    int warmup = 0, tail = 0;
    long grid_ms = 0;
    int events = 0;
    char **pfx = xcalloc((size_t)argc, sizeof *pfx);
    int npfx = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--sids") && i + 1 < argc) sids_path = argv[++i];
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out = argv[++i];
        else if (!strcmp(argv[i], "--warmup") && i + 1 < argc) warmup = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--tail") && i + 1 < argc) tail = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--grid-ms") && i + 1 < argc) grid_ms = atol(argv[++i]);
        else if (!strcmp(argv[i], "--trace") && i + 1 < argc) trace_sid = (int32_t)atol(argv[++i]);
        else if (!strcmp(argv[i], "--events")) events = 1;
        else if (!strcmp(argv[i], "--mdp3x") && i + 1 < argc) mdp3x_path = argv[++i];
        else if (argv[i][0] == '-') usage();
        else pfx[npfx++] = argv[i];
    }
    if (!sids_path || !out || npfx == 0 || warmup < 0 || tail < 0 || warmup + tail >= npfx || grid_ms < 0) usage();
    if (!mdp3x_path) {
        static char buf[4096];
        const char *slash = strrchr(argv[0], '/');
        if (slash) snprintf(buf, sizeof buf, "%.*s/mdp3x", (int)(slash - argv[0]), argv[0]);
        else snprintf(buf, sizeof buf, "mdp3x");
        mdp3x_path = buf;
    }

    FILE *f = fopen(sids_path, "r");
    if (!f) die("cannot open %s", sids_path);
    char line[256];
    int cap = 64;
    inst = xcalloc((size_t)cap, sizeof *inst);
    while (fgets(line, sizeof line, f)) {
        char *end;
        long v = strtol(line, &end, 10);
        if (end == line) continue;
        if (ninst == cap) {
            inst = realloc(inst, (size_t)(cap *= 2) * sizeof *inst);
            if (!inst) die("out of memory");
        }
        memset(&inst[ninst], 0, sizeof *inst);
        /* optional second column: SecurityGroup, so group-wide trading status applies to the SID */
        while (*end == ' ' || *end == '\t') end++;
        size_t glen = strcspn(end, " \t\r\n#");
        if (glen >= sizeof inst[ninst].group) die("SecurityGroup too long in %s: %s", sids_path, line);
        memcpy(inst[ninst].group, end, glen);
        inst[ninst++].sid = (int32_t)v;
    }
    fclose(f);
    if (!ninst) die("no SecurityIDs in %s", sids_path);
    uint32_t tsz = 16;
    while (tsz < 4u * (uint32_t)ninst) tsz <<= 1;
    sid_mask = tsz - 1;
    sid_tab = xcalloc(tsz, sizeof *sid_tab);
    for (int k = 0; k < ninst; k++) {
        if (find_inst(inst[k].sid)) die("SecurityID %d listed twice", inst[k].sid);
        uint32_t h = ((uint32_t)inst[k].sid * 2654435761u) & sid_mask;
        while (sid_tab[h]) h = (h + 1) & sid_mask;
        sid_tab[h] = k + 1;
    }

    emit_start = prefix_ns(pfx[warmup]);
    run_end = prefix_ns(pfx[npfx - 1]) + (uint64_t)FILE_S * NS;
    emit_end = tail ? prefix_ns(pfx[npfx - tail]) : run_end;
    if (emit_end <= emit_start) die("prefixes are not in time order");
    nbkt = (int64_t)((emit_end - emit_start + BUCKET_NS - 1) / BUCKET_NS);
    for (int k = 0; k < ninst; k++) {
        Inst *in = &inst[k];
        side_clear(&in->bid, DEPTH, 0);
        side_clear(&in->ask, DEPTH, 0);
        side_clear(&in->ibid, IDEPTH, 0);
        side_clear(&in->iask, IDEPTH, 0);
        in->snap.bid = in->snap.ask = NULL_PX;
        in->slot = -1;
        in->acc = xcalloc((size_t)nbkt, sizeof(Acc));
    }
    if (grid_ms > 0) {
        char cmd[4200];
        if (strchr(out, '\'')) die("quote character in --out");
        snprintf(cmd, sizeof cmd, "zstd -q -3 -f -o '%s.grid.zst'", out);
        f_grid = popen(cmd, "w");
        if (!f_grid) die("cannot start zstd for the grid output");
        grid_ns = (uint64_t)grid_ms * 1000000ull;
    }
    if (events) {
        char cmd[4200];
        if (strchr(out, '\'')) die("quote character in --out");
        snprintf(cmd, sizeof cmd, "zstd -q -3 -f -o '%s.ev.zst'", out);
        f_ev = popen(cmd, "w");
        if (!f_ev) die("cannot start zstd for the events output");
    }

    for (int i = 0; i < npfx; i++) process_prefix(pfx[i]);

    for (int k = 0; k < ninst; k++) {
        Inst *in = &inst[k];
        if (in->dirty) finalize(in);
        if (f_ev && in->e_has) ev_write(in, in->e_ts, in->e_tx, &in->snap, 0);
        integrate(in, run_end);
        for (int h = 0; h < NH; h++) in->qc.unresolved += in->pend[h].n;
        if (f_grid && in->slot_act) grid_emit(in);
    }
    if (f_grid && pclose(f_grid) != 0) die("zstd failed on the grid output");
    if (f_ev && pclose(f_ev) != 0) die("zstd failed on the events output");
    write_outputs(out);
    fprintf(stderr, "mdp3book: files=%llu holes=%llu items=%llu ts_back=%llu evt R=%llu G=%llu B=%llu S=%llu buckets=%lld\n",
            (unsigned long long)g.files, (unsigned long long)g.holes, (unsigned long long)g.items,
            (unsigned long long)g.ts_back, (unsigned long long)g.evt[0], (unsigned long long)g.evt[1],
            (unsigned long long)g.evt[2], (unsigned long long)g.evt[3], (long long)nbkt);
    return 0;
}
