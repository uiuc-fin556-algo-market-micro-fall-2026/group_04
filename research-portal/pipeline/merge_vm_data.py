"""Rebuild portal data, optionally reusing the published China series."""
import argparse
import json

from . import analytics
from .build_portal_data import EXAMPLES, clean, load_vm, main
from .config import COMMODITIES, ROOT


def refresh_cross_market(root=ROOT):
    """Recompute both comparisons without fetching or overwriting China data."""
    updates = {}
    for name, merge in [('futures', analytics.merge_cme_futures),
                        ('options', analytics.merge_cme_options)]:
        path = root/'portal/data'/f'{name}.json'
        reports = json.loads(path.read_text())
        vm = load_vm(root/'data/vm_dropin'/f'cme_{name}.json', EXAMPLES['cme_'+name])
        for key, report in reports.items():
            if not vm.get(key):
                raise ValueError(f'Missing {key} {name} drop-in')
            cross = clean(merge(report['series'], vm[key], COMMODITIES[key]))
            old = report.get('cross_market', {}).get('series', [])
            dates = {r['trade_date'] for r in vm[key]}
            if any(r['trade_date'] not in dates and r.get('cme_vol', r.get('cme_total_vol')) is not None
                   for r in old):
                raise ValueError(f'Incomplete {key} {name} drop-in')
            report['cross_market'] = cross
        updates[path] = json.dumps(reports, allow_nan=False, indent=2)+'\n'
    for path, content in updates.items():
        temp = path.with_suffix('.tmp')
        temp.write_text(content)
        temp.replace(path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cross-only', action='store_true',
                        help='Use published China series and complete CME drop-ins')
    if parser.parse_args().cross_only:
        refresh_cross_market()
    else:
        main()
