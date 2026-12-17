# DLP Control · v0.1

用于实验室的 Elegoo Mars 4 DLP 曝光控制程序。树莓派通过 GPIO、I²C 和 SPI 驱动投影模块，电脑或手机通过网页上传图案、设置参数和执行单次曝光。

当前版本：**v0.1** · 2026-12-18。版本号记录于 [VERSION](VERSION)，变更记录见 [CHANGELOG.md](CHANGELOG.md)。

## v0.1 能做什么

| 功能 | 当前实现 |
| --- | --- |
| 图案 | 内置棋盘格与十字；支持上传 PNG、JPEG、BMP |
| 图像处理 | 2560 × 1440 灰度画布，小图居中，不自动缩放 |
| 单次曝光 | 0.1–120 秒，按 60 帧/秒换算为整数帧 |
| LED 参数 | PWM 0–1023，默认 100；数值比例不等于实测光强 |
| 自检 | 检查启动、I²C 响应、SPI 接口打开、控制器复用及待机；不发送曝光命令 |
| 任务控制 | 曝光和自检互斥，支持停止请求及任务日志 |
| 网络 | 局域网访问；可选 `DLP-Control` 并发 Wi-Fi 热点 |
| 服务 | 网页服务与热点服务由 systemd 管理 |

v0.1 仅控制投影曝光，不包含 Z 轴运动、切片、多层打印、曝光剂量标定或完整实验历史管理。

## 程序如何协作

```mermaid
flowchart TD
    UI["浏览器：control.html"] -->|"HTTP :8080"| WEB["web_control.py<br/>参数校验、单任务调度、状态接口"]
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
├── VERSION                    当前版本 v0.1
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
    ├── control.html           中文网页
    ├── exposure_worker.py     单次曝光工作进程
    ├── check_startup.py       不曝光自检
    ├── UV_projector/          DLPC1438 驱动与图像转换
    ├── network/               热点脚本、服务、安装和撤销
    └── test_*.py              三组无硬件回归测试
```

`control_data/` 在程序运行时自动生成，不上传到 Git。PCB、外壳模型、旧照片及独立演示脚本已移出 v0.1 软件目录，可从整理前的提交 `d329979` 恢复。

## 使用入口

首次部署按 [安装与更新说明](deploy/README.md) 安装依赖、开启接口并启动服务。

1. 连接树莓派所在局域网，或连接 `DLP-Control` 热点。
2. 在浏览器输入 `http://<树莓派IP>:8080/`；使用热点时输入 `http://192.168.50.1:8080/`。
3. 先运行“不曝光自检”，检查返回结果。
4. 选择测试图案或上传图片，预览并设置时间和 PWM。
5. 关闭 UV 遮光罩并确认后开始曝光；停止按钮用于发送停止请求。

详细操作和错误排查见 [网页使用说明](docs/web-control.md)。

## 开发与验证

完整运行环境为树莓派 Linux；无硬件自动测试可在安装 NumPy、Pillow 的 Linux 上执行：

```bash
cd src
python3 -m unittest -v test_controller_startup.py test_exposure_worker.py test_web_diagnostic.py
```

测试模拟硬件和工作进程，不发出实际曝光。Windows 可编辑代码并做语法检查，但原生环境缺少 `fcntl`、`signal.alarm` 等接口，不能直接完成整套测试。

2026-12-18 的归档检查确认原始 16 个程序相关文件与 SD 卡一致，关键依赖通过文件校验；Windows 测试结果为 10 项通过、8 项受平台接口限制而报错。v0.1 的整理保留运行逻辑，移除两个旧演示脚本并更新界面版本标识；仍需回实验室验证启动、热点、图像传输和实际曝光。

## 当前限制

- 网页显示的任务耗时包含初始化和传图，不等于实际发光时长。
- 自检不验证 SPI 图像传输或光输出；“最近自检通过”不是实时硬件就绪状态。
- 热点启动依赖网页状态接口返回空闲；网页服务异常时热点可能无法建立。
- 热点默认无密码，网页没有账户登录功能；请求令牌不等于用户身份认证。
- 刷新页面、关闭浏览器或断开 Wi-Fi 不会主动停止曝光。
- `control_data/` 使用固定文件名，后续任务会覆盖前次任务及同类日志。

## 来源

底层驱动源自 openMLA 的 `elegoo-mars-4-dlp-controller`，在其基础上维护实验室网页控制、自检、曝光工作进程和热点功能。原始来源保留为 Git 远程 `origin`，本项目仓库使用远程 `github`。原作者版权及许可条款保留于 [LICENSE](LICENSE)。
