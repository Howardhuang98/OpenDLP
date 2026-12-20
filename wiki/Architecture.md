# 架构与开发

## 控制流程

```mermaid
flowchart TD
    UI[浏览器 control.html] --> WEB[web_control.py]
    WEB --> IMG[image_preview.py 图案渲染]
    WEB --> SETTINGS[app_settings.py 标定与默认值]
    WEB --> EXP[exposure_worker.py 曝光子进程]
    WEB --> REC[exposure_recording.py 录像任务]
    REC --> EXP
    REC --> CAM[camera_process / camera_worker 相机采集]
    REC --> HISTORY[exposure_history.py 图案配置与视频]
    WEB --> VISION[vision_alignment / vision_geometry 标定与照片校正]
    VISION --> CAM
    WEB --> DIAG[check_startup.py 自检子进程]
    EXP --> DRIVER[UV_projector 底层驱动]
    DIAG --> DRIVER
    DRIVER --> HW[DLP 模块]
    WEB --> NET[网络设置与 NetworkManager]
    WEB --> OTA[独立 OTA 用户服务]
    AP[系统热点服务] --> NET
    AP -. 空闲状态与网络偏好 .-> WEB
```

浏览器不直接操作 GPIO。曝光与自检共用任务槽，使用独立子进程。网络修改和更新维护与硬件任务协调，避免任务期间切换系统状态。

模拟路径为 `control.html → simulate_control.py → image_preview.py`，不导入硬件服务。前端与图像处理共用，任务与网络由模拟实现替代。

## 一次曝光

1. 后端生成最终预览并返回像素校验值。
2. 前端携带当前图案、参数和预览快照提交开始请求。
3. 后端检查令牌、参数、任务互斥及预览一致性，保存最终图案与任务配置。
4. 工作进程初始化控制器，经 SPI 传图，按整数帧执行曝光。
5. 工作进程清理接口、尝试停止与待机；网页读取结果及日志。

`exposure_history.py` 在启动进程前保存图案／配置，任务观察器更新结果；`machine_status.py` 只读采集系统指标，不调用投影驱动。

勾选录像后：取得相机首帧 → 前置录像 → 启动曝光子进程 → 从实际曝光结束计时后置录像 → FFmpeg 编码 → 保存 MP4。完整流程占用一个任务槽；停止请求会中止曝光并保存已取得片段。模拟使用同一录像归档流程，但图像和曝光由合成实现替代。

## 代码入口

| 文件／目录 | 职责 |
| --- | --- |
| `src/control.html` | 投影、设置、标定向导和交互 |
| `src/web_control.py` | HTTP API、校验、任务调度 |
| `src/image_preview.py` | 解码、灰度、几何变换、最终画布 |
| `src/calibration_workflow.py` | 标定几何、比例与复核 |
| `src/app_settings.py` | 设置校验和持久化 |
| `src/vision_alignment.py`、`vision_geometry.py` | 自动测光、径向校正、迭代精修、独立验证、工件对位与尺寸测量 |
| `src/camera_process.py`、`camera_worker.py` | 相机子进程与 Aravis 采集 |
| `src/exposure_matrix.py` | 布局与逐格参数校验、格号图、顺序曝光和归档 |
| `src/exposure_recording.py` | 前后录像、曝光时序、取消与 MP4 编码 |
| `src/exposure_history.py` | 图案、配置、结果与录像数据库 |
| `src/network_settings.py`、`network_preferences.py`、`wifi_provision.py` | 网络查询、偏好与凭据提交 |
| `src/network/` | 系统热点服务 |
| `src/ota_update.py` | Release 更新与事务恢复 |
| `src/UV_projector/` | GPIO、I²C、SPI 驱动 |
| `deploy/` | 打包、预检查、安装、验证、回退 |

详细 API、时序及 BCM 引脚映射见源码 `docs/architecture.md`。请求令牌用于请求校验，不是账户身份认证。

## 本机验证

准备 Python、Pillow、NumPy；视觉识别另需带 ArUco 的 OpenCV，录像测试需 FFmpeg/libx264，前端测试另需 Node.js。在根目录运行常用测试：

```powershell
python -m unittest discover -s src -p test_simulate_control.py -v
python -m unittest discover -s src -p test_image_preview.py -v
python -m unittest discover -s src -p test_vision_alignment.py -v
python -m unittest discover -s src -p test_exposure_recording.py -v
python -m unittest discover -s src -p test_ota_update.py -v
python -m unittest discover -s deploy -p test_deploy.py -v
node --test src/test_control_*.js
```

驱动测试依赖 Linux 专用接口；在 Linux 安装测试依赖后，于 `src/` 执行 `python3 -m unittest -v test_controller_startup.py test_exposure_worker.py`。这些测试使用模拟对象，不替代硬件验收。

界面、共享图像模块与服务需同版本部署，不能只上传 HTML。保留运行数据和原版权许可。维护文档见 [Wiki 维护](Wiki-Maintenance)。
