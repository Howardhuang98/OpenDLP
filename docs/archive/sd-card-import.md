# SD 卡控制程序归档记录

历史记录，仅用于来源追溯，不作为当前部署教程。当前操作以 [部署教程](../../deploy/README.md) 为准。

核对日期：2026-12-18（Asia/Shanghai）。

此记录对应整理前的提交 `d329979`，作为初始来源证明保留。v0.1 后续移除了两个旧演示脚本并修改页面版本标识，因此下文的“16 个文件一致”是归档时的结果，不表示当前版本仍逐字节等同于 SD 卡。

本项目的 `src/` 保存从树莓派 SD 卡核对的 DLP 驱动、网页曝光控制台及热点脚本。SD 卡原路径为 `/home/hao/dlp-test/`。此次核对时，本地已有对应文件，因此保留现有目录，不另建重复副本；将尚未提交的自检功能、测试和配套文档纳入版本管理。

## 文件对应关系

| SD 卡路径 | 项目路径 | 用途 |
| --- | --- | --- |
| `/home/hao/dlp-test/UV_projector/` | `src/UV_projector/` | DLPC1438、FPGA 通信和图像转换 |
| `/home/hao/dlp-test/*.py` | `src/*.py` | 网页服务、曝光、自检、演示和测试 |
| `/home/hao/dlp-test/control.html` | `src/control.html` | 网页操作界面 |
| `/home/hao/dlp-test/network/` | `src/network/` | 热点程序和安装脚本 |
| `/home/hao/.config/systemd/user/dlp-control.service` | `deploy/dlp-control.service` | 用户级网页服务 |
| `/usr/local/lib/dlp-hotspot.py` | `src/network/dlp-hotspot.py` | 系统安装的热点程序 |
| `/etc/systemd/system/dlp-hotspot.service` | `src/network/dlp-hotspot.service` | 系统级热点服务 |

## 验证结果与限制

- 16 个程序、页面、服务模板和 shell 脚本与 SD 卡对应文件逐字节一致；Python 文件通过语法编译检查。
- 已安装的网页服务、热点服务和热点脚本与本地对应文件一致。
- 文件级完整性检查中，SD 卡程序目录的 40 个文件全部读取成功；9 个关键依赖包的 1,091 个文件与卡内软件包校验记录一致。
- Windows 原生环境运行 18 项自动测试：10 项通过，8 项因缺少 `errno.EREMOTEIO`、`signal.alarm` 或 `fcntl` 而报错。此次未将其认定为完整测试通过，需在 Linux 上复核。
- 本次未连接树莓派或 DLP，不验证实际启动、热点、图像传输或光输出，也不替代整卡文件系统和坏块检查。

运行数据 `control_data/`、缓存、旧备份、Wi-Fi 凭据和 SSH 密钥不属于此源码归档。

归档时发现 SD 卡缺少旧 `main.py` 引用的两张示例图片。本地整理前版本包含它们，但网页控制台不依赖这些图片。v0.1 已将旧演示和示例图像移出当前目录，历史文件可从提交 `d329979` 恢复。

## 后续部署

按 [部署说明](../../deploy/README.md) 安装到 `/home/hao/dlp-test/`，不要把仓库根目录当作运行目录。已有热点由统一部署流程同步更新；首次安装热点才参考 [无线说明](../concurrent-wifi.md)。

在 Linux 环境的 `src/` 下运行无硬件自动测试：

```bash
python3 -m unittest -v test_controller_startup.py test_exposure_worker.py test_web_diagnostic.py
```

原项目来源为 openMLA 的 `elegoo-mars-4-dlp-controller`，保留原 Git 历史和根目录 `LICENSE`。
