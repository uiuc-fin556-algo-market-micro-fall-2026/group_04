/* evlab: event-clock predictability, latency and sweep statistics from `mdp3book --events` output.
 *
 *   evlab --cfg SIDS_V2G --front FRONT_TSV --date YYYYMMDD --ev FILE.ev.zst --out OUT.tsv [--beta FILE]
 *
 * Reads every EvRec of one UTC-date run (warm-up and tail included). Statistics cover events of the
 * front-month SecurityID (front.tsv, thin days excluded) whose capture time falls on DATE (UTC), keyed
 * by session date (UTC time + 2 h) and product, so two files contribute to one session date and the
 * reader adds them up. An event is used only when its quote is valid and every feature and label below
 * exists (look-back: 100 events and 1 s; look-ahead: 500 events and 300 s / L + H; next mid change),
 * so all statistics of one key use the same events.
 *
 * Features (bounded by T(x) = x / (1 + |x|) where noted), from the event and earlier events only:
 *   0 qi      (bq - aq) / (bq + aq), best level incl. implied
 *   1 cnt     (bn - an) / (bn + an), outright orders at the best level
 *   2 ofi10   T(sum of ofi1 over the last 10 events / D)        D = EWMA (alpha 1e-3 per event) of (bq + aq) / 2
 *   3 ofi100  T(sum of ofi1 over the last 100 events / D)
 *   4 ofi5    T(sum of ofi5 over the last 10 events / D5)       D5 = EWMA of (bd5 + ad5) / 10
 *   5 tfi10   T(signed traded volume over the last 10 events / D)
 *   6 tfi100  T(signed traded volume over the last 100 events / D)
 *   7 ret1s   T(own mid return over the last 1 s, bps)
 *   8 lead1s  T(leader product's front-month mid return over the last 1 s, bps)
 *             leaders: ES<->NQ; RTY, M2K, NIY, ZN, 6J, 6E, CL, HG <- ES; NG <- CL; GOLD/GC <-> SI; MGC <- SI
 *   9 lead100 T(leader return over the last 100 ms, bps)
 * Labels, mid changes in ticks (mid = (bid + ask) / 2 incl. implied; "as of t" = last event at or before t):
 *   event clock  E_h = mid(event i + h) - mid(event i), h in EV_H
 *   combo c      mid(as of t + L + H) - mid(as of t + L) for (L, H) in COMBO (L = 0 means event i itself);
 *                hs_c = half spread (ticks) at both ends, the taker's round-trip spread cost
 *   next change  sign of the next mid change (no invalid quote in between)
 *
 * Output rows (tab-separated; sd = session date, prod = product):
 *   A   sd prod n sum_mid_ticks sum_spread_ticks tick_mantissa n_lead
 *   ZZ  sd prod z'z (11 x 11, z = [1, x0..x9], row-major)
 *   ZY  sd prod label z'y (11) y'y            labels: 0-8 event clock, 9-24 combos 0-15
 *   B   sd prod feat bin n n_up n_dn {sum y, sum y^2, sum hs} per combo   feat 0-9 features, 10-12 predictions
 *                                                                        bins: 40 over T in [-1, 1] (predictions:
 *                                                                        pred / sigma in [-4, 4])
 *   L   sd prod utc_hour bin count            capture - TransactTime: bin 0 <= 0, 1 < 1 us, k >= 2 covers
 *                                            [10^((k-2)/10), 10^((k-1)/10)) us, last bin open-ended
 *   S   sd prod thr_bin group n sum|y1s| sum|y5s| n_tr sum d*y1s sum d*y5s
 *                                            group 1: latency in or above the key's 99th-percentile bin
 *   W   sd prod class n vol sum m0 sum m0^2 sum m1 sum m1^2 sum m10 sum m10^2 sum m60 sum m60^2
 *                                            aggressor events: m = d * (mid after - mid before), ticks;
 *                                            class 0 one level < half the opposite best qty, 1 one level
 *                                            >= half, 2 two levels, 3 three or more levels
 * --beta FILE: lines "prod k combo sigma b0..b10" (k = 0-2) add predictions pred_k = b . z as features 10+k.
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
#define NF 10
#define NP 3
#define NZ (NF + 1)
#define NB 40
#define NEV 9
#define NC 16
#define NY (NEV + NC)
#define NLB 82
#define MAXP 16
#define MAXK 64

static const int EV_H[NEV] = {1, 2, 5, 10, 20, 50, 100, 200, 500};
static const int64_t CL_[NC] = {0, 0, 0, 0, 0, 0, 0, 0,
                                1000000, 10000000, 100000000, 1000000000, 1000000, 10000000, 100000000, 1000000000};
static const int64_t CH_[NC] = {100000000, 500000000, 1000000000, 5000000000LL, 10000000000LL, 30000000000LL,
                                60000000000LL, 300000000000LL, 1000000000, 1000000000, 1000000000, 1000000000,
                                10000000000LL, 10000000000LL, 10000000000LL, 10000000000LL};
#define C_1S 2
#define C_5S 3
#define C_10S 4
#define C_60S 6

static void die(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    fputs("evlab: ", stderr);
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

/* ---------- configuration ---------- */
typedef struct { int32_t sid; int prod; double tick; } Cfg;
static Cfg cfg[256];
static int ncfg;
static char prods[MAXP][8];
static int nprod;
static int lead_of[MAXP];

