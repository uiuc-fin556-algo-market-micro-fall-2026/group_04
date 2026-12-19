/* mbostat: order-size statistics per SecurityID from `mdp3x extract --mbo` output (MboRec, records.h).
 *
 *   mbostat --sids SIDS [--sids SIDS2] --date YYYYMMDD --out OUT.tsv [--mdp3x PATH] FILE.mbo.pk.zst...
 *
 * FILEs are read in the order given (decoded with `zstd -dc | mdp3x unpack`). Records count when their capture
 * time falls on DATE (UTC); rows are keyed by session date sd = date(UTC + 2 h) and SecurityID (first column of
 * the SIDS files).
 *
 *   new orders     src 46 / 47 with action New; size = displayed quantity
 *   aggressors     TradeSummary order groups: the src 48 records of one (capture time, packet sequence, port,
 *                  TransactTime). The first order of a CME TradeSummary order group is the aggressor, and its
 *                  LastQty equals the sum of the passive orders' LastQty, so a group is split into messages as
 *                  runs "first order, then orders whose quantities add up to the first one's". A group with an
 *                  ambiguous SecurityID (flags bit 0), or that does not split exactly, is not used (n_bad).
 *
 * Output rows (tab-separated), sizes in contracts of the SecurityID:
 *   O sd sid n_new sum_new h_new[NQ] n_del n_upd n_aggr sum_aggr h_aggr[NQ] n_pass sum_pass n_grp n_bad
 *   size bins: 1, 2, 3-5, 6-10, 11-25, 26-100, 101+
 */
#define _GNU_SOURCE
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "records.h"

#define NS 1000000000LL
#define NQ 7
#define MAXS 256
#define NSD 2
#define MAXG 4096

static void die(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    fputs("mbostat: ", stderr);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
    exit(1);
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

typedef struct {
    double n_new, sum_new, h_new[NQ], n_del, n_upd, n_aggr, sum_aggr, h_aggr[NQ], n_pass, sum_pass, n_grp, n_bad;
} Acc;

static int32_t sids[MAXS];
static Acc acc[MAXS][NSD];
static int nsid;
static int64_t day_start, day_end, sd0;

static int sid_index(int32_t sid) {
    static int last = 0;
    if (last < nsid && sids[last] == sid) return last;
    for (int i = 0; i < nsid; i++)
        if (sids[i] == sid) return last = i;
    return -1;
}

static void load_sids(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f) die("cannot open %s", path);
    char line[512];
    while (fgets(line, sizeof line, f)) {
        char *end;
        long v = strtol(line, &end, 10);
        if (end == line || sid_index((int32_t)v) >= 0) continue;
        if (nsid == MAXS) die("too many SecurityIDs");
        sids[nsid++] = (int32_t)v;
    }
    fclose(f);
}

static int qbin(int32_t q) {
    return q <= 1 ? 0 : q == 2 ? 1 : q <= 5 ? 2 : q <= 10 ? 3 : q <= 25 ? 4 : q <= 100 ? 5 : 6;
}

static int sdq(int64_t ts) { return (int)((ts / NS + 7200) / 86400 - sd0); }

/* ---------- TradeSummary order groups ---------- */
static MboRec grp[MAXG];
static int ngrp;
static int grp_over;

static void flush_group(void) {
    if (!ngrp && !grp_over) return;
    const MboRec *r0 = &grp[0];
    int si = sid_index(r0->sid);
    int ok_time = (int64_t)r0->ts >= day_start && (int64_t)r0->ts < day_end;
    if (si >= 0 && ok_time) {
        Acc *a = &acc[si][sdq((int64_t)r0->ts)];
        a->n_grp += 1;
        int bad = grp_over;
        for (int i = 0; i < ngrp && !bad; i++)
            if ((grp[i].flags & 1) || grp[i].sid != r0->sid || grp[i].qty <= 0 || grp[i].qty == INT32_MAX) bad = 1;
        /* split into messages: aggressor, then passives adding up to its quantity */
        int na = 0;
        int32_t aq[MAXG];
        int64_t np = 0, sp = 0;
        int i = 0;
        while (!bad && i < ngrp) {
            int32_t q = grp[i].qty;
            int64_t s = 0;
            int j = i + 1;
            while (j < ngrp && s < q) s += grp[j++].qty;
            if (s != q) { bad = 1; break; }            /* also catches an order with no passive side */
            aq[na++] = q;
            np += j - i - 1;
            sp += s;
            i = j;
        }
        if (bad) a->n_bad += 1;
        else {
            for (int k = 0; k < na; k++) {
                a->n_aggr += 1;
                a->sum_aggr += aq[k];
                a->h_aggr[qbin(aq[k])] += 1;
            }
            a->n_pass += (double)np;
            a->sum_pass += (double)sp;
        }
    }
    ngrp = 0;
    grp_over = 0;
}

