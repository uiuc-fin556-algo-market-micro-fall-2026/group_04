/* Fixed-size binary records written by mdp3x extract (little-endian, packed, 56 bytes each).
 * Python/numpy readers in tools/ use the same field order; keep them in sync. */
#pragma once
#include <stdint.h>

#pragma pack(push, 1)
/* One MDIncrementalRefreshBook46 entry for a target SecurityID. */
typedef struct {
    uint64_t ts;        /* pcap capture time, ns since epoch */
    uint64_t transact;  /* TransactTime from the message, ns since epoch */
    int64_t  px;        /* MDEntryPx mantissa, price = px * 1e-9; INT64_MAX = null */
    uint32_t msgseq;    /* MDP packet MsgSeqNum (per channel) */
    int32_t  sid;       /* SecurityID */
    uint32_t rptseq;    /* RptSeq (per instrument) */
    int32_t  size;      /* MDEntrySize; INT32_MAX = null */
    int32_t  norders;   /* NumberOfOrders; INT32_MAX = null */
    uint16_t port;      /* UDP destination port (channel = port - 14000 for incremental feed A) */
    uint8_t  level;     /* MDPriceLevel, 1-based */
    uint8_t  action;    /* MDUpdateAction: 0 New 1 Change 2 Delete 3 DeleteThru 4 DeleteFrom 5 Overlay */
    char     etype;     /* MDEntryType: '0' bid '1' offer 'E' implied bid 'F' implied offer 'J' book reset */
    uint8_t  mei;       /* MatchEventIndicator bits (bit 7 = end of event) */
    uint8_t  pad[6];
} BookRec;

/* One MDIncrementalRefreshTradeSummary48 entry for a target SecurityID. */
typedef struct {
    uint64_t ts;
    uint64_t transact;
    int64_t  px;
    uint32_t msgseq;
    int32_t  sid;
    uint32_t rptseq;
    int32_t  size;
    int32_t  norders;
    uint32_t tradeid;   /* MDTradeEntryID */
    uint16_t port;
    uint8_t  aggressor; /* AggressorSide: 0 none, 1 buy, 2 sell */
    uint8_t  action;
    uint8_t  mei;
    uint8_t  pad[3];
} TradeRec;

/* One SnapshotFullRefresh52 entry for a target SecurityID. */
typedef struct {
    uint64_t ts;
    uint64_t transact;
    int64_t  px;
    uint32_t msgseq;
    int32_t  sid;
    uint32_t rptseq;
    uint32_t lastmsgseq; /* LastMsgSeqNumProcessed on the incremental feed */
    int32_t  size;
    int32_t  norders;
    uint16_t port;
    int8_t   level;
    char     etype;
    uint8_t  status;     /* MDSecurityTradingStatus */
    uint8_t  pad[3];
} SnapRec;
/* One market-by-order (MBO) entry for a target SecurityID, 64 bytes, written by mdp3x extract --mbo.
 * Three sources, in feed order:
 *   src 46: NoOrderIDEntries of MDIncrementalRefreshBook46 (orders in the top 10 MBP levels). Price,
 *           side, SecurityID and RptSeq come from the MBP entry the ReferenceID points to;
 *           action = OrderUpdateAction (0 New, 1 Update, 2 Delete); ref = ReferenceID (1-based).
 *   src 47: MDIncrementalRefreshOrderBook47 entries (orders outside the MBP depth, and others CME
 *           sends without an MBP change); action = MDUpdateAction (0 New, 1 Change, 2 Delete).
 *   src 48: NoOrderIDEntries of MDIncrementalRefreshTradeSummary48 (orders filled in the match
 *           event); qty = LastQty. The group does not say which trade entry an order belongs to:
 *           sid is the trade entries' SecurityID when they all share one, else the first target SID
 *           with flags bit 0 set (resolve it through the OrderID); px/rptseq are the trade entry's
 *           when the message has exactly one, else null/0 with flags bit 1 set. Written when any
 *           trade entry is a target SID. */