static int prod_index(const char *name) {
    for (int i = 0; i < nprod; i++)
        if (!strcmp(prods[i], name)) return i;
    if (nprod == MAXP) die("too many products");
    snprintf(prods[nprod], sizeof prods[nprod], "%s", name);
    return nprod++;
}

static const Cfg *cfg_of(int32_t sid) {
    for (int i = 0; i < ncfg; i++)
        if (cfg[i].sid == sid) return &cfg[i];
    return NULL;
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

/* front month: (product, session day) -> sid */
typedef struct { int prod; int64_t day; int32_t sid; } Front;
static Front *fronts;
static int nfront;

static int32_t front_sid(int prod, int64_t day) {
    for (int i = 0; i < nfront; i++)
        if (fronts[i].prod == prod && fronts[i].day == day) return fronts[i].sid;
    return 0;
}

static void load_cfg(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f) die("cannot open %s", path);
    char line[512];
    while (fgets(line, sizeof line, f)) {
        char grp[32], con[32];
        long sid;
        double tick, disp;
        if (line[0] == '#' || sscanf(line, "%ld %31s %31s %lf %lf", &sid, grp, con, &tick, &disp) != 5) continue;
        if (ncfg == 256) die("too many SecurityIDs");
        size_t n = strlen(con);
        char pn[32];
        if (n && con[n - 1] == '?') snprintf(pn, sizeof pn, "GOLD");
        else snprintf(pn, sizeof pn, "%.*s", (int)(n > 2 ? n - 2 : n), con);
        cfg[ncfg++] = (Cfg){(int32_t)sid, prod_index(pn), tick * 1e9};
    }
    fclose(f);
    static const char *LEAD[][2] = {{"ES", "NQ"}, {"NQ", "ES"}, {"RTY", "ES"}, {"NIY", "ES"}, {"ZN", "ES"},
                                    {"6J", "ES"}, {"6E", "ES"}, {"CL", "ES"}, {"NG", "CL"}, {"GOLD", "SI"},
                                    {"SI", "GOLD"}, {"HG", "ES"}, {"M2K", "ES"}, {"GC", "SI"}, {"SI", "GC"},
                                    {"MGC", "SI"}};       /* M2K, GC, MGC: sids_v3 labels */
    for (int i = 0; i < nprod; i++) {
        lead_of[i] = -1;
        for (size_t k = 0; k < sizeof LEAD / sizeof LEAD[0]; k++)
            if (!strcmp(prods[i], LEAD[k][0]))
                for (int j = 0; j < nprod; j++)
                    if (!strcmp(prods[j], LEAD[k][1])) lead_of[i] = j;
    }
}

