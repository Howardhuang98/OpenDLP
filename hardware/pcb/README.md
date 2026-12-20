# PCB 工程

入口：[PCB-v1.kicad_pro](PCB-v1.kicad_pro)。原理图与 PCB 文件头记录 KiCad 10.0；原始说明中的 KiCad 7.0 是历史信息，不是当前文件格式。

## 文件用途

| 文件／目录 | 用途 |
| --- | --- |
| [PCB-v1.kicad_sch](PCB-v1.kicad_sch) | 原理图 |
| [PCB-v1.kicad_pcb](PCB-v1.kicad_pcb) | PCB 布局、布线及板内封装 |
| `libs/symbols/` | 7 个项目符号库：16 个原理图快照符号，加官方 `Connector:USB_A`，共 17 个符号 |
| `libs/footprints/` | 17 个所需封装，覆盖 PCB、原理图及符号默认值 |
| `libs/3dmodels/` | 已收集的 9 个 STEP 模型；还有 3 个原始缺失模型待补齐 |
| [libs/README.md](libs/README.md) | 依赖来源、缺失清单与校验方式 |
| `board-assets/` | 随附 STEP 模型、`openmla-logo.kicad_mod` 与标志图片 |
| [production/README.md](production/README.md) | 已有制造输出索引 |
| `fabrication-toolkit-options.json` | 制造插件配置，当前归档名称为 `v2` |
| [README.upstream.md](README.upstream.md) | 原始英文说明，完整保留供来源追溯 |

所有源文件、素材及生产文件保留原名和相对位置。原英文说明引用的 PDF 和 `media/` 图片未随这次文件提供；其中价格、器件表和验收描述属于历史内容，不能代替当前原理图和 BOM。

## 换电脑使用

复制整个 `hardware/pcb/`，安装兼容 KiCad 10 的程序后打开工程。项目库表及模型引用均使用 `${KIPRJMOD}`，不需要原来的 H 盘、个人全局库表或 JLCPCB 插件。输出路径改为 `production/generated/`，原有制造文件不覆盖。

已用独立临时目录、空用户配置以及不存在的全局库路径验证：7 个符号库可解析导出，17 个封装可载入，原理图网表与 PCB 图层可导出。二维设计依赖已齐全；**3D 装配预览尚缺 3 个原先就不存在的连接器模型**，完整检查会明确失败，不以近似模型冒充。

```powershell
python hardware/pcb/tools/check_dependencies.py --2d-only
python hardware/pcb/tools/check_dependencies.py
```

以上在项目根目录运行。第一条检查二维依赖；第二条还检查所有模型，目前会列出缺少的 3 个 STEP 文件。

原理图未修改，PCB 只改模型路径和输出目录，走线、网络、坐标和焊盘保持不变。U1 原理图指定个人 LCD 封装，而 PCB 指定 TE 翻转封装，两份均保留，没有自动同步。ERC／DRC 检查仍报告已有设计问题（例如未连接项、悬空走线、U1 不一致），依赖整理不是电气或生产验收。

## 本地文件

整理时已有的自动备份、`.history` 历史仓库、`*.kicad_prl`、`fp-info-cache`、`libs/lcd.bak` 和 `jlcpcb/project.db` 已移入本地归档，原内容保留。插件数据库可能含历史映射，若需要恢复，应先关闭相应编辑器，按归档清单恢复到新 PCB 目录的对应相对路径，不覆盖新生成的状态。

原作者说明与标志素材均保留。项目许可见 [LICENSE](../../LICENSE)，本次收集的第三方库另保留在 `libs/licenses/` 中的许可及来源说明，不替换成项目许可。
