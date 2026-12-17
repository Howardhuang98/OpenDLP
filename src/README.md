# 软件目录说明

本目录与树莓派 SD 卡控制程序的对应关系及核对结果见 [SD 卡归档记录](../docs/sd-card-import.md)。

## 文件用途

| 文件或目录 | 用途 |
| --- | --- |
| `web_control.py` | HTTP 服务入口，提供预览、曝光、自检、停止和状态接口，监听 8080 端口 |
| `control.html` | 中文网页界面，与 HTTP 服务放在同一目录 |
| `exposure_worker.py` | 每次任务启动的独立曝光进程，负责有限帧曝光和结束清理 |
| `UV_projector/controller.py` | GPIO、I²C、SPI、FPGA 缓冲区和 DLPC1438 控制 |
| `UV_projector/img_convert.py` | 原项目图像转换辅助函数 |
| `test_exposure_worker.py` | 模拟硬件的自动测试，不发出实际曝光 |
| `test_controller_startup.py` | 模拟启动、模式切换、通信重试及超时的回归测试 |
| `test_web_diagnostic.py` | 自检 HTTP 接口、任务互斥、停止和异常结果的回归测试 |
| `check_startup.py` | 实机初始化、复用和待机诊断，不发送曝光命令；运行前须停止网页服务 |
| `test_pattern.py` | 独立硬件测试：PWM 100、棋盘格与中心十字、约 10 秒实际曝光 |
| `main.py` | 原项目硬件演示，包含多次曝光、连续曝光和缓冲切换；PWM 为 1000 |
| `network/` | 同时连接 Wi-Fi 和开启热点的程序、服务及安装/撤销脚本 |

网页服务模板位于 [`../deploy/dlp-control.service`](../deploy/dlp-control.service)。

## 运行关系

浏览器访问 `web_control.py`，服务读取 `control.html`，将任务保存到自动生成的 `control_data/`，然后启动 `exposure_worker.py`。工作进程通过 `UV_projector` 驱动投影模块。

因此，`web_control.py`、`control.html`、`exposure_worker.py`、`check_startup.py` 和 `UV_projector/` 应保持同级。自检请求由服务启动 `check_startup.py`，与曝光共用单一任务槽位。树莓派的安装目录目前为 `/home/hao/dlp-test/`。

## 不曝光的自动测试

在安装了 NumPy 和 Pillow 的环境中，进入本目录执行：

```bash
python3 -m unittest -v test_controller_startup.py test_exposure_worker.py test_web_diagnostic.py
```

这组测试模拟硬件，验证启动状态检测、超时，以及正常结束、通信错误和停止请求时的清理。测试不能证明实际光输出正常。启动逻辑与可调超时见 [启动流程说明](../docs/startup.md)。

## 实际硬件测试与示例

`test_pattern.py` 和 `main.py` 会实际操作光源。运行前应结束网页任务，确认遮光和散热正常，并避免其他进程同时访问硬件。

`main.py` 使用相对路径 `../media/` 读取示例图案，需要从仓库的 `src/` 目录运行，并保留相邻的 `media/` 目录。它是开发演示，不是日常网页服务入口。

日常曝光请按 [使用说明书](../docs/web-control.md) 操作。
