# 程序流程

本文描述当前源码实际执行的流程。系统由网页服务、每次任务的工作进程、底层驱动和可选热点服务组成。

## 1. 模块职责

| 模块 | 输入 | 输出／职责 |
| --- | --- | --- |
| `control.html` | 图案、曝光时间、PWM、操作按钮 | 请求接口；每秒查询状态；显示预览、自检和日志 |
| `web_control.py` | HTTP 请求 | 参数校验、图像处理、任务互斥、启动／停止子进程 |
| `simulate_control.py` | 本机 HTTP 请求 | 独立模拟服务；内存计时、模拟状态及日志，不导入硬件服务 |
| `image_preview.py` | 图像数据 | 硬件服务与模拟服务共用的灰度画布、内置图案和居中处理 |
| `calibration_workflow.py` | 固定像素几何、人工毫米观测、验证阈值 | 生成目标坐标、计算 X/Y 比例和验证误差；无硬件／相机依赖 |
| `exposure_matrix.py` | 单格图形、排版与逐格参数 | 生成格号图、校验计划、按 PWM 分组执行并归档 |
| `matrix_projection.py` | 格号图与组内截止时间 | 预检传图、同时点亮、按截止时间切换双缓冲 |
| `exposure_worker.py` | `control_data/job.json` | 初始化、传图、有限帧曝光和资源清理 |
| `exposure_recording.py` | 录像选项、相机帧、曝光进程 | 前后录像、实际曝光时序、取消、FFmpeg 编码及入库 |
| `exposure_history.py` | 最终图案、配置、状态、可选 MP4 | SQLite 历史，读取／下载／删除 |
| `vision_alignment.py`、`vision_geometry.py` | 相机照片、ChArUco 棋盘／方块／十字、手动选点 | 平面映射、独立验证、照片校正、圆点板尺寸测量 |
| `camera_process.py`、`camera_worker.py` | 相机采集请求 | 隔离 Aravis 子进程，采集原始帧或返回灰度小图 |
| `check_startup.py` | 可选 `--result` 输出路径 | 启动、复用、待机检查；写入结构化结果 |
| `UV_projector/controller.py` | I²C／SPI 对象与图像数组 | DLPC1438 模式、LED 参数、FPGA 缓冲和状态信号 |
| `UV_projector/img_convert.py` | 文件路径 | 底层文件图像接口使用的转换函数；保留供驱动调用 |
| `network/dlp-hotspot.py` | 无线信道、网页空闲状态 | 通过 NetworkManager 维护虚拟接口 `ap0` |

网页不直接操作 GPIO。任务工作进程使用底层驱动，热点服务不调用投影驱动。

手动标定由网页四步向导组织，独立预览 `source=calibration`，不改变图案编辑器状态。`image_preview.py` 生成两组固定十字中心距图案，预览与曝光沿用同一渲染及哈希校验；用户明确确认后才通过原任务接口投影。`app_settings.py` 保存原始观测和可选 `workflow` 记录，通过 `calibration_workflow.py` 重新验证，响应附带派生误差报告。旧标定无流程记录仍可读取，标记为未经向导复核。

自动视觉标定默认先用一次棋盘投影调整相机曝光和增益。随后用 ChArUco 棋盘估计工作面径向畸变，去畸变后用方块拟合透视、用独立十字验证。可继续精修，也可选择手动对应点流程。保存后 `vision.json` 包含径向系数、透视映射和有效区。工件单拍后校正为 DLP 平面底图，用户手动定位图案。尺寸自动测量另外使用已知间距圆点板，不把透视映射当作毫米标定。详见[相机文档](camera.md)。

录像任务预留相同任务槽：相机首帧 → 前置录像 → 曝光子进程 → 实际曝光结束后计时 → 后置录像 → FFmpeg 编码 → 历史入库。期间不允许其他硬件任务、设置变更或删除当前记录。取消会终止曝光并保存已有片段，采集失败会中止曝光。模拟路径使用合成相机帧与模拟曝光，仍会调用本机 FFmpeg 编码。

本机开发走独立路径：`control.html → simulate_control.py → image_preview.py / 内存计时状态`，监听 `127.0.0.1:8081`，没有到驱动、工作进程、热点或 `control_data/` 的调用路径。模拟接口沿用同名 HTTP 路径，状态增加 `simulation=true` 和曝光 `remaining` 秒数；页面依据服务注入的模式标识显示明确的模拟文案。详见 [本机模拟预览](local-preview.md)。以下硬件流程不适用于模拟模式。

