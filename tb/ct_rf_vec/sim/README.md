# ct_rf_vec 端口级仿真

`ct_rf_vec_tb.sv` 导入公开的 `ct_pkg`，把结构体端口展平给 cocotb。`test_ct_rf_vec.py` 通过公共 `Bench` 驱动输入，在上升沿前比较 10 个操作数和两个冲突输出。模型和绑定的检查器只使用端口与输入历史。每次运行的覆盖统计写入 `OUT/sim/functional.json`。

## 复现

在项目根目录运行普通仿真。

```bash
make sim MODULE=ct_rf_vec
```

使用替身时，分别指定替身文件和独立输出目录。切换种子时修改 `SEED`，`SEEDS` 是从该种子开始连续执行的次数。

```bash
source scripts/env.sh
export JOBS=2 FORMAL_JOBS=1 PYTHONDONTWRITEBYTECODE=1
export TMPDIR="$PWD/build/rfv_tmp"
mkdir -p "$TMPDIR"
ulimit -c 0
ulimit -v 12582912
sim=tb/ct_rf_vec/sim
for unit in rfv_model_unit rfv_timing_unit rfv_negative_unit rfv_coverage_unit; do
    python -B "$sim/$unit.py" || exit 1
done
make -C . lint MODULE=ct_rf_vec RTL="$sim/standin/ct_rf_vec.sv" OUT=build/rfv_lint
make -C . sim MODULE=ct_rf_vec RTL="$sim/standin/ct_rf_vec.sv" OUT=build/rfv_sim SEED=1 SEEDS=5
make -C . check-negative MODULE=ct_rf_vec RTL="$sim/standin/ct_rf_vec.sv" OUT=build/rfv_negative FORMAL_TB="$sim"
```

## 采样和定义位

- 详细拍次见[读写时序](rfv_timing.md)。`rfv_model.py` 按推进次数保存 D 级地址。E1 读 rs、mva、mvb、vca、vcb、vcq 和移动源，E2 读 rq 并写回移动结果，E3 读 ac1/ac2，E7 读 ru。停顿不移位，推进但不发射时插入空包，序号只在发射时加一。
- 首次复位前不比较。首次复位且停顿时可确定写冲突为零。以后的同步复位拍仍按沿前状态比较定义输出，沿后清流水并保留寄存器，下拍立即检查共享冲突为零。无使用者的字段或空级返回 `None`。未写片、同级重叠和含未知源的移动逐位传播定义掩码，其余片及高位补零继续比较。同级重叠时本拍写冲突未定义。
- 违规拍保留仍有定义的比较。写口非法或停顿期间改变写入时，忽略受影响的写冲突及可能接收 X 旁路的操作数。从违规后的下一拍到复位拍结束全部未定义，恢复后重新写入并读回。`undefined_causes` 和 `undefined_by_output` 分别按原因和端口统计。片段未定义可以与同一输出的部分比较并存。
- `rfv_stimulus.py` 先定向，后用 `SEED` 生成 5000 拍。随机部分独立选择有效读字段，在禁用 rs/ru、未发射、无效移动、无效写口时随机化无使用者的位。写口只能选表内的堆与级号，要求相应级有包，停顿时保持有效写到释放拍。X 高两位 mask 要求偶数编号，Q 只取 0001。ru 至多一片，mvb/vcb 至多两片，rq/vcq 为 Q 编号，其余读者至多四片。

## 规则和证据

