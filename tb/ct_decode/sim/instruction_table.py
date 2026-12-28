"""Single source of truth for the ct_decode instruction and coverage table.

The rows below are transcribed from open-xdna/docs/spec/ct/ct_decode.md and the
AIE2 ISA manual chapters 3--8.  The table deliberately contains reserved rows
and the out-of-range register encodings, so a stimulus generator can prove
both recognition and rejection without inferring coverage from labels.
"""
from dataclasses import dataclass
from typing import Callable, Optional

@dataclass(frozen=True)
class Instruction:
    rule: str
    slot: str
    name: str
    fixed: str
    variable: str
    outputs: str
    reserved: str = ""
    tier: int = 1
    encoder: str = ""
    matcher: str = ""

# Matcher names are intentionally data.  dec_model owns the independent
# implementation of these predicates and output packing.
ROWS = []
def row(rule, slot, name, fixed, variable, outputs, reserved="", tier=1,
        encoder="", matcher=""):
    ROWS.append(Instruction(rule, slot, name, fixed, variable, outputs,
                            reserved, tier, encoder, matcher))

# DEC_SLOT is a complete 78-template inventory.  The model imports the actual
# bit templates from dec_model and checks that their names are represented here.
_TEMPLATE_NAMES = [
    "I16_NOP","I32_LDA","I32_ST","I32_ALU","I32_MV","I32_LDB","I32_VEC",
    "I128_LDB_LDA_ST_ALU_MV_VEC","I128_LDB_LDA_ST_LNG_VEC","I48_LNG","I48_LDA_MV",
    "I48_LDA_ST","I48_LDA_ALU","I48_ST_ALU","I48_LDA_LDB","I48_LDB_MV",
    "I48_LDB_ST","I48_LDB_ALU","I64_ALU_MV","I64_NOP_LNG","I64_ALU_VEC",
    "I64_MV_VEC","I64_LDB_VEC","I64_LDA_VEC","I64_ST_VEC","I64_ST_MV",
    "I64_LDA_LDB_ALU","I64_LDA_LDB_ST","I64_ST_LDB_ALU","I80_ALU_MV_VEC",
    "I80_LNG_VEC","I80_LDA_ALU_MV","I80_LDA_LNG","I80_LDA_ALU_VEC",
    "I80_LDA_LDB_MV","I80_LDA_LDB_VEC","I80_LDA_MV_VEC","I80_LDA_ST_ALU",
    "I80_LDA_ST_MV","I80_LDA_ST_VEC","I80_LDB_ALU_MV","I80_LDB_LNG",
    "I80_LDB_ALU_VEC","I80_LDB_MV_VEC","I80_ST_LDB_MV","I80_ST_LDB_VEC",
    "I80_ST_ALU_MV","I80_ST_LNG","I80_ST_ALU_VEC","I80_ST_MV_VEC",
    "I96_LDA_ALU_MV_VEC","I96_LDA_LNG_VEC","I96_ST_ALU_MV_VEC","I96_ST_LNG_VEC",
    "I96_LDB_ALU_MV_VEC","I96_LDB_LNG_VEC","I96_LDA_LDB_ALU_MV","I96_LDA_LDB_LNG",
    "I96_LDA_LDB_ALU_VEC","I96_LDA_LDB_MV_VEC","I96_LDA_LDB_ALU_ST","I96_LDA_LDB_ST_MV",
    "I96_LDA_LDB_ST_VEC","I96_LDA_ST_ALU_MV","I96_LDA_ST_LNG","I96_LDA_ST_ALU_VEC",
    "I96_ST_LDB_ALU_MV","I96_ST_LDB_LNG","I96_ST_LDB_ALU_VEC","I96_ST_LDB_MV_VEC",
    "I112_LDA_LDB_ALU_MV_VEC","I112_LDA_LDB_LNG_VEC","I112_ST_LDB_ALU_MV_VEC",
    "I112_ST_LDB_LNG_VEC","I112_LDA_LDB_ALU_MV_ST","I112_LDA_LDB_LNG_ST",
    "I112_LDA_LDB_ALU_ST_VEC","I112_LDA_ST_MV_VEC",
]
for n in _TEMPLATE_NAMES:
    row("DEC_SLOT", "packet", n, "template constants from §3.3", "all present slots",
        "slot extraction", "constant/fill bit mismatch -> DEC_NO_TEMPLATE")

