# OpenDLP · v0.4

用于实验室的 Elegoo Mars 4 DLP 网页控制程序。树莓派通过 GPIO、I²C 和 SPI 驱动投影模块，电脑或手机通过浏览器编辑图案、标定尺寸和执行单次曝光。

当前版本为 **v0.4**，新增三轮视觉标定、精确尺寸与位置输入，以及曝光前后录像。[下载 Release](https://github.com/Howardhuang98/OpenDLP/releases/tag/v0.4) · [更新记录](CHANGELOG.md)。支持本机模拟。此前 Pi Zero 2 W + Raspberry Pi OS Lite 64 位（Trixie）已实测网页自启动、图像传输和单次投影出光；本版新增视觉与录像流程尚待实机验收，详见[相机说明](docs/camera.md)。

项目现名 **OpenDLP**（原 WISE DLP），GitHub 仓库为 `Howardhuang98/OpenDLP`。v0.2 标签与附件保留原内容。服务名、安装／备份路径和 OTA 包协议保持不变。旧版 OTA 固定了原仓库路径，已安装设备需通过 SSH 部署当前源码以迁移更新源，不能依赖旧地址跳转。

## 从这里开始

当前工作区新增（未发布）：[曝光测试矩阵](docs/web-control.md#曝光测试矩阵未发布)、[迭代视觉标定与精度估算](docs/calibration-settings.md#迭代视觉标定未发布)、[视觉标定快速复核](docs/calibration-settings.md#视觉标定快速复核未发布)。

在线[中文 Wiki](https://github.com/Howardhuang98/OpenDLP/wiki)包含部署、图案编辑、标定、相机录像、网络和故障排查；源稿保存在 [wiki/](wiki/Home.md)，页面间链接由 GitHub Wiki 解析。发布与维护见 [Wiki 维护](wiki/Wiki-Maintenance.md)。

| 你现在要做什么 | 入口 |
| --- | --- |
| 只有电脑，先试界面 | 下方“本机预览”，或 [模拟模式说明](docs/local-preview.md) |
| 准备新卡、首次联网 | [烧录与首次登录](deploy/README.md#烧录系统) |
| 用 Mac 或 Windows 安装／升级 | [新手部署教程](deploy/README.md) |
| 曝光提示 GPIO busy | [检查 GPIO 7 与 SPI0 CS1](deploy/README.md#gpio-7-冲突) |
| 让 AI 通过 SSH 部署 | [AI 部署交接与可复制提示词](deploy/AI_DEPLOY.md) |
| 使用投影、编辑图案 | [网页使用说明](docs/web-control.md) · [图案编辑器](docs/pattern-editor.md) |
| 标定尺寸、视觉对位、录制曝光 | [标定与设置](docs/calibration-settings.md) · [工业相机](docs/camera.md) |
| 配置 Wi-Fi 和热点 | [网络设置](docs/calibration-settings.md#wi-fi) · [热点维护](docs/concurrent-wifi.md) |
| 从 GitHub 更新软件 | [OTA 启用、发布与恢复](docs/ota.md) |
| 查看 PCB 和 3D 结构 | [硬件文件与打开方式](hardware/README.md) |

## 本机预览

在项目根目录的终端执行，已有 Pillow 时跳过安装：

```powershell
python -m pip install Pillow
python src/simulate_control.py
```

打开 `http://127.0.0.1:8081/`；端口占用时使用 `python src/simulate_control.py --port 8082` 并访问对应端口。停止服务按 `Ctrl+C`，不要直接双击 HTML。

模拟模式不连接硬件，不修改电脑 Wi-Fi，也不执行真实 OTA。标定与历史保存在独立的 `src/simulation_data/`。演练视觉识别另需 NumPy 和带 ArUco 的 OpenCV；模拟录像另需 PATH 中可用的 FFmpeg/libx264，详见[完整模拟说明](docs/local-preview.md)。

## 部署到树莓派

首次安装从[新手部署教程](deploy/README.md)开始。标准接线要给 GPIO 7 留出 `SPI_RDY` 输入，只使用 GPIO 8 的 CS0。先备份启动配置，把接口和 SPI 缓冲区设好再重启。升级已有设备时保留原系统、账号和数据。

电脑上先按教程用 SSH 核对设备身份，再运行 `python3 deploy/stage.py 用户名@树莓派IP`（Windows 用 `python`）。脚本自动打包、上传、核对 SHA-256 并解压。登录树莓派后，在输出的 `bundle` 目录依次执行[检查、安装和验证](deploy/README.md#5-预检查)。

想让 AI 操作？先按教程确认 SSH 能登录，再复制其中的“交给 AI 帮你部署”文字；密码不要发到聊天里。已有旧版也走同一套安装流程，工具会备份旧程序并保留设置和历史记录。

先把网页打开，再按需要配置热点、网页 Wi-Fi 和在线更新。首次安装网页不会自动创建热点，也不会自动曝光或重启设备。系统权限、旧版迁移和恢复细节单独放在 [高级维护参考](deploy/ADVANCED.md)。

| 访问方式 | 浏览器地址 |
| --- | --- |
| 与树莓派处于同一局域网 | `http://<树莓派局域网IP>/` |
| 连接已配置的 `DLP-Control` 热点 | `http://192.168.50.1/` |
| 电脑本机模拟 | `http://127.0.0.1:8081/` |

实机默认 **80 端口**，不需要加 `:80`。电脑上的 `127.0.0.1` 只代表电脑自己，不是树莓派。热点默认无密码；HTTP 不加密且网页没有账户认证，只用于可信受控网络，不暴露到公网。

## 主要功能

| 功能 | v0.4 |
| --- | --- |
| 图案编辑 | 2560 × 1440 灰度画布；内置测试图案，导入 PNG、JPEG、BMP、TIFF、WebP、GIF |
| 变换 | 图标工具栏、宽高／中心偏移／旋转精确输入，px/mm 自动切换；拖动、方向键移动、缩放、翻转；画布外内容不投影 |
| 预览与输出 | 像素坐标、参考网格、最终 PNG 导出；编辑后重新确认预览，校验曝光图像与预览一致 |
| 尺寸标定 | 手动尺量向导或已知圆点板自动测量；保存后显示结果与重新标定入口，支持查看基向量 |
| 曝光 | 单次 0.1–120 秒，按 60 帧/秒换算整数帧；PWM 0–1023，默认 100 |
| 自检与任务 | 不曝光自检、单任务互斥、停止请求和日志 |
| 机器状态 | CPU、内存、CPU 温度、存储占用与运行时间，每 5 秒刷新 |
| [工业相机](docs/camera.md) | 设置页预览、单拍、手动曝光和增益；曝光录像默认前后各 5 秒，可从历史播放及下载 MP4 |
| [视觉对位](docs/camera.md#视觉对位) | 设置 → 标定：白纸 → ChArUco 棋盘去畸变 → 自动标定或手动选点 → 查看结果并保存；投影页拍摄静态工件底图并移动图案，视野可放大。有效区外仅提示，实机试验入口默认关闭 |
| 历史记录 | 自动保存最终图案、曝光／变换参数和标定快照；查看、下载与删除 |
| 设置 | 默认参数、热点／Wi-Fi 双开关、分别显示实际 IP 和访问地址、搜索与添加网络、选择默认 Wi-Fi |
| 更新 | GitHub 正式 Release 检查，确认后安装应用更新，保留运行配置并提供恢复机制 |

“投影”页处理图案、曝光与历史记录；“设置”分为曝光、标定、Wi-Fi、固件更新。切页保留草稿，刷新／关闭会丢失未保存内容。实际曝光前需现场核对图案、参数和 UV 防护；PWM 数值不等于实测光强。“固件更新”当前更新应用，不刷写 DLP/FPGA 固件。

### 历史记录与机器状态

投影页下方展开“历史记录”，查看缩略图、执行时间和结果；点击“查看”可下载原始 2560 × 1440 PNG 和 JSON 配置。每次曝光（包括标定投影）自动保存最终输出图案、秒数、帧数、PWM、图案变换及当时的标定，单纯预览和自检不入库。结果区分进行中、完成、停止、失败和服务重启后的结果未知；不自动删除旧记录。

实机历史保存在 `control_data/history.sqlite3`，CLI 模拟历史保存在 `src/simulation_data/history.sqlite3`，重启仍保留。勾选「保存曝光视频」后，录像默认覆盖曝光前后各 5 秒，可在「设置 → 曝光」调整。历史详情支持播放和下载 MP4。删除记录会同时删除图片、配置与录像，不能删除进行中的记录。部署与 OTA 保留整个 `control_data/`；手工备份数据库前先停止服务。新增历史功能不会自动补录以前被覆盖的任务。

设置页“机器状态”显示服务所在设备的实际数据：树莓派读自身状态，模拟服务读当前电脑状态。缺失的传感器显示 `—`；CPU 占用需要两个采样点，首次读取可能暂空。只在设置页可见时查询，每 5 秒刷新，不调用硬件驱动。

## 程序关系

```mermaid
flowchart TD
    UI["浏览器 control.html"] --> WEB["web_control.py · HTTP 80<br/>校验、状态、互斥调度"]
    WEB --> PREVIEW["image_preview.py<br/>预览与最终图像"]
    WEB --> DATA["control_data/<br/>标定、偏好、任务与日志"]
    WEB --> HISTORY["exposure_history.py<br/>图案与配置历史数据库"]
    WEB --> RECORD["exposure_recording.py<br/>前置录像 → 曝光 → 后置录像 → MP4"]
    RECORD --> EXP
    RECORD --> HISTORY
    RECORD --> CAMERA["camera_process.py / camera_worker.py<br/>Aravis 相机采集"]
    WEB --> VISION["vision_alignment.py / vision_geometry.py<br/>视觉标定与照片校正"]
    VISION --> CAMERA
    HISTORY --> DATA
    WEB --> METRICS["machine_status.py<br/>只读系统状态"]
    WEB --> EXP["exposure_worker.py<br/>曝光子进程"]
    WEB --> DIAG["check_startup.py<br/>自检子进程"]
    EXP --> DRIVER["UV_projector/<br/>GPIO / I²C / SPI"]
    DIAG --> DRIVER
    DRIVER --> DLP["DLP 投影模块"]
    WEB --> OTA["ota_update.py<br/>独立用户服务执行更新"]
    OTA --> RELEASE["固定 GitHub 仓库正式 Release"]
    AP["系统 dlp-hotspot.service"] -->|"空闲状态与网络偏好"| WEB
    AP --> NM["NetworkManager<br/>wlan0 客户端 + ap0 热点"]
```

曝光和自检共用任务槽位；OTA 维护期间禁止开始硬件任务和变更设置。热点管理与网页服务独立，但依赖网页状态决定何时调整网络。详细启动、停止与接口流程见 [程序流程说明](docs/architecture.md)。

```text
.
├── VERSION / CHANGELOG.md / LICENSE
├── hardware/
│   ├── pcb/                 KiCad 工程、库、素材与制造输出
│   └── mechanical/          FreeCAD 结构源文件
├── deploy/
│   ├── README.md             新手部署教程
│   ├── ADVANCED.md           系统配置、升级与恢复参考
│   ├── AI_DEPLOY.md          AI + SSH 操作边界与交接
│   ├── package.py           校验部署包
│   ├── wise_deploy.py       检查、安装、验证、回退
│   ├── prepare_release.py   OTA 发布附件生成
│   └── dlp-control.service  普通用户网页服务模板
├── docs/                    使用、标定、网络、OTA 与架构
│   └── archive/             历史来源核对记录
└── src/
    ├── web_control.py / simulate_control.py
    ├── control.html / image_preview.py
    ├── app_settings.py / calibration_workflow.py
    ├── network_settings.py / network_preferences.py / wifi_provision.py
    ├── ota_update.py / simulated_ota.py
    ├── camera_session.py / camera_process.py / camera_worker.py
    ├── camera_geometry.py / simulated_camera.py
    ├── vision_alignment.py / vision_geometry.py
    ├── exposure_recording.py
    ├── exposure_worker.py / check_startup.py
    ├── exposure_history.py / machine_status.py
    ├── UV_projector/        底层驱动
    ├── network/             系统热点组件
    └── test_*               Python 与前端测试
```

源码运行数据在 `src/control_data/`；正式部署后在 `~/dlp-test/control_data/`，不提交 Git。备份也留在设备本地，具体位置见部署教程。新添加的 PCB 和 3D 结构已整理到 [hardware/](hardware/README.md)；更早的硬件及演示素材仍可从提交 `d329979` 找回。原 SD 卡核对记录见 [归档说明](docs/archive/sd-card-import.md)。

测试源码和 `hardware/` 保留在仓库，但不进入 SSH／OTA 安装包。`.temp/` 用于本地构建和调试产物，不提交 Git；旧截图与试验包可清理，正式发布附件须与标签对应保存。硬件自动备份及本地缓存已转移到 `.local-archive/hardware-import-2026-12-19/`，原始归档仍保留且不提交 Git；不要将其当作无用文件删除。不要清理 `control_data/` 或 `simulation_data/` 来腾出空间，它们可能包含标定及用户设置。

## 开发与测试

本机应用测试需 Python、NumPy 和 Pillow；视觉测试另需带 ArUco 的 OpenCV，录像编码测试需 FFmpeg/libx264，前端测试另需 Node.js。在项目根目录执行：

```powershell
python -m unittest discover -s src -p test_camera.py -v
python -m unittest discover -s src -p test_vision_alignment.py -v
python -m unittest discover -s src -p test_exposure_recording.py -v
python -m unittest discover -s src -p test_simulate_control.py -v
python -m unittest discover -s src -p test_image_preview.py -v
python -m unittest discover -s src -p test_ota_update.py -v
python -m unittest discover -s src -p test_web_diagnostic.py -v
python -m unittest discover -s deploy -p test_deploy.py -v
node --test src/test_control_*.js
```

Linux 专用驱动测试使用模拟硬件，不实际曝光；在安装依赖的 Linux 环境执行：

```bash
cd src
python3 -m unittest -v test_controller_startup.py test_exposure_worker.py
```

完整的自动化回归可在支持上述依赖的 macOS 或 Linux 上运行 `python3 -m unittest discover -s src`、`python3 -m unittest discover -s deploy` 和 `node --test src/test_*.js`。Windows 缺少 `fcntl`、`signal.alarm` 等 Linux 接口，不能直接运行全部驱动测试。

## 边界与安全

- 视觉对位校正的是工件照片，由用户手动移动图案；没有自动识别装夹变化、自动启动工件曝光或测量曝光剂量。本版不包含 Z 轴、切片或多层打印。
- 自检不验证 SPI 图像传输和实际光输出；HTTP 健康检查更不代表硬件安全。
- 任务耗时包括初始化与传图，不等于发光时长。浏览器关闭、刷新或断网不会主动停止曝光。
- 手动尺寸标定只建立 X/Y 比例，不修正畸变；更换光路或曝光平面后需重新标定。
- 请求令牌不是账户认证；能访问控制台的人可能操作设备、网络和已启用的更新功能。
- 热点依赖无线硬件并发能力，网络切换可能断线；保持有线或本地恢复入口。
- 运行日志并非完整实验历史，固定文件可能被后续任务覆盖。

本次单机出光记录不涵盖曝光时间精度、剂量、关光保护、热点并发、OTA 回退或断电恢复。以上项目需单独验收。

## 来源

底层驱动源自 openMLA 的 `elegoo-mars-4-dlp-controller`。本项目在其基础上维护实验室控制界面、曝光、自检、网络和更新功能。原作者版权和许可条款保留于 [LICENSE](LICENSE)。Git 远程 `origin` 为上游，`github` 为本项目发布仓库；发布时不要推送到上游。
