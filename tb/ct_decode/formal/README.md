# ct_decode 形式环境

本目录当前交付第一批模板与 `sys_o.err` 检查。编码表由 `gen_encoding_tables.py` 从冻结的 `docs/aie2-isa-spec/model/include/aie2/encoding_tables.hpp` 解析，生成 `generated_packet_tables.svh`。生成器要求解析出 78 个 `PacketEncoding`，并把包长以上的位加入模板掩码。当前不读取 RTL 内部信号。唯一环境假设是 `DEC_ENV_LEN`。

运行第一批检查可以使用：

```sh
python3 tb/ct_decode/formal/gen_encoding_tables.py
make lint MODULE=ct_decode RTL=tb/ct_decode/formal/standin/ct_decode.sv
make formal MODULE=ct_decode RTL=tb/ct_decode/formal/standin/ct_decode.sv
python3 tb/ct_decode/formal/negative.py
```

`run.sby` 有两个 `abc pdr` 无界任务。`dec_template` 检查已知 NOP 的模板覆盖、无模板必报错以及 NOP 清错。`dec_nop` 检查 8 个定义的硬件 NOP 的规范 idle 控制字段。它只检查 err/done/event、运算或单元 valid/op/mode 等规格有定义的字段，不约束 rd/agrd、payload 或未定义选择字段。两个证明任务和 cover 任务都带唯一的 `DEC_ENV_LEN` 假设。它读取 `pkt_i[3:0]` 的包长前缀，分别识别 16、32、48、64、80、96、112 和 128 位，并约束包长以上位全为 0。该假设不约束模板匹配、槽指令是否合法或任何输出。第一批的 `DEC_ERR_ALL` 只覆盖已知 NOP 的无错方向，任一匹配模板中槽编码的 Tier1、Tier2 或保留编码尚未接入，因此没有把匹配模板直接断言为无错。

`negative.py` 先验证干净替身，再验证 3 个植错。分别覆盖 NOP 输出污染、NOP 错误标志和无模板错误标志。其余植错宏保留在后续槽内容批次接入前不运行，避免用当前尚未实现的断言制造假证据。

cover 任务覆盖 8 种长度的合法模板和 16、32、48、64、80、96、112 位的无模板包。128 位即 16 B，按规范排除在无模板要求之外。逐槽参考模型、Tier1 内容和空闲单元的完整检查属于后续批次。当前报告见 `build/stage1_report.md`。

本次 NOP idle 修正只在本检出的 standin 上运行，未在真实 RTL 上执行。
