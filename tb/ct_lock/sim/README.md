# ct_lock 动态验证

依据 [ct_lock 规格](../../../docs/spec/ct/ct_lock.md)、[端口和地址定义](../../../docs/spec/ct/yaml/ct_lock.yaml) 和[共同约定](../../../docs/spec/conventions.md)。动态验证覆盖 34 条规则，其中 4 条是环境假设。静态规则 `LOCK_REG_OUT` 交给综合和时序检查。

## 运行

在仓库根目录执行。真实设计使用默认 RTL，替身只需替换 `RTL`。

```sh
make sim MODULE=ct_lock
make sim MODULE=ct_lock RTL=tb/ct_lock/sim/standin/ct_lock.sv
make lint MODULE=ct_lock RTL=tb/ct_lock/sim/standin/ct_lock.sv
```

`SEED` 默认是 1234。每次仿真先执行定向序列，再用 `SEED`、`SEED ^ 0x67B9`、`SEED ^ 0xDA35` 各运行 1200 拍随机激励，最后故意违反环境假设。允许加 `WAVES=1` 和 `OUT=build/...`。默认结果在 `build/ct_lock/sim/functional.json`。

```sh
source scripts/env.sh
python -B tb/ct_lock/sim/negative.py --powerup-only
python -B tb/ct_lock/sim/negative.py
```

- `--powerup-only` 复用最近一次 `make sim` 生成的可执行文件，适用于真实设计或替身。自定义输出目录时给 Python 命令传同一个 `OUT`。并行度为 4，种子 N 从 1 到 60。每个进程带 `+verilator+rand+reset+2 +verilator+seed+N`，同时把 `SEED` 和 cocotb 随机种子设为 N，检查 `functional.json` 内的种子。每个进程的日志和结果分别保存在 `OUT/powerup/startup_N/`。
- 无参数时在 `OUT/negative/` 下重编替身，先检查无错误版本，再用同样的方式并行重放 16 个上电种子。基线通过后运行 34 个独立植错用例，每次只激活一个错误。每个子目录保留 `run.log`。SVA 植错必须得到指定的 SVA 致命错误，其他植错必须得到带指定规则名的逐拍比较失败。单纯的编译错误、非零退出码或其他规则报错都不能通过。
- 批量运行用 `DEFINES=CT_LOCK_FAULT_BANK=1` 启用运行时选择。独立复现可用下面的命令，预期仿真失败并报告 `LOCK_REL_BOUND`。编号用整数表示。

```sh
make sim MODULE=ct_lock RTL=tb/ct_lock/sim/standin/ct_lock.sv \
    DEFINES=CT_LOCK_FAULT=31 OUT=build/ct_lock/fault31
```

## 上电和无效输入

随机初始化也会改变顶层时钟的初值。普通 cocotb 赋值可能延迟到首轮求值之后，高电平初值会让绑定检查器在 0 ns 先采样一次随机输入。若此时复位有效，检查器会过早把输出视为有定义，否则可能记录虚假请求。测试入口用 `Immediate(0)` 在首次求值前拉低时钟，检查器显式初始化全部历史和计数器。首个计划上升沿之前要求计数为零，沿后确认只有请求操作检查触发一次。全程还核对 `LOCK_PEND` 的触发拍数和参考模型的有定义拍数。

定向和随机序列使用独立的随机数流产生无效载荷。`req=0` 时仍驱动全部 17 位字段，包含操作码 2、3。`cfg_req_i=0` 时仍驱动读写方向、完整地址和写数据，地址可越界。随机序列的复位拍和部分定向复位拍还随机化所有请求有效位。专门检查复位中保持和撤销的序列保留规定的值。

- `LOCK_GNT_EXCL.withdrawn_same_id` 从当前驱动字中逐口提取请求位和锁号，检查所有应答口都已撤销、锁号改成同一个新值。其余字段仍然随机。
- 定向序列还在空闲配置口和无效的请求口放置看似可执行的 release，随后读回目标锁，检查无效请求没有改变状态。

