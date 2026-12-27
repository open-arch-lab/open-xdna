"""Functional coverage from independent pin records produced by Bench."""

import json
from pathlib import Path

from pm_model import MEMORY_CONTROL, PROGRAM_BASE, program_word


POINTS = {
    "PM_GRANT_FETCH": ("PM_GRANT", "取指请求独占存储宏"),
    "PM_GRANT_CFG": ("PM_GRANT", "程序配置访问获得存储宏"),
    "PM_GRANT_ZERO": ("PM_GRANT", "清零写访问独占存储宏"),
    "PM_GRANT_NONE": ("PM_GRANT", "无请求时存储宏未使用"),
    "PM_RDY_RESET_FIRST": ("PM_RDY", "复位结束后的第一拍 ready 为 0"),
    "PM_RDY_ZERO": ("PM_RDY", "清零期间 ready 为 0"),
    "PM_RDY_STARVE": ("PM_RDY", "强制配置访问拍 ready 为 0"),
    "PM_STARVE_LIMIT": ("PM_STARVE", "达到 STARVE_LIMIT 后配置访问强制占用"),
    "PM_FETCH_NEXT": ("PM_FETCH", "取指受理后一拍返回数据"),
    "PM_CFG_WR_WORD": ("PM_CFG_WR", "配置写接受后两拍应答且覆盖行内字"),
    "PM_CFG_RD_WORD": ("PM_CFG_RD", "配置读接受后两拍应答且覆盖行内字"),
    "PM_ZERO_ALL": ("PM_ZERO", "清零写满全部四个字"),
    "PM_ZERO_REG_ACCESS": ("PM_ZERO_REG", "MEMORY_CONTROL 访问得到应答"),
    "PM_ZERO_WAIT_CFG": ("PM_ZERO_WAIT", "清零中待处理程序访问不获 SRAM grant"),
    "PM_RST_CE": ("PM_RST", "复位拍不访问存储宏"),
    "PM_RST_MID": ("PM_RST_MID", "运行中首个复位拍保持 fetch 并中止未完成配置"),
    "CFG_ENV_HOLD": ("CFG_ENV_HOLD", "配置访问从受理到应答保持字段"),
    "CFG_ENV_ADDR": ("CFG_ENV_ADDR", "有效配置请求地址对齐且属于模块"),
}


def _inputs(record):
    return record.get("inputs", record)


def _expected(record, name, default=None):
    return record.get("expected", {}).get(name, default)


def _program(address):
    return PROGRAM_BASE <= address <= 0x23FFF and address % 4 == 0


def _control(address):
    return address == MEMORY_CONTROL


def _zero_output(record):
    return (_expected(record, "sram_ce_o") == 1 and
            _expected(record, "sram_we_o") == 1 and
            _expected(record, "sram_wmask_o") == 0xF and
            _expected(record, "sram_wdata_o") == 0)


def _cfg_write_grant(record):
    x = _inputs(record)
    return (_expected(record, "sram_ce_o") == 1 and
            _expected(record, "sram_we_o") == 1 and
            x.get("cfg_req_i") and _program(int(x.get("cfg_addr_i", 0))) and
            not _zero_output(record))


def _cfg_read_grant(record):
    x = _inputs(record)
    return (_expected(record, "sram_ce_o") == 1 and
            _expected(record, "sram_we_o") == 0 and
            x.get("cfg_req_i") and _program(int(x.get("cfg_addr_i", 0))) and
            (not x.get("pm_req_i") or _expected(record, "pm_rdy_o") == 0))