static void load_front(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f) die("cannot open %s", path);
    char line[512];
    int cap = 0;
    while (fgets(line, sizeof line, f)) {
        char pn[32], con[32];
        int y, m, d, thin;
        long sid;
        double vol;
        if (sscanf(line, "%31s %d-%d-%d %ld %31s %lf %d", pn, &y, &m, &d, &sid, con, &vol, &thin) != 8) continue;
        if (thin) continue;
        if (nfront == cap) fronts = xrealloc(fronts, (size_t)(cap = cap ? cap * 2 : 1024) * sizeof *fronts);
        fronts[nfront++] = (Front){prod_index(pn), days_from_civil(y, m, d), (int32_t)sid};
    }
    fclose(f);
}

/* ---------- events ---------- */
typedef struct {
    int64_t ts, tx, mid2;       /* mid2 = bid + ask (mantissa) */
    int32_t sp;                 /* spread in ticks */
    int32_t bq, aq, bd5, ad5, svol, vol;
    int32_t bn, an;
    uint8_t nlev, valid;
} Ev;

typedef struct {
    int32_t sid;
    const Cfg *c;
    Ev *e;
    size_t n, cap;
} Ser;

static Ser ser[256];
static int nser;

static Ser *ser_of(int32_t sid) {
    for (int i = 0; i < nser; i++)
        if (ser[i].sid == sid) return &ser[i];
    return NULL;
}

/* last index with ts <= t, or -1 */
static ptrdiff_t asof(const Ser *s, int64_t t) {
    size_t lo = 0, hi = s->n;
    while (lo < hi) {
        size_t m = (lo + hi) / 2;
        if (s->e[m].ts <= t) lo = m + 1;
        else hi = m;
    }
    return (ptrdiff_t)lo - 1;
}

/* ---------- accumulators ---------- */
typedef struct { double n, nup, ndn, sy[NC], syy[NC], shs[NC]; } Bin;
typedef struct {
    int64_t day;
    int prod;
    double n, smid, ssp, nlead;
    double zz[NZ][NZ], zy[NY][NZ], yy[NY];
    Bin bins[NF + NP][NB];
    uint64_t lat[24][NLB];
    int thr;
    double sp_n[2], sp_a1[2], sp_a5[2], sp_nt[2], sp_d1[2], sp_d5[2];
    double sw[4][10];
} Acc;

static Acc *accs[MAXK];
static int nacc;

static Acc *acc_of(int prod, int64_t day) {
    for (int i = 0; i < nacc; i++)
        if (accs[i]->prod == prod && accs[i]->day == day) return accs[i];
    if (nacc == MAXK) die("too many keys");
    Acc *a = calloc(1, sizeof *a);
    if (!a) die("out of memory");
    a->prod = prod;
    a->day = day;
    return accs[nacc++] = a;
}

typedef struct { int ok; int combo; double sigma, b[NZ]; } Beta;
static Beta beta[MAXP][NP];

static void load_beta(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f) die("cannot open %s", path);
    char line[4096];
    while (fgets(line, sizeof line, f)) {
        char pn[32];
        int k, c, off;
        double sg;
        if (line[0] == '#' || sscanf(line, "%31s %d %d %lf%n", pn, &k, &c, &sg, &off) != 4) continue;
        if (k < 0 || k >= NP || c < 0 || c >= NC) die("bad beta line: %s", line);
        int p = prod_index(pn);
        Beta *b = &beta[p][k];
        char *s = line + off;
        for (int j = 0; j < NZ; j++) {
            char *end;
            b->b[j] = strtod(s, &end);
            if (end == s) die("short beta line: %s", line);
            s = end;
        }
        b->combo = c;
        b->sigma = sg > 0 ? sg : 1;
        b->ok = 1;
    }
    fclose(f);
}

