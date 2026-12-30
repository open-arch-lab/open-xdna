# `ct_ctrl` 形式验证

## 运行

```sh
make lint MODULE=ct_ctrl RTL=tb/ct_ctrl/formal/standin/ct_ctrl.sv
make formal MODULE=ct_ctrl RTL=tb/ct_ctrl/formal/standin/ct_ctrl.sv
make points MODULE=ct_ctrl SIDE=formal
make check-negative MODULE=ct_ctrl RTL=tb/ct_ctrl/formal/standin/ct_ctrl.sv SIM_TB=tb/ct_ctrl/formal
```

接真实 RTL 时省略 `RTL` 参数。`checks.sv` 从端口和端口历史重建参考状态，`decode_control.sv` 从指令包提取控制槽。`tasks.py` 配置 PDR 和覆盖任务。`standin/ct_ctrl.sv` 提供可综合替身，`negative.py` 启用单个错误宏并检查反例中的断言名称。

## 采样与证明

| 时机 | 采样和校验 |
|---|---|
| D 级有效 | 约束包长、补零、控制译码，以及等待期间包的保持 |
| D 级发射 | 记录包地址、包长、控制字和事件，供 E1 及后续级使用 |
| E1 连续两拍未推进 | 约束操作数和有效 ZOL 写口保持 |
| E1 推进 | 计算转移条件、目标、循环写入、循环递减和事件 |
| E1 写 ZOL 后一拍 | 从当时的 E1 和 ZOL 构造再下一拍的重新取指命令 |
| 配置受理 | 保存当前读值和访问类型，下一拍检查应答及读数据 |

默认任务对 42 个断言做 PDR 无界证明。控制、事件、写回、命令数据和配置分别运行。重新取指的地址和循环计数跟踪任意一位，循环计数的预期结果从这一位及其借位得到。故障回归对 42 个独立宏逐个执行有界检查，每个宏应在 21 步内击中对应断言，其中两例分别破坏重新取指地址和循环计数的最高位。普通转移的 `jump` 和 ZOL 重新取指的 `flush+jump` 有不同的触发条件。关闭取指、译码和操作数假设的独立复核可用以下命令运行。

```sh
make formal MODULE=ct_ctrl RTL=tb/ct_ctrl/formal/standin/ct_ctrl.sv \
    TASKS='command_without_env cover_refetch_without_env'
```

译码约束精确检查已建模的转移、停机和指令事件。其余指令类别和部分非法编码采用抽象约束，事件覆盖另外用相应的机器编码作为样本。取指的包序列和外部事务完成时序也采用端口级抽象。组合路径由结构和时序检查处理。

默认任务 `cover_assertion_enables` 在原环境假设下直接覆盖各断言的使能信号，搜索范围为 20 步。PDR 仍做无界证明，证明任务也显式提供相同的深度供可达性检查使用。复位后要经历启动和发射才会触发这些规则。无故障替身的 `CTRL_ZOL_REFETCH_COMMAND` 和 `CTRL_ZOL_REFETCH_TARGET` 最早在第 12 步生效，`CTRL_ZOL_REFETCH_PC`、`CTRL_ZOL_REFETCH_LC` 和 `CTRL_LINK_HOLD` 在第 13 步，`CTRL_DRAIN` 在第 14 步。

## 覆盖

325 个覆盖标签对应 spec 清单中 84 个可达的测试点。写口覆盖枚举三个口所有非空且目的互异的 33 种分配。配置覆盖逐字段读回，遍历各未实现段的写后读，并对具有保留位的寄存器写全 1 后读回。调试快照定向执行两个空操作并暂停，再依次读完 11 个寄存器。软复位重启通过在复位前后发射相同地址和内容的六个包验证，重启后检查停机。链接早到指已经进入 E4、但在其他停顿解除前收到链接地址。`CT_BR_ALWAYS` 没有不成立的情况。

以首次 tile 复位为第 0 拍，以下是覆盖判定的最早时序基准。SBY 对这些立即 `cover` 报告的 `step` 比采样拍编号大 1。需要连续多拍、后续停顿或重复访问的标签，在对应基准上再加所需拍数。

| 情形 | 最早采样拍 |
|---|---:|
| 复位后定义的状态和首个配置请求 | 1 |
| 首次配置应答、首末有效地址的应答 | 2 |
| 无空闲拍的写后读应答 | 4 |
| 最早 RUN、首次启动 `flush`、首次发射 | 5、6、8 |
| 循环寄存器在 E1 的首次推进和写回 | 9、10 |
| 首包为空操作时，后续转移的 E1 判定、命令和调用进入 E4 | 10、11、13 |
| 五个延迟槽均发射后，目标地址包离开 E1 所产生的事件 | 17 |
| 首包译码错误、首包含 `done`，无停顿且事务均已完成时的停机 | 21、25 |
| 定向调试快照读完全部寄存器 | 33 |
| 六包程序软复位后重新运行并停机 | 43 |

### 不可达测试点

- `CFG_ACK_2` 要求多拍等待。`CTRL_CFG_LAT` 固定在受理后一拍应答。
- `CFG_ACK_3` 要求在仍等待应答的拍复位。受理之后的第一个复位拍已经是应答拍。这种应答与撤请求的重合由 `CFG_ENV_HOLD_2` 和 `CFG_RDATA_3` 覆盖。

无故障任务的状态和覆盖波形位于 `build/ct_ctrl/formal/`。故障反例位于 `build/ct_ctrl/negative_formal/`，对应目录中的 `engine_0/trace.yw` 和 VCD 可用于复查触发拍及判定拍。