typedef struct {
    uint64_t ts;        /* pcap capture time, ns since epoch */
    uint64_t transact;  /* TransactTime of the message */
    int64_t  px;        /* order price mantissa (1e-9); INT64_MAX = null */
    uint32_t msgseq;    /* MDP packet MsgSeqNum */
    int32_t  sid;       /* SecurityID */
    uint32_t rptseq;    /* RptSeq of the referenced MBP / trade entry (src 46, 48), else 0 */
    int32_t  qty;       /* MDDisplayQty (46, 47) or LastQty (48); INT32_MAX = null */
    uint64_t order_id;  /* OrderID */
    uint64_t priority;  /* MDOrderPriority; UINT64_MAX = null; 0 for src 48 */
    uint16_t port;
    uint8_t  src;       /* 46, 47 or 48 */
    uint8_t  action;
    char     side;      /* MDEntryType of the order: '0' bid, '1' offer; 0 for src 48 */
    uint8_t  mei;       /* MatchEventIndicator of the message */
    uint8_t  ref;       /* src 46: ReferenceID; src 48: number of trade entries in the message */
    uint8_t  flags;     /* src 48: bit 0 SecurityID ambiguous, bit 1 price ambiguous */
} MboRec;

/* One time slot of one SecurityID written by mdp3book --grid-ms (only slots with activity).
 * numpy: dtype([('t','<i8'),('bid','<i8'),('ask','<i8'),('sid','<i4'),('bq','<i4'),('aq','<i4'),
 *               ('ofi','<i4'),('svol','<i4'),('vol','<i4'),('nupd','<u4'),('ntr','<u2'),
 *               ('valid','u1'),('pad','u1')]) */
typedef struct {
    int64_t  t;          /* slot start, ns since epoch */
    int64_t  bid, ask;   /* best bid/offer (outright + implied) at slot end, mantissa 1e-9; INT64_MAX if no valid quote */
    int32_t  sid;
    int32_t  bq, aq;     /* quantity at best bid/offer at slot end */
    int32_t  ofi;        /* best-level order-flow imbalance (Cont-Kukanov-Stoikov) summed over the slot */
    int32_t  svol;       /* aggressor-signed traded volume (buy +, sell -) */
    int32_t  vol;        /* traded volume */
    uint32_t nupd;       /* book entries applied */
    uint16_t ntr;        /* trade entries */
    uint8_t  valid;      /* 1 if the slot-end quote is valid */
    uint8_t  pad;
} GridRec;

/* One book/trade event of one SecurityID written by mdp3book --events: emitted when the best quote
 * (outright + implied) or its validity changes, or the event has trades. Deeper-level OFI of events
 * that change only levels 2-5 is carried into the next emitted event.
 * numpy: dtype([('ts','<u8'),('tx','<u8'),('bid','<i8'),('ask','<i8'),('sid','<i4'),('bq','<i4'),
 *               ('aq','<i4'),('ofi1','<i4'),('ofi5','<i4'),('svol','<i4'),('vol','<i4'),('bd5','<i4'),
 *               ('ad5','<i4'),('bn','<u2'),('an','<u2'),('ntr','<u2'),('nord','<u2'),('nlev','u1'),
 *               ('valid','u1'),('pad','u1',2)]) */
typedef struct {
    uint64_t ts;         /* capture time of the event's last record */
    uint64_t tx;         /* TransactTime */
    int64_t  bid, ask;   /* best bid/offer after the event, mantissa 1e-9; INT64_MAX when not valid */
    int32_t  sid;
    int32_t  bq, aq;     /* quantity at the best bid/offer */
    int32_t  ofi1;       /* best-level OFI (Cont-Kukanov-Stoikov) of this event */
    int32_t  ofi5;       /* sum of per-level OFI over outright levels 1-5 since the last emitted event */
    int32_t  svol;       /* aggressor-signed traded volume of the event (buy +) */
    int32_t  vol;        /* traded volume */
    int32_t  bd5, ad5;   /* outright quantity on levels 1-5 (0 when not confirmed) */
    uint16_t bn, an;     /* outright orders at the best level */
    uint16_t ntr;        /* trade entries */
    uint16_t nord;       /* sum of NumberOfOrders over the trade entries (capped at 65535) */
    uint8_t  nlev;       /* distinct trade prices in the event */
    uint8_t  valid;      /* 1 if the quote after the event is valid */
    uint8_t  pad[2];
} EvRec;
#pragma pack(pop)

_Static_assert(sizeof(GridRec) == 56, "GridRec size");
_Static_assert(sizeof(EvRec) == 80, "EvRec size");
_Static_assert(sizeof(BookRec) == 56, "BookRec size");
_Static_assert(sizeof(MboRec) == 64, "MboRec size");
_Static_assert(sizeof(TradeRec) == 56, "TradeRec size");
_Static_assert(sizeof(SnapRec) == 56, "SnapRec size");
