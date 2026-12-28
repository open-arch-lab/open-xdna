# ct_rf_vec 端口形式验证

五项默认无界证明检查 `rs` 的普通读取、`mva` 的 x 旁路以及两个冲突输出。五项默认覆盖给出特定场景的可达见证。另有五项深度 6 的有界检查，需单独指定。

## 文件与运行

- `checks.sv` 通过 `bind` 接收模块端口，保存读者、写回和移动的参考历史，并给出假设和断言。`model.sv` 提供选择器合法性、写口分组、片重叠和片在数据总线中的序号。
- `cover.sv` 独立记录端口事件序列。`run.sby` 分组选择属性与引擎，覆盖模式移除断言，保留原环境假设。
- `standin/ct_rf_vec.sv` 提供独立的寄存器堆、裁决、全部读口和移动流水。`negative.py` 选择替身错误并检查具名反例。两者只用于自检。

在已安装工具的检出根目录执行下列替身自检。每次调用使用独立目录。省略 `TASKS` 运行默认集合，`COVER=0` 只保留默认无界证明。

```sh
source scripts/env.sh
ulimit -v 12582912
export MODULE=ct_rf_vec RTL=tb/ct_rf_vec/formal/standin/ct_rf_vec.sv
export JOBS=1 FORMAL_JOBS=1
unset TASKS COVER
sby --dumpdefaults tb/ct_rf_vec/formal/run.sby
sby --dumptasks tb/ct_rf_vec/formal/run.sby

run_vec_formal() {
    local out
    mkdir -p build
    out=$(mktemp -d build/ct_rf_vec.XXXXXXXX) || return
    mkdir -p "$out/tmp"
    TMPDIR="$PWD/$out/tmp" make -C . -o tools-ready -j1 MODULE="$MODULE" RTL="$RTL" \
        JOBS=1 FORMAL_JOBS=1 OUT="$out" SIM_TB=tb/ct_rf_vec/formal "$@"
}

run_vec_formal lint
run_vec_formal formal
run_vec_formal formal COVER=0
run_vec_formal formal TASKS=prove_rs_x_bmc
run_vec_formal formal TASKS=cover_pipe
run_vec_formal check-negative
```

每项由独立 SBY 进程执行。查看输出目录的 `formal/run_<任务>/logfile.txt` 获取状态和墙钟时间，`engine_0/` 保存求解日志和见证。`check-negative` 的结果位于输出目录下独立的 `rfv_negative_*` 子目录。

## 证明和有界排错

| 默认无界 | 有界排错 | 具名断言 | 输出 | 数量 |
| --- | --- | --- | --- | ---: |
| `prove_control` | `prove_control_bmc` | `RFV_RST`、`RFV_RD_SHARE`、`RFV_WB_CONFLICT` | `rd_conflict_o`、`wb_conflict_o` | 3 |
| `prove_rs_q` | `prove_rs_q_bmc` | `RFV_RD_RS_Q` | `op_o.rs` | 128 |
| `prove_rs_x` | `prove_rs_x_bmc` | `RFV_RD_RS` | `op_o.rs` | 256 |
| `prove_rs_cm` | `prove_rs_cm_bmc` | `RFV_RD_RS_CM` | `op_o.rs` | 256 |
| `prove_byp` | `prove_byp_bmc` | `RFV_BYP` | `op_o.mva` | 256 |

无界证明使用 ABC PDR。数据任务的 `-l` 抵消 SBY 自动加入的同一开关，`-g -f` 调整泛化和触发器排序。无界任务要求 ABC 报告 `Property proved.` 且 SBY 返回 PASS。控制组逐一证明三个输出，数据组另核对归纳不变式校验成功。BMC 使用 ABC bmc3，旁路组选择 Glucose。深度 6 只能检查前六步，不能观察到 E7 和 E1 同时争用的正例。ABC 反例由 Bitwuzla 回放。控制 BMC 时限 600 秒，其他任务均为 1500 秒，单项墙钟验收线分别为 200 秒和 500 秒。

### 任意目标及数据历史

寄存器号、切片号和选位集合都是无初值、自保持的形式变量。选位集合可以只选其中任意一位，也可选多位。各位分别生成原始断言。ABC 在合入环境约束后用 `&iso` 归并同构输出，q 形成一类 128 位，x 和 cm 的低、高 128 位分开，区分从 q 移动时的有效数据和补零。

- x 编号 0 至 11，物理行 0 至 5，每行容纳一对偶、奇编号。每个 x 的切片为 0 或 1，片内位为 0 至 255。选择器第 2、3 片映射到相邻奇编号 x。每个 x 覆盖位 0 至 511。
- cm 编号 0 至 8，物理行 6 至 14，每行四片，片号 0 至 3，片内位 0 至 255，合计覆盖位 0 至 1023。
- q 独立四行，编号 0 至 3，掩码 0001，位号 0 至 127。

