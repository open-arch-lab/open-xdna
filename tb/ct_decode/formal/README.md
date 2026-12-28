# ct_decode 形式验证

检查器由 `bind` 接到端口。模块是组合逻辑，D 级当拍取 `pkt_i`，当拍比较输出，没有时钟、复位、历史值或停顿。唯一支持的参数为 `TIER2=0`。

## 运行

在仓库根目录使用替身运行以下命令。检查实际实现时，前两条 make 命令去掉 `RTL=...`。植错始终使用替身。

```sh
ulimit -v 12582912
export FORMAL_JOBS=1
d=tb/ct_decode/formal
make lint MODULE=ct_decode RTL="$d/standin/ct_decode.sv"
make formal MODULE=ct_decode RTL="$d/standin/ct_decode.sv"
make check-negative MODULE=ct_decode SIM_TB="$d" RTL="$d/standin/ct_decode.sv"
```

可用 `TASKS="dec_template dec_ldb_fields"` 选择任务。每项超时 60 秒。所有证明用 `abc pdr` 无界检查当拍关系。三个覆盖任务用 `smtbmc --nomem boolector`，深度 1，最早在第 0 步命中。覆盖仅说明存在见证。

## 输入边界

所有任务仅保留 `DEC_ENV_LEN`。由最低四位决定有效长度，超过包长的位为零。

| 低位前缀 | 0001 | 1001 | x101 | 0011 | 1011 | 0111 | 1111 | xxx0 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 包长，位 | 16 | 32 | 48 | 64 | 80 | 96 | 112 | 128 |

包内填充、模板是否匹配、寄存器是否合法、无关位和全部输出均不作假设。按规格 §7，报错时只检查错误位。

## 替身实现与证明范围

`standin/ct_decode.sv` 在包拆槽后按 §4.2 和 §4.4 生成 Tier1 端口。各槽使用同拍输入，槽之间的事件可以同时置位。实现范围包括以下内容。

- ALU 算术、条件选择、访锁、控制流和系统指令，MV 与 LNG 的寄存器、分段立即数、延迟搬运及向量搬运。例如 `pkt_i=0x10011c19` 的 ALU 槽为 `0x238`，输出 `CT_ALU_ABS`，编码为 25。
- 三条访存通道、AGU 和标量、向量读地址。SP 栈帧偏移采用负区间编码，指针更新采用有符号立即数。TM 仅驱动 TM 与地址控制，不置数据访存事件。子字存储在 LDA 槽。
- 流和级联操作、延迟与旁路控制、分支事件和包级事件汇总。未使用单元按 §4.2 空闲，报错时按 §7 只依赖错误位。

下文的端口证明仍限于全包与六槽报错、全空包空闲控制及 B 通道字段。替身能输出其余五槽的控制字，但这些字段没有独立的形式断言。重生成只替换 `BEGIN GENERATED PACKETS` 与 `END GENERATED PACKETS` 之间的模板拆槽代码。

## 端口证明

| 任务 | 端口断言 | 范围 |
|---|---|---|
| `dec_template` | `DEC_TEMPLATE_NOP` | 手册 §4.5 的八个独立 NOP 包均拆为空槽。所有匹配且全空的包均满足 `sys_o.err=0` |
| 同上 | `DEC_NO_TEMPLATE` | 无模板匹配时 `sys_o.err=1` |
| 同上 | `DEC_ERR_ALL`、`DEC_ERR_ALL_REJECT` | 任一匹配模板的全部槽合法则清错，至少一个槽非法则报错。包括组合包、非空 vec、nop=1 及多错 |
| `dec_nop` | `DEC_SLOT_NOP` | 全空有效包的 §4.2 空闲控制。读地址、数据及未定义选择位自由 |
| `dec_{lda,ldb,st,alu,mv,lng}_err` | 六条 `DEC_<槽>_ERR` | 五种 I32 独立槽包与 I48_LNG，错误位与该槽 Tier1 成员关系互为反值 |
| `dec_ldb_fields` | `DEC_LDB_FIELDS` | 有效包 B 通道的 AGU 模式、使用的 p、m、立即数及 agrd 一致性，加载操作和向量目的。I32_LDB 另外比较整个事件向量 |