static inline double T(double x) { return x / (1 + fabs(x)); }
static inline int bin_of(double u) {
    int b = (int)floor((u + 1) * 0.5 * NB);
    return b < 0 ? 0 : b >= NB ? NB - 1 : b;
}
static inline int lat_bin(int64_t lat) {
    if (lat <= 0) return 0;
    if (lat < 1000) return 1;
    int b = 2 + (int)floor(10 * log10((double)lat / 1000.0));
    return b < 2 ? 2 : b >= NLB ? NLB - 1 : b;
}

static int64_t day_start, day_end;

static int64_t sess_day(int64_t ts) { return (ts / NS + 7200) / 86400; }

static void lead_ret(const Ser *L, int64_t t, int64_t back, int *ok, double *r) {
    ptrdiff_t j1 = asof(L, t), j0 = asof(L, t - back);
    if (j1 < 0 || j0 < 0 || !L->e[j1].valid || !L->e[j0].valid) { *ok = 0; return; }
    *r = (double)(L->e[j1].mid2 - L->e[j0].mid2) / (double)L->e[j0].mid2 * 1e4;
}

/* Raw per-event OFI values are kept apart from Ev to keep Ev small. */
static int32_t **raw_ofi1, **raw_ofi5;

static void run_series(int k) {
    Ser *s = &ser[k];
    const Cfg *c = s->c;
    size_t n = s->n;
    if (n < 2 || !c) return;
    Ev *e = s->e;
    double tick2 = 2.0 * c->tick;
    int64_t *P1 = xrealloc(NULL, (n + 1) * sizeof(int64_t));
    int64_t *P5 = xrealloc(NULL, (n + 1) * sizeof(int64_t));
    int64_t *PV = xrealloc(NULL, (n + 1) * sizeof(int64_t));
    double *D = xrealloc(NULL, n * sizeof(double)), *D5 = xrealloc(NULL, n * sizeof(double));
    ptrdiff_t *nc = xrealloc(NULL, n * sizeof(ptrdiff_t));
    P1[0] = P5[0] = PV[0] = 0;
    double d = 0, d5 = 0;
    int dinit = 0, d5init = 0;
    for (size_t i = 0; i < n; i++) {
        P1[i + 1] = P1[i] + raw_ofi1[k][i];
        P5[i + 1] = P5[i] + raw_ofi5[k][i];
        PV[i + 1] = PV[i] + e[i].svol;
        if (e[i].valid && e[i].bq + e[i].aq > 0) {
            double x = (e[i].bq + e[i].aq) * 0.5;
            d = dinit ? d + 1e-3 * (x - d) : x;
            dinit = 1;
        }
        if (e[i].valid && e[i].bd5 + e[i].ad5 > 0) {
            double x = (e[i].bd5 + e[i].ad5) * 0.1;
            d5 = d5init ? d5 + 1e-3 * (x - d5) : x;
            d5init = 1;
        }
        D[i] = dinit ? d : 0;
        D5[i] = d5init ? d5 : D[i];
    }
    nc[n - 1] = -1;
    for (size_t i = n - 1; i-- > 0;) {
        if (!e[i + 1].valid) nc[i] = -1;
        else if (e[i + 1].mid2 != e[i].mid2) nc[i] = (ptrdiff_t)i + 1;
        else nc[i] = nc[i + 1];
    }

    /* pass A: latency histogram over front events of the date */
    for (size_t i = 0; i < n; i++) {
        int64_t ts = e[i].ts;
        if (ts < day_start || ts >= day_end) continue;
        int64_t sd = sess_day(ts);
        if (front_sid(c->prod, sd) != s->sid) continue;
        Acc *a = acc_of(c->prod, sd);
        int hour = (int)((ts / NS) % 86400 / 3600);
        a->lat[hour][lat_bin(ts - e[i].tx)]++;
    }
    for (int q = 0; q < nacc; q++) {
        Acc *a = accs[q];
        if (a->prod != c->prod) continue;
        uint64_t tot = 0, cum = 0;
        for (int h = 0; h < 24; h++)
            for (int b = 0; b < NLB; b++) tot += a->lat[h][b];
        a->thr = NLB;
        for (int b = 0; b < NLB && tot; b++) {
            for (int h = 0; h < 24; h++) cum += a->lat[h][b];
            if (cum >= 0.99 * (double)tot) { a->thr = b; break; }
        }
    }

    /* pass B: as-of pointers for every look-ahead/look-back offset */
    int64_t offs[64];
    int noff = 0;
    int ci1[NC], ci2[NC];
#define ADD_OFF(o, dst) do { int64_t o_ = (o); int f_ = -1; \
        for (int j_ = 0; j_ < noff; j_++) if (offs[j_] == o_) f_ = j_; \
        if (f_ < 0) { offs[noff] = o_; f_ = noff++; } dst = f_; } while (0)
    for (int q = 0; q < NC; q++) {
        ci1[q] = -1;
        if (CL_[q] > 0) ADD_OFF(CL_[q], ci1[q]);
        ADD_OFF(CL_[q] + CH_[q], ci2[q]);
    }
    int cback;
    ADD_OFF(-NS, cback);
