# 更新与恢复

## 选择更新方式

当前正式版本为 [OpenDLP v0.4](https://github.com/Howardhuang98/OpenDLP/releases/tag/v0.4)，带 OTA ZIP 和 SHA-256 附件。v0.3 为保留的源码标签，没有对应正式 Release。

| 场景 | 方式 |
| --- | --- |
| 首次安装、v0.1 升级、旧 WISE DLP 迁移 | [SSH 完整部署](Deployment) |
| 同版本源码修改、仅更新 main | SSH 部署；不是 OTA 新版本 |
| 系统服务、热点组件、权限或依赖改变 | SSH 部署与系统检查 |
| 已建立基线，更新兼容的应用版本 | 设置页 OTA |

OTA 检查固定仓库 `Howardhuang98/OpenDLP` 的**正式 Release**，不是拉取 main，也不是定时自动安装。同版本号不视为可升级；没有发布 Release，就不会因推送代码而触发 OTA。

旧 v0.2 安装包仍包含原更新源，不能依靠仓库改名跳转完成迁移。先通过 SSH 安装当前源码。原 v0.2 标签和附件保持不变。

## 启用与使用 OTA

完成 SSH 部署，确认 `ota-system.json` 基线已由安装器建立。用原普通服务用户编辑：

```bash
systemctl --user edit dlp-control.service
```

合并以下设置，不覆盖已有 Wi-Fi 等变量：

```ini
[Service]
Environment=DLP_ALLOW_OTA=1
```

设备空闲时执行 daemon-reload、重启用户服务并刷新页面。在「设置 → 固件更新」点击检查，核对版本后确认安装。此入口更新应用，不刷写 DLP/FPGA 固件。

更新流程：检查 Release → 下载和校验 → 进入维护 → 备份并替换应用 → 启动健康检查 → 成功或尝试回退。更新期间不可启动曝光、自检或修改设置。完成后手动刷新页面。

应用数据保留于 `control_data/`，NetworkManager 的 Wi-Fi 凭据不由更新器改写。更新不自动曝光、自检、装依赖或重启树莓派。

### v0.4 升级前检查

录像需要 FFmpeg/libx264；视觉识别需要 NumPy 和带 ArUco 的 OpenCV；实机相机需要 Aravis/GI 和 USB 权限。缺少这些依赖时，普通投影可以先使用，相机功能按[相机部署文档](https://github.com/Howardhuang98/OpenDLP/blob/v0.4/docs/camera.md)另行安装。OTA 不会代装依赖或打开 `DLP_ALLOW_VISION`。

旧尺寸标定、默认参数和历史随升级保留；未设置的录像前后时长采用各 5 秒。升级后刷新页面，避免旧网页与新后端混用。新增视觉与录像仍需现场验收。

## SSH 部署回退

SSH 部署备份位于 `~/.local/state/wise-dlp/deployments/<ID>/`。在已验证的完整部署包根目录，使用安装时打印的实际 ID：

```bash
python3 deploy/wise_deploy.py rollback '<实际备份ID>' --confirm-idle
```

涉及系统热点恢复时，需确认网络恢复入口，再按工具要求加 `--allow-network-restart`。旧版可能使用 8080，按备份记录验证，不能只检查 80 端口。

## OTA 失败或断电

```bash
systemctl --user status wise-dlp-ota.service --no-pager
journalctl --user -u wise-dlp-ota.service -n 100 --no-pager
cat "$HOME/.local/state/wise-dlp/ota/status.json"
systemctl --user status dlp-control.service --no-pager
```

OTA 事务位于 `~/.local/state/wise-dlp/ota/<事务ID>/`，与 SSH 部署备份不同。临时更新服务结束后可能已回收，需结合事务记录判断。

断电不保证自动续装或解除维护。不要删锁文件后直接曝光：确认更新器已停止、现场关光，保存当前应用和配置，按源码 `docs/ota.md` 的恢复流程核对 `old-app` 等目录并恢复。需要人工核验配置后再解除维护状态。

## 发布附件约定

正式 OTA 需要同一 Release 中的 `wise-dlp-update.zip` 与 `wise-dlp-update.zip.sha256`，不能用 GitHub 自动生成的 Source code ZIP 替代。包协议 `WISE DLP` 与旧命名为兼容字段，不应仅为改名而替换。

既有 v0.2 附件和 v0.3 源码标签保持不变，不用新版文件覆盖旧标签内容。
