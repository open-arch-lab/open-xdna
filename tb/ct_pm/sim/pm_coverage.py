"""Functional coverage derived from pin records and reference-model outputs.

The random partition is reported separately and is never allowed to satisfy a
required directed point.  Scenario labels select a trace segment, while every
hit predicate below inspects only recorded inputs and outputs.
"""

import json
from collections import defaultdict
from pathlib import Path

from pm_model import (MEMORY_CONTROL, PM_DEPTH, PROGRAM_BASE, STARVE_LIMIT,
                      program_row, program_word)


POINTS = {
    "PM_GRANT_TABLE": ("PM_GRANT", "五种表内仲裁结果均出现"),
    "PM_GRANT_COMPETE": ("PM_GRANT", "取指和配置同拍竞争时取指获胜"),
    "PM_GRANT_ZERO_WAIT": ("PM_GRANT", "清零期间取指和配置都等待"),
    "PM_RDY_RESET_FIRST": ("PM_RDY", "复位后的第一拍为 0"),
    "PM_RDY_ZERO_START": ("PM_RDY", "清零开始拍为 0"),
    "PM_RDY_ZERO_END": ("PM_RDY", "清零最后一拍为 0且结束后恢复"),
    "PM_RDY_FORCE": ("PM_RDY", "强制配置占用拍为 0"),
    "PM_STARVE_EXACT": ("PM_STARVE", "连续取指达到恰好上限的强制拍"),
    "PM_STARVE_PRELIMIT": ("PM_STARVE", "上限前一拍取指空出而不强制"),
    "PM_STARVE_CONSEC": ("PM_STARVE", "连续多次配置访问"),
    "PM_FETCH_CONT": ("PM_FETCH", "连续取指"),
    "PM_FETCH_FIRST_LAST": ("PM_FETCH", "第一行和最后一行"),
    "PM_FETCH_ALT": ("PM_FETCH", "取指与配置交替"),
    "PM_CFG_WR_FOUR": ("PM_CFG_WR", "行内四个字各写一次并读回整行"),
    "PM_CFG_WR_IMMEDIATE": ("PM_CFG_WR", "写后立即取同一行"),
    "PM_CFG_RD_FOUR": ("PM_CFG_RD", "行内四个字都读到应答"),
    "PM_CFG_RD_FIRST_LAST": ("PM_CFG_RD", "地址范围第一个和最后一个字"),
    "PM_ZERO_READBACK": ("PM_ZERO", "清零后读回每一行"),
    "PM_ZERO_FETCH": ("PM_ZERO", "清零期间一直有取指请求"),
    "PM_ZERO_REG_BEFORE": ("PM_ZERO_REG", "清零之前读 MEMORY_CONTROL"),
    "PM_ZERO_REG_DURING": ("PM_ZERO_REG", "清零期间读 MEMORY_CONTROL"),
    "PM_ZERO_REG_AFTER": ("PM_ZERO_REG", "清零之后读 MEMORY_CONTROL"),
    "PM_ZERO_REG_WRITE_ONE": ("PM_ZERO_REG", "清零期间写 1"),
    "PM_ZERO_REG_WRITE_ZERO": ("PM_ZERO_REG", "写 0"),
    "PM_ZERO_REG_LAST_WRITE": ("PM_ZERO_REG", "最后一行清零写同拍控制写 bit0=1 且不重启清零"),
    "PM_ZERO_REG_LAST_READ": ("PM_ZERO_REG", "最后一行清零拍控制读返回 zero bit=1，完成后读回 0"),
    "PM_ZERO_WAIT_READ": ("PM_ZERO_WAIT", "清零期间受理读并等待到结束"),
    "PM_ZERO_WAIT_WRITE": ("PM_ZERO_WAIT", "清零期间受理写并等待到结束"),
    "PM_ZERO_END_FETCH": ("PM_ZERO_WAIT", "清零结束后的第一拍与取指同时出现"),
    "PM_CFG_BOUND_FETCH": ("PM_CFG_BOUND", "取指一直占用"),
    "PM_CFG_BOUND_INTERRUPT": ("PM_CFG_BOUND", "配置等待期间取指间断"),
    "PM_FETCH_LOSS": ("PM_FETCH_LOSS", "配置和取指都连续不断并重复访问"),
    "PM_GRANT_BOUNDARY_CFG_WAIT": ("PM_GRANT", "第一行和最后一行取指均与已有配置等待同拍"),
    "PM_STARVE_BOUNDARY_WORD": ("PM_STARVE", "第一个字和最后一个字连续取指后均在上限强制服务"),
    "PM_STARVE_LAST_WORD_FORCE": ("PM_STARVE", "最后一个字连续取指后在上限强制服务"),
    "PM_CFG_WR_ROW0_WORD1_MASK": ("PM_CFG_WR", "第0行 word1 单字写掩码且 word0 写前后不变"),
    "PM_CFG_RD_LAST_WORD2": ("PM_CFG_RD", "最后一行 word2 返回自身数据而非 word0"),
    "PM_ZERO_END_FETCH_READ": ("PM_ZERO_WAIT", "清零期间受理读并在结束第一拍与取指竞争"),
    "PM_ZERO_END_FETCH_WRITE": ("PM_ZERO_WAIT", "清零期间受理写并在结束第一拍与取指竞争"),
    "PM_RST_PARTIAL": ("PM_RST", "清零到一半复位并读回低半和高半"),
    "PM_RST_CONSEC": ("PM_RST", "多个连续复位拍且请求有效"),
    "PM_RST_MID_FETCH": ("PM_RST_MID", "取指受理下一拍复位"),
    "PM_RST_MID_CFG_WRITE": ("PM_RST_MID", "配置写使用宏下一拍复位"),
    "CFG_ENV_HOLD": ("CFG_ENV_HOLD", "受理到应答字段保持"),
    "CFG_ENV_ADDR": ("CFG_ENV_ADDR", "有效配置请求为合法对齐地址"),
}