## 2. 开机与网络

```mermaid
flowchart TD
    BOOT["树莓派开机"] --> USER["用户 systemd<br/>需为运行用户启用 linger"]
    USER --> SERVICE["dlp-control.service"]
    SERVICE --> WEB["启动 web_control.py<br/>独占文件锁，监听 0.0.0.0:80"]
    BOOT --> NM["NetworkManager"]
    NM --> AP["dlp-hotspot.service<br/>启动 dlp-hotspot.py"]
    AP --> POLL["约每 10 秒读取 wlan0 信道和 ap0 状态"]
    POLL --> IDLE{"需要调整热点且<br/>网页返回 active=false？"}
    WEB -.->|"GET /api/status"| IDLE
    IDLE -->|"是"| CONNECT["建立或更新 ap0<br/>DLP-Control / 192.168.50.1"]
    IDLE -->|"否，或接口不可访问"| POLL
    CONNECT --> POLL
```

两个服务没有直接的 systemd 启动顺序依赖：网页服务属于用户实例，热点服务属于系统实例。热点脚本通过 HTTP 查询进行运行时协调。无法读取网页状态时 `control_status()` 返回 None 并暂缓网络变更，因此网页未启动可能导致热点也无法建立。

热点使用与 `wlan0` 相同的信道；无已知信道时首次回退到信道 6。已建立热点的情况下，没有新信道信息时沿用脚本记住的信道。原 Wi-Fi 配置由 NetworkManager 保留。

## 3. 图案预览

`POST /api/preview` 通过共享 `image_preview.render_image()` 处理内置图案或上传图片，应用编辑参数后放到 2560 × 1440 灰度画布，返回 PNG 和 `X-Image-Meta` 元数据头。默认原尺寸居中、不自动缩放；可手动选择适配、缩放、旋转、翻转、反相、二值化及像素偏移。允许越界并自动只输出画布内部分，不修改源图；内存上限仍适用。此接口只做内存图像处理，不启动工作进程或操作光源。

新编辑请求通过 SHA256 检查提交图案与预览像素是否一致；真实服务把编辑元数据写入 `job.json`。详细处理顺序和边界见 [图案编辑器](pattern-editor.md)。底层工作进程仍读取最终 `pattern.png`，不重复应用变换。

矩阵使用 `POST /api/matrix/preview` 生成整组预览和 schema 3 计划摘要。`POST /api/matrix/start` 重新核对布局、逐格参数、尺寸比例和可选工件照片凭据。按 PWM 首次出现顺序分组，同组各格同时开始，同一截止帧只换图一次。总时长为各组最大帧数之和，最多 36,000 帧；分组及截止时间纳入计划哈希。

服务与曝光子进程各持有一张 8 位格号图，按需生成剩余格掩膜，上传后释放主机像素数组，不缓存所有阶段图。每组启动一次工作进程，有限曝光帧数取该组最大值。曝光前测量初始图和第一次熄灭图的传输耗时，后者留在备用缓冲区；各阶段传图尺寸相同，不重复预传所有阶段图。以 PRINT_ACTIVE 的首次高电平观测作为主机时间基准，用单调时钟按截止时间切换 FPGA 双缓冲；截止后超过两帧的主机迟到、信号提前结束或未结束都使任务失败。两帧是软件异常判断容差，不是实测曝光精度保证，实际视频帧同步仍需硬件验证。

子进程在阶段变化时原子更新 `control_data/matrix-progress.json`，以批次 ID 和组号隔离旧状态。页面恢复组内已熄灭格数和剩余计划曝光秒数；准备时间不计入有效曝光。历史按 PWM 组保存初始掩膜、完整逐格计划和组执行状态。停止或失败后取消后续组。

网页限制上传文件为 8 MB，服务限制 JSON 请求体为 12 MB；上传图像通过 Base64 放入 JSON。

## 4. 单次曝光

