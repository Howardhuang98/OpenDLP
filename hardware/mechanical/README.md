# 3D 结构

源文件：[holder.FCStd](holder.FCStd)，使用 FreeCAD 打开。文件记录保存版本为 `1.1R20260928 (Git shallow)`。

可编辑工程为上述 `holder.FCStd`；另保存 [holder-v2-pcb-nuts.stl](holder-v2-pcb-nuts.stl) 作为阶段性结构草稿。该 STL 与源文件及当前 PCB 的一致性尚未确认，机械结构仍待更新，不作为已完成装配验证的加工文件。本次仅保存现有文件，没有重建或修改模型，也没有猜测加工尺寸。

如需打印或加工，先在 FreeCAD 中确认最终可见实体、单位、孔位和装配关系，再导出相应 STL／STEP。导出文件不能替代 `.FCStd` 源文件。

原文件从 `structure/holder.FCStd` 移入此处，SHA-256 与移动前一致。源文件现在不再被整目录忽略，可以纳入 Git；编辑器自动备份仍被忽略。硬件文件不随软件 OTA 安装到树莓派。
