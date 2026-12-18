# WISE DLP · v0.2

用于实验室的 Elegoo Mars 4 DLP 曝光控制程序。树莓派通过 GPIO、I²C 和 SPI 驱动投影模块，电脑或手机通过网页上传图案、设置参数和执行单次曝光。

当前版本：**v0.2** · 2026-12-19。版本号记录于 [VERSION](VERSION)，变更记录见 [CHANGELOG.md](CHANGELOG.md)。

## 当前工作区能做什么

v0.2 包含本机模拟、图案编辑器、手动尺寸标定、Wi-Fi 设置、SSH 部署工具和 GitHub OTA。旧 v0.1 标签保留。编辑器用法见 [图案编辑说明](docs/pattern-editor.md)。

| 功能 | 当前实现 |
| --- | --- |
| 图案 | 棋盘格、十字、网格、条纹、点阵、全白／全黑；支持导入 PNG、JPEG、BMP、TIFF、WebP、GIF，画布拖动移动／旋转／缩放 |
| 图像处理 | 2560 × 1440 灰度画布；缩放、旋转、翻转、反相、阈值与像素位置调整 |
| 编辑保护 | 允许越界，画布外内容不投影；修改后重新预览确认，校验预览／曝光像素一致 |
| 输出 | 像素坐标与显示参考网格；导出不含辅助线的最终 PNG |
| 尺寸标定 | 手动向导：准备 → 固定图案测量 → 独立复核 → 保存；毫米坐标与尺寸估计，不改变投影像素，无需相机 |
| 系统设置 | 默认曝光／PWM、预览选项、刷新间隔；热点／Wi-Fi 独立开关、默认网络、搜索 Wi-Fi 并填写密码连接（实机需一次性启用及新版热点服务） |
| 单次曝光 | 0.1–120 秒，按 60 帧/秒换算为整数帧 |
| LED 参数 | PWM 0–1023，默认 100；数值比例不等于实测光强 |
| 自检 | 检查启动、I²C 响应、SPI 接口打开、控制器复用及待机；不发送曝光命令 |
| 任务控制 | 曝光和自检互斥，支持停止请求及任务日志 |
| 网络 | 局域网访问；可选 `DLP-Control` 并发 Wi-Fi 热点 |
| 服务 | 网页服务与热点服务由 systemd 管理 |
| OTA | 设置页检查 GitHub 正式 Release，确认后更新应用；保留配置、失败尝试恢复。首次需 SSH 部署并启用，见 [OTA 说明](docs/ota.md) |

v0.2 仅控制投影曝光，不包含 Z 轴运动、切片、多层打印、曝光剂量标定或完整实验历史管理。

## 程序如何协作

```mermaid
flowchart TD
    UI["浏览器：control.html"] -->|"HTTP :80"| WEB["web_control.py<br/>参数校验、单任务调度、状态接口"]
    WEB -->|"预览"| PREVIEW["Pillow 灰度画布<br/>返回 PNG，不操作硬件"]
    WEB -->|"曝光子进程"| EXP["exposure_worker.py"]
    WEB -->|"自检子进程"| DIAG["check_startup.py"]
    WEB --> DATA["control_data/<br/>任务、图像、日志、自检结果"]
    EXP --> DRIVER["UV_projector/controller.py<br/>DLPC1438 驱动"]
    DIAG --> DRIVER
    DRIVER -->|"I²C 命令 / SPI 图像 / GPIO 状态"| DLP["DLPC1438 + FPGA + DLP 投影模块"]
    AP["network/dlp-hotspot.py"] -.->|"查询是否空闲"| WEB
    AP --> NM["NetworkManager<br/>维护 ap0 热点"]
```

网页服务负责接收请求；曝光和自检分别在独立进程中执行。两类任务共用一个任务槽位，不允许同时运行。热点程序只管理网络，它会先查询网页服务状态，再决定是否建立或调整热点。

启动顺序、曝光步骤、停止处理、接口和硬件信号详见 [程序流程说明](docs/architecture.md)。

## 目录

```text
.
├── README.md                  项目入口
├── VERSION                    当前版本 v0.2
├── CHANGELOG.md               版本变更
├── LICENSE                    保留原项目许可证和版权声明
├── deploy/
│   ├── README.md              依赖、安装、更新和回退
│   └── dlp-control.service    网页服务模板
├── docs/
│   ├── architecture.md        模块关系与执行流程
│   ├── web-control.md         网页使用说明
│   ├── concurrent-wifi.md     热点安装、使用和排查
│   └── sd-card-import.md      初始 SD 卡版本核对记录
└── src/
    ├── web_control.py         HTTP 服务入口
    ├── simulate_control.py    本机模拟入口（不连接硬件）
    ├── image_preview.py       两种服务共用的图像处理
    ├── control.html           中文网页
    ├── exposure_worker.py     单次曝光工作进程
    ├── check_startup.py       不曝光自检
    ├── UV_projector/          DLPC1438 驱动与图像转换
    ├── network/               热点脚本、服务、安装和撤销
    └── test_*.py              硬件逻辑模拟测试及跨平台模拟服务测试
```