`ldb` 不加载时，`ls_o[1]` 只比较 `op=CT_LS_NONE`，包括 `0x0161`。加载时检查 `st=0`、`op`、`vdst.file/idx/mask`。`sdst` 始终自由。I32_LDB 的 `iev_o` 在加载时仅第 7 位为 1，其他操作全零。组合包的事件可以来自其他槽，未对它们做全包事件译码。§5.2 的指针立即数按有符号拼接再缩放，普通 PADDB 用 `{x[12:7],x[4:2]} × 4`，SP 用 `{x[15:7],x[4:2]} × 32`。VLDB 的变址和后增分别取有符号 3 位和 4 位乘以 32。

检查器对 lda、st、alu、mv、lng 只判定 Tier1 成员关系，不生成这五槽的控制字段表、字段断言或字段任务。未检查非全空包中所有未使用单元的 idle，也未按子类区分 Tier2 与保留编码。两者都要报错。

## 参考模型自检

下列断言检查手册模型本身，不作为 DUT 端口证明计数。

| 任务 | 自检断言 | 数量 | 方法 |
|---|---|---:|---|
| `dec_template` | `DEC_SLOT_I*` | 78 | 按手册位序把拆出的槽与常量重新拼包，检查未出现的槽为各自的 NOP |
| 同上 | `DEC_SLOT_UNIQUE` | 1 | 模板命中向量至多一位为 1 |
| 六个独立槽 ERR 任务 | `DEC_<槽>_UNIQUE` | 6 | 原始指令命中向量至多一位为 1 |

每行独立计算固定位和全部受限操作数的合取，再对命中向量归约。无首匹配、优先级或重叠剔除。生成器在写表前检查原始满足集合。ldb 遍历全部 16 位取值，另四个短槽对每行的全部自由位赋值逐个检查合法操作数及重复占用。lng 的 6 行共 15 对，每对都在公共固定位上矛盾，即 `((v1 ^ v2) & m1 & m2) != 0`，因此 42 位空间的所有自由位赋值及其任意操作数子集都不相交。

- 访存标量允许 lr，mova 改为允许 lc，MS 两者都不允许。MOVX 的 6 位目的只允许 R 和 lc，写 CR 的独立形式限制为 0 到 11。
- MV 和 MOVXM 使用 7 位寄存器域，含 P、S、CR、SR 及专用寄存器，CORE_ID 仅可作源。延迟传送只允许 0 到 5 的编码。VMOV 分开检查 256、512、1024 位的源与目的，包括 W 的重排索引。
- 三维限制为 d0 到 d3。区分 ag_all、ag_nospill、ag_no_imm 以及三槽独立指针格式。保留锁号的无关位、MS 的两种 1x、指针格式的 x 位。某个候选寄存器非法时仍检查所有其他行。

## 可达性和植错

- `dec_cover` 共 39 点。含八种长度的合法包、七种长度无模板、六槽逐一合法非空与非法、全空、B 通道空闲、填充单错、八槽逐一单错和组合多错。128 位两种模板由第 27 位区分，必有一个匹配。
- `dec_split_cover` 共 78 点。每种模板各一个合法包，其中除 vec 与 nop 外的所有显式槽同时非空。
- `dec_ldb_cover` 见证独立 B 通道加载。
- `negative.py` 使用公共 `faults.py` 先证明干净替身，再对 15 个植错按原断言名要求真实反例。两个正对照分别改变超出包长的行为和空闲 B 通道的未定义字段，均须通过。反例保存在 `build/negative_ct_decode/`。

## 文件和重生成

`checks.sv` 包含端口契约，`run.sby` 选择上述证明与覆盖。替身 `standin/ct_decode.sv` 按固定位段直接提取槽，用独立的手写谓词判断成员。检查器使用模板掩码、按偏移分组的取槽函数和指令命中向量。二者共用手册的模板布局来源，生成结果不构成对手册转录的外部独立审计。

`gen_encoding_tables.py` 读取指令集手册 310c841 版 §3.3，生成 `generated_packet_tables.svh` 和替身的拆槽段。`gen_ldb_tables.py`、`gen_slot_tables.py` 按手册 §§2、4、5、6、8 生成 `generated_ldb_tables.svh` 与 `generated_slot_tables.svh`。运行 lint、证明和植错只需随附文件。重生成时将 `ISA_MANUAL` 设为手册目录。

```sh
python3 -I "$d/gen_encoding_tables.py" "$ISA_MANUAL/02_vliw_encoding_and_pipeline.md"
python3 -I "$d/gen_ldb_tables.py"
python3 -I "$d/gen_slot_tables.py"
```