#undef ADD_OFF
    ptrdiff_t ptr[64];
    for (int j = 0; j < noff; j++) ptr[j] = -1;

    for (size_t i = 0; i < n; i++) {
        int64_t ts = e[i].ts;
        for (int j = 0; j < noff; j++)
            while ((size_t)(ptr[j] + 1) < n && e[ptr[j] + 1].ts <= ts + offs[j]) ptr[j]++;
        if (ts < day_start || ts >= day_end || !e[i].valid || e[i].sp < 1 || i < 100) continue;
        int64_t sd = sess_day(ts);
        if (front_sid(c->prod, sd) != s->sid) continue;
        if (i + 500 >= n || nc[i] < 0) continue;
        int ok = 1;
        for (int h = 0; h < NEV && ok; h++) ok = e[i + EV_H[h]].valid;
        if (!ok) continue;
        double y[NY], hs[NC];
        for (int h = 0; h < NEV; h++) y[h] = (double)(e[i + EV_H[h]].mid2 - e[i].mid2) / tick2;
        for (int q = 0; q < NC && ok; q++) {
            ptrdiff_t j1 = ci1[q] < 0 ? (ptrdiff_t)i : ptr[ci1[q]], j2 = ptr[ci2[q]];
            if (j1 < 0 || j2 < 0 || !e[j1].valid || !e[j2].valid) { ok = 0; break; }
            /* the as-of window must stay inside the series: an index at n - 1 may be cut by the run end */
            if ((size_t)j2 >= n - 1) { ok = 0; break; }
            y[NEV + q] = (double)(e[j2].mid2 - e[j1].mid2) / tick2;
            hs[q] = 0.5 * (e[j1].sp + e[j2].sp);
        }
        if (!ok) continue;
        ptrdiff_t jb = ptr[cback];
        if (jb < 0 || !e[jb].valid) continue;
        /* features */
        double x[NF];
        x[0] = (double)(e[i].bq - e[i].aq) / (double)(e[i].bq + e[i].aq > 0 ? e[i].bq + e[i].aq : 1);
        x[1] = e[i].bn + e[i].an > 0 ? (double)(e[i].bn - e[i].an) / (double)(e[i].bn + e[i].an) : 0;
        double Di = D[i] > 0 ? D[i] : 1, D5i = D5[i] > 0 ? D5[i] : Di;
        x[2] = T((double)(P1[i + 1] - P1[i + 1 - 10]) / Di);
        x[3] = T((double)(P1[i + 1] - P1[i + 1 - 100]) / Di);
        x[4] = T((double)(P5[i + 1] - P5[i + 1 - 10]) / D5i);
        x[5] = T((double)(PV[i + 1] - PV[i + 1 - 10]) / Di);
        x[6] = T((double)(PV[i + 1] - PV[i + 1 - 100]) / Di);
        x[7] = T((double)(e[i].mid2 - e[jb].mid2) / (double)e[jb].mid2 * 1e4);
        x[8] = x[9] = 0;
        int lok = 0;
        int lp = lead_of[c->prod];
        Acc *a = acc_of(c->prod, sd);
        if (lp >= 0) {
            int32_t ls = front_sid(lp, sd);
            Ser *L = ls ? ser_of(ls) : NULL;
            if (L && L->n) {
                double r1 = 0, r2 = 0;
                lok = 1;
                lead_ret(L, ts, NS, &lok, &r1);
                if (lok) lead_ret(L, ts, NS / 10, &lok, &r2);
                if (lok) { x[8] = T(r1); x[9] = T(r2); }
            }
        }
        /* accumulate */
        double z[NZ];
        z[0] = 1;
        for (int f = 0; f < NF; f++) z[f + 1] = x[f];
        a->n += 1;
        a->smid += (double)e[i].mid2 / tick2;
        a->ssp += e[i].sp;
        a->nlead += lok;
        for (int p = 0; p < NZ; p++)
            for (int q = 0; q < NZ; q++) a->zz[p][q] += z[p] * z[q];
        for (int l = 0; l < NY; l++) {
            for (int p = 0; p < NZ; p++) a->zy[l][p] += z[p] * y[l];
            a->yy[l] += y[l] * y[l];
        }
        int up = e[nc[i]].mid2 > e[i].mid2;
        double u[NF + NP];
        int nu = NF;
        for (int f = 0; f < NF; f++) u[f] = x[f];
        for (int k2 = 0; k2 < NP; k2++) {
            Beta *b = &beta[c->prod][k2];
            if (!b->ok) { u[NF + k2] = NAN; continue; }
            double pr = 0;
            for (int p = 0; p < NZ; p++) pr += b->b[p] * z[p];
            u[NF + k2] = pr / b->sigma / 4.0;          /* [-4, 4] sigma -> [-1, 1] */
            nu = NF + NP;
        }
        for (int f = 0; f < nu; f++) {
            if (isnan(u[f])) continue;
            Bin *B = &a->bins[f][bin_of(u[f])];
            B->n += 1;
            B->nup += up;
            B->ndn += !up;
            for (int q = 0; q < NC; q++) {
                double v = y[NEV + q];
                B->sy[q] += v;
                B->syy[q] += v * v;
                B->shs[q] += hs[q];
            }
        }
        /* latency spike */
        int g = lat_bin(ts - e[i].tx) >= a->thr;
        int dd = e[i].svol > 0 ? 1 : e[i].svol < 0 ? -1 : 0;
        a->sp_n[g] += 1;
        a->sp_a1[g] += fabs(y[NEV + C_1S]);
        a->sp_a5[g] += fabs(y[NEV + C_5S]);
        if (dd) {
            a->sp_nt[g] += 1;
            a->sp_d1[g] += dd * y[NEV + C_1S];
            a->sp_d5[g] += dd * y[NEV + C_5S];
        }
        /* aggressor events */
        if (dd && e[i].vol > 0 && e[i - 1].valid) {
            int32_t dep = dd > 0 ? e[i - 1].aq : e[i - 1].bq;
            int cls = e[i].nlev >= 3 ? 3 : e[i].nlev == 2 ? 2 : (2.0 * e[i].vol >= dep ? 1 : 0);
            double m0 = dd * (double)(e[i].mid2 - e[i - 1].mid2) / tick2;
            /* combos at L = 0 measure from mid(i); add m0 to measure from the mid before the event */
            double m1 = m0 + dd * y[NEV + C_1S], m10 = m0 + dd * y[NEV + C_10S], m60 = m0 + dd * y[NEV + C_60S];
            double *w = a->sw[cls];
            w[0] += 1; w[1] += e[i].vol;
            w[2] += m0; w[3] += m0 * m0; w[4] += m1; w[5] += m1 * m1;
            w[6] += m10; w[7] += m10 * m10; w[8] += m60; w[9] += m60 * m60;
        }
    }
    free(P1); free(P5); free(PV); free(D); free(D5); free(nc);
}

