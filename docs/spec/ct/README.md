# Compute Tile 模块 spec

本目录存放 `rtl/ct/` 下各模块的 spec。模块划分和相互连线见 [CT 微架构 §1](../../arch/ct-uarch.md#1-顶层框图与模块划分)，各 spec 共同的约定见 [conventions.md](../conventions.md)。

| 模块 | 文件 | 状态 | 内容 |
|---|---|---|---|
| `ct_lock` | [ct_lock.md](ct_lock.md)、[ct_lock.yaml](ct_lock.yaml) | 草案 | 16 把信号量锁：请求仲裁、应答、寄存器访问。IT 也使用这个模块 |