# DEC_TIER1.  Every mnemonic variant is a row.  Fields use the manual's names
# and bit ranges, while output columns point to ct_decode control structures.
for name,op in [("add",0),("sub",1),("adc",2),("sbc",3),("and",4),("or",5),
                ("xor",6),("eq",7),("ne",8),("ge",9),("lt",10),("geu",11),
                ("ltu",12),("lshl",13),("ashl",14),("mul",15)]:
    row("DEC_ALU", "alu", name, f"[0]=1, op[3:0]={op:04b}",
        "mRx0[19:15], mRx[14:10], mRy[9:5]", "alu_o.op,dst; rd_o.a,b",
        "all r0..r31 valid", encoder="alu_rr")
row("DEC_ALU", "alu", "add.imm", "[2:0]=110,[0]=0", "mRx0[19:15],mRx[14:10],c7s[9:3]",
    "alu_o=ADD,use_imm,imm; rd_o.a", "reserved fixed bits [2:1] must be 11", encoder="alu_add_imm")
for name,op in [("clb",0),("clz",1),("extend.s8",2),("extend.s16",3),("extend.u8",4),
                ("extend.u16",5),("eqz",6),("nez",7),("abs",8)]:
    row("DEC_ALU", "alu", name, f"[5:1]=11100, [0]=0, unary_op={op:04b}",
        "mRx0[19:15],mRx[14:10]", "alu_o.op,dst; rd_o.a", "unary_op 9..15 reserved", encoder="alu_unary")
row("DEC_ALU", "alu", "divs", "[4:0]=10100", "s0[19:15],d0[14:10],s1[9:5]",
    "alu_o=DIVS,d0; rd_o.a,b", "d0 is r0..r31 only", encoder="alu_divs")
for name,sel in [("sel.eqz",0),("sel.nez",1)]:
    row("DEC_ALU", "alu", name, "[3:1]=110, sel=%d, [0]=0"%sel,
        "mRx0[19:15],mRx[14:10],mRy[9:5]", "alu_o=SEL,rd_o.a,b; implicit r27", encoder="alu_sel")
row("DEC_ALU", "alu", "movx.imm", "[2:1]=01,[0]=0", "i[10:6],dst[5:0],i[5:0]",
    "alu_o=MOVI,use_imm,imm; rd_o none", "dst encodings except r0..r31/lc reserved", encoder="alu_movi")
row("DEC_ALU", "alu", "movx.cr", "[10:7]=0000,[6]=1,[5:1]=00000,[0]=0", "mRx[19:15],mCRm[14:11]",
    "alu_o=MOVA; rd_o.a", "CR number outside manual table reserved", encoder="alu_mova")
for name,sub in [("j $p",4),("jl $p",20),("jnzd",12),("ret",24)]:
    row("DEC_BR", "alu", name, f"[0]=0, sub_opc={sub:06b}",
        "mRx0[19:15],mRx[14:10],mPm[9:7]", "br_o; rd_o.a,bp", "mRx/mRx0 zero where syntax requires", encoder="alu_branch")
for name,mode in [("rel",0),("acq",1),("rel.cond",2),("acq.cond",3)]:
    row("DEC_LOCK", "alu", name, f"mLockId[6:0], [12]=0, mode={mode:02b}, [4:1]=0010,[0]=0",
        "lock id immediate or mRx, mRy[9:5]", "lk_o; rd_o.a/b; iev.acq/rel", "lock id 0..63, mRx 0..31", encoder="alu_lock")
for i in range(4):
    row("DEC_SYS", "alu", f"event #{i}", "[5:1]=10000,[0]=0", f"val[19:18]={i:02b}",
        f"sys_o.evt[{i}]", "event val outside 0..3 reserved", encoder="alu_event")
row("DEC_SYS", "alu", "done", "[5:1]=01000,[0]=0", "none", "sys_o.done", "all other bits fixed", encoder="alu_done")

for name in ["mov.imm","mov.reg","mov.d1","mov.d2","mov.d3","mov.d4","mov.d5","mov.d6","add.nc","mov.cntr"]:
    enc = {"mov.imm":"mv_imm","mov.reg":"mv_reg", "mov.d1":"mv_dly", "mov.d2":"mv_dly",
           "mov.d3":"mv_dly","mov.d4":"mv_dly","mov.d5":"mv_dly","mov.d6":"mv_dly",
           "add.nc":"mv_add","mov.cntr":"mv_cntr"}[name]
    fixed = {"mov.imm":"[5:4]=11,[2:0]=100", "mov.reg":"[7:6]=10,[5:2]=1100,[1:0]=10",
             "add.nc":"[5:4]=11,[1:0]=11", "mov.cntr":"[21:18]=0000,[14]=0,[13:10]=0000,[9:6]=0100,[5:2]=1100,[1:0]=10"}.get(name,"[6]=1,[5:2]=1100,[1:0]=10")
    var = {"mov.imm":"dst[21:15],i[9:0]", "mov.reg":"dst[21:15],src[14:8]",
           "add.nc":"dst[21:15],s0[14:10],imm={bits[9:6],bits[3:2]}", "mov.cntr":"dst[17:15]"}.get(name,"dst[21:17],dly-1={bits[16:15],bit[7]},src[14:8]")
    row("DEC_MOV", "mv", name, fixed, var, "mov_o; rd_o.mv", "reg numbers outside OP_mMvScl reserved", encoder=enc)
