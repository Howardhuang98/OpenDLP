# 本机模拟预览

没有树莓派和 DLP 时，可以在 Windows、Linux 或 macOS 上测试同一份 `control.html`。模拟服务只监听 `127.0.0.1`，不访问 SD 卡、GPIO、I²C、SPI，不导入硬件服务，不启动硬件工作进程。

## 启动

在项目根目录打开终端，已有 Pillow 时直接启动：

```powershell
python src/simulate_control.py
```

浏览器输入 `http://127.0.0.1:8081/`。如提示缺少 `PIL`，先安装项目已有的图像依赖：

```powershell
python -m pip install Pillow
```

停止服务：在启动它的终端按 `Ctrl+C`。如果 8081 已被其他程序使用，可指定其他端口：

```powershell
python src/simulate_control.py --port 8082
```

此时访问 `http://127.0.0.1:8082/`。顶部“投影”和“设置”切换页面，也可直接打开 `/#projection` 或 `/#settings`。切页保留图案和草稿，刷新会重置未保存内容。不要直接双击 HTML；图片预览和状态接口需要模拟服务。真实树莓派服务仍使用 `web_control.py` 和端口 80，两个入口没有自动切换或降级关系。

## 可以测试什么

1. 确认黄色“本机模拟模式”提示及标题中的 `[模拟]`。
2. 查看内置图案或上传图片；测试缩放、旋转、翻转、反相、二值化、像素偏移及自动裁剪，详见 [图案编辑器](pattern-editor.md)。
3. 点击“运行模拟自检”，约 2 秒后显示模拟结果。所有通过项仅为演示，不证明硬件正常。
4. 确认新预览已生成，设置 0.1–120 秒、PWM 0–1023；勾选模拟确认后开始模拟曝光。
5. 观察模拟初始化 → 传图 → 曝光倒计时 → 清理 → 完成；运行中参数锁定，不能并发自检。
6. 点击“停止模拟任务”，取消当前自检或曝光；展开运行日志查看说明。

图片由两种服务共用的 `image_preview.py` 处理。模拟初始化 1 秒、传图 0.7 秒、清理 0.5 秒；这些固定时间只是 UI 演示，不是设备性能估计。曝光按 `round(seconds × 60) / 60` 计时；每秒刷新一次页面状态，因此短任务的某些阶段可能不会显示。

当前任务状态和日志在内存中，重启后清空；CLI 启动的曝光历史（含可选录像）保存在 `src/simulation_data/history.sqlite3`。模拟不创建或覆盖实机 `control_data/`。所有浏览器标签页共用一个模拟任务。刷新或关闭标签页不会重置服务器计时。

## 视觉标定与录像演练

视觉识别需要 NumPy 和带 ArUco 的 OpenCV。在独立 Python 环境中，缺少依赖时执行：

```powershell
python -m pip install numpy opencv-contrib-python-headless
```

已有 `cv2.aruco` 时不要再混装其他 OpenCV 包。进入「设置 → 标定 → 视觉对位」，按白纸准备、三轮自动标定、结果保存操作；模拟每轮停留 5 秒并显示进度。保存后，在投影工具栏点相机，使用合成工件照片练习拖动、方向键、视野放大和精确输入。毫米尺寸自动测量另需已知间距圆点板；模拟器使用合成板。

录像演练还需要 PATH 中可用的 FFmpeg（含 libx264），可用 `ffmpeg -version` 和 `ffmpeg -encoders` 检查。在曝光设置中调整前后录像时长，投影页勾选「保存曝光视频」，执行模拟曝光。完成后在历史详情播放或下载真实编码的 MP4；内容是合成帧，不访问电脑摄像头。

视觉结果保存在 `src/simulation_data/vision.json`。同一模拟数据目录不要同时启动多个服务；不同端口不会隔离数据。测试用 `make_server()` 默认使用内存历史，与 CLI 持久化行为不同。

## 测试与边界

尺寸标定和默认参数独立保存在 `src/simulation_data/settings.json`，重启仍保留，不会自动同步为实机测量值。Wi-Fi 面板只提供虚拟网络，连接状态不持久化、不访问电脑无线网卡。详见 [尺寸标定与系统设置](calibration-settings.md)。

```powershell
python -m unittest discover -s src -p test_simulate_control.py -v
```

测试覆盖图案预览、上传居中、非法图片与参数、帧数换算、各阶段及完成、停止、互斥、请求令牌和模拟标识。不需要 Linux 专用接口或硬件模拟库。

模拟服务不能验证真实驱动初始化、I²C/SPI 通信、光输出、关光、图像投影、热点或真实设备时序。需要回到实验室另外验收。页面外观的修改由两个入口共用；修改 HTML 后刷新浏览器，修改 Python 后重启服务并刷新。