`RFV_RD` 根据包在 D 级的选择器确定读取内容。发射且推进才产生有效 E1 读者，推进未发射时注入空包，停顿保持。选中片在总线中的位置按原掩码中较低选中片的个数计算。`PIPE_RBW` 比较时钟沿之前的参考值。上电未写过的部分没有确定数据，第一次复位前不比较。

`RFV_WR`、`RFV_GROUP` 和 `RFV_CROSS` 通过后续读口检查。使能写入先按组保留级号最小者，再按物理片独立裁决。组内落败会丢掉整笔，跨组仅丢重叠片。x 和 cm 的空掩码仍参与组内裁决，丢弃空掩码自身不计丢片。同级同片并列胜出时只撤销受影响片的已知标记。已定义时，`wb_conflict_o` 当且仅当推进且确有丢片。

`RFV_VMOV` 在 E1 读源，E2 以级号 2 写回。源和目的都可随包改变，参考历史保留所有可能成为后续移动源的物理片。每 128 位独立记录已知性。q 源只复制低 128 位且高 128 位已知为零，q 目的只取低 128 位。未知数据不改变裁决资格。接受旁路的 E1 移动源和 `mva` 只从最终保留、同一 x 片且带旁路标记的写者接收新值。旁路不受 `step` 门控。停顿不提交写入。

`RFV_RD_SHARE` 比较 E7 有效 `ru_en` 与 E1 有效 `rs_en` 选择 x 时的冲突。同步低有效复位首拍仍按复位前的在途包比较有定义的组合输出。复位沿清除在途读者和移动，保留已写数据及已知标记。前拍复位时 `RFV_RST` 检查本拍 `rd_conflict_o` 为零，包括单拍复位后立即释放。

### 环境假设

复位历史有效且本拍不复位时，`PIPE_ENV_STEP` 要求发射必推进。`PIPE_ENV_CTL` 约束发射且使用的 rs，`RFV_ENV_VMOV` 只约束发射且有效的移动源和目的。未使用的控制字段自由。按模块规范 §2.2 和 §3，`RFV_ENV_WR` 只在写使能有效时限制对应写口的文件、级号、编号和掩码。x 选到下一个寄存器时起始编号必须为偶数。q 掩码必须为 0001。未假设无冲突、源已写、旁路关闭或移动无效。另有 x、cm 的目标编号范围约束。

## 可达性

覆盖使用 SMTBMC 和 Bitwuzla。每个场景从实际复位沿开始，连续记录相关端口事件。数据见证用每个选中片的低四位区分旧内容、落败数据与获胜数据，q 补零还观察高半片。特定地址和数值仅用于产生见证。步号从 0 开始，时钟沿上的 cover 在下一步报告，首次复位在步骤 0，步骤 1 写入并发射，步骤 2 观察 E1，所以最早在步骤 3 命中。

| 默认任务 | 深度 | 点数 | 场景与最早步号 |
| --- | ---: | ---: | --- |
| `cover_env` | 5 | 20 | 17 种写口、文件和级号组合，另有 cm 第 1 至 3 片各自单写，均为 3 |
| `cover_read` | 7 | 11 | x 单片和双片、q、cm 四片、停顿读旧值为 3，同拍写前读和连续两拍停顿为 4，空包后读为 5，恢复写回后读为 6 |
| `cover_arb` | 8 | 21 | 冲突输出为 3，双写、三写最年轻者和空掩码为 4，两组 M、不同目的回读、E2 移动争用为 5，向量 M 不同目的双地址回读为 6 |
| `cover_byp` | 8 | 15 | 接受、拒绝、无旁路标记、整笔与部分丢弃为 3，连续停顿与 E2 移动转发为 4，移动转发停顿为 5，连续两次移动后读回为 6 |
| `cover_pipe` | 17 | 9 | 跨复位保留为 5，E1 移动被清除为 6，E7 与 E1 争用、cm 不争用及满流水停顿为 9，再停一拍和复位释放为 10，停顿后复位释放为 11，连续 11 个空包后读回为 15 |

覆盖结果只说明存在满足相应条件的轨迹。端口断言的无界结论由各自的证明任务给出。

## 自检和分工

负测先检查无错替身，再分别打开单一错误。共享与复位检查到深度 10，写冲突到深度 4，数据到深度 6。数据负测选取原具名断言的片内第 0 位，寄存器及切片仍可任意选择。写入、组内整笔丢弃、跨组部分保留、写前读取、移动、共享、冲突、复位和旁路错误都必须产生对应的原断言失败、YW 见证和 VCD 波形。非法输入检查在复位后施加指定违规，要求求解器报告假设不可满足，并在最小冲突集合中指出预期命名假设。

`ru`、`rq`、`mvb`、`vca`、`vcb`、`vcq`、`ac1`、`ac2` 的读值、全部切片排列和 `vmov` 的全部源目的组合由仿真检查。`RFV_COMB` 的结构路径由综合检查负责。