def _inputs(record):
    return record.get("inputs", record)


def _expected(record, name, default=None):
    return record.get("expected", {}).get(name, default)


def _program(address):
    return PROGRAM_BASE <= int(address) <= 0x23FFF and int(address) % 4 == 0


def _ce(record):
    return _expected(record, "sram_ce_o") == 1


def _zero(record):
    return (_ce(record) and _expected(record, "sram_we_o") == 1 and
            _expected(record, "sram_wmask_o") == 0xF and
            _expected(record, "sram_wdata_o") == 0)


def _fetch(record):
    x = _inputs(record)
    return (_ce(record) and _expected(record, "sram_we_o") == 0 and
            bool(x.get("pm_req_i")) and _expected(record, "pm_rdy_o") == 1 and
            _expected(record, "sram_addr_o") == int(x.get("pm_addr_i", -1)))


def _cfg_grant(record):
    x = _inputs(record)
    # Zeroisation owns the SRAM even when a program request is held.
    if _zero(record):
        return False
    if not (_ce(record) and x.get("cfg_req_i") and
            _program(x.get("cfg_addr_i", -1))):
        return False
    if _fetch(record):
        return False
    return (_expected(record, "sram_addr_o") ==
            program_row(int(x["cfg_addr_i"])))


def _cfg_write(record):
    return _cfg_grant(record) and _expected(record, "sram_we_o") == 1


def _cfg_read(record):
    return _cfg_grant(record) and _expected(record, "sram_we_o") == 0


def _ack(record):
    return _expected(record, "cfg_ack_o") == 1


def _program_request(record):
    x = _inputs(record)
    return bool(x.get("cfg_req_i")) and _program(x.get("cfg_addr_i", -1))


def _zero_wait_access(records, write):
    """Require acceptance while zeroing and a matching use after its end."""
    zero_indices = [i for i, record in enumerate(records) if _zero(record)]
    if not zero_indices:
        return False
    first_zero, last_zero = min(zero_indices), max(zero_indices)
    accepted = any(_program_request(record) and
                   bool(_inputs(record).get("cfg_we_i")) == bool(write)
                   for record in records[first_zero:last_zero + 1])
    used_after = any((i > last_zero and
                      (_cfg_write(record) if write else _cfg_read(record)))
                     for i, record in enumerate(records))
    return accepted and used_after


def _last_zero_control_write(records):
    """Check a bit-one control write on row 1023 and no second zero run."""
    last = next((i for i, record in enumerate(records)
                 if _zero(record) and
                 _expected(record, "sram_addr_o") == PM_DEPTH - 1), None)
    if last is None:
        return False
    x = _inputs(records[last])
    if not (x.get("cfg_req_i") and x.get("cfg_we_i") and
            x.get("cfg_addr_i") == MEMORY_CONTROL and
            (x.get("cfg_wdata_i", 0) & 1)):
        return False
    write_ack = next((i for i in range(last + 1, len(records))
                      if _ack(records[i]) and
                      _inputs(records[i]).get("cfg_addr_i") == MEMORY_CONTROL and
                      _inputs(records[i]).get("cfg_we_i")), None)
    if write_ack is None:
        return False
    next_read = next((i for i in range(write_ack + 1, len(records))
                      if _program_request(records[i]) is False and
                      _inputs(records[i]).get("cfg_req_i") and
                      _inputs(records[i]).get("cfg_addr_i") == MEMORY_CONTROL and
                      not _inputs(records[i]).get("cfg_we_i")), None)
    next_ack = next((i for i in range(next_read + 1, len(records))
                     if _ack(records[i]) and
                     _inputs(records[i]).get("cfg_addr_i") == MEMORY_CONTROL and
                     not _inputs(records[i]).get("cfg_we_i") and
                     _expected(records[i], "cfg_rdata_o") == 0), None) \
        if next_read is not None else None
    no_restart = not any(_zero(record) for record in records[write_ack + 1:])
    return next_ack is not None and no_restart


