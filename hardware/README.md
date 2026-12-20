# OpenDLP 硬件文件

PCB 与 3D 结构集中存放在这里，软件仍位于根目录 `src/`。硬件设计不进入树莓派 SSH／OTA 安装包。

## 当前进度：未完成

本次保存树莓派 Zero 2 W 转接板的阶段性设计，不是可生产版本。

- 原理图、PCB 和工程配置仍在调整；已补入项目内 `Connector:USB_A` 符号，USB 接线、具体插座封装和供电路径待确认。
- 机械结构仍待更新；`mechanical/holder-v2-pcb-nuts.stl` 作为当前草稿快照保存，未确认与可编辑源文件及当前 PCB 一致。
- 下次继续核对接口、布线、安装孔、连接器避让和装配，再进行 ERC／DRC 与机械检查。既有制造输出未重新生成，不用于代表这次设计。

```text
hardware/
├── pcb/
│   ├── PCB-v1.kicad_pro       KiCad 工程入口
│   ├── PCB-v1.kicad_sch       原理图
│   ├── PCB-v1.kicad_pcb       PCB 布局与布线
│   ├── libs/                 项目符号库、封装、模型及来源清单
│   ├── board-assets/         元件 STEP 模型、标志与封装素材
│   ├── production/           已有制造输出，保留原文件名
│   ├── fp-lib-table / sym-lib-table
│   ├── fabrication-toolkit-options.json
│   └── README.upstream.md    原始说明，供来源追溯
└── mechanical/
    ├── holder.FCStd          FreeCAD 结构源文件
    └── holder-v2-pcb-nuts.stl 结构草稿快照，待更新与核对
```

## 打开方式

- [PCB 使用说明](pcb/README.md)：用 KiCad 打开 `PCB-v1.kicad_pro`。
- [3D 结构说明](mechanical/README.md)：用 FreeCAD 打开 `holder.FCStd`。
- [制造文件索引](pcb/production/README.md)：区分旧输出、v1.2 和 v2。

原理图与 PCB 文件头标记为 KiCad 10.0；FreeCAD 文件记录保存版本为 `1.1R20260928 (Git shallow)`。这是文件自身记录，不表示本次已在相应 GUI 中打开或完成设计检查。

## 整理记录

2026-12-19 将原 `PCB/` 移至 `hardware/pcb/`，原 `structure/` 移至 `hardware/mechanical/`。保留设计、工程配置、制造输出和素材的原始内容及内部相对位置，没有改电路、布线或几何。

自动备份、嵌套 `.history` 仓库、编辑器状态、封装缓存和插件本地数据库移至本机 `.local-archive/hardware-import-2026-12-19/`，不提交 Git。该目录的 `inventory.json` 记录全部 154 个原文件的旧位置、新位置、大小及 SHA-256，便于核对和恢复；没有删除文件。

正式目录保留 28 个原文件，另补用途说明。新增自动备份与缓存已列入根目录 `.gitignore`，但 `.FCStd` 源文件、制造 ZIP 和随附 STEP 模型可以正常纳入版本管理。

## 后续维护

保留原工程名称 `PCB-v1`，不因软件版本变化重命名硬件工程。制造文件名中的 v1.2／v2 不等于软件版本，也不证明与当前设计一致。更改电路后先完成设计检查，再导出新的制造文件；更改结构后再导出用于加工的模型。

PCB 符号和封装已本地化；三维模型仍有 3 个原始缺失文件，见 [依赖清单](pcb/libs/README.md)。依赖收集后二维导出验证通过，ERC／DRC 仍有设计问题待另行处理，不代表完成装配、尺寸或实机验收。