- `RFV_ENV_WR` 检查写口、寄存器堆、级号、物理选择和包有效。`RFV_RD` 与 `RFV_RD_PACK` 按字段、物理片和合法选择逐项统计。所有已选片与高位补零都完成比较才计入打包点。刚改写的 rq、ac1、ac2、ru 取前拍写回和本拍实际读级的交集。
- `RFV_RD_SHARE` 在 E7 的 ru 与 E1 的 rs 同时有效且 rs 选 X 时取 rs 第一片，否则检查正常读。争用和 CM 不争用要求可区分的原值。`RFV_RD_IDLE` 绑定断言检查无使用者时不产生争用，在存储未变且有效地址不变时比较其他有效操作数。
- `RFV_WR` 检查逐片写回及后续读回。`RFV_GROUP` 按堆分组并整笔淘汰较老写入，零掩码仍参加分组。`RFV_CROSS` 对幸存者按物理片取最小级号，沿用原数据段偏移。`RFV_WB_CONFLICT` 只在推进且有非空片实际丢弃时置位。覆盖检查后续读回，遇覆盖写或复位停止跟踪。
- `RFV_VMOV` 按冻结的 DEC_VSEL 和 DEC_VMOV 枚举 wl、wh、x、q、am、bm 和 cm 的每个源、每个目的及同片数视图配对。Q 源补零、Q 目的截低 128 位。`RFV_BYP` 只考虑胜出的 X 片及接受旁路的 E1 读者，要求读者命中并能分辨新旧值。相邻移动还要核对第二次写回的目的读值。
- `PIPE_STEP`、`PIPE_CTL`、`PIPE_EMPTY` 通过停顿、连续推进、交替发射及排空后的读回检查。停顿不计空包，未发射的有效移动控制字在排空时也不能写入。`PIPE_ISS`、`PIPE_SEQ` 监测发射蕴含推进及发射序号。模块无 D 级包有效输入，不能从此接口证明上游确有包。
- `PIPE_WB`、`PIPE_RBW`、`PIPE_YOUNGEST` 核对停顿读旧值、同级读写、相邻包读回和两级或三级同目的裁决。`PIPE_OPND_HOLD` 绑定检查各读级的定义操作数。`RFV_RST`、`PIPE_RST` 核对满流水或停顿中的复位、三堆读回与 E1 移动取消。
- `PIPE_ENV_STEP` 由发射和序号检查覆盖。`PIPE_ENV_CTL` 检查有效读地址、宽度和移动视图，`PIPE_ENV_OPND` 检查有效写在停顿到释放期间的稳定性。接口不提供指令编码，不能从该接口证明整个指令包可译码。

## 排空写回与 CM 切片交叉检查

- `PIPE_WB.drain_x/q/cm` 分别检查口 0 的 E7 写回。先预写，再连续发射九拍。写回拍 t 推进但不发射，E1 的 rs 此时仍读到旧值。t+1 发射同一选择，t+2 的 rs 必须读到新值。Q 还检查 vcq。`PIPE_WB.q_stall_release` 额外要求先停顿，口 0 从停顿到释放保持不变，停顿拍的 rs、vcq 和 rq 均实际比较旧值。
- `PIPE_CTL.drain_x/q/cm` 还要求 t 拍的 D 级给出一条有效外观的移动，目的与写回相同，源值可由 vca 读出且与新旧值均不同。t+3 再查 rs，Q 也查 rq。若错误地发射该移动，E2 写回会在此时暴露。
- `RFV_WR.cm_{sparse,single}.p端口.E级号` 用 rs 读满四片，同时检查选中片和预写的保留片。写入掩码 0101 时，第 0、2 片分别取源段 0、1，随后掩码 0100 只把新源段 0 写进第 2 片。各源段使用不同确定值。`RFV_RD_PACK` 的同名子项还要求 mva 对应的紧凑排列和高位补零全部比较通过。两类检查覆盖口 0、1、6、7、8 的全部八种合法 CM 口与级号组合。
- `rfv_coverage_unit.py` 对 39 个交叉点逐项截去读回、移除比较记录，再用停顿数据变化、无效 D 控制、保留片破坏和补零错误检查计数是否拒绝误命中。随机记录不参与这些计数。

## 覆盖和负测输出

`rfv_coverage.py` 从定向段的 `Bench.records` 回放输入历史。首种子结果在 `OUT/sim/functional.json`，后续在 `OUT/sim/seed_<n>/functional.json`。`points` 是逐点命中数，`groups` 按规则汇总，`missing` 非空时仿真失败。随机记录只进入 `random_statistics`，包含输入摘要、逐口文件和级号、各读字段片数、写并发直方图及未用字段变化位数。

`ct_rf_vec_sva.sv` 用 `bind` 连接端口，`+sva=规则名` 可单选行为检查，结束时检查被选断言是否实际执行。`negative.py` 先编译并验证无错替身，然后独立执行指定错误。逐拍比较必须在目标规则和预期端口失败，行为断言必须在 `SCOREBOARD=0` 时报告唯一的目标规则。违规激励各运行两次，一次检查仍定义的输出和复位恢复，一次关闭逐拍比较确认监视器独立报错。明细在 `OUT/negative/negative.json` 和各子目录的 `run.log`。缺失、错因、编译错误和基准失败均返回非零。
