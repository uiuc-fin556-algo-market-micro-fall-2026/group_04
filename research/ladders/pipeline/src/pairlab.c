/* pairlab: cross-contract statistics for futures on the same underlying and expiry that differ in contract
 * size (standard / E-mini / micro: GC-MGC, ES-MES, CL-MCL, ...), from `mdp3book --events` output.
 *
 *   pairlab --pairs PAIRS.tsv --date YYYYMMDD --out OUT.tsv [--lags L] [--window HHMM-HHMM] [--vecm-only]
 *           EV.zst [EV.zst ...]
 *
 * --window HHMM-HHMM: a time-of-day window in Chicago time (US daylight saving rule: from the second Sunday
 * of March to the first Sunday of November, decided by the local date; the window must start after 02:00).
 * D rows then count only events whose TransactTime is in the window, and their time integrals only the parts
 * of each quote's life inside the window (each part credited to the session date of its start). V and U rows
 * keep only observations whose grid time is in the window; their lags may lie before it. Without --window
 * the output is unchanged, and the V/U sums over a window and over its complement add up to the full-day sums.
 * --vecm-only skips the W, M and X rows.
 *
 * PAIRS.tsv, one pair per line ('#' starts a comment):
 *   name sidB sidS ratio tickB dispB tickS dispS
 * B is the larger contract, S the smaller; ratio = contract size of B in units of S (GC/MGC = 10);
 * tick = MinPriceIncrement in raw price units (mantissa * 1e-9), disp = DisplayFactor, both from the CME
 * instrument definitions (template 54). Both legs are put on one scale, the display price
 * (mantissa * 1e-9 * disp), and every price difference is measured in ticks of B ("B ticks").
 *
 * Events of one SecurityID may come from one EV file only (a SID seen in a second file is skipped there and
 * counted). Time is TransactTime (the matching engine's clock, common to both legs); a TransactTime lower
 * than the previous one of the same SID is raised to it (counted). A quote is valid when mdp3book marks it
 * valid and ask > bid. Statistics cover events whose TransactTime falls on DATE (UTC); rows are keyed by
 * session date sd = date(UTC + 2 h), so one run gives rows for two session dates.
 *
 * Output rows (tab-separated):
 *   N  date pair nB nS backB backS skipB skipS              events loaded, raised TransactTimes, skipped
 *   D  sd sid n_ev n_mid valid_s spread_s depth_s vol n_aggr
 *        per leg SecurityID: events, mid changes, seconds with a valid quote, time integral (seconds) of
 *        the spread in own ticks and of (bq + aq) / 2, traded volume, aggressor events
 *   W  sd pair leg cls eb gb n sum_eq {so so2 sy sy2 soy} x NH
 *        aggressor events of leg (0 = B, 1 = S): d = sign of the signed volume; own(h) = mid of the leg as of
 *        t + h minus its mid before the event (h = 0: right after the event); oth(h) = mid of the other leg as
 *        of t + h minus its mid before t (last event with TransactTime < t); so = d * own(h), sy = d * oth(h),
 *        B ticks; h in HZ. cls as in evlab (0 one level < half the opposite best qty, 1 one level >= half,
 *        2 two levels, 3 three or more). eq = volume in B contracts (vol / ratio for S); eb = bucket of eq
 *        (edges EQB). gb = bucket of g = d * (other mid - own mid) before the event: 0 g <= -1/2 (the trade
 *        moves the leg away from the other), 1 |g| < 1/2, 2 g >= 1/2 (the trade moves it toward the other)
 *   M  sd pair leg tr gb n sum_abs {so so2 sy sy2 soy} x NH
 *        mid changes of leg, same sums with d = sign of the mid change; tr = 1 if the event traded;
 *        sum_abs = sum of |mid change| in B ticks; gb as above with d
 *        W and M use an event only if both legs have valid quotes before it and at every horizon, and both
 *        series reach t + 300 s.
 *   X  sd pair dir n dur_s g0 gmax q0 hist[NDB]
 *        crossed pairs, quotes merged by TransactTime (all events of one TransactTime applied first):
 *        dir 0 bid(S) > ask(B), dir 1 bid(B) > ask(S), by more than 1e-6 B ticks, both quotes valid.
 *        An episode starts when the condition becomes true and ends when it is false (or a quote is
 *        invalid); counted when it starts on DATE and ends in the data. g0 / gmax = cross in B ticks at the
 *        start / its maximum, q0 = quantity at the start in B contracts (min of the two touch sizes),
 *        hist = durations in bins with edges DURB (ns)
 *   V  sd pair dt_ms L n nz sum_z sum_z2 chgB chgS XX[P(P+1)/2] XY[P x 2] YY[3]
 *        VECM sufficient statistics on a grid of step dt (1 ms, 10 ms, 100 ms, 1 s) from 00:00 UTC: p = mid as of the
 *        grid time in B ticks; a grid point is usable when both quotes are valid and B's last event is at
 *        most 300 s old. Observation k needs points k-L-1..k usable: y = (dpB_k, dpS_k),
 *        x = (1, z_{k-1}, dpB_{k-1}, dpS_{k-1}, ..., dpB_{k-L}, dpS_{k-L}), z = pB - pS, P = 2 + 2L.
 *        XX upper triangle row by row; XY row-major (x index, then y index); YY = (BB, BS, SS).
 *        nz, sum_z, sum_z2: usable points and their basis; chgB / chgS: grid steps (both ends usable)
 *        where pB / pS changed.
 *   U  same fields as V on the 1 ms and 10 ms grids, with p = microprice bid + (ask - bid) * bq / (bq + aq) (top
 *        of book sizes; the mid if both are 0) instead of the mid: a coarse tick makes the mid sticky by
 *        construction, the microprice moves with the queues inside the spread.
 */
