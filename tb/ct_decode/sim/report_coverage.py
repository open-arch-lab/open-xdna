"""Replay scored ct_decode pin samples and render the §8 report."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

# Match the common library search path installed by the cocotb runner.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "sim"))

from dec_coverage import DecodeCoverage, RESULT, PINS, compared_hits, length
from test_ct_decode import IdleMaskedDecodeModel


def read_run(path):
    result = json.loads((path / RESULT).read_text())
    if result["tier2"] or result["missing"]:
        raise ValueError(f"incomplete or unsupported run {path}")
    return result


def check_seeds(primary, same, different):
    runs = [primary, same, different]
    if primary["seed"] != same["seed"] or primary["seed"] == different["seed"]:
        raise AssertionError("expected one repeated SEED and one distinct SEED")
    for phase in ("directed", "violation"):
        if any(r["stimulus"][phase] != primary["stimulus"][phase] for r in runs):
            raise AssertionError(f"{phase} depends on SEED")
    random = [r["stimulus"]["random"] for r in runs]
    if len({s["packets"] for s in random}) != 1 or random[0]["packets"] < 5000:
        raise AssertionError("random replay requires equal lengths of at least 5000 packets")
    digests = [s["pkt_sha256"] for s in random]
    if digests[0] != digests[1] or digests[0] == digests[2]:
        raise AssertionError("random packet stream is not reproducibly seeded")
    return [{"seed": r["seed"], "random_sha256": d} for r, d in zip(runs, digests)]


def exclusions(pins):
    """Remove whole measured packets by output bits, never by a coverage label."""
    if not pins or pins["sys_o"] & 32:
        return
    ms = pins["ms_o"]
    if ms >> 7 == 0b1_10_011:
        yield "DEC_STREAM/cph/3"
    vm = pins["vmov_o"]
    src, dst = (vm >> 10) & 1023, vm & 1023
    if vm >> 22 and src & 0x30f == 2 and dst & 0x30f == 0x101:
        yield "DEC_VMOV/wh/q"
    b = (pins["agu_o"] >> 30) & 0x3fffffff
    if b >> 26 == 8 and b & 0xfffff == 0xf0000:
        yield "DEC_AGU/step/PADDB_sp_imm.x32.min"


def require_failure(measured, path):
    try:
        measured.bins.finish(path)
    except AssertionError:
        failed = json.loads(path.read_text())
        if set(failed["missing"]) == measured.missing() and measured.missing():
            return
        raise
    raise AssertionError("incomplete coverage was accepted")


def verify(path, result):
    model = IdleMaskedDecodeModel(0)
    full, short = DecodeCoverage(), DecodeCoverage()
    deleted = {name: DecodeCoverage() for name in (
        "DEC_STREAM/cph/3", "DEC_VMOV/wh/q", "DEC_AGU/step/PADDB_sp_imm.x32.min")}
    removed, examples = Counter(), {}
    digests = {k: sha256() for k in ("directed", "violation")}
    limit = result["stimulus"]["directed"]["packets"] // 16
    phases = Counter()
    with gzip.open(path / PINS, "rt", encoding="utf-8") as archive:
        for index, line in enumerate(archive):
            sample, raw, pins = json.loads(line)
            if sample != index:
                raise AssertionError("noncontiguous pin archive")
            pkt = int(raw, 16)
            phase = "violation" if pkt >> length(pkt) else "directed"
            phases[phase] += 1
            digests[phase].update(pkt.to_bytes(16, "little"))
            expected = model.comb({"pkt_i": pkt})
            points = compared_hits(pkt, expected, pins)
            full.observe(index, pkt, points)
            if index < limit:
                short.observe(index, pkt, points)
            exclude = set(exclusions(pins))
            for name, partial in deleted.items():
                if name in exclude:
                    removed[name] += 1
                    examples.setdefault(name, (index, pkt, pins))
                else:
                    partial.observe(index, pkt, points)
    for key, digest in digests.items():
        summary = result["stimulus"][key]
        if summary["packets"] != phases[key] or summary["pkt_sha256"] != digest.hexdigest():
            raise AssertionError(f"pin archive differs from scored {key} run")
    if full.bins.counts != result["coverage"] or full.first != result["witness"]:
        raise AssertionError("replayed hits differ from the recorded coverage or witnesses")
    count = len(full.bins.counts)
    if len(short.first) >= count // 2:
        raise AssertionError("short prefix did not expose substantial missing coverage")
    controls = {"full": count, "prefix_packets": limit, "prefix_hits": len(short.first),
                "prefix_missing": len(short.missing()), "isolated": {}}
    with TemporaryDirectory(dir=path) as tmp:
        check = Path(tmp) / "coverage.json"
        require_failure(short, check)
        for name, partial in deleted.items():
            if partial.missing() != {name}:
                raise AssertionError(f"{name}: expected one gap, got {sorted(partial.missing())[:8]}")
            require_failure(partial, check)
            index, pkt, pins = examples[name]
            before = len(partial.first)
            partial.observe(index, pkt, compared_hits(pkt, model.comb({"pkt_i": pkt}), pins))
            partial.bins.finish(check)
            controls["isolated"][name] = {"removed": removed[name], "before": before,
                                          "after": len(partial.first), "restore": [index, hex(pkt)]}
    return controls


RULES = {
    "DEC_ENV_LEN": "8 种包长高位清零，另测 7 种短包越界。128 位没有更高位",
    "DEC_SLOT": "除 vec 与填充 nop 外各槽非空、逐模板逐槽读回、每种带 vec 的模板单独发非空 vec",
    "DEC_NO_TEMPLATE": "7 种短包各有不匹配编码，另验单个填充位翻转",
    "DEC_IDLE": "逐单元空闲控制字，以及六槽全空操作包",
    "DEC_TIER1": "每个编码行、每个寄存器字段的最小值、最大值及全部有效编号",
    "DEC_TIER2": "每个未实现的合法编码格式单独触发整包报错",
    "DEC_RESERVED": "逐槽全宽探针及保留编码，失效编号、UNPACK 与 PADDB 竞争",
    "DEC_ERR_ALL": "多槽包仅一槽错误，其余普通槽合法且非空。分别测保留码和未实现指令",
    "DEC_SREG": "按操作数角色检查全部 7 位、6 位取值，包括非法值",
    "DEC_RD": "各读地址的每种来源，要求地址非零且字段参与比较",
    "DEC_AGU": "三套寻址、独立指针步进、纯指针、逐行带比例的立即数上下界和栈偏移两端",
    "DEC_ALU": "运算码和两种立即数的上下界",
    "DEC_MOV": "六种搬运形式、延迟 1 到 6 和各类立即数上下界",
    "DEC_MOVA": "目的寄存器类别及有符号立即数上下界",
    "DEC_BR": "逐行检查转移种类、链接位、目标来源",
    "DEC_LS": "加载和存储的通道、方向、操作类型",
    "DEC_VSEL": "按寄存器堆、编号和掩码还原每个向量寄存器名",
    "DEC_VRD": "vst、vst.128、vmov MCD、st.q 四种读源",
    "DEC_VMOV": "按宽度交叉源和目的，256 位 16 种、512 位 4 种、1024 位 1 种",
    "DEC_LOCK": "四类锁操作各测立即数 0、63 和寄存器形式无关位 0、1",
    "DEC_STREAM": "数据字、数据包头、控制包头分别交叉 dst 的 8 种取值",
    "DEC_SCD": "普通、低半、高半三种 cascade 读",
    "DEC_SYS": "done 及四种 event",
    "DEC_IEV": "逐位单独置位，另测同一包多类事件并存",
}


def render(run, controls):
    counts = run["coverage"]
    totals = Counter(key.split("/")[0] for key in counts)
    if totals.keys() != RULES.keys():
        raise AssertionError("§8 rule inventory differs from the coverage registry")
    groups = Counter("/".join(k.split("/")[:2]) for k in counts)
    witness = run["witness"]
    phases = run["stimulus"].values()
    nonzero = sum(sum(s["compared_ports"].values()) for s in phases)
    ports = set().union(*(s["compared_ports"] for s in phases))
    submitted = sum((s["packets"] - s["error_packets"]) * len(ports) + s["error_packets"]
                    for s in phases if s["error_packets"] is not None)
    lines = [
        "# ct_decode 功能覆盖实测", "",
        f"支持配置 `TIER2=0`，种子 {run['seed']}。按 [模块规范第 8 节](../../../docs/spec/ct/ct_decode.md) "
        f"登记 {len(totals)} 条规则，命中 **{len(witness):,}/{len(counts):,}** 个覆盖点，"
        f"缺失 {len(run['missing'])} 个。对拍对象为本目录的可综合替身。", "",
        "## 激励与比较", "",
        "| 实测输入 | 包数 | 其中 err 为 1 | 有效端口比较次数 | 计入功能覆盖 |",
        "|---|---:|---:|---:|---|",
    ]
    for phase, title in (("directed", "定向"), ("violation", "包长违规"), ("random", "随机回归")):
        data = run["stimulus"][phase]
        errors = "—" if data["error_packets"] is None else f"{data['error_packets']:,}"
        lines.append(f"| {title} | {data['packets']:,} | {errors} | "
                     f"{sum(data['compared_ports'].values()):,} | {'否' if phase == 'random' else '是'} |")
    lines.extend([
        "", "每拍从端口读回输入和组合输出。表中每个掩码非零的输出端口每拍计一次比较。"
        "错误包只比较 `sys_o.err`。正常包还要检查三个通道的 `agrd_o` 与 `agu_o` 读地址相等。",
        "", f"本次共比较 {nonzero:,} 个掩码非零的端口样本。公共测试台日志中的 `Compared` 为 {submitted:,}，"
        f"其中另计了 {submitted - nonzero:,} 个掩码为零的端口样本，这些样本没有可比较位。",
        "", "定向输入含固定种子的逐槽全宽探针。每个探针覆盖点核对实际槽位编码及比较结果。"
        "按 §3，包长违规样本只计相应的高位越界点，不比较输出，也不统计 err。独立随机回归不补定向缺口。",
        "", "## 逐条核验", "",
        "| 规则 | 覆盖条件 | 命中 / 登记 | 示例采样序号 |", "|---|---|---:|---:|",
    ])
    for rule, description in RULES.items():
        samples = [v[0] for k, v in witness.items() if k.startswith(rule + "/")]
        lines.append(f"| `{rule}` | {description} | {len(samples):,} / {totals[rule]:,} | {min(samples)} |")
    lines.extend([
        "", f"模板非空检查 {groups['DEC_SLOT/nonempty']} 项，逐槽输出检查 {groups['DEC_SLOT/decoded']} 项，"
        f"非空向量槽检查 {groups['DEC_SLOT/vec_nonempty']} 项。非空 `vec` 在本配置下只能检查错误位。",
        "", f"Tier1 含空操作共 {groups['DEC_TIER1/encoding']} 个编码行、{groups['DEC_TIER1/min']} 个寄存器字段。"
        f"对每个字段轮换全部编号，{groups['DEC_TIER1/register']:,} 个有效编号和 "
        f"{groups['DEC_RESERVED/invalid']:,} 个无效编号分别统计。无效编号可使另一编码行生效。",
        "", "## 截短与单项缺失复查", "",
        f"重放实测记录的前 {controls['prefix_packets']:,} 拍，命中 {controls['prefix_hits']:,} 项，"
        f"缺 {controls['prefix_missing']:,} 项，覆盖检查按预期失败。下表按端口值排除满足条件的整拍记录。"
        "每组只缺目标项且检查失败，补回一拍后通过。", "",
        "| 目标项 | 排除拍数 | 排除后命中 | 补回后命中 | 补回序号 | 实测 pkt_i |",
        "|---|---:|---:|---:|---:|---|",
    ])
    for name, trial in controls["isolated"].items():
        idx, raw = trial["restore"]
        lines.append(f"| `{name}` | {trial['removed']} | {trial['before']:,} | {trial['after']:,} | {idx} | `{raw}` |")
    lines.extend(["", "## 随机输入复现", "",
                  "按驱动顺序将每个实测包写成 16 字节小端数后计算 SHA-256。相同种子的两次仿真序列一致，"
                  "换种子后随机序列变化，定向与违规序列保持不变。", "",
                  "| 运行 | SEED | 随机序列 SHA-256 |", "|---|---:|---|"])
    for i, trial in enumerate(controls["seeds"], 1):
        lines.append(f"| {i} | {trial['seed']} | `{trial['random_sha256']}` |")
    lines.extend([
        "", "## 样本与复查方法", "",
        "每次仿真的输出目录中，`ct_decode_coverage.json` 的 `coverage` 保存各点命中次数，"
        "`witness` 保存首个命中的零起始序号和实际包值。按序号在 `ct_decode_pins.jsonl.gz` 中读取"
        "同拍输出。除用于核对地址相等的字段外，未定义位已清零。错误包只保存错误位。高位越界的样本保存空输出集。"
        "复查结果保存在主运行目录的 `ct_decode_controls.json`。", "",
        "用下列命令重放记录、逐点核对命中次数及首个样本，执行缺项检查并重新生成本报告。"
        "三个路径分别指向主运行、同种子复跑和不同种子运行的仿真输出目录。", "",
        "```sh", "python -B tb/ct_decode/sim/report_coverage.py RUN --same REPEAT --different OTHER", "```",
    ])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--same", type=Path, required=True)
    parser.add_argument("--different", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("coverage_report.md"))
    args = parser.parse_args()
    result = read_run(args.run)
    controls = verify(args.run, result)
    controls["seeds"] = check_seeds(result, read_run(args.same), read_run(args.different))
    (args.run / "ct_decode_controls.json").write_text(json.dumps(controls, indent=4) + "\n")
    args.output.write_text(render(result, controls))
    print(f"Replayed {controls['full']} bins, prefix {controls['prefix_hits']}, 3 isolated checks passed")


if __name__ == "__main__":
    main()