static void write_out(const char *path) {
    FILE *f = fopen(path, "w");
    if (!f) die("cannot create %s", path);
    for (int q = 0; q < nacc; q++) {
        Acc *a = accs[q];
        int y, m, d;
        civil_from_days(a->day, &y, &m, &d);
        char key[64];
        snprintf(key, sizeof key, "%04d-%02d-%02d\t%s", y, m, d, prods[a->prod]);
        double tick = 0;
        for (int i = 0; i < ncfg; i++)
            if (cfg[i].prod == a->prod) tick = cfg[i].tick;
        fprintf(f, "A\t%s\t%.0f\t%.17g\t%.17g\t%.17g\t%.0f\n", key, a->n, a->smid, a->ssp, tick, a->nlead);
        if (a->n > 0) {
            fprintf(f, "ZZ\t%s", key);
            for (int i = 0; i < NZ; i++)
                for (int j = 0; j < NZ; j++) fprintf(f, "\t%.17g", a->zz[i][j]);
            fputc('\n', f);
            for (int l = 0; l < NY; l++) {
                fprintf(f, "ZY\t%s\t%d", key, l);
                for (int i = 0; i < NZ; i++) fprintf(f, "\t%.17g", a->zy[l][i]);
                fprintf(f, "\t%.17g\n", a->yy[l]);
            }
            for (int ft = 0; ft < NF + NP; ft++)
                for (int b = 0; b < NB; b++) {
                    Bin *B = &a->bins[ft][b];
                    if (B->n == 0) continue;
                    fprintf(f, "B\t%s\t%d\t%d\t%.0f\t%.0f\t%.0f", key, ft, b, B->n, B->nup, B->ndn);
                    for (int c = 0; c < NC; c++) fprintf(f, "\t%.17g\t%.17g\t%.17g", B->sy[c], B->syy[c], B->shs[c]);
                    fputc('\n', f);
                }
            for (int g = 0; g < 2; g++)
                fprintf(f, "S\t%s\t%d\t%d\t%.0f\t%.17g\t%.17g\t%.0f\t%.17g\t%.17g\n", key, a->thr, g, a->sp_n[g],
                        a->sp_a1[g], a->sp_a5[g], a->sp_nt[g], a->sp_d1[g], a->sp_d5[g]);
            for (int cl = 0; cl < 4; cl++) {
                fprintf(f, "W\t%s\t%d", key, cl);
                for (int j = 0; j < 10; j++) fprintf(f, "\t%.17g", a->sw[cl][j]);
                fputc('\n', f);
            }
        }
        for (int h = 0; h < 24; h++)
            for (int b = 0; b < NLB; b++)
                if (a->lat[h][b]) fprintf(f, "L\t%s\t%d\t%d\t%llu\n", key, h, b, (unsigned long long)a->lat[h][b]);
    }
    if (fclose(f)) die("write error on %s", path);
}

