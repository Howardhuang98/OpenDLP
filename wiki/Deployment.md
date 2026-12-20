# 部署到树莓派

[完整命令与检查步骤](https://github.com/Howardhuang98/OpenDLP/blob/main/deploy/README.md) · [维护与回退](https://github.com/Howardhuang98/OpenDLP/blob/main/deploy/ADVANCED.md) · [AI 部署清单](https://github.com/Howardhuang98/OpenDLP/blob/main/deploy/AI_DEPLOY.md)

## 选安装方式

- **新卡**　用 Raspberry Pi Imager 写入 Raspberry Pi OS Lite 64 位，设置账号、网络和 SSH。Zero 2 W 使用 2.4 GHz Wi-Fi。
- **已有系统**　保留系统和账号，核对接口后直接安装。已有 OpenDLP 时使用原服务用户。
- **只更新正式版**　已配置 OTA 的设备可在「设置 → 固件更新」操作。要使用 `main` 分支上的新功能，按下表通过 SSH 部署。

## 安装顺序

| 位置 | 操作 | 完成标志 |
| --- | --- | --- |
| 电脑 | 用 SSH 登录，核对主机指纹、型号、账号和服务 | 确认目标设备和恢复入口 |
| 树莓派 | 按[首次系统准备](https://github.com/Howardhuang98/OpenDLP/blob/main/deploy/README.md#首次系统准备)配置接口、组权限、80 端口和开机运行 | I²C 和 SPI0 可用，BCM 7 留作输入，BCM 8 为 CS0，缓冲区至少 65536 字节 |
| 电脑 | 在项目根目录运行 `python3 deploy/stage.py 用户名@树莓派IP`，Windows 用 `python` | 保存包摘要和 `STAGE OK` 后的路径 |
| 树莓派 | 进入对应 `bundle` 目录，运行 `sudo -v && python3 deploy/wise_deploy.py check` | 确认 `CHECK OK`、处理所有警告，核对 `hotspot installed` |
| 树莓派 | 确认关光、设备空闲，再按[安装分支](https://github.com/Howardhuang98/OpenDLP/blob/main/deploy/README.md#6-安装)执行 | 记录 `Backup ID` 和恢复命令 |
| 树莓派 | 运行 `python3 deploy/wise_deploy.py verify` | `HTTP 80: OK; service online` |

已有热点时，安装可能中断 Wi-Fi 和 SSH。先准备有线或本地恢复入口，在持续会话中执行。断线后查看原进度，避免重复安装。

## 访问和验收

在可信局域网打开 `http://树莓派IP/`，退出 SSH 后刷新，确认「投影」和「设置」可用。已配置热点时，连接 `DLP-Control` 另测 `http://192.168.50.1/`。网页没有账户认证。

安装保留设置与历史。相机、视觉对位及录像另需[可选依赖](https://github.com/Howardhuang98/OpenDLP/blob/main/deploy/README.md#相机与录像)。缺少径向参数的旧视觉映射需用白纸重新标定。实际光输出和对位精度需在现场另行验证。

[网络与访问](Network) · [相机与录像](Camera) · [更新与恢复](Updates) · [故障排查](Troubleshooting)