def _last_zero_control_read(records):
    """Pair a row-1023 read request with status-one and post-zero status-zero."""
    last = next((i for i, record in enumerate(records)
                 if _zero(record) and
                 _expected(record, "sram_addr_o") == PM_DEPTH - 1), None)
    if last is None:
        return False
    x = _inputs(records[last])
    if not (x.get("cfg_req_i") and not x.get("cfg_we_i") and
            x.get("cfg_addr_i") == MEMORY_CONTROL):
        return False
    status_one = next((i for i in range(last + 1, len(records))
                       if _ack(records[i]) and
                       _inputs(records[i]).get("cfg_addr_i") == MEMORY_CONTROL and
                       not _inputs(records[i]).get("cfg_we_i") and
                       _expected(records[i], "cfg_rdata_o") == 1), None)
    if status_one is None:
        return False
    next_request = next((i for i in range(status_one + 1, len(records))
                         if _inputs(records[i]).get("cfg_req_i") and
                         _inputs(records[i]).get("cfg_addr_i") == MEMORY_CONTROL and
                         not _inputs(records[i]).get("cfg_we_i")), None)
    status_zero = next((i for i in range(next_request + 1, len(records))
                        if _ack(records[i]) and
                        _inputs(records[i]).get("cfg_addr_i") == MEMORY_CONTROL and
                        not _inputs(records[i]).get("cfg_we_i") and
                        _expected(records[i], "cfg_rdata_o") == 0), None) \
        if next_request is not None else None
    return status_zero is not None


def _cfg_loss_runs(records):
    """Find sustained cfg/fetch request intervals ending in an SRAM grant."""
    runs = []
    for end, record in enumerate(records):
        if not _cfg_grant(record):
            continue
        x = _inputs(record)
        fields = (x.get("cfg_we_i"), x.get("cfg_addr_i"),
                  x.get("cfg_wdata_i"))
        start = end
        while start > 0:
            prev = records[start - 1]
            px = _inputs(prev)
            if not (px.get("rst_n") and px.get("pm_req_i") and
                    _program_request(prev) and
                    (px.get("cfg_we_i"), px.get("cfg_addr_i"),
                     px.get("cfg_wdata_i")) == fields):
                break
            start -= 1
        segment = records[start:end + 1]
        if len(segment) < STARVE_LIMIT + 1:
            continue
        if not all(_inputs(item).get("pm_req_i") and
                   _program_request(item) for item in segment):
            continue
        rejected = [start + offset for offset, item in enumerate(segment)
                    if not _fetch(item) and _inputs(item).get("pm_req_i")]
        runs.append({"start": start, "end": end, "write": bool(fields[0]),
                     "rejected": rejected})
    return runs


def _fetch_loss_hit(records):
    runs = _cfg_loss_runs(records)
    if not any(not run["write"] for run in runs):
        return False
    if not any(run["write"] for run in runs):
        return False
    rejected = sorted({index for run in runs for index in run["rejected"]})
    return len(rejected) >= 2 and all((right - left) >= STARVE_LIMIT + 3
                                      for left, right in zip(rejected, rejected[1:]))


def _same_cfg_request(left, right):
    left = _inputs(left)
    right = _inputs(right)
    return (left.get("cfg_req_i") and right.get("cfg_req_i") and
            (left.get("cfg_we_i"), left.get("cfg_addr_i"),
             left.get("cfg_wdata_i")) ==
            (right.get("cfg_we_i"), right.get("cfg_addr_i"),
             right.get("cfg_wdata_i")))


def _boundary_fetch_wait(records, address):
    """Require a boundary fetch while an earlier program request is held."""
    for index, record in enumerate(records):
        if not (_fetch(record) and
                _expected(record, "sram_addr_o") == address and
                _program_request(record) and index > 0):
            continue
        previous = records[index - 1]
        if (_same_cfg_request(previous, record) and
                _program_request(previous) and not _cfg_grant(previous)):
            return True
    return False


def _boundary_starve_force(records, address):
    """Require an exact-limit force grant for a boundary program word."""
    for index, record in enumerate(records):
        x = _inputs(record)
        if not (_cfg_grant(record) and not x.get("pm_req_i") and
                x.get("cfg_addr_i") == address and
                _expected(record, "pm_rdy_o") == 0):
            continue
        if index >= STARVE_LIMIT and all(
                _fetch(item) for item in records[index - STARVE_LIMIT:index]):
            return True
    return False


def _cfg_wr_row0_word1_hit(records):
    writes = [record for record in records
              if _cfg_write(record) and
              _inputs(record).get("cfg_addr_i") == PROGRAM_BASE + 4 and
              _expected(record, "sram_wmask_o") == 2]
    if not writes:
        return False
    reads = [record for record in records if _ack(record) and
             not _inputs(record).get("cfg_we_i")]
    before = [record for record in reads
              if _inputs(record).get("cfg_addr_i") == PROGRAM_BASE]
    after = [record for record in reads
             if _inputs(record).get("cfg_addr_i") == PROGRAM_BASE and
             records.index(record) > records.index(writes[0])]
    word1 = [record for record in reads
             if _inputs(record).get("cfg_addr_i") == PROGRAM_BASE + 4 and
             records.index(record) > records.index(writes[0])]
    if not before or not after or not word1:
        return False
    first_value = _expected(before[-1], "cfg_rdata_o")
    after_value = _expected(after[0], "cfg_rdata_o")
    word1_value = _expected(word1[0], "cfg_rdata_o")
    return (first_value == after_value and first_value != 0 and
            word1_value != 0 and first_value != word1_value)