int main(int argc, char **argv) {
    const char *cfgp = NULL, *frontp = NULL, *date = NULL, *evp = NULL, *out = NULL, *betap = NULL;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--cfg") && i + 1 < argc) cfgp = argv[++i];
        else if (!strcmp(argv[i], "--front") && i + 1 < argc) frontp = argv[++i];
        else if (!strcmp(argv[i], "--date") && i + 1 < argc) date = argv[++i];
        else if (!strcmp(argv[i], "--ev") && i + 1 < argc) evp = argv[++i];
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out = argv[++i];
        else if (!strcmp(argv[i], "--beta") && i + 1 < argc) betap = argv[++i];
        else die("usage: evlab --cfg F --front F --date YYYYMMDD --ev F.ev.zst --out F.tsv [--beta F]");
    }
    if (!cfgp || !frontp || !date || !evp || !out || strlen(date) != 8) die("missing arguments");
    load_cfg(cfgp);
    load_front(frontp);
    if (betap) load_beta(betap);
    int y = (date[0] - '0') * 1000 + (date[1] - '0') * 100 + (date[2] - '0') * 10 + (date[3] - '0');
    int m = (date[4] - '0') * 10 + (date[5] - '0'), d = (date[6] - '0') * 10 + (date[7] - '0');
    day_start = days_from_civil(y, m, d) * 86400 * NS;
    day_end = day_start + 86400 * NS;

    if (strchr(evp, '\'')) die("quote character in path");
    char cmd[4200];
    snprintf(cmd, sizeof cmd, "zstd -dc < '%s'", evp);
    FILE *f = popen(cmd, "r");
    if (!f) die("cannot run zstd");
    static EvRec buf[65536];
    size_t got;
    raw_ofi1 = xrealloc(NULL, 256 * sizeof *raw_ofi1);
    raw_ofi5 = xrealloc(NULL, 256 * sizeof *raw_ofi5);
    size_t rawcap[256] = {0};
    uint64_t nrec = 0;
    while ((got = fread(buf, sizeof(EvRec), 65536, f)) > 0) {
        for (size_t k = 0; k < got; k++) {
            const EvRec *r = &buf[k];
            nrec++;
            Ser *s = ser_of(r->sid);
            if (!s) {
                if (nser == 256) die("too many SecurityIDs in events");
                s = &ser[nser];
                memset(s, 0, sizeof *s);
                s->sid = r->sid;
                s->c = cfg_of(r->sid);
                raw_ofi1[nser] = raw_ofi5[nser] = NULL;
                nser++;
            }
            int si = (int)(s - ser);
            if (s->n == s->cap) {
                s->cap = s->cap ? s->cap * 2 : 4096;
                s->e = xrealloc(s->e, s->cap * sizeof(Ev));
            }
            if (s->n == rawcap[si]) {
                rawcap[si] = s->cap;
                raw_ofi1[si] = xrealloc(raw_ofi1[si], rawcap[si] * sizeof(int32_t));
                raw_ofi5[si] = xrealloc(raw_ofi5[si], rawcap[si] * sizeof(int32_t));
            }
            if (s->n && (int64_t)r->ts < s->e[s->n - 1].ts) die("events of SID %d out of time order", r->sid);
            Ev *v = &s->e[s->n];
            memset(v, 0, sizeof *v);
            v->ts = (int64_t)r->ts;
            v->tx = (int64_t)r->tx;
            v->valid = r->valid && r->bid != NULL_PX && r->ask != NULL_PX && s->c;
            if (v->valid) {
                v->mid2 = r->bid + r->ask;
                v->sp = (int32_t)llround((double)(r->ask - r->bid) / s->c->tick);
            }
            v->bq = r->bq; v->aq = r->aq; v->bd5 = r->bd5; v->ad5 = r->ad5;
            v->svol = r->svol; v->vol = r->vol; v->bn = r->bn; v->an = r->an;
            v->nlev = r->nlev;
            raw_ofi1[si][s->n] = r->ofi1;
            raw_ofi5[si][s->n] = r->ofi5;
            s->n++;
        }
    }
    if (pclose(f) != 0) die("zstd failed on %s", evp);
    for (int k = 0; k < nser; k++) run_series(k);
    write_out(out);
    fprintf(stderr, "evlab: %s records=%llu series=%d keys=%d\n", date, (unsigned long long)nrec, nser, nacc);
    return 0;
}
