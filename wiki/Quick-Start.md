# 本机预览

适用于只有电脑、暂时没有树莓派和 DLP 的情况。

## 启动

准备 Python，在项目根目录执行：

```powershell
python -m pip install Pillow
python src/simulate_control.py
```

打开 `http://127.0.0.1:8081/`。端口被占用时：

```powershell
python src/simulate_control.py --port 8082
```

改用 `http://127.0.0.1:8082/`。终端按 `Ctrl+C` 停止。不要直接双击 HTML，预览需要后端服务。

## 建议试用顺序

1. 在“投影”选一个内置图案，再试导入图片。
2. 用移动、旋转、缩放工具拖动，检查松开后生成的最终预览。
3. 运行模拟自检，设置时间与 PWM，然后执行一次模拟曝光。
4. 在“设置”走一遍手动标定，试用网络双开关与虚拟 Wi-Fi。

模拟不会驱动光源或修改电脑网络，Wi-Fi 和 OTA 是演示。模拟标定不等于实机标定。

## 文件与重启

标定、默认参数保存在 `src/simulation_data/settings.json`。虚拟网络和任务日志随模拟服务重启清空；多个标签页共用一个服务任务。

**本地待发布功能**：CLI 模拟曝光历史保存在 `src/simulation_data/history.sqlite3`，重启保留。同一数据目录不要同时运行多个模拟服务，不同端口不隔离数据库。机器状态读取运行模拟服务的电脑，而非树莓派。

修改 HTML 后刷新浏览器；修改 Python 后停止并重新启动服务，再刷新浏览器。

下一步：[投影与图案](Projection) · [部署到树莓派](Deployment)