for name in ["vmov.256","vmov.512","vmov.1024"]:
    row("DEC_VMOV", "mv", name, "marker [5:2]=1110/1101", "polymorphic dst/src fields",
        "vmov_o; iev.vec", "x12, bm9, cm9, q4 and impossible directions reserved", tier=1, encoder="mv_vmov")
row("DEC_VMOV", "vec", "vmov.d", "[20]=0,[16:12]=11110,[11:8]=0000,[3:0]=0000", "csrc[20:17],cdst[7:4]",
    "t2_o when TIER2=1", "cm9 reserved", tier=2, encoder="vec_vmovd")
for name in ["j.imm","jl.imm","jz","jnz"]:
    row("DEC_BR", "lng", name, "opc=010/100/110 and op", "target[36:17],mRx[41:37],op[16]",
        "br_o; iev.call for jl", "register field restrictions", encoder="lng_branch")
row("DEC_MOV", "lng", "movxm", "[2:0]=001", "dst[21:15],imm[41:22,14:3]", "mov_o", "dst invalid reserved", encoder="lng_movxm")
row("DEC_MOVA", "lda", "mova", "[0]=1,[9:8]=00", "imm[20:10],dst[7:1]", "mova_o", "destination encoding invalid reserved", encoder="lda_mova")
for slot,name in [("lda","padda"),("ldb","paddb"),("st","padds")]:
    row("DEC_AGU", slot, name, "ag_standalone marker per §5.2", "ptr,mod/imm,dimension",
        "agu_o/agrd_o", "all other fixed marker combinations reserved", encoder=slot+"_padd")
for name in ["lda.w","lda.s8","lda.u8","lda.s16","lda.u16","lda.q","st.w","st.s8","st.s16","st.q","lda.tm","st.tm"]:
    slot="lda" if name.startswith("lda") or name in ("st.s8","st.s16") else "st"
    row("DEC_LS", slot, name, "opcode from §5.3.1", "AGU + scalar/q fields", "ls_o; agu_o; rd_o", "invalid AGU or register reserved", encoder=slot+"_mem")
for name in ["vlda.w","vlda.am","vlda.128","vldb","vldb.128","vst.w","vst.am","vst.128"]:
    slot = "ldb" if name.startswith("vldb") else ("st" if name.startswith("vst") else "lda")
    row("DEC_LS", slot, name, "opcode from §5.4.1", "AGU + vector register", "ls_o; agu_o; vrd_o", "w12/am9/x12 reserved", encoder=slot+"_v_mem")
for name in ["mov.ss","mov.nb.ss","mov.ms","mov.nb.ms","mov.tlast.ms","mov.ph.ms","mov.cph.ms"]:
    slot="lda" if name.endswith("ss") else "st"
    row("DEC_STREAM", slot, name, "fixed stream marker", "nb,tlast,id,ptype,op,nw", "ss_o/ms_o; iev.sget/sput", "reserved packet-header fields", encoder=slot+"_stream")
for name in ["vmov.scd","vmov.lo.scd","vmov.hi.scd","vmov.mcd"]:
    slot="lda" if name != "vmov.mcd" else "st"
    reserved = "x12,bm9,cm9 reserved"
    row("DEC_SCD", slot, name, "fixed cascade marker", "x/bm/cm selector,hilo", "scd_o or mcd_o; vrd_o", reserved, encoder=slot+"_cascade")

# DEC_TIER1 empty operations are distinct encodings in every slot.
for slot,name,width in [("nop","nop",1),("lda","nopa",21),("ldb","nopb",16),("st","nops",21),
                       ("alu","nopx",20),("mv","nopm",22),("vec","nopv",26),("lng","nopxm",42)]:
    row("DEC_TIER1",slot,name,"all slot bits zero (mv=0x38, vec=0x1e0)","none","idle control words","any noncanonical value is DEC_RESERVED",encoder="nop")