`control_data/` 在程序运行时自动生成，不上传到 Git。PCB、外壳模型、旧照片及独立演示脚本已移出 v0.1 软件目录，可从整理前的提交 `d329979` 恢复。

## 使用入口

首次部署按 [安装与更新说明](deploy/README.md) 安装依赖、开启接口并启动服务。从 v0.1 升级需先通过 SSH 完成端口、热点服务及 OTA 基线迁移；不能只替换网页或直接使用 OTA。

使用 AI + SSH 部署时，从 [AI 部署交接](deploy/AI_DEPLOY.md) 开始：包含任务提示、校验打包、预检查、备份安装、验收与回退；不会自动曝光。

1. 连接树莓派所在局域网，或连接 `DLP-Control` 热点。
2. 在浏览器输入 `http://<树莓派IP>/`；使用热点时输入 `http://192.168.50.1/`。
3. 先运行“不曝光自检”，检查返回结果。
4. 选择测试图案或上传图片，编辑后确认“预览已更新”，再设置时间和 PWM。
5. 核对图案与参数、关闭 UV 遮光罩并确认后开始曝光；停止按钮用于发送停止请求。

详细操作和错误排查见 [网页使用说明](docs/web-control.md)。

顶部“投影”页用于图案编辑、预览与曝光；“设置”页集中管理尺寸标定、默认参数与 Wi-Fi。切页保留当前图案和草稿，顶部始终保留停止入口。设置用法、数据保存位置与网络限制见 [尺寸标定与系统设置](docs/calibration-settings.md)。模拟与实机标定独立保存，没有预填的实测标定。

## 开发与验证

### 没有树莓派时在本机预览

在项目根目录运行（需 Python 和 Pillow）：

```powershell
python src/simulate_control.py
```

浏览器打开 `http://127.0.0.1:8081/`。页面显示“模拟模式 · 未连接硬件”提示，支持真实图片预览、模拟自检、曝光倒计时、停止和日志；不会导入硬件驱动或写入真实任务文件。仅监听本机，关闭终端中的服务可按 `Ctrl+C`。详细说明见 [本机模拟预览](docs/local-preview.md)。

### 自动测试

模拟服务测试可直接在 Windows、Linux 或 macOS 执行：

```powershell
python -m unittest discover -s src -p test_simulate_control.py -v
python -m unittest discover -s src -p test_image_preview.py -v
```

完整运行环境为树莓派 Linux；无硬件自动测试可在安装 NumPy、Pillow 的 Linux 上执行：

```bash
cd src
python3 -m unittest -v test_controller_startup.py test_exposure_worker.py test_web_diagnostic.py
```

测试模拟硬件和工作进程，不发出实际曝光。Windows 可编辑代码并做语法检查，但原生环境缺少 `fcntl`、`signal.alarm` 等接口，不能直接完成整套测试。

2026-12-18 的归档检查确认原始 16 个程序相关文件与 SD 卡一致，关键依赖通过文件校验；Windows 测试结果为 10 项通过、8 项受平台接口限制而报错。v0.1 的整理保留运行逻辑，移除两个旧演示脚本并更新界面版本标识；仍需回实验室验证启动、热点、图像传输和实际曝光。

v0.2 的跨平台应用／网络／OTA、前端和部署测试可在电脑验证；实际树莓派更新、热点连续性和光输出尚待实验室验收。发布软件不代表完成实机验收。

## 当前限制

- 网页显示的任务耗时包含初始化和传图，不等于实际发光时长。
- 自检不验证 SPI 图像传输或光输出；“最近自检通过”不是实时硬件就绪状态。
- 热点启动依赖网页状态接口返回空闲；网页服务异常时热点可能无法建立。
- 热点默认无密码，网页没有账户登录功能；请求令牌不等于用户身份认证。
- 刷新页面、关闭浏览器或断开 Wi-Fi 不会主动停止曝光。
- `control_data/` 使用固定文件名，后续任务会覆盖前次任务及同类日志。

## 来源

底层驱动源自 openMLA 的 `elegoo-mars-4-dlp-controller`，在其基础上维护实验室网页控制、自检、曝光工作进程和热点功能。原始来源保留为 Git 远程 `origin`，本项目仓库使用远程 `github`。原作者版权及许可条款保留于 [LICENSE](LICENSE)。