## 文件和检查方法

- [ct_lock_tb.sv](ct_lock_tb.sv) 把 8 个请求打包给 DUT，编号 0 在最低 18 位。额外输出只导出验证器计数。
- [ct_lock_sva.sv](ct_lock_sva.sv) 用 `bind` 接入 10 条端口断言。计数器用每条属性的同一触发条件累加。应答检查保留第一拍复位的历史，互斥检查使用上一拍的锁号。release 分别跟踪各口请求年龄、同锁直接写次数和已应答标志。
- [lock_model.py](lock_model.py) 从端口激励计算逐拍状态和 5 组输出。按候选到轮转起点的模 9 距离取最小值，用整数 `divmod` 同时得到模 64 结果和越界方向。[standin/ct_lock.sv](standin/ct_lock.sv) 采用逐锁顺序扫描、带符号整数求和和低位截取。
- [stimulus.py](stimulus.py) 生成定向、约束随机和违规序列。`examples` 用规格 §9 的逐拍常量交叉检查模型。随机激励偏向热点锁和边界值，保留未撤销请求的全部字段，配置访问保持到应答或复位。
- [test_ct_lock.py](test_ct_lock.py) 在上升沿前采样当拍所有有定义输出，在沿后核对断言和比较结果。首次复位拍及之前跳过比较。违规当拍仍比较，从下一拍至下一个复位拍跳过，随后恢复。环境监视器失败分支输出 `SVA ERROR` 并记录次数，测试每拍核对这些次数。正常通过时预期出现 21 条，包括请求保持 4 次、非法操作 2 次、配置保持 5 次和地址错误 10 次。
- [lock_coverage.py](lock_coverage.py) 从通过逐拍比较的定向记录重建请求、仲裁和配置事务。`directed` 包含 370 个具名覆盖点，边界运算要求读回锁值和两组状态，轮转指针用后继争用的实际胜者验证。`directed_assertions` 和 `assertions` 分别记录定向阶段和全程的触发次数。`random` 分种子报告争用、边界值、撤销、应答后保持、复位、直接写冲突、窗口推迟、空闲请求的非法操作码和空闲配置口的越界地址及读写方向。任一必测点、定向断言触发数或各种子的上述随机事件为零都会失败。
- [negative.py](negative.py) 管理随机上电复测和植错回归。多个规则可能产生相同的端口差异，读回失败会同时列出读规则和相关的先前操作。规则名用于定位，不能仅凭端口唯一推断内部故障。

## 规则对应

表中函数位于 `stimulus.py`，`a_` 开头的是绑定断言。所有有定义的输出还由参考模型逐拍检查。编号对应 `CT_LOCK_FAULT`。