#define _GNU_SOURCE
#include <math.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "records.h"

#define NS 1000000000LL
#define NULL_PX INT64_MAX
#define NH 8
#define NEB 8
#define NG 3
#define NCL 4
#define NSD 2
#define NDB 9
#define NDT 6
#define MAXS 128
#define MAXPAIR 64
#define MAXL 64
#define STALE_NS (300 * NS)
#define GAP_T 0.5
#define EPS 1e-6

static const int64_t HZ[NH] = {0, 1000000, 10000000, 100000000, NS, 10 * NS, 60 * NS, 300 * NS};
static const double EQB[NEB - 1] = {0.2, 0.5, 1, 2, 5, 10, 25};
static const int64_t DURB[NDB - 1] = {1000, 10000, 100000, 1000000, 10000000, 100000000, NS, 10 * NS};
static const int64_t DT[NDT] = {1000000, 10000000, 100000000, NS, 1000000, 10000000};
static const char VKIND[NDT] = {'V', 'V', 'V', 'V', 'U', 'U'}; /* V: mid, U: microprice */

static void die(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    fputs("pairlab: ", stderr);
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

static void *xcalloc(size_t n, size_t s) {
    void *p = calloc(n ? n : 1, s ? s : 1);
    if (!p) die("out of memory");
    return p;
}

static int64_t days_from_civil(int y, int m, int d) {
    y -= m <= 2;
    int64_t era = (y >= 0 ? y : y - 399) / 400;
    int64_t yoe = y - era * 400;
    int64_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    int64_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

static void civil_from_days(int64_t z, int *y, int *m, int *d) {
    z += 719468;
    int64_t era = (z >= 0 ? z : z - 146096) / 146097;
    int64_t doe = z - era * 146097;
    int64_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    int64_t yy = yoe + era * 400;
    int64_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    int64_t mp = (5 * doy + 2) / 153;
    *d = (int)(doy - (153 * mp + 2) / 5 + 1);
    *m = (int)(mp < 10 ? mp + 3 : mp - 9);
    *y = (int)(yy + (*m <= 2));
}

/* ---------- series ---------- */
typedef struct {
    int64_t tx, bid, ask;
    int32_t bq, aq, svol, vol;
    uint8_t nlev, valid;
} Ev;

typedef struct {
    double n_ev, n_mid, valid_s, sp_s, dep_s, vol, n_aggr;
} DAcc;

typedef struct {
    int32_t sid;
    int file;
    double tick;          /* own MinPriceIncrement, mantissa units */
    Ev *e;
    size_t n, cap;
    uint64_t nback, nskip;
    DAcc d[NSD];
} Ser;

static Ser sers[MAXS];
static int nsers;

static Ser *ser_of(int32_t sid) {
    static int last = 0;
    if (last < nsers && sers[last].sid == sid) return &sers[last];
    for (int i = 0; i < nsers; i++)
        if (sers[i].sid == sid) { last = i; return &sers[i]; }
    return NULL;
}

static Ser *ser_add(int32_t sid, double tick_raw) {
    Ser *s = ser_of(sid);
    if (s) {
        if (fabs(s->tick - tick_raw * 1e9) > 1e-6 * s->tick) die("SID %d has two tick sizes", sid);
        return s;
    }
    if (nsers == MAXS) die("too many SecurityIDs");
    s = &sers[nsers++];
    memset(s, 0, sizeof *s);
    s->sid = sid;
    s->file = -1;
    s->tick = tick_raw * 1e9;
    return s;
}

static inline double mid(const Ev *e) { return 0.5 * ((double)e->bid + (double)e->ask); }
static inline int64_t mid2(const Ev *e) { return e->bid + e->ask; }
/* microprice bid + (ask - bid) * bq / (bq + aq) = (bid * aq + ask * bq) / (bq + aq); the mid when a size is
 * negative or both are 0 */
static inline double micro(const Ev *e) {
    if (e->bq < 0 || e->aq < 0 || (int64_t)e->bq + e->aq == 0) return mid(e);
    return (double)e->bid + (double)(e->ask - e->bid) * ((double)e->bq / ((double)e->bq + (double)e->aq));
}

/* ---------- pairs and accumulators ---------- */
typedef struct { double n, a, s[NH][5]; } Cell;

typedef struct {
    double n, nz, sz, sz2, chgB, chgS;
    double *xx, *xy, yy[3];
} VAcc;

typedef struct {
    char name[48];
    int32_t sidB, sidS;
    double ratio, tickB, dispB, tickS, dispS, kB, kS;
    Ser *B, *S;
    Cell W[NSD][2][NCL][NEB][NG];
    Cell M[NSD][2][2][NG];
    double X[NSD][2][5 + NDB];
    VAcc V[NSD][NDT];
} Pair;

static Pair *pairs[MAXPAIR];
static int npairs;
static int L = 20, P;
static int64_t day_start, day_end, sd0;
static int nwin, vecm_only;                     /* nwin = 0: no window */
static int64_t wlo[4], whi[4];                  /* window intervals in UTC ns */

static int64_t sess_day(int64_t t) { return (t / NS + 7200) / 86400; }
static int sdq(int64_t t) {
    int64_t q = sess_day(t) - sd0;
    if (q < 0 || q >= NSD) die("session date out of range");
    return (int)q;
}
static int in_day(int64_t t) { return t >= day_start && t < day_end; }

/* ---------- time-of-day window (Chicago time) ---------- */
static int wday(int64_t z) { return (int)(((z % 7) + 11) % 7); }   /* 0 = Sunday; day 0 = 1970-01-01, a Thursday */

static int us_dst(int64_t z) {
    int y, m, d;
    civil_from_days(z, &y, &m, &d);
    int64_t m1 = days_from_civil(y, 3, 1), n1 = days_from_civil(y, 11, 1);
    int64_t start = m1 + (7 - wday(m1)) % 7 + 7, end = n1 + (7 - wday(n1)) % 7;
    return z >= start && z < end;
}

static void set_window(const char *spec) {
    int h0, m0, h1, m1;
    char tail;
    if (sscanf(spec, "%2d%2d-%2d%2d%c", &h0, &m0, &h1, &m1, &tail) != 4 || strlen(spec) != 9 || m0 > 59 || m1 > 59)
        die("bad --window %s (want HHMM-HHMM)", spec);
    int64_t s0 = h0 * 3600 + m0 * 60, s1 = h1 * 3600 + m1 * 60;
    if (s0 < 2 * 3600 || s1 <= s0 || s1 > 86400) die("bad --window %s (02:00 <= start < end <= 24:00)", spec);
    int64_t z0 = day_start / NS / 86400;
    for (int64_t z = z0 - 1; z <= z0 + 1; z++) {        /* local dates that can overlap the UTC day */
        int64_t off = (us_dst(z) ? 5 : 6) * 3600LL;      /* UTC minus Chicago time, seconds */
        wlo[nwin] = (z * 86400 + s0 + off) * NS;
        whi[nwin] = (z * 86400 + s1 + off) * NS;
        nwin++;
    }
}

static int in_win(int64_t t) {
    if (!nwin) return 1;
    for (int i = 0; i < nwin; i++)
        if (t >= wlo[i] && t < whi[i]) return 1;
    return 0;
}

static void load_pairs(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f) die("cannot open %s", path);
    char line[512];
    while (fgets(line, sizeof line, f)) {
        char name[64];
        long sb, ss;
        double r, tb, db, ts, ds;
        if (line[0] == '#' || sscanf(line, "%63s %ld %ld %lf %lf %lf %lf %lf", name, &sb, &ss, &r, &tb, &db, &ts, &ds) != 8)
            continue;
        if (npairs == MAXPAIR) die("too many pairs");
        if (r <= 0 || tb <= 0 || db <= 0 || ts <= 0 || ds <= 0) die("bad pair line: %s", line);
        Pair *p = xcalloc(1, sizeof *p);
        snprintf(p->name, sizeof p->name, "%s", name);
        p->sidB = (int32_t)sb;
        p->sidS = (int32_t)ss;
        p->ratio = r;
        p->tickB = tb; p->dispB = db; p->tickS = ts; p->dispS = ds;
        p->kB = 1e-9 / tb;                       /* mantissa -> B ticks */
        p->kS = 1e-9 * ds / (tb * db);
        p->B = ser_add(p->sidB, tb);
        p->S = ser_add(p->sidS, ts);
        pairs[npairs++] = p;
    }
    fclose(f);
    if (!npairs) die("no pairs in %s", path);
}

static void load_events(const char *path, int fi) {
    if (strchr(path, '\'')) die("quote character in path");
    char cmd[4200];
    snprintf(cmd, sizeof cmd, "zstd -dc < '%s'", path);
    FILE *f = popen(cmd, "r");
    if (!f) die("cannot run zstd");
    static EvRec buf[65536];
    size_t got;
    while ((got = fread(buf, sizeof(EvRec), 65536, f)) > 0) {
        for (size_t k = 0; k < got; k++) {
            const EvRec *r = &buf[k];
            Ser *s = ser_of(r->sid);
            if (!s) continue;
            if (s->file < 0) s->file = fi;
            if (s->file != fi) { s->nskip++; continue; }
            if (s->n == s->cap) {
                s->cap = s->cap ? s->cap * 2 : 65536;
                s->e = xrealloc(s->e, s->cap * sizeof(Ev));
            }
            Ev *v = &s->e[s->n];
            v->tx = (int64_t)r->tx;
            if (s->n && v->tx < s->e[s->n - 1].tx) { v->tx = s->e[s->n - 1].tx; s->nback++; }
            v->valid = r->valid && r->bid != NULL_PX && r->ask != NULL_PX && r->ask > r->bid;
            v->bid = r->bid;
            v->ask = r->ask;
            v->bq = r->bq; v->aq = r->aq; v->svol = r->svol; v->vol = r->vol;
            v->nlev = r->nlev;
            s->n++;
        }
    }
    if (pclose(f) != 0) die("zstd failed on %s", path);
}

/* ---------- D: per-leg description ---------- */
static void desc_pass(Ser *s) {
    for (size_t i = 0; i < s->n; i++) {
        const Ev *e = &s->e[i];
        int64_t t1 = i + 1 < s->n ? s->e[i + 1].tx : e->tx;
        int64_t a = e->tx > day_start ? e->tx : day_start, b = t1 < day_end ? t1 : day_end;
        if (b > a && e->valid) {
            for (int j = 0; j < (nwin ? nwin : 1); j++) {
                int64_t lo = a, hi = b;
                if (nwin) {
                    if (wlo[j] > lo) lo = wlo[j];
                    if (whi[j] < hi) hi = whi[j];
                    if (hi <= lo) continue;
                }
                DAcc *d = &s->d[sdq(lo)];
                double w = (double)(hi - lo) / NS;
                d->valid_s += w;
                d->sp_s += w * (double)(e->ask - e->bid) / s->tick;
                d->dep_s += w * 0.5 * (e->bq + e->aq);
            }
        }
        if (!in_day(e->tx) || !in_win(e->tx)) continue;
        DAcc *d = &s->d[sdq(e->tx)];
        d->n_ev += 1;
        if (i > 0 && e->valid && s->e[i - 1].valid && mid2(e) != mid2(&s->e[i - 1])) d->n_mid += 1;
        d->vol += e->vol;
        if (e->svol != 0 && e->vol > 0) d->n_aggr += 1;
    }
}

/* ---------- W, M: event responses ---------- */
static void cell_add(Cell *c, double a, int d, const double *own, const double *oth) {
    c->n += 1;
    c->a += a;
    for (int h = 0; h < NH; h++) {
        double so = d * own[h], sy = d * oth[h];
        c->s[h][0] += so; c->s[h][1] += so * so;
        c->s[h][2] += sy; c->s[h][3] += sy * sy;
        c->s[h][4] += so * sy;
    }
}

static int gap_bucket(double g) { return g <= -GAP_T + EPS ? 0 : g >= GAP_T - EPS ? 2 : 1; }

static void leg_pass(Pair *p, int leg) {
    Ser *X = leg ? p->S : p->B, *Y = leg ? p->B : p->S;
    double kx = leg ? p->kS : p->kB, ky = leg ? p->kB : p->kS;
    double eqd = leg ? p->ratio : 1.0;
    if (X->n < 2 || Y->n < 1) return;
    int64_t lastX = X->e[X->n - 1].tx, lastY = Y->e[Y->n - 1].tx;
    ptrdiff_t po[NH], py[NH], pb = -1;
    for (int h = 0; h < NH; h++) { po[h] = 0; py[h] = -1; }
    for (size_t i = 1; i < X->n; i++) {
        const Ev *c = &X->e[i], *pv = &X->e[i - 1];
        int64_t t = c->tx;
        if (!in_day(t) || !c->valid || !pv->valid) continue;
        int aggr = c->svol != 0 && c->vol > 0;
        int mchg = mid2(c) != mid2(pv);
        if (!aggr && !mchg) continue;
        if (t + HZ[NH - 1] > lastX || t + HZ[NH - 1] > lastY) continue;
        while (pb + 1 < (ptrdiff_t)Y->n && Y->e[pb + 1].tx < t) pb++;
        for (int h = 0; h < NH; h++) {
            while (po[h] + 1 < (ptrdiff_t)X->n && X->e[po[h] + 1].tx <= t + HZ[h]) po[h]++;
            while (py[h] + 1 < (ptrdiff_t)Y->n && Y->e[py[h] + 1].tx <= t + HZ[h]) py[h]++;
        }
        if (pb < 0 || !Y->e[pb].valid) continue;
        int ok = 1;
        for (int h = 0; h < NH && ok; h++) {
            const Ev *a = h ? &X->e[po[h]] : c;
            if (!a->valid || py[h] < 0 || !Y->e[py[h]].valid) ok = 0;
        }
        if (!ok) continue;
        double mo0 = mid(pv) * kx, my0 = mid(&Y->e[pb]) * ky;
        double own[NH], oth[NH];
        for (int h = 0; h < NH; h++) {          /* integer mid differences first: exact zero when unchanged */
            own[h] = (double)(mid2(h ? &X->e[po[h]] : c) - mid2(pv)) * 0.5 * kx;
            oth[h] = (double)(mid2(&Y->e[py[h]]) - mid2(&Y->e[pb])) * 0.5 * ky;
        }
        int q = sdq(t);
        if (aggr) {
            int d = c->svol > 0 ? 1 : -1;
            int32_t dep = d > 0 ? pv->aq : pv->bq;
            int cls = c->nlev >= 3 ? 3 : c->nlev == 2 ? 2 : (2.0 * c->vol >= dep ? 1 : 0);
            double eq = c->vol / eqd;
            int eb = 0;
            while (eb < NEB - 1 && eq >= EQB[eb]) eb++;
            cell_add(&p->W[q][leg][cls][eb][gap_bucket(d * (my0 - mo0))], eq, d, own, oth);
        }
        if (mchg) {
            int d = mid2(c) > mid2(pv) ? 1 : -1;
            cell_add(&p->M[q][leg][aggr][gap_bucket(d * (my0 - mo0))], fabs(own[0]), d, own, oth);
        }
    }
}

/* ---------- X: crossed quotes across the pair ---------- */
static void cross_pass(Pair *p) {
    Ser *B = p->B, *S = p->S;
    size_t i = 0, j = 0;
    const Ev *cb = NULL, *cs = NULL;
    int in[2] = {0, 0};
    int64_t t0[2] = {0, 0};
    double g0[2] = {0, 0}, gm[2] = {0, 0}, q0[2] = {0, 0};
    while (i < B->n || j < S->n) {
        int64_t t;
        if (i < B->n && (j >= S->n || B->e[i].tx <= S->e[j].tx)) t = B->e[i].tx;
        else t = S->e[j].tx;
        while (i < B->n && B->e[i].tx == t) cb = &B->e[i++];
        while (j < S->n && S->e[j].tx == t) cs = &S->e[j++];
        double g[2] = {-1, -1}, qq[2] = {0, 0};
        if (cb && cs && cb->valid && cs->valid) {
            g[0] = (double)cs->bid * p->kS - (double)cb->ask * p->kB;
            g[1] = (double)cb->bid * p->kB - (double)cs->ask * p->kS;
            double a0 = cs->bq / p->ratio, a1 = cs->aq / p->ratio;
            qq[0] = a0 < cb->aq ? a0 : cb->aq;
            qq[1] = a1 < cb->bq ? a1 : cb->bq;
        }
        for (int k = 0; k < 2; k++) {
            int now = g[k] > EPS;
            if (now && !in[k]) { in[k] = 1; t0[k] = t; g0[k] = gm[k] = g[k]; q0[k] = qq[k]; }
            else if (now) { if (g[k] > gm[k]) gm[k] = g[k]; }
            else if (in[k]) {
                in[k] = 0;
                if (!in_day(t0[k])) continue;
                int64_t dur = t - t0[k];
                int b = 0;
                while (b < NDB - 1 && dur >= DURB[b]) b++;
                double *x = p->X[sdq(t0[k])][k];
                x[0] += 1; x[1] += (double)dur / NS; x[2] += g0[k]; x[3] += gm[k]; x[4] += q0[k];
                x[5 + b] += 1;
            }
        }
    }
}

/* ---------- V: VECM sufficient statistics ---------- */
/* The grid is streamed with a ring of the last L + 2 points. A step k with no change of pB or pS in steps
 * k-L..k (y and all lags zero, z_{k-1} = z_k) only adds to xx[0][0], xx[0][1], xx[1][1]: the same sums as the
 * full update, which adds exact zeros everywhere else. */
static void vecm_pass(Pair *p) {
    Ser *B = p->B, *S = p->S;
    double x[2 + 2 * MAXL], rb[MAXL + 2], rs[MAXL + 2];
    const int64_t R = L + 2;
#define RB(j) rb[(j) % R]
#define RS(j) rs[(j) % R]
    for (int di = 0; di < NDT; di++) {
        int64_t dt = DT[di];
        double (*px)(const Ev *) = VKIND[di] == 'U' ? micro : mid;
        int64_t K = (day_end - day_start) / dt;
        ptrdiff_t ib = -1, is = -1;
        int run = 0;
        int64_t lastchg = INT64_MIN / 2;
        for (int64_t k = 0; k < K; k++) {
            int64_t t = day_start + k * dt;
            while (ib + 1 < (ptrdiff_t)B->n && B->e[ib + 1].tx <= t) ib++;
            while (is + 1 < (ptrdiff_t)S->n && S->e[is + 1].tx <= t) is++;
            if (!(ib >= 0 && is >= 0 && B->e[ib].valid && S->e[is].valid && t - B->e[ib].tx <= STALE_NS)) {
                run = 0;
                continue;
            }
            run++;
            RB(k) = px(&B->e[ib]) * p->kB;
            RS(k) = px(&S->e[is]) * p->kS;
            VAcc *v = &p->V[sdq(t)][di];
            if (!v->xx) { v->xx = xcalloc((size_t)P * P, sizeof(double)); v->xy = xcalloc((size_t)P * 2, sizeof(double)); }
            int inw = in_win(t);
            double z = RB(k) - RS(k);
            if (inw) { v->nz += 1; v->sz += z; v->sz2 += z * z; }
            if (run >= 2) {
                int cb = RB(k) != RB(k - 1), cs = RS(k) != RS(k - 1);
                if (inw) { v->chgB += cb; v->chgS += cs; }
                if (cb || cs) lastchg = k;
            }
            if (run < L + 2 || !inw) continue;
            if (k - lastchg > L) {
                v->n += 1;
                v->xx[0] += 1;
                v->xx[1] += z;
                v->xx[(size_t)P + 1] += z * z;
                continue;
            }
            double y0 = RB(k) - RB(k - 1), y1 = RS(k) - RS(k - 1);
            x[0] = 1;
            x[1] = RB(k - 1) - RS(k - 1);
            for (int l = 1; l <= L; l++) {
                x[2 * l] = RB(k - l) - RB(k - l - 1);
                x[2 * l + 1] = RS(k - l) - RS(k - l - 1);
            }
            v->n += 1;
            for (int a = 0; a < P; a++) {
                double xa = x[a];
                if (xa == 0) continue;
                double *row = v->xx + (size_t)a * P;
                for (int b = a; b < P; b++) row[b] += xa * x[b];
                v->xy[2 * a] += xa * y0;
                v->xy[2 * a + 1] += xa * y1;
            }
            v->yy[0] += y0 * y0; v->yy[1] += y0 * y1; v->yy[2] += y1 * y1;
        }
    }
#undef RB
#undef RS
}

/* ---------- output ---------- */
static void sd_str(int q, char *buf, size_t n) {
    int y, m, d;
    civil_from_days(sd0 + q, &y, &m, &d);
    snprintf(buf, n, "%04d-%02d-%02d", y, m, d);
}

static void put_cell(FILE *f, const Cell *c) {
    fprintf(f, "\t%.0f\t%.17g", c->n, c->a);
    for (int h = 0; h < NH; h++)
        for (int j = 0; j < 5; j++) fprintf(f, "\t%.17g", c->s[h][j]);
    fputc('\n', f);
}

static void write_out(const char *path, const char *date) {
    FILE *f = fopen(path, "w");
    if (!f) die("cannot create %s", path);
    char sd[16];
    for (int k = 0; k < npairs; k++) {
        Pair *p = pairs[k];
        fprintf(f, "N\t%s\t%s\t%zu\t%zu\t%llu\t%llu\t%llu\t%llu\n", date, p->name, p->B->n, p->S->n,
                (unsigned long long)p->B->nback, (unsigned long long)p->S->nback,
                (unsigned long long)p->B->nskip, (unsigned long long)p->S->nskip);
    }
    for (int i = 0; i < nsers; i++) {
        Ser *s = &sers[i];
        for (int q = 0; q < NSD; q++) {
            DAcc *d = &s->d[q];
            if (d->n_ev == 0 && d->valid_s == 0) continue;
            sd_str(q, sd, sizeof sd);
            fprintf(f, "D\t%s\t%d\t%.0f\t%.0f\t%.17g\t%.17g\t%.17g\t%.0f\t%.0f\n", sd, s->sid, d->n_ev, d->n_mid,
                    d->valid_s, d->sp_s, d->dep_s, d->vol, d->n_aggr);
        }
    }
    for (int k = 0; k < npairs; k++) {
        Pair *p = pairs[k];
        for (int q = 0; q < NSD; q++) {
            sd_str(q, sd, sizeof sd);
            for (int leg = 0; leg < 2; leg++)
                for (int c = 0; c < NCL; c++)
                    for (int e = 0; e < NEB; e++)
                        for (int g = 0; g < NG; g++) {
                            const Cell *x = &p->W[q][leg][c][e][g];
                            if (x->n == 0) continue;
                            fprintf(f, "W\t%s\t%s\t%d\t%d\t%d\t%d", sd, p->name, leg, c, e, g);
                            put_cell(f, x);
                        }
            for (int leg = 0; leg < 2; leg++)
                for (int tr = 0; tr < 2; tr++)
                    for (int g = 0; g < NG; g++) {
                        const Cell *x = &p->M[q][leg][tr][g];
                        if (x->n == 0) continue;
                        fprintf(f, "M\t%s\t%s\t%d\t%d\t%d", sd, p->name, leg, tr, g);
                        put_cell(f, x);
                    }
            for (int dir = 0; dir < 2; dir++) {
                const double *x = p->X[q][dir];
                if (x[0] == 0) continue;
                fprintf(f, "X\t%s\t%s\t%d\t%.0f", sd, p->name, dir, x[0]);
                for (int j = 1; j < 5 + NDB; j++) fprintf(f, "\t%.17g", x[j]);
                fputc('\n', f);
            }
            for (int di = 0; di < NDT; di++) {
                const VAcc *v = &p->V[q][di];
                if (v->nz == 0) continue;
                fprintf(f, "%c\t%s\t%s\t%lld\t%d\t%.0f\t%.0f\t%.17g\t%.17g\t%.0f\t%.0f", VKIND[di], sd, p->name,
                        (long long)(DT[di] / 1000000), L, v->n, v->nz, v->sz, v->sz2, v->chgB, v->chgS);
                for (int a = 0; a < P; a++)
                    for (int b = a; b < P; b++) fprintf(f, "\t%.17g", v->xx[(size_t)a * P + b]);
                for (int j = 0; j < 2 * P; j++) fprintf(f, "\t%.17g", v->xy[j]);
                fprintf(f, "\t%.17g\t%.17g\t%.17g\n", v->yy[0], v->yy[1], v->yy[2]);
            }
        }
    }
    if (fclose(f)) die("write error on %s", path);
}

int main(int argc, char **argv) {
    const char *pairsp = NULL, *date = NULL, *out = NULL, *wspec = NULL;
    const char *evs[64];
    int nev = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--pairs") && i + 1 < argc) pairsp = argv[++i];
        else if (!strcmp(argv[i], "--date") && i + 1 < argc) date = argv[++i];
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out = argv[++i];
        else if (!strcmp(argv[i], "--lags") && i + 1 < argc) L = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--window") && i + 1 < argc) wspec = argv[++i];
        else if (!strcmp(argv[i], "--vecm-only")) vecm_only = 1;
        else if (argv[i][0] == '-' || nev == 64)
            die("usage: pairlab --pairs F --date YYYYMMDD --out F.tsv [--lags L] [--window HHMM-HHMM] [--vecm-only] "
                "EV.zst...");
        else evs[nev++] = argv[i];
    }
    if (!pairsp || !date || !out || !nev || strlen(date) != 8 || L < 1 || L > MAXL) die("missing or bad arguments");
    P = 2 + 2 * L;
    int y = (date[0] - '0') * 1000 + (date[1] - '0') * 100 + (date[2] - '0') * 10 + (date[3] - '0');
    int m = (date[4] - '0') * 10 + (date[5] - '0'), d = (date[6] - '0') * 10 + (date[7] - '0');
    day_start = days_from_civil(y, m, d) * 86400 * NS;
    day_end = day_start + 86400 * NS;
    sd0 = sess_day(day_start);
    if (wspec) set_window(wspec);
    load_pairs(pairsp);
    for (int i = 0; i < nev; i++) load_events(evs[i], i);
    for (int i = 0; i < nsers; i++) desc_pass(&sers[i]);
    for (int k = 0; k < npairs; k++) {
        Pair *p = pairs[k];
        if (!p->B->n || !p->S->n) continue;
        if (!vecm_only) {
            leg_pass(p, 0);
            leg_pass(p, 1);
            cross_pass(p);
        }
        vecm_pass(p);
    }
    write_out(out, date);
    size_t tot = 0;
    for (int i = 0; i < nsers; i++) tot += sers[i].n;
    fprintf(stderr, "pairlab: %s events=%zu sids=%d pairs=%d lags=%d window=%s%s\n", date, tot, nsers, npairs, L,
            wspec ? wspec : "none", vecm_only ? " vecm-only" : "");
    return 0;
}
