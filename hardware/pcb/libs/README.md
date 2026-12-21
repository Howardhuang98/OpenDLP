# 项目内依赖

整理日期：2026-12-19；使用本机 KiCad 10.0.7。库表全部采用 `${KIPRJMOD}`，保留既有库昵称与封装分配，不要求原作者的电脑盘符或全局库配置。

## 已收集

### M3 安装孔

工程的 `MountingHole` 库优先于同名全局库，已从 KiCad 10.0.7 官方库补入 `MountingHole:MountingHole_3.2mm_M3`。它是直径 3.2 mm 的非金属化通孔，无接地焊盘。原有 M2.5 封装保留。

在 PCB 编辑器按 `A`，搜索 `MountingHole_3.2mm_M3`。若已打开的工程仍只显示 M2.5，保存设计后关闭并重新打开工程。通过原理图添加时，先放置 `Mechanical:MountingHole` 符号，再为它分配上述封装。

### 新增 USB-A 符号

项目的 `Connector` 库会覆盖同名全局库，原精简库不含 USB 接口。现已从本机 KiCad 10 官方库补入 `Connector:USB_A`，保留既有符号不变，使用上文所述 KiCad 库许可。该符号包含 1/VBUS、2/D−、3/D+、4/GND 和 5/Shield。

在本工程的原理图编辑器按 `A`，搜索 `USB_A`。若已有编辑器未刷新库，先保存自己的设计，再关闭并重新打开工程。这里只添加项目内符号，不放置器件、不修改电路或布线；默认封装留空，待实际 USB-A 母座采购型号确定后匹配，不能按外观选择通用焊盘。

以下为最初收集记录；新增 USB_A 后项目库共含 17 个基础符号。

| 内容 | 来源与处理 |
| --- | --- |
| 7 个符号库、16 个基础符号 | 从当前原理图的 `lib_symbols` 提取，保持当前项目版本；原理图内的实例变体不改 |
| 15 个 PCB 封装 | 用 KiCad 库导出器提取当前板内实际封装，归一化为库坐标；不从同名新库替换板内几何 |
| 个人 LCD 封装 | 从原理图已引用的 `Hao_personal_encap` 目录复制，保留内容 |
| Murata DC/DC 默认封装 | 从本机 KiCad 10 库复制，供符号默认封装引用解析 |
| 9 个 STEP 模型 | 从本机 KiCad 10 与已安装 JLCPCB 库复制，保持文件内容，改用项目路径 |

重复使用同一封装 ID 时，导出的库以首次板内实例为代表，其他板内实例没有修改。不要以“更新所有封装”操作覆盖实例级修改。旧 KiCad 8／9 变量对应的可用模型取自本机当前安装库，来源明确记录，未声称与旧安装版本逐字一致。

详细源引用、导出来源及 SHA-256 见 [dependencies.json](dependencies.json)。`lcd.kicad_sym` 为原先附带的库文件，原样保留；实际项目库表指向 `symbols/lcd.kicad_sym` 的原理图快照。

## 仍缺少的 3D 模型

二维原理图和 PCB 可以独立使用，但完整 3D 装配模型目前不能全部显示。下列文件原引用已存在于 PCB，本机 KiCad 库和相关个人库中未找到；没有创建假模型或改成相近器件。

| 器件 | 待补的项目相对路径 |
| --- | --- |
| J2 / Molex 12 pin | `3dmodels/kicad/Connector_Molex.3dshapes/Molex_Pico-Clasp_501331-1207_1x12-1MP_P1.00mm_Vertical.step` |
| J3 / Molex 8 pin | `3dmodels/kicad/Connector_Molex.3dshapes/Molex_Pico-Clasp_501331-0807_1x08-1MP_P1.00mm_Vertical.step` |
| U1 / TE FPC | `3dmodels/kicad/Connector_FFC-FPC.3dshapes/TE_1-1734839-2_1x12-1MP_P0.5mm_Horizontal.step` |

表内路径以本 `libs/` 目录为起点。取得原文件后放入对应位置，再运行完整依赖检查。`board-assets/` 中虽有两个 Molex 厂商 STEP，但尚未核对原点、方向与安装变换，不能只改文件名充当上述模型。

## 验证与恢复

根目录执行 `python hardware/pcb/tools/check_dependencies.py --2d-only` 检查符号、封装、局部路径和子原理图；去掉 `--2d-only` 则还要求所有模型存在。脚本只读取，不联网、不修改设计。

已在隔离目录导出网表和 PCB 图层，且逐个解析 16 个符号与 17 个封装。原理图与迁移前逐字相同；PCB 逆向替换模型路径和输出目录后与原文相同。

迁移前完整 PCB 副本在本机 `.local-archive/pcb-dependencies-2026-12-19/original/`。外部安装库与个人库没有被删除或移动，其他工程不受影响。`production/` 的既有制造文件未修改。

## 第三方来源与许可

- KiCad 官方库及由其派生的项目封装、符号保留 [KiCad 库许可](licenses/KiCad-library-license.md)。来源仓库为 `KiCad/kicad-symbols`、`KiCad/kicad-footprints`、`KiCad/kicad-packages3D`，当前上游维护于 KiCad 官方 GitLab libraries 组。
- `PCM_JLCPCB` 和 JLCPCB 模型来自已安装的 `CDFER/JLCPCB-Kicad-Library`，保留 [MIT 许可](licenses/JLCPCB-library-license.txt) 及模型中的原始头部。
- 个人封装、项目内修改及既有素材保留其原内容和来源，不声称为本次新设计。

本次变更为项目快照提取、路径本地化与依赖收集，不修改原始模型文件内容。第三方库合集遵循各自许可，不由项目根 LICENSE 自动替代。