static void on_rec(const MboRec *r) {
    if (r->src == 48) {
        if (ngrp && (grp[0].ts != r->ts || grp[0].msgseq != r->msgseq || grp[0].port != r->port ||
                     grp[0].transact != r->transact))
            flush_group();
        if (ngrp < MAXG) grp[ngrp++] = *r;
        else grp_over = 1;
        return;
    }
    flush_group();
    int si = sid_index(r->sid);
    if (si < 0 || (int64_t)r->ts < day_start || (int64_t)r->ts >= day_end) return;
    Acc *a = &acc[si][sdq((int64_t)r->ts)];
    if (r->action == 0) {
        if (r->qty <= 0 || r->qty == INT32_MAX) return;
        a->n_new += 1;
        a->sum_new += r->qty;
        a->h_new[qbin(r->qty)] += 1;
    } else if (r->action == 1) a->n_upd += 1;
    else if (r->action == 2) a->n_del += 1;
}

int main(int argc, char **argv) {
    const char *date = NULL, *out = NULL, *mdp3x = NULL;
    char **files = calloc((size_t)argc, sizeof *files);
    int nf = 0;
    if (!files) die("out of memory");
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--sids") && i + 1 < argc) load_sids(argv[++i]);
        else if (!strcmp(argv[i], "--date") && i + 1 < argc) date = argv[++i];
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out = argv[++i];
        else if (!strcmp(argv[i], "--mdp3x") && i + 1 < argc) mdp3x = argv[++i];
        else if (argv[i][0] == '-') die("usage: mbostat --sids F --date YYYYMMDD --out F.tsv [--mdp3x P] FILE...");
        else files[nf++] = argv[i];
    }
    if (!date || !out || !nsid || strlen(date) != 8) die("missing arguments");
    static char mpath[4096];
    if (!mdp3x) {
        const char *slash = strrchr(argv[0], '/');
        if (slash) snprintf(mpath, sizeof mpath, "%.*s/mdp3x", (int)(slash - argv[0]), argv[0]);
        else snprintf(mpath, sizeof mpath, "mdp3x");
        mdp3x = mpath;
    }
    int y = atoi((char[]){date[0], date[1], date[2], date[3], 0});
    int m = (date[4] - '0') * 10 + (date[5] - '0'), d = (date[6] - '0') * 10 + (date[7] - '0');
    day_start = days_from_civil(y, m, d) * 86400 * NS;
    day_end = day_start + 86400 * NS;
    sd0 = (day_start / NS + 7200) / 86400;
    static MboRec buf[65536];
    for (int k = 0; k < nf; k++) {
        if (strchr(files[k], '\'') || strchr(mdp3x, '\'')) die("quote character in path");
        char cmd[9000];
        snprintf(cmd, sizeof cmd, "zstd -dc < '%s' | '%s' unpack", files[k], mdp3x);
        FILE *f = popen(cmd, "r");
        if (!f) die("cannot run %s", cmd);
        size_t got;
        while ((got = fread(buf, sizeof(MboRec), 65536, f)) > 0)
            for (size_t i = 0; i < got; i++) on_rec(&buf[i]);
        flush_group();
        if (pclose(f) != 0) die("decode failed on %s", files[k]);
    }
    FILE *fo = fopen(out, "w");
    if (!fo) die("cannot create %s", out);
    for (int i = 0; i < nsid; i++)
        for (int q = 0; q < NSD; q++) {
            Acc *a = &acc[i][q];
            if (a->n_new + a->n_del + a->n_upd + a->n_grp == 0) continue;
            int yy, mm, dd;
            civil_from_days(sd0 + q, &yy, &mm, &dd);
            fprintf(fo, "O\t%04d-%02d-%02d\t%d\t%.0f\t%.0f", yy, mm, dd, sids[i], a->n_new, a->sum_new);
            for (int b = 0; b < NQ; b++) fprintf(fo, "\t%.0f", a->h_new[b]);
            fprintf(fo, "\t%.0f\t%.0f\t%.0f\t%.0f", a->n_del, a->n_upd, a->n_aggr, a->sum_aggr);
            for (int b = 0; b < NQ; b++) fprintf(fo, "\t%.0f", a->h_aggr[b]);
            fprintf(fo, "\t%.0f\t%.0f\t%.0f\t%.0f\n", a->n_pass, a->sum_pass, a->n_grp, a->n_bad);
        }
    if (fclose(fo)) die("write error on %s", out);
    fprintf(stderr, "mbostat: %s files=%d sids=%d\n", date, nf, nsid);
    return 0;
}