def _cfg_rd_last_word2_hit(records):
    word0_writes = [record for record in records
                    if _cfg_write(record) and
                    _inputs(record).get("cfg_addr_i") == PROGRAM_BASE + 0x3FF0]
    word2_writes = [record for record in records
                    if _cfg_write(record) and
                    _inputs(record).get("cfg_addr_i") == PROGRAM_BASE + 0x3FF8]
    reads = [record for record in records if _ack(record) and
             not _inputs(record).get("cfg_we_i") and
             _inputs(record).get("cfg_addr_i") == PROGRAM_BASE + 0x3FF8]
    if not word0_writes or not word2_writes or not reads:
        return False
    word0 = _inputs(word0_writes[0]).get("cfg_wdata_i")
    word2 = _inputs(word2_writes[0]).get("cfg_wdata_i")
    return (word0 != word2 and word0 != 0 and word2 != 0 and
            _expected(reads[-1], "cfg_rdata_o") == word2)


def _zero_end_fetch_hit(records, write):
    """Require a pending program access and a fetch on the first post-zero beat."""
    last_zero = next((index for index, record in enumerate(records)
                      if _zero(record) and
                      _expected(record, "sram_addr_o") == PM_DEPTH - 1), None)
    if last_zero is None or last_zero + 1 >= len(records):
        return False
    next_record = records[last_zero + 1]
    if not (_fetch(next_record) and _program_request(next_record) and
            bool(_inputs(next_record).get("cfg_we_i")) == bool(write)):
        return False
    for index in range(last_zero + 1):
        record = records[index]
        if (_zero(record) and _program_request(record) and
                bool(_inputs(record).get("cfg_we_i")) == bool(write) and
                not _cfg_grant(record) and _same_cfg_request(record, next_record)):
            return True
    return False


def _rst_mid_cfg_write_hit(records):
    """Require a cfg SRAM write immediately before the reset sampling beat."""
    for index in range(len(records) - 1):
        if not _cfg_write(records[index]):
            continue
        reset_record = records[index + 1]
        if (not _inputs(reset_record).get("rst_n") and
                _expected(reset_record, "sram_ce_o") == 0 and
                _expected(reset_record, "cfg_ack_o") == 0):
            return True
    return False


def _records_by_label(records):
    grouped = defaultdict(list)
    for record in records:
        grouped[record.get("label", _inputs(record).get("label", ""))].append(record)
    return grouped


def _has_consecutive(records, predicate, count):
    run = 0
    for record in records:
        if predicate(record):
            run += 1
            if run >= count:
                return True
        else:
            run = 0
    return False


def _hold_ok(records):
    pending = None
    saw_response = False
    for record in records:
        x = _inputs(record)
        if not x.get("rst_n"):
            pending = None
            continue
        if x.get("cfg_req_i"):
            fields = (x.get("cfg_we_i"), x.get("cfg_addr_i"),
                      x.get("cfg_wdata_i"))
            if pending is None:
                pending = fields
            elif fields != pending:
                return False
        if pending is not None and _ack(record):
            saw_response = True
            pending = None
    return saw_response


