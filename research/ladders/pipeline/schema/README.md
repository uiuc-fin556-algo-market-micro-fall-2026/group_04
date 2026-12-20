# CME MDP 3.0 SBE schema (not committed)

The repository rules keep CME's schema files out of the repository (README, "Rules of the repo"). The C decoder does
not need the file at build or run time: its message layouts are already generated into `../src/mdp3_layout.h`.

The file is only needed to regenerate that header. Download CME's published schema (schema id 1, version 13) into this
folder and check that its hash matches the one recorded in the header:

```bash
curl -o templates_FixBinary.xml ftp://ftp.cmegroup.com/SBEFix/Production/Templates/templates_FixBinary.xml
shasum -a 256 templates_FixBinary.xml   # must equal the sha256 on line 3 of ../src/mdp3_layout.h
python3 ../tools/gen_layout.py templates_FixBinary.xml > ../src/mdp3_layout.h
```

If CME has published a newer version, the hash differs and the regenerated header shows what changed (`git diff`).