| 规则 | 主要检查或序列 | 编号与植错 |
|---|---|---|
| `LOCK_ENV_HOLD` | `a_LOCK_ENV_HOLD`、`handshake`、`resets`、`illegal` | 分别改变 id、op、val、tag |
| `LOCK_ENV_OP` | `a_LOCK_ENV_OP`、`operations`、`illegal` | 非法编码 2 和 3 |
| `CFG_ENV_HOLD` | `a_CFG_ENV_HOLD`、`bounds`、`resets`、`illegal` | 等待或应答时撤销、改变控制或数据 |
| `CFG_ENV_ADDR` | `a_CFG_ENV_ADDR`、`config`、`registers`、`illegal` | 越界或未对齐 |
| `LOCK_OP_RESULT` | `operations` 两条路径的算术边界和读回 | 1 和为 126 时漏置溢出 |
| `LOCK_UPDATE` | `rotation` 六种非零起点操作后再争用、`directed` 空闲窗口读回 | 2 零增量未推进起点，33 空闲配置口静默执行窗口操作 |
| `LOCK_ONE_OP` | `bounds`、`rotation` | 3 窗口额外执行一次 |
| `LOCK_RR` | `rotation`、`bounds` | 4 固定从 0 开始 |
| `LOCK_PARALLEL` | `handshake` 并行执行和直接写旁路 | 5 八路并行时漏一路 |
| `LOCK_WR_PRIO` | `handshake` 写后重判、写后撤销 | 6 同锁写入时仍执行请求 |
| `LOCK_GNT` | `operations` 每口单独执行两种操作 | 7 漏掉口 5 的 acquire 应答 |
| `LOCK_ONCE` | `handshake` 保持和间隔一拍重发 | 8 长保持时再次 release |
| `LOCK_CANCEL` | `acquisition`、`handshake`、`directed` 无效请求 | 9 给撤销的等待请求应答，34 误执行无效请求口的 release |
| `LOCK_PEND` | `a_LOCK_PEND`、`handshake` | 10 完成后提前撤掉 pend |
| `LOCK_TAG` | `handshake` 随机排列全部标签并连续复用 | 11 标签 15 影响选择 |
| `LOCK_REG_RD` | `registers` 同拍更新三种寄存器 | 12 读到更新后的值 |
| `LOCK_REG_WR` | `operations`、`registers` | 13 高位影响锁值 |
| `LOCK_W1C` | `registers` 两组清除、冲突和逐次读回 | 14 清除覆盖同拍置位 |
| `LOCK_WIN_RD` | `acquisition`、`bounds` | 15 窗口失败后在应答拍重新执行 |
| `LOCK_WIN_WR` | `config`、`rotation` | 16 写窗口参加轮转 |
| `LOCK_RAZ_WI` | `registers` 58 个保留字地址的读写 | 17 最后一个保留字返回非零 |
| `LOCK_ERR` | `registers`、`operations` | 18 汇总遗漏下溢 |
| `LOCK_ACQ_NO_BLOCK` | `acquisition` 等待、重新满足、再读回 | 19 不满足的请求阻塞后续候选 |
| `LOCK_ACQ_NEG64` | `operations` 在 0 和 63 分别等待 18 拍及读窗口 | 20 错误接受 −64 |
| `LOCK_GNT_EXCL` | `a_LOCK_GNT_EXCL`、`handshake` | 21 同锁给两个普通口应答 |
| `LOCK_REL_BOUND` | `a_LOCK_REL_BOUND`、`bounds` | 22、31、32 分别漏掉等待 8、9、15 拍后的应答 |
| `LOCK_WIN_BOUND` | `a_LOCK_WIN_BOUND`、`bounds` | 23 第 9 拍不应答 |
| `LOCK_RST` | `resets` 带请求复位、逐锁读回和争用 | 24 复位后残留下溢 |
| `LOCK_RST_MID` | `resets` 应答重合、推迟中止和重新受理 | 25 第一个复位拍丢 grant |
| `LOCK_RST_FIRST` | `resets` 保持请求跨越复位 | 26 忽略复位后首拍 grant |
| `CFG_ACK` | `a_CFG_ACK`、`a_LOCK_WIN_BOUND`、`resets` | 27 应答重复 |
| `CFG_ONCE` | `config` 相同访问、不同访问、复位和空闲 | 28 成功窗口在应答拍重放 |
| `CFG_RDATA` | `a_CFG_RDATA`、`registers`、`resets` | 29 写应答时返回非零 |
| `CFG_RAZ_WI` | `registers` 每段未实现地址都读写 | 30 事件选择寄存器错误保存写入值 |

### 上限序列

`bounds` 先让口 0 胜出，把起点移到 1，再撤销一拍。八口同时请求，口 0 前面依次是口 1 至 7 和窗口，等待 8 拍。先插入一次直接写得到 9 拍。另一个 9 拍序列在原期限上直接写，验证当前拍写入也能推迟执行。连续在偶数拍写八次、奇数拍由七个其他口胜出，口 0 在第 15 拍执行。还检查了把最后一次写换成窗口胜出的情形。上述拍数从第 0 拍发起算到执行，应答再晚一拍，包含撤销或复位与应答重合的情形。

窗口上限单独从起点 0 开始，九个编号同时竞争，八个普通口先执行，窗口在第 8 拍胜出，第 9 拍应答。
