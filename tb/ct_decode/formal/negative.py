#!/usr/bin/env python3
"""Check the clean model and require a named counterexample per mutation."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path('tb/lib/formal').resolve()))
from faults import _config, _run, run_faults

OUT = 'build/negative_ct_decode'
PUBLIC = ['rtl/common/oxd_pkg.sv', 'rtl/ct/ct_pkg.sv']
PUBLIC += [str(p) for p in sorted(Path('tb/ct_decode/formal').glob('generated_*.svh'))]
MUTANTS = {
    'all_nop': ('DEC_TEMPLATE_NOP', 'BUG_TEMPLATE_NOP'),
    'ldb_split_imm': ('DEC_LDB_FIELDS', 'BUG_LDB_IMM'),
    'slot_pad': ('DEC_SLOT_NOP', 'BUG_SLOT_PAD'),
    'no_template': ('DEC_NO_TEMPLATE', 'BUG_NO_TEMPLATE'),
    'reject_legal_bundle': ('DEC_ERR_ALL', 'BUG_ERR_ALL'),
    'accept_bad_vec': ('DEC_ERR_ALL_REJECT', 'BUG_MISS_ERROR'),
    'ldb_paddb_mode': ('DEC_LDB_FIELDS', 'BUG_LDB_PADDB_MODE'),
    'ldb_sp_sign': ('DEC_LDB_FIELDS', 'BUG_LDB_SP_SIGN'),
    'ldb_iev_vec': ('DEC_LDB_FIELDS', 'BUG_LDB_VEC'),
}
for slot in ('LDB', 'LDA', 'ST', 'ALU', 'MV', 'LNG'):
    MUTANTS[slot.lower() + '_err'] = (f'DEC_{slot}_ERR', f'BUG_{slot}_ERR')

if __name__ == '__main__':
    ok = run_faults('ct_decode', MUTANTS, OUT, jobs=1, public_files=PUBLIC)
    if not ok:
        sys.exit(1)
    # These changes must stay outside the contract. Keep the normal assumptions
    # and the exact same named assertions for these two positive controls.
    for name, rule, macro in [('length', 'DEC_NO_TEMPLATE', 'BUG_LENGTH'),
                              ('inactive', 'DEC_LDB_FIELDS', 'BUG_LDB_INACTIVE')]:
        config = _config('ct_decode', rule, macro, 1, 'prove', public_files=PUBLIC)
        result, _, status = _run(config, Path(OUT) / name)
        if result.returncode or status != 'PASS':
            sys.exit(f'FAIL {name} ({rule}, SBY status {status})')
        print(f'PASS {name} ({rule})', flush=True)
    print(f'Counterexamples {len(MUTANTS)}/{len(MUTANTS)}, controls 2/2')
