"""Render the manual index from the same effective rows the model decodes."""
import argparse
from itertools import groupby
from pathlib import Path

from dec_model import (
    OPERAND_FIELDS, SLOT_W, TEMPLATES, _catalog_canonical, _operand_ok, field_widths,
)
from dec_sweep import ROWS, audit, base, insert

OUTPUT = Path(__file__).with_suffix(".md")


def section(row):
    """Map an encoding family to the manual's bit layout, not its execution unit."""
    n, slot = row.name, row.slot
    family = n.split("_")[0]
    if n.startswith("NOP"):
        return "4.5"
    if family in ("ACQ", "REL"):
        return "8.1.1"
    if family in ("EVENT", "DONE"):
        return "8.4.1"
    if family == "VMOV":
        return "8.2.1" if slot in ("lda", "st") else "6.1.1"
    if family == "MOV" and slot in ("lda", "st"):
        return "8.3.1–2"
    if n == "ADD_NC" or family in ("MOV", "MOVX", "MOVXM", "MOVA"):
        return "4.3.1"
    if n.startswith(("J", "RET")):
        return "4.4.1"
    if slot == "alu":
        return "4.2.1" if n.startswith(("ABS", "CL", "DIVS", "EXTEND", "EQZ", "NEZ", "SEL")) else "4.1.1"
    if n.startswith("PADD"):
        return "5.2"
    if family in ("LDA", "ST"):
        return "5.3.1"
    if family in ("VLDA", "VLDB", "VST"):
        if _catalog_canonical(row):
            return "5.4.1"
        return "5.5.1" if slot == "ldb" else "5.6.1"
    if slot == "vec":
        return "7.2.2" if "_vmac_" in n else "7.3.1"
    if family in ("VUNPACK", "VPACK", "VUPS", "VCONV", "VSRS", "VFLOOR", "VSRSM"):
        return "6.4.1"
    if n.startswith(("VBCST", "VEXT", "VINSERT", "VPUSH", "VSHIFT", "VSHUFFLE")):
        return "6.3.1"
    if slot == "mv" and family.startswith("V"):
        return "6.2.1"
    raise ValueError(f"unmapped row {row.name}")


def span(lsb, width):
    return f"[{lsb + width - 1}:{lsb}]" if width > 1 else f"[{lsb}]"


def domain(row, key, width):
    """Project operand legality including fixed bits within an operand (MS)."""
    if width > 9:
        if key not in ("c11s", "cpmaddr", "i", "imm") or insert(row, 0, key, -1) & row.mask:
            raise ValueError(f"unexpected wide operand {row.name}.{key}")
        return f"0–{(1 << width) - 1}"
    valid = [v for v in range(1 << width) if _operand_ok(row, key, v, width)
             and insert(row, base(row), key, v) & row.mask == row.value]
    groups = []
    for _, members in groupby(enumerate(valid), lambda item: item[1] - item[0]):
        codes = [v for _, v in members]
        groups.append(str(codes[0]) if len(codes) == 1 else f"{codes[0]}–{codes[-1]}")
    return ",".join(groups)


def format_row(row):
    width = SLOT_W[row.slot]
    fragments = OPERAND_FIELDS[row.operand_begin:row.operand_begin + row.operand_count]
    described = row.mask
    layout = []
    for field in fragments:
        if field.lsb + field.width > width:
            raise ValueError(f"field exceeds {row.name}")
        described |= ((1 << field.width) - 1) << field.lsb
        layout.append(f"{field.name}{span(field.operand_lsb, field.width)}←{span(field.lsb, field.width)}")
    bits = "".join(str(row.value >> i & 1) if row.mask >> i & 1 else
                   "f" if described >> i & 1 else "x" for i in reversed(range(width)))
    limits = [f"{key}={domain(row, key, size)}" for key, size in field_widths(row).items()]
    tier = 1 if _catalog_canonical(row) else 2
    fields = " ".join(layout) or "—"
    ranges = " ".join(limits) or "—"
    return (f"| `{row.name}` | §{section(row)} | {tier} | `{bits}` | "
            f"`{fields}` | `{ranges}` |")


def render():
    audit()
    tier1 = sum(bool(_catalog_canonical(row)) for row in ROWS)
    lines = [
        "# ct_decode 包模板与指令编码", "",
        f"按 AIE2 指令集手册 `310c841` 和 [ct_decode §4](../../../docs/spec/ct/ct_decode.md) "
        f"整理 {len(TEMPLATES)} 个模板与 {len(ROWS)} 个互斥编码行。"
        f"其中 Tier 1 有 {tier1} 行，Tier 2 有 {len(ROWS) - tier1} 行。"
        "本版只支持 `TIER2=0`，遇到 Tier 2 或保留编码时整包报错。", "",
        "`instruction_table.py` 从本地有效编码表和模型的字段检查生成此索引。"
        "`MOV_OR` 是 §4.1.2 的汇编别名，按 `OR` 编码处理。"
        "寄存器编号见 §§2.2.1、2.3、2.4、2.5.1、6.1.2，访存寻址子字段见 §5.1.1。", "",
        "## 包模板", "",
        "按 §3.2 确定长度，按 §3.3 匹配长度内的固定位。掩码和值均为十六进制，"
        "槽位置从包的最低位 0 起算。", "",
        "| 模板 | 位数 | 掩码 | 值 | 槽位置 |", "|---|---:|---|---|---|",
    ]
    for t in TEMPLATES:
        slots = " ".join(f"{s.slot}{span(s.lsb, s.width)}" for s in t.packet_slots)
        lines.append(f"| `{t.name}` | {t.width} | `{t.mask:x}` | `{t.value:x}` | `{slots}` |")
    lines.extend([
        "", "## 槽内编码", "",
        "位串从高到低排列。`0`、`1` 为固定位，`f` 为操作数，`x` 为无关位。"
        "箭头左侧是重组后操作数的位段，右侧是槽内位段。取值列为符号扩展和步长换算前的十进制编码。"
        "每行还须满足全部操作数限制。`mv`、`vec` 槽全零以及 `nop` 槽为 1 均为保留编码。", "",
        "例如 `PADDB_sp_imm` 的 12 位立即数由两段拼合，按 §5.2 有符号扩展后乘 32。"
        "`mov ms`、`mov.ph`、`mov.cph` 取完整 `ms_dst`，其中 `last=ms_dst[1:0]`，"
        "因此 `10` 和 `11` 都可编码寄存器来源。",
    ])
    for slot, width in SLOT_W.items():
        rows = sorted((r for r in ROWS if r.slot == slot), key=lambda r: r.name)
        lines.extend(["", f"### {slot}（{width} 位，{len(rows)} 行）", "",
                      "| 行名 | 手册 | Tier | 位串 | 字段拼接 | 允许编码 |", "|---|---|---:|---|---|---|"])
        lines.extend(format_row(row) for row in rows)
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if the checked-in table is stale")
    args = parser.parse_args()
    text = render()
    if args.check:
        if OUTPUT.read_text() != text:
            raise SystemExit("instruction_table.md is stale")
    else:
        OUTPUT.write_text(text)
    print(f"{len(TEMPLATES)} templates, {len(ROWS)} unique encodings")


if __name__ == "__main__":
    main()