def _scenario_hits(records):
    """Return point booleans and PM_GRANT row subhits for one partition."""
    groups = _records_by_label(records)
    hit = {name: False for name in POINTS}
    grant_rows = {name: False for name in ("RESET", "ZERO", "FETCH", "CFG", "NONE")}

    table = groups["01_PM_GRANT_RESET"] + groups["01_PM_GRANT_NONE"]
    table += groups["01_PM_GRANT_FETCH"] + groups["01_PM_GRANT_CFG"]
    table += groups["01_PM_GRANT_ZERO"]
    for record in table:
        x = _inputs(record)
        if not x.get("rst_n") and _expected(record, "sram_ce_o") == 0:
            grant_rows["RESET"] = True
        elif _zero(record):
            grant_rows["ZERO"] = True
        elif _fetch(record):
            grant_rows["FETCH"] = True
        elif _cfg_grant(record):
            grant_rows["CFG"] = True
        elif _expected(record, "sram_ce_o") == 0:
            grant_rows["NONE"] = True
    hit["PM_GRANT_TABLE"] = all(grant_rows.values())

    g = groups["02_PM_GRANT_COMPETE"]
    hit["PM_GRANT_COMPETE"] = any(
        _fetch(r) and _inputs(r).get("cfg_req_i") for r in g)
    g = groups["03_PM_GRANT_ZERO_WAIT"]
    hit["PM_GRANT_ZERO_WAIT"] = any(
        _zero(r) and _inputs(r).get("cfg_req_i") and
        _program(_inputs(r).get("cfg_addr_i", -1)) for r in g)
    g = groups["04_PM_RDY_RESET_FIRST"]
    hit["PM_RDY_RESET_FIRST"] = any(
        _inputs(r).get("rst_n") and _expected(r, "pm_rdy_o") == 0 for r in g)
    g = groups["05_PM_RDY_ZERO_START"]
    hit["PM_RDY_ZERO_START"] = any(_zero(r) and
                                    _expected(r, "pm_rdy_o") == 0 for r in g)
    g = groups["06_PM_RDY_ZERO_END"]
    last = any(_zero(r) and _expected(r, "sram_addr_o") == PM_DEPTH - 1 for r in g)
    restored = any(_inputs(r).get("rst_n") and
                   _expected(r, "pm_rdy_o") == 1 for r in g)
    hit["PM_RDY_ZERO_END"] = last and any(
        _expected(r, "pm_rdy_o") == 0 for r in g) and restored
    g = groups["07_PM_RDY_FORCE"]
    hit["PM_RDY_FORCE"] = any(_cfg_grant(r) and
                               _expected(r, "pm_rdy_o") == 0 for r in g)

    g = groups["08_PM_STARVE_EXACT"]
    forced_indices = [i for i, r in enumerate(g) if _cfg_read(r) and
                      _expected(r, "pm_rdy_o") == 0]
    hit["PM_STARVE_EXACT"] = any(
        i >= 16 and all(_fetch(r) for r in g[i - 16:i])
        for i in forced_indices)
    g = groups["09_PM_STARVE_PRELIMIT"]
    cfg_indices = [i for i, r in enumerate(g) if _cfg_read(r)]
    hit["PM_STARVE_PRELIMIT"] = any(
        i >= 15 and all(_fetch(r) for r in g[i - 15:i]) and
        _expected(g[i], "pm_rdy_o") == 1 for i in cfg_indices)
    hit["PM_STARVE_CONSEC"] = sum(_cfg_grant(r) for r in groups["10_PM_STARVE_CONSECUTIVE"]) >= 3

    hit["PM_FETCH_CONT"] = _has_consecutive(groups["11_PM_FETCH_CONTINUOUS"], _fetch, 8)
    g = groups["12_PM_FETCH_FIRST_LAST"]
    hit["PM_FETCH_FIRST_LAST"] = any(_fetch(r) and
                                      _expected(r, "sram_addr_o") == 0 for r in g) and any(
        _fetch(r) and _expected(r, "sram_addr_o") == PM_DEPTH - 1 for r in g)
    g = groups["13_PM_FETCH_ALTERNATE"]
    hit["PM_FETCH_ALT"] = any(_fetch(r) for r in g) and any(_cfg_read(r) for r in g)

    g = groups["14_PM_CFG_WR_FOUR_WORDS"]
    words = {program_word(_inputs(r)["cfg_addr_i"]) for r in g if _cfg_write(r)}
    hit["PM_CFG_WR_FOUR"] = words == {0, 1, 2, 3} and any(
        _ack(r) and _inputs(r).get("cfg_addr_i") == PROGRAM_BASE + 24 * 16 for r in g)
    g = groups["15_PM_CFG_WR_IMMEDIATE_FETCH"]
    hit["PM_CFG_WR_IMMEDIATE"] = any(
        _cfg_write(g[i]) and i + 1 < len(g) and _fetch(g[i + 1]) and
        _expected(g[i + 1], "sram_addr_o") == 25 for i in range(len(g)))
    g = groups["16_PM_CFG_RD_FOUR_WORDS"]
    words = {program_word(_inputs(r)["cfg_addr_i"]) for r in g if _cfg_read(r)}
    hit["PM_CFG_RD_FOUR"] = words == {0, 1, 2, 3} and any(_ack(r) for r in g)
    g = groups["17_PM_CFG_RD_FIRST_LAST"]
    hit["PM_CFG_RD_FIRST_LAST"] = any(_cfg_read(r) and
                                       _inputs(r).get("cfg_addr_i") == PROGRAM_BASE for r in g) and any(
        _cfg_read(r) and _inputs(r).get("cfg_addr_i") == PROGRAM_BASE + 0x3FFC for r in g)

    g = groups["18_PM_ZERO_READBACK"]
    read_rows = {_inputs(r).get("cfg_addr_i") for r in g if _ack(r) and
                 _program(_inputs(r).get("cfg_addr_i", -1))}
    hit["PM_ZERO_READBACK"] = len(read_rows) == PM_DEPTH
    g = groups["19_PM_ZERO_FETCH"]
    hit["PM_ZERO_FETCH"] = sum(_zero(r) and _inputs(r).get("pm_req_i") for r in g) >= PM_DEPTH // 2
    for name, label, value in (
            ("PM_ZERO_REG_BEFORE", "20_PM_ZERO_REG_BEFORE", 0),
            ("PM_ZERO_REG_DURING", "21_PM_ZERO_REG_DURING", 1),
            ("PM_ZERO_REG_AFTER", "22_PM_ZERO_REG_AFTER", 0)):
        hit[name] = any(_ack(r) and _inputs(r).get("cfg_addr_i") == MEMORY_CONTROL and
                        _expected(r, "cfg_rdata_o") == value for r in groups[label])
    g = groups["23_PM_ZERO_REG_WRITE_ONE"]
    hit["PM_ZERO_REG_WRITE_ONE"] = any(_ack(r) and _inputs(r).get("cfg_addr_i") == MEMORY_CONTROL and
                                       _inputs(r).get("cfg_we_i") and _inputs(r).get("cfg_wdata_i", 0) & 1 for r in g)
    g = groups["24_PM_ZERO_REG_WRITE_ZERO"]
    hit["PM_ZERO_REG_WRITE_ZERO"] = any(_ack(r) and _inputs(r).get("cfg_addr_i") == MEMORY_CONTROL and
                                        _inputs(r).get("cfg_we_i") and not (_inputs(r).get("cfg_wdata_i", 0) & 1) for r in g)
    hit["PM_ZERO_REG_LAST_WRITE"] = _last_zero_control_write(
        groups["37_PM_ZERO_LAST_WRITE"])
    hit["PM_ZERO_REG_LAST_READ"] = _last_zero_control_read(
        groups["38_PM_ZERO_LAST_READ"])

    for name, label, write in (("PM_ZERO_WAIT_READ", "25_PM_ZERO_WAIT_READ", False),
                               ("PM_ZERO_WAIT_WRITE", "26_PM_ZERO_WAIT_WRITE", True)):
        g = groups[label]
        hit[name] = _zero_wait_access(g, write)
    g = groups["27_PM_ZERO_END_FETCH"]
    hit["PM_ZERO_END_FETCH"] = (_zero_end_fetch_hit(g, False) or
                                _zero_end_fetch_hit(g, True))
    g = groups["28_PM_CFG_BOUND_FETCH"]
    first_cfg = next((i for i, r in enumerate(g)
                      if _inputs(r).get("cfg_req_i") and
                      _program(_inputs(r).get("cfg_addr_i", -1))), None)
    first_grant = next((i for i, r in enumerate(g)
                        if i >= (first_cfg or 0) and _cfg_read(r)), None)
    hit["PM_CFG_BOUND_FETCH"] = (first_cfg is not None and
                                  first_grant is not None and
                                  all(_inputs(r).get("pm_req_i")
                                      for r in g[first_cfg:first_grant + 1]))
    g = groups["29_PM_CFG_BOUND_INTERRUPTED"]
    first_cfg = next((i for i, r in enumerate(g) if _program_request(r)), None)
    first_grant = next((i for i, r in enumerate(g)
                        if first_cfg is not None and i > first_cfg and
                        _cfg_grant(r)), None)
    hit["PM_CFG_BOUND_INTERRUPT"] = (first_cfg is not None and
                                      first_grant is not None and
                                      any(not _inputs(r).get("pm_req_i")
                                          for r in g[first_cfg + 1:first_grant + 1]))
    g = groups["30_PM_FETCH_LOSS"]
    hit["PM_FETCH_LOSS"] = _fetch_loss_hit(g)

    g = groups["39_PM_GRANT_BOUNDARY_CFG_WAIT"]
    hit["PM_GRANT_BOUNDARY_CFG_WAIT"] = (
        _boundary_fetch_wait(g, 0) and
        _boundary_fetch_wait(g, PM_DEPTH - 1))
    g = groups["40_PM_STARVE_BOUNDARY_WORD"]
    hit["PM_STARVE_BOUNDARY_WORD"] = (
        _boundary_starve_force(g, PROGRAM_BASE) and
        _boundary_starve_force(g, PROGRAM_BASE + 0x3FFC))
    hit["PM_STARVE_LAST_WORD_FORCE"] = _boundary_starve_force(
        g, PROGRAM_BASE + 0x3FFC)
    hit["PM_CFG_WR_ROW0_WORD1_MASK"] = _cfg_wr_row0_word1_hit(
        groups["41_PM_CFG_WR_ROW0_WORD1"])
    hit["PM_CFG_RD_LAST_WORD2"] = _cfg_rd_last_word2_hit(
        groups["42_PM_CFG_RD_LAST_WORD2"])
    hit["PM_ZERO_END_FETCH_READ"] = _zero_end_fetch_hit(
        groups["43_PM_ZERO_END_FETCH_READ"], False)
    hit["PM_ZERO_END_FETCH_WRITE"] = _zero_end_fetch_hit(
        groups["44_PM_ZERO_END_FETCH_WRITE"], True)

    g = groups["31_PM_RST_PARTIAL_ZERO"]
    hit["PM_RST_PARTIAL"] = any(not _inputs(r).get("rst_n") for r in g) and any(
        _fetch(r) and _expected(r, "sram_addr_o") < PM_DEPTH // 2 for r in g) and any(
        _fetch(r) and _expected(r, "sram_addr_o") >= PM_DEPTH - 8 for r in g)
    g = groups["32_PM_RST_CONSECUTIVE"]
    hit["PM_RST_CONSEC"] = sum(not _inputs(r).get("rst_n") for r in g) >= 3 and all(
        _inputs(r).get("pm_req_i") and _inputs(r).get("cfg_req_i") for r in g if not _inputs(r).get("rst_n"))
    g = groups["33_PM_RST_MID_FETCH"]
    hit["PM_RST_MID_FETCH"] = any(not _inputs(r).get("rst_n") and
                                   _expected(r, "pm_rvalid_o") == 1 for r in g)
    g = groups["34_PM_RST_MID_CFG_WRITE"]
    hit["PM_RST_MID_CFG_WRITE"] = _rst_mid_cfg_write_hit(g)
    hit["CFG_ENV_HOLD"] = _hold_ok(groups["35_CFG_ENV_HOLD"])
    g = groups["36_CFG_ENV_ADDR"]
    hit["CFG_ENV_ADDR"] = any(_inputs(r).get("cfg_req_i") and
                               _program(_inputs(r).get("cfg_addr_i", -1)) and
                               _inputs(r).get("cfg_addr_i", 1) % 4 == 0 for r in g)
    return hit, grant_rows