```mermaid
sequenceDiagram
    participant UI as 浏览器
    participant WEB as web_control.py
    participant WORK as exposure_worker.py
    participant HW as DLPC1438 / FPGA
    UI->>WEB: POST /api/start：图像、seconds、pwm
    WEB->>WEB: 验证令牌、参数、当前无任务
    WEB->>WEB: 保存 pattern.png 和 job.json
    WEB->>WORK: 启动独立进程，日志重定向到 exposure.log
    WEB-->>UI: 返回任务状态
    WORK->>HW: 打开 I²C / SPI，初始化或复用控制器
    WORK->>HW: 设置 PWM，进入 EXTERNALPRINT
    WORK->>HW: SPI 发送图像到缓冲区，交换缓冲区
    WORK->>HW: 按 round(seconds × 60) 帧启动曝光
    WORK->>HW: 轮询 PRINT_ACTIVE
    loop 浏览器每秒查询
        UI->>WEB: GET /api/status
        WEB-->>UI: 进程状态、任务耗时、日志
    end
    WORK->>HW: 尝试停止曝光、待机、拉低 PROJ_ON
    WORK->>WORK: 关闭接口、清理 GPIO 并退出
```

图片存盘后由工作进程转为 `uint8` 数组，转置为驱动使用的 `(width, height)` 顺序。当前参数为 I²C 总线 1、SPI 总线 0 / 设备 0、SPI 模式 3、请求时钟 125 MHz；实际稳定传输能力需要实机验证。

`PRINT_ACTIVE` 至少被观察到一次才会记录曝光确认；它不证明光功率、图案内容或曝光剂量正确。网页的 `elapsed` 从任务启动时计时，包含初始化与传图，不是实际光输出计时。

## 5. 控制器初始化

1. 读取 FPGA 活动缓冲区寄存器 `0xC6`。
2. 若返回合法的 0 或 1，复用当前控制器，不先拉低 `PROJ_ON` 重启。
3. 若通信尚不可用，先拉低 `PROJ_ON` 1 秒，再拉高，轮询寄存器直至就绪或超时。
4. 临时 I²C 错误允许重试，权限错误立即报告。`HOST_IRQ` 仅作为诊断信息，不是必须为高的启动条件。
5. 模式切换后检查寄存器 `0x06`；进入 `EXTERNALPRINT` 还需等待 `SYS_RDY` 为高。

| 阶段 | 当前期限 |
| --- | --- |
| 冷启动就绪轮询 | 默认 15 秒，另有前置低电平 1 秒 |
| 模式切换轮询 | 默认 5 秒 |
| 曝光工作进程初始化和传图 | 45 秒进程定时器 |
| 曝光等待 | 设定秒数取整后加 15 秒的进程定时器 |
| 曝光清理 | 停止／待机阶段设置 8 秒定时器 |
| 自检 | 35 秒定时器；清理阶段重新设置为 8 秒 |

轮询期限与进程信号不保证能中断所有内核阻塞调用。程序执行清理动作也不等于光源状态已经由外部传感器确认。

## 6. 自检与停止

自检由 `POST /api/diagnose` 启动 `check_startup.py --result ...`，检查接口打开、有效寄存器响应、控制器复用及待机，最后关闭投影控制器。结果先写临时文件再替换为 `diagnostic.json`。自检不发送曝光命令，也不验证 SPI 图像内容。

曝光与自检共用一个工作进程槽位。有任务未退出时，新曝光或自检请求返回 HTTP 409。

`POST /api/stop` 向当前子进程发送终止信号。工作进程的信号处理使执行进入清理路径；网页随后通过轮询观察进程退出。服务收到退出信号时也会请求子进程停止，等待最多 12 秒，之后仍未退出会强制结束。不能把“请求已发送”或“进程已退出”当作硬件关光的独立证明。

## 7. HTTP 接口

| 方法 | 路径 | 功能 |
| --- | --- | --- |
| GET | `/` | 共用页面文档与本次服务启动生成的请求令牌；`#projection` / `#settings` 由前端切页，不发送到服务端 |
| GET | `/api/status` | 当前进程状态、日志、自检结果；实机另提供无凭据的网络意图给系统服务 |
| GET | `/api/settings` | 标定、默认参数、修订号与存储状态 |
| GET | `/api/machine` | 只读 CPU、内存、温度、存储和运行时间 |
| GET | `/api/history`、`/api/history/<id>` | 历史列表与详情 |
| GET | `/api/history/<id>/image`、`/api/history/<id>/video` | 令牌校验后的图案与可选 MP4 |
| POST | `/api/history/delete` | 确认删除非运行中记录，连同视频删除 |
| POST | `/api/camera/vision` | 视觉标定与工件拍照操作，受相机访问权限和任务互斥约束 |
| POST | `/api/settings` | 校验修订号后保存标定或默认参数；任务运行时拒绝 |
| GET | `/api/network` | 请求令牌保护，空闲时查询已保存网络 |
| POST | `/api/network/connect` | 空闲时切换已有 wlan0 客户端网络；实机需显式启用 |
| POST | `/api/network/add` | 空闲时校验 SSID／密码并创建 wlan0 网络；允许 HTTP，实机仍要求显式启用与已有权限 |
| POST | `/api/network/scan` | 显式搜索 wlan0 附近网络，最多 40 条；要求令牌、启用和空闲 |
| POST | `/api/network/configure` | 保存两个开关或已保存网络的默认 UUID；带修订号及确认，不接收密码或任意命令 |
| GET | `/api/ota` | 请求令牌保护，读取更新状态 |
| POST | `/api/ota/check` | 空闲时检查固定 GitHub 仓库正式 Release |
| POST | `/api/ota/install` | 确认版本后交给独立用户更新器；需显式启用，维护期间禁止新任务和设置修改 |
| POST | `/api/preview` | 图像预览 |
| POST | `/api/start` | 开始单次曝光 |
| POST | `/api/diagnose` | 开始不曝光自检 |
| POST | `/api/stop` | 停止当前曝光或自检 |

