# v0.1 程序流程

本文描述当前源码实际执行的流程。系统由网页服务、每次任务的工作进程、底层驱动和可选热点服务组成。

## 1. 模块职责

| 模块 | 输入 | 输出／职责 |
| --- | --- | --- |
| `control.html` | 图案、曝光时间、PWM、操作按钮 | 请求接口；每秒查询状态；显示预览、自检和日志 |
| `web_control.py` | HTTP 请求 | 参数校验、图像处理、任务互斥、启动／停止子进程 |
| `exposure_worker.py` | `control_data/job.json` | 初始化、传图、有限帧曝光和资源清理 |
| `check_startup.py` | 可选 `--result` 输出路径 | 启动、复用、待机检查；写入结构化结果 |
| `UV_projector/controller.py` | I²C／SPI 对象与图像数组 | DLPC1438 模式、LED 参数、FPGA 缓冲和状态信号 |
| `UV_projector/img_convert.py` | 文件路径 | 底层文件图像接口使用的转换函数；保留供驱动调用 |
| `network/dlp-hotspot.py` | 无线信道、网页空闲状态 | 通过 NetworkManager 维护虚拟接口 `ap0` |

网页不直接操作 GPIO。任务工作进程使用底层驱动，热点服务不调用投影驱动。

## 2. 开机与网络

```mermaid
flowchart TD
    BOOT["树莓派开机"] --> USER["用户 systemd<br/>需为运行用户启用 linger"]
    USER --> SERVICE["dlp-control.service"]
    SERVICE --> WEB["启动 web_control.py<br/>独占文件锁，监听 0.0.0.0:8080"]
    BOOT --> NM["NetworkManager"]
    NM --> AP["dlp-hotspot.service<br/>启动 dlp-hotspot.py"]
    AP --> POLL["约每 10 秒读取 wlan0 信道和 ap0 状态"]
    POLL --> IDLE{"需要调整热点且<br/>网页返回 active=false？"}
    WEB -.->|"GET /api/status"| IDLE
    IDLE -->|"是"| CONNECT["建立或更新 ap0<br/>DLP-Control / 192.168.50.1"]
    IDLE -->|"否，或接口不可访问"| POLL
    CONNECT --> POLL
```

两个服务没有直接的 systemd 启动顺序依赖：网页服务属于用户实例，热点服务属于系统实例。热点脚本通过 HTTP 查询进行运行时协调。无法读取网页状态时 `idle()` 返回 false，因此网页未启动可能导致热点也无法建立。

热点使用与 `wlan0` 相同的信道；无已知信道时首次回退到信道 6。已建立热点的情况下，没有新信道信息时沿用脚本记住的信道。原 Wi-Fi 配置由 NetworkManager 保留。

## 3. 图案预览

`POST /api/preview` 使用内置图案或上传图片，转换为灰度并放到 2560 × 1440 画布中央，返回 PNG。超出画布的图片被拒绝，不自动缩放。此接口只做内存图像处理，不启动工作进程或操作光源。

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
| GET | `/` | 页面与本次服务启动生成的请求令牌 |
| GET | `/api/status` | 当前进程状态、日志、自检结果 |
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

三组测试保留在 `src/`：`test_controller_startup.py` 验证启动与模式切换，`test_exposure_worker.py` 验证工作进程清理，`test_web_diagnostic.py` 验证自检 API、任务互斥、停止和令牌。它们使用模拟对象，不能代替实验室验收。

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