def _hits(records):
    hits, grant_rows = _scenario_hits(records)
    return {name: int(value) for name, value in hits.items()}, grant_rows


def _generic_hits(records):
    """Report random observations separately without satisfying directed points."""
    rows = {name: False for name in ("RESET", "ZERO", "FETCH", "CFG", "NONE")}
    for record in records:
        x = _inputs(record)
        if not x.get("rst_n") and _expected(record, "sram_ce_o") == 0:
            rows["RESET"] = True
        elif _zero(record):
            rows["ZERO"] = True
        elif _fetch(record):
            rows["FETCH"] = True
        elif _cfg_grant(record):
            rows["CFG"] = True
        elif _expected(record, "sram_ce_o") == 0:
            rows["NONE"] = True
    out = {name: 0 for name in POINTS}
    out["PM_GRANT_TABLE"] = int(all(rows.values()))
    out["PM_GRANT_COMPETE"] = int(any(_fetch(r) and _inputs(r).get("cfg_req_i") for r in records))
    out["PM_GRANT_ZERO_WAIT"] = int(any(_zero(r) and _inputs(r).get("cfg_req_i") and
                                         _program(_inputs(r).get("cfg_addr_i", -1)) for r in records))
    out["PM_RDY_RESET_FIRST"] = int(any(_inputs(r).get("rst_n") and
                                         _expected(r, "pm_rdy_o") == 0 for r in records))
    out["PM_RDY_ZERO_START"] = int(any(_zero(r) and _expected(r, "pm_rdy_o") == 0 for r in records))
    out["PM_RDY_FORCE"] = int(any(_cfg_grant(r) and _expected(r, "pm_rdy_o") == 0 for r in records))
    out["PM_STARVE_EXACT"] = out["PM_RDY_FORCE"]
    out["PM_STARVE_PRELIMIT"] = int(any(_cfg_grant(r) and _expected(r, "pm_rdy_o") == 1 for r in records))
    out["PM_STARVE_CONSEC"] = int(sum(_cfg_grant(r) for r in records) >= 3)
    out["PM_FETCH_CONT"] = int(_has_consecutive(records, _fetch, 8))
    fetch_addrs = {_expected(r, "sram_addr_o") for r in records if _fetch(r)}
    out["PM_FETCH_FIRST_LAST"] = int(0 in fetch_addrs and PM_DEPTH - 1 in fetch_addrs)
    out["PM_FETCH_ALT"] = int(any(_fetch(r) for r in records) and any(_cfg_grant(r) for r in records))
    wr_words = {program_word(_inputs(r)["cfg_addr_i"]) for r in records if _cfg_write(r)}
    rd_words = {program_word(_inputs(r)["cfg_addr_i"]) for r in records if _cfg_read(r)}
    out["PM_CFG_WR_FOUR"] = int(wr_words == {0, 1, 2, 3})
    out["PM_CFG_WR_IMMEDIATE"] = int(any(_cfg_write(records[i]) and i + 1 < len(records) and
                                          _fetch(records[i + 1]) for i in range(len(records))))
    out["PM_CFG_RD_FOUR"] = int(rd_words == {0, 1, 2, 3})
    addresses = {_inputs(r).get("cfg_addr_i") for r in records if _cfg_read(r)}
    out["PM_CFG_RD_FIRST_LAST"] = int(PROGRAM_BASE in addresses and PROGRAM_BASE + 0x3FFC in addresses)
    out["PM_ZERO_READBACK"] = int(len({_inputs(r).get("cfg_addr_i") for r in records if _ack(r) and
                                       _program(_inputs(r).get("cfg_addr_i", -1))}) >= PM_DEPTH)
    out["PM_ZERO_FETCH"] = int(any(_zero(r) and _inputs(r).get("pm_req_i") for r in records))
    out["PM_ZERO_REG_BEFORE"] = int(any(_ack(r) and _inputs(r).get("cfg_addr_i") == MEMORY_CONTROL and
                                         _expected(r, "cfg_rdata_o") == 0 for r in records))
    out["PM_ZERO_REG_DURING"] = int(any(_ack(r) and _inputs(r).get("cfg_addr_i") == MEMORY_CONTROL and
                                         _expected(r, "cfg_rdata_o") == 1 for r in records))
    out["PM_ZERO_REG_AFTER"] = out["PM_ZERO_REG_BEFORE"]
    out["PM_ZERO_REG_WRITE_ONE"] = int(any(_ack(r) and _inputs(r).get("cfg_addr_i") == MEMORY_CONTROL and
                                            _inputs(r).get("cfg_we_i") and _inputs(r).get("cfg_wdata_i", 0) & 1 for r in records))
    out["PM_ZERO_REG_WRITE_ZERO"] = int(any(_ack(r) and _inputs(r).get("cfg_addr_i") == MEMORY_CONTROL and
                                             _inputs(r).get("cfg_we_i") and not (_inputs(r).get("cfg_wdata_i", 0) & 1) for r in records))
    out["PM_ZERO_REG_LAST_WRITE"] = int(_last_zero_control_write(records))
    out["PM_ZERO_REG_LAST_READ"] = int(_last_zero_control_read(records))
    out["PM_ZERO_WAIT_READ"] = int(_zero_wait_access(records, False))
    out["PM_ZERO_WAIT_WRITE"] = int(_zero_wait_access(records, True))
    out["PM_ZERO_END_FETCH"] = out["PM_ZERO_FETCH"]
    out["PM_CFG_BOUND_FETCH"] = int(any(_cfg_grant(r) for r in records))
    first_cfg = next((i for i, r in enumerate(records) if _program_request(r)), None)
    first_grant = next((i for i, r in enumerate(records)
                        if first_cfg is not None and i > first_cfg and
                        _cfg_grant(r)), None)
    out["PM_CFG_BOUND_INTERRUPT"] = int(first_cfg is not None and
                                         first_grant is not None and
                                         any(not _inputs(r).get("pm_req_i")
                                             for r in records[first_cfg + 1:first_grant + 1]))
    out["PM_FETCH_LOSS"] = int(_fetch_loss_hit(records))
    out["PM_GRANT_BOUNDARY_CFG_WAIT"] = int(
        _boundary_fetch_wait(records, 0) and
        _boundary_fetch_wait(records, PM_DEPTH - 1))
    out["PM_STARVE_BOUNDARY_WORD"] = int(
        _boundary_starve_force(records, PROGRAM_BASE) and
        _boundary_starve_force(records, PROGRAM_BASE + 0x3FFC))
    out["PM_STARVE_LAST_WORD_FORCE"] = int(
        _boundary_starve_force(records, PROGRAM_BASE + 0x3FFC))
    out["PM_CFG_WR_ROW0_WORD1_MASK"] = int(_cfg_wr_row0_word1_hit(records))
    out["PM_CFG_RD_LAST_WORD2"] = int(_cfg_rd_last_word2_hit(records))
    out["PM_ZERO_END_FETCH_READ"] = int(_zero_end_fetch_hit(records, False))
    out["PM_ZERO_END_FETCH_WRITE"] = int(_zero_end_fetch_hit(records, True))
    out["PM_RST_PARTIAL"] = int(any(not _inputs(r).get("rst_n") for r in records))
    out["PM_RST_CONSEC"] = int(sum(not _inputs(r).get("rst_n") for r in records) >= 3)
    out["PM_RST_MID_FETCH"] = int(any(not _inputs(r).get("rst_n") and _expected(r, "pm_rvalid_o") == 1 for r in records))
    out["PM_RST_MID_CFG_WRITE"] = int(any(not _inputs(r).get("rst_n") and _expected(r, "sram_ce_o") == 0 for r in records))
    out["CFG_ENV_HOLD"] = int(_hold_ok(records))
    out["CFG_ENV_ADDR"] = int(any(_inputs(r).get("cfg_req_i") and _program(_inputs(r).get("cfg_addr_i", -1)) and
                                   _inputs(r).get("cfg_addr_i", 1) % 4 == 0 for r in records))
    return out