POST 请求必须带 `X-Control-Token`。令牌由页面提供，不是账户认证；服务重启后页面应刷新。

## 8. 数据与测试

| 文件 | 使用方式 |
| --- | --- |
| `control_data/pattern.png` | 最近一次曝光图像；新任务覆盖 |
| `control_data/job.json` | 最近一次曝光参数；新任务覆盖 |
| `control_data/exposure.log` | 最近一次曝光日志 |
| `control_data/diagnostic.log` | 最近一次自检日志 |
| `control_data/diagnostic.json` | 最近一次自检结果，非实时硬件状态 |
| `control_data/server.lock` | 网页服务的进程独占锁 |
| `control_data/settings.json` | 实机标定与默认参数；模拟端使用独立 simulation_data/settings.json |
| `control_data/vision.json` | 持久视觉映射和有效区域；模拟另存 simulation_data/vision.json |
| `control_data/history.sqlite3` | 最终图案、配置、任务结果与 MP4；模拟另存 simulation_data/history.sqlite3 |
| `control_data/network.json` | 实机热点／客户端开关与默认网络 UUID；无密码，模拟仅存内存 |
| `/run/dlp-network-state.json` | 系统网络服务 v2 心跳，提供已应用修订及实际接口状态 |

`app_settings.py` 负责校验与原子保存；`network_settings.py` 使用固定参数 nmcli 查询／切换网络，新增则调用 `wifi_provision.py`，通过 D-Bus 将密码交给 NetworkManager，不放入命令行。`wifi_config.py` 在模拟和实机间共用输入校验。设置与网络提交操作共用任务锁，各次网络调用有超时。可选 TLS 监听与 HTTP 共用任务锁、令牌及状态；HTTP 80 仍服务于热点脚本。部署需同步新增模块，详见 [尺寸标定与系统设置](calibration-settings.md)。

三组测试保留在 `src/`：`test_controller_startup.py` 验证启动与模式切换，`test_exposure_worker.py` 验证工作进程清理，`test_web_diagnostic.py` 验证自检 API、任务互斥、停止和令牌。它们使用模拟对象，不能代替实验室验收。

另有跨平台的 `test_simulate_control.py`，覆盖本机模拟服务和共享图片处理，不需要 `fcntl` 或硬件依赖。

`network_preferences.py` 校验并保存网络意图。系统中的新版 `network/dlp-hotspot.py` 空闲时应用固定接口配置，独立维护热点并发布心跳；客户端失败不跳过热点维护。服务未就绪时禁止网页开关，保存修订未应用时拒绝新曝光／自检。`test_network_controls.py` 用模拟命令验证意图持久化、扫描过滤、服务状态、接口边界和客户端失败后的热点处理；不会运行真实网络命令。

## 9. 当前硬件映射

| 接口／信号 | 当前代码配置 |
| --- | --- |
| I²C | 总线 1，地址 `0x1B` |
| SPI | 总线 0，设备 0，模式 3，缓冲区 65536 字节 |
| PROJ_ON | BCM GPIO 5 |
| SYS_RDY | BCM GPIO 6 |
| HOST_IRQ | BCM GPIO 19 |
| SPI_RDY | BCM GPIO 7 |
| PRINT_ACTIVE | BCM GPIO 13 |

以上是 GPIO 的 BCM 编号，不是排针物理针脚编号。接线以对应的实际 HAT 和投影控制板为准。