def _hits(records):
    hits = {name: 0 for name in POINTS}
    word_hits = {"PM_CFG_WR_WORD": set(), "PM_CFG_RD_WORD": set()}
    previous = None
    previous2 = None
    pending_cfg = None
    for record in records:
        x = _inputs(record)
        ce = _expected(record, "sram_ce_o") == 1
        we = _expected(record, "sram_we_o") == 1
        addr = int(x.get("cfg_addr_i", 0))
        pm_req = bool(x.get("pm_req_i"))
        rst_n = bool(x.get("rst_n"))
        zero = _zero_output(record)

        if ce and pm_req and not we and not x.get("cfg_req_i"):
            hits["PM_GRANT_FETCH"] += 1
        elif _cfg_write_grant(record) or _cfg_read_grant(record):
            hits["PM_GRANT_CFG"] += 1
        elif zero:
            hits["PM_GRANT_ZERO"] += 1
        elif not ce:
            hits["PM_GRANT_NONE"] += 1

        if previous and not _inputs(previous).get("rst_n") and rst_n:
            if _expected(record, "pm_rdy_o") == 0:
                hits["PM_RDY_RESET_FIRST"] += 1
        if zero and _expected(record, "pm_rdy_o") == 0:
            hits["PM_RDY_ZERO"] += 1
        if (rst_n and _expected(record, "pm_rdy_o") == 0 and
                ce and x.get("cfg_req_i")):
            hits["PM_RDY_STARVE"] += 1
        if ((_cfg_write_grant(record) or _cfg_read_grant(record)) and
                _expected(record, "pm_rdy_o") == 0):
            hits["PM_STARVE_LIMIT"] += 1

        if previous:
            prev_exp = previous.get("expected", {})
            prev_x = _inputs(previous)
            prev_fetch = (prev_exp.get("sram_ce_o") == 1 and
                          prev_exp.get("sram_we_o") == 0 and
                          prev_x.get("pm_req_i") and
                          prev_exp.get("pm_rdy_o") == 1)
            if prev_fetch and _expected(record, "pm_rvalid_o") == 1:
                hits["PM_FETCH_NEXT"] += 1

        if zero:
            hits["PM_ZERO_ALL"] += 1
        if (x.get("cfg_req_i") and _control(addr) and
                _expected(record, "cfg_ack_o") == 1):
            hits["PM_ZERO_REG_ACCESS"] += 1
        if zero and x.get("cfg_req_i") and _program(addr):
            hits["PM_ZERO_WAIT_CFG"] += 1

        if not rst_n and _expected(record, "sram_ce_o") == 0:
            hits["PM_RST_CE"] += 1
        if previous and _inputs(previous).get("rst_n") and not rst_n:
            prev_exp = previous.get("expected", {})
            prev_x = _inputs(previous)
            if (prev_exp.get("sram_ce_o") == 1 or
                    prev_exp.get("pm_rvalid_o") == 1 or
                    (prev_x.get("cfg_req_i") and
                     _program(int(prev_x.get("cfg_addr_i", 0))))):
                hits["PM_RST_MID"] += 1

        if previous2:
            if (_cfg_write_grant(previous2) and
                    _expected(record, "cfg_ack_o") == 1):
                hits["PM_CFG_WR_WORD"] += 1
                word_hits["PM_CFG_WR_WORD"].add(
                    program_word(int(_inputs(previous2).get("cfg_addr_i", 0))))
            if (_cfg_read_grant(previous2) and
                    _expected(record, "cfg_ack_o") == 1):
                hits["PM_CFG_RD_WORD"] += 1
                word_hits["PM_CFG_RD_WORD"].add(
                    program_word(int(_inputs(previous2).get("cfg_addr_i", 0))))

        if x.get("cfg_req_i"):
            current_cfg = (x.get("cfg_we_i"), x.get("cfg_addr_i"),
                           x.get("cfg_wdata_i"))
            if pending_cfg is None:
                pending_cfg = current_cfg
            elif current_cfg == pending_cfg:
                hits["CFG_ENV_HOLD"] += 1
            if rst_n and (_program(addr) or _control(addr)) and addr % 4 == 0:
                hits["CFG_ENV_ADDR"] += 1
        if _expected(record, "cfg_ack_o") == 1:
            pending_cfg = None

        previous2 = previous
        previous = record
    return hits, word_hits


def build_report(directed_records, random_records, output=None):
    directed_hits, directed_words = _hits(directed_records)
    random_hits, random_words = _hits(random_records)
    combined = {name: directed_hits[name] + random_hits[name] for name in POINTS}
    prefix = {}
    for length in (10, 100, 500):
        partial, _ = _hits(directed_records[:length])
        prefix[str(length)] = {
            "hit_points": sum(bool(partial[name]) for name in POINTS),
            "points": partial,
        }
    report = {
        "points": {
            name: {
                "rule": rule,
                "condition": condition,
                "hits": combined[name],
                "directed_hits": directed_hits[name],
                "random_hits": random_hits[name],
                "words": sorted(directed_words.get(name, set()) |
                                random_words.get(name, set())),
            }
            for name, (rule, condition) in POINTS.items()
        },
        "missing": [name for name, count in combined.items() if not count],
        "directed_records": len(directed_records),
        "random_records": len(random_records),
        "prefix": prefix,
    }
    if output is not None:
        Path(output).write_text(json.dumps(report, indent=4, sort_keys=True) + "\n")
    if report["missing"]:
        raise AssertionError(f"missing functional coverage: {report['missing']}")
    return report


if __name__ == "__main__":
    from pm_model import PmModel
    from pm_stimulus import directed

    trace = directed()
    model = PmModel()
    records = []
    for values in trace:
        records.append({"inputs": values, "expected": model.comb(values)})
        model.step(values)
    report = build_report(records, [], "functional_coverage.json")
    print(json.dumps(report, indent=2, sort_keys=True))