# Tier-2 families are explicit so TIER2=0 can reject them and TIER2=1 can
# carry their source slot bits to t2_o.
for slot,name in [("ldb","vldb.4x"),("ldb","vldb.unpack"),("ldb","vldb.compr"),("ldb","vldb.sparse"),
                  ("lda","vlda.ups"),("st","vst.srs"),("st","vst.pack"),("st","vst.conv"),
                  ("mv","vups/vsrs/vconv"),("vec","vector arithmetic/reorder")]:
    row("DEC_TIER2",slot,name,"manual-defined tier2 marker","all variable fields","t2_o slot valid and payload",
        "reserved opcode/register values -> DEC_RESERVED",tier=2,encoder="tier2")

# Reserved and out-of-range rows are part of the table and get dedicated
# stimulus.  They are intentionally not folded into a generic 'illegal' label.
for slot,width,bad in [("alu",20,"op/unary sub-op outside listed values"),("mv",22,"x12, bm9, cm9, q4, bad marker"),
                       ("lng",42,"opcode outside movxm/j/jl/jz/jnz"),("lda",21,"r32, p8, q4, w12, cm9, bad AGU"),
                       ("ldb",16,"dst x12 or bad AGU marker"),("st",21,"r32, q4, w12, cm9, bad AGU"),("vec",26,"bad destination or reserved opcode")]:
    row("DEC_RESERVED",slot,"reserved/absent encoding",f"{width}-bit slot",bad,"sys_o.err","every listed reserved value must be hit",encoder="reserved")

INSTRUCTION_TABLE = tuple(ROWS)
TIER1 = tuple(r for r in INSTRUCTION_TABLE if r.tier == 1 and r.rule != "DEC_SLOT" and r.rule != "DEC_RESERVED")
TIER2 = tuple(r for r in INSTRUCTION_TABLE if r.tier == 2)
RESERVED = tuple(r for r in INSTRUCTION_TABLE if r.rule == "DEC_RESERVED")

# Canonical order is useful for deterministic coverage reports.
RULE_ORDER = ("DEC_SLOT","DEC_TIER1","DEC_RESERVED","DEC_SREG","DEC_VSEL",
              "DEC_AGU","DEC_ALU","DEC_MOV","DEC_MOVA","DEC_BR","DEC_LS",
              "DEC_IEV","DEC_LOCK","DEC_STREAM","DEC_SCD","DEC_VRD",
              "DEC_VMOV","DEC_TIER2")

# DEC_SREG/DEC_VSEL/DEC_IEV are cross-cutting rules, recorded explicitly in the
# same file so coverage reports never mistake output labels for instruction hits.
CROSS_RULES = {
    "DEC_SREG": "reg7 classes r,p,m,dn,dj,dc,s,spc,cr,sr plus invalid numbers",
    "DEC_VSEL": "x/w, q, cm/bm/am selectors including x12, cm9, bm9 and q4",
    "DEC_IEV": "call, ret, vec, load, store, sget, sput, cget, cput, acq, rel",
    "DEC_VRD": "rs/rs_en, rq, and tier2 vector read addresses",
}

def rows_for(rule=None, slot=None, tier=None):
    return tuple(r for r in INSTRUCTION_TABLE
                 if (rule is None or r.rule == rule)
                 and (slot is None or r.slot == slot)
                 and (tier is None or r.tier == tier))

def row_key(r):
    return f"{r.rule}:{r.slot}:{r.name}"

def table_markdown():
    lines = ["# ct_decode 完整指令与规则表", "", "本表由 `instruction_table.py` 生成，模型和激励均以同一份记录为来源。", "",
             "| 规则 | 槽 | 指令/类别 | 固定位 | 可变字段 | 输出字段 | 保留取值 |", "|---|---|---|---|---|---|---|"]
    for rule in RULE_ORDER:
        for r in rows_for(rule=rule):
            lines.append("| %s | %s | %s | `%s` | `%s` | `%s` | %s |" %
                         (r.rule,r.slot,r.name,r.fixed,r.variable,r.outputs,r.reserved or "—"))
        if rule == "DEC_TIER1":
            for r in TIER1:
                lines.append("| DEC_TIER1 | %s | %s | `%s` | `%s` | `%s` | %s |" %
                             (r.slot,r.name,r.fixed,r.variable,r.outputs,r.reserved or "—"))
        if rule in CROSS_RULES:
            lines.append("| %s | — | cross-cutting | — | — | — | %s |" % (rule,CROSS_RULES[rule]))
    return "\n".join(lines) + "\n"

if __name__ == "__main__":
    from pathlib import Path
    Path(__file__).with_name("instruction_table.md").write_text(table_markdown())
    print(f"wrote {len(INSTRUCTION_TABLE)} rows")
