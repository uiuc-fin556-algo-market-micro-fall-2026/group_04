"""Command-line pipeline over the lab VM's CME Globex pcaps (see docs/pipeline.md).

    extract   one .pcap.zst -> <name>.npz of compact entry arrays for the requested SecurityIDs
    inventory one .pcap.zst -> which channels (UDP port - 14000) and templates it contains
    build     entries (several files, in order) -> MBP book replay -> 5-minute bucket Parquet + coverage
    run_all   batch: extract every file of a date range with a process pool, then build per contract

Everything writes only to the output directory you give it; raw pcaps are read-only inputs.
"""
