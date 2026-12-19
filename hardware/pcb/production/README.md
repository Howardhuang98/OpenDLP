# 制造文件索引

这里保留添加时已有的输出，不重新生成、不重命名，也不把任何一组自动认定为当前可下单版本。

| 分组 | ZIP | 配套表格 |
| --- | --- | --- |
| v2 | `v2.zip` | `v2_bom.csv`、`v2_positions.csv`、`v2_designators.csv` |
| v1.2 | `v1.2.zip` | `v1.2_bom.csv`、`v1.2_positions.csv`、`v1.2_designators.csv` |
| 旧输出／未标版本表格 | `elegoo-dlp-controller-v0-1.zip` | `bom.csv`、`positions.csv`、`designators.csv`；对应关系尚未核验 |

另有 `netlist.ipc`，未核验所属版本。表格一般用于物料、贴片位置及位号映射；文件是否符合具体制造商导入要求需在下单前检查。

当前插件配置中的归档名是 `v2`，仅代表输出命名设置，不证明 `v2.zip` 比当前 PCB 新，或已通过制造审核。下单前核对原理图、板文件、BOM、坐标、器件方向和版本对应关系。

原 `backups/` 已完整转移到本地归档；不要用备份文件名推断正式生产版本。