def build_report(directed_records, random_records, output=None):
    directed_hits, directed_rows = _hits(directed_records)
    random_hits = _generic_hits(random_records)
    points = {}
    for name, (rule, condition) in POINTS.items():
        points[name] = {
            "rule": rule,
            "condition": condition,
            "hits": directed_hits[name] + random_hits[name],
            "directed_hits": directed_hits[name],
            "random_hits": random_hits[name],
        }
    points["PM_GRANT_TABLE"]["subhits"] = {
        row: int(directed_rows[row]) for row in directed_rows
    }
    report = {
        "points": points,
        "missing": [name for name, count in directed_hits.items() if not count],
        "directed_records": len(directed_records),
        "random_records": len(random_records),
        "random_only_hits": [name for name, count in random_hits.items() if count and not directed_hits[name]],
    }
    if output is not None:
        Path(output).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    if report["missing"]:
        raise AssertionError(f"missing directed functional coverage: {report['missing']}")
    return report


if __name__ == "__main__":
    from pm_model import PmModel
    from pm_stimulus import directed

    model = PmModel()
    records = []
    for values in directed():
        records.append({"inputs": values, "expected": model.comb(values)})
        model.step(values)
    report = build_report(records, [], "functional_coverage.json")
    print(json.dumps(report, indent=2, sort_keys=True))
