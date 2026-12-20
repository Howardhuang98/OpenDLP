# GitHub OTA 更新

在「设置 → 固件更新」点击「检查更新」，核对版本后确认安装。此操作只更新 OpenDLP 应用。DLP／FPGA 固件、系统依赖和热点组件需要分别维护。

- 树莓派从 [GitHub 正式发布页](https://github.com/Howardhuang98/OpenDLP/releases)获取版本和附件。只有版本号更高且系统组件匹配时才能安装。
- 首次安装、更新 `main` 源码、更新源或系统组件不匹配时，使用 [SSH 部署](../deploy/README.md)。
- 相机和录像需要单独[安装依赖](../deploy/README.md#相机与录像)。模拟模式只演示更新流程。

## 升级到 v0.5

从 v0.4 升级时，先确认设备空闲并备份数据。若已启用 OTA 且系统组件匹配，可在网页更新。成功后刷新页面，核对版本、尺寸标定和历史。视觉对位需要支持 ChArUco 的 OpenCV，按[相机与录像](../deploy/README.md#相机与录像)核对依赖。旧视觉映射缺少径向校正参数时，在相同工作高度重新做[白纸标定](camera.md#视觉对位)。已有毫米比例可独立保留，光路变化后需重新测量。

## 首次部署与启用

通过 SSH 安装时，`wise_deploy.py` 会在 `~/dlp-test/ota-system.json` 记录服务／热点组件的基线。仅复制网页、直接拉取源码或手工建立基线不等于完成部署。

以原普通服务用户运行，标准位置为 `~/dlp-test`，用户服务 `dlp-control.service`，HTTP 80。需要已有的 `systemd-run --user` 和持续运行的用户服务管理器，不需要新增 sudo、root 或 polkit 权限。

确认现场无曝光、自检及其他操作，且只用于可信受控网络后，编辑用户服务覆盖配置（保留原有 Wi-Fi／TLS 环境变量）：

```bash
systemctl --user edit dlp-control.service
```

添加／合并：

```ini
[Service]
Environment=DLP_ALLOW_OTA=1
```

随后在空闲维护窗口执行：

```bash
systemctl --user daemon-reload
systemctl --user restart dlp-control.service
```

网页目前没有独立账号登录。页面令牌用于请求校验，**不是用户身份认证**；能访问网页的可信用户可以发起更新。HTTP 本身不加密，不得将 80 端口直接暴露公网或不可信局域网。OTA 开关默认关闭；启用代表允许这些控制台使用者安装固定仓库发布的应用代码，权限与原服务用户相同。HTTPS／SSH 隧道可继续用于保护控制连接。

## 更新过程及边界

1. 检查 GitHub 正式版本及附件，不安装。网络错误／限流／缺失附件显示具体原因。
2. 确认安装后进入持久化维护状态，禁止曝光、自检、设置和网络变更；停止请求仍可用。热点控制器暂停自动调整，已建立的连接不主动拆除。
3. 将**当前已安装的更新器**复制到独立事务目录，通过同一普通用户的临时 systemd 服务 `wise-dlp-ota.service` 执行，使其能跨网页服务重启继续运行。不运行下载包里的安装脚本。
4. HTTPS 下载；校验整个 ZIP 的 SHA-256、逐文件清单、版本、文件大小、路径和系统组件基线。压缩包上限 32 MiB，展开上限 96 MiB，最多 512 项。SHA-256 用于完整性检查，不是独立数字签名；信任边界仍是该 GitHub 仓库及其维护者。
5. 停止网页服务，保留旧应用树，将 `control_data` 复制到新目录再替换。保留标定、默认参数、网络偏好和日志；不改 NetworkManager 保存的 Wi-Fi 密码。
6. 启动服务，检查本机 HTTP 状态及版本。失败尝试恢复旧目录并重新启动；回退失败保持维护锁，要求 SSH 恢复。成功后手动刷新页面取得新界面和令牌，不自动丢弃浏览器草稿。

健康检查只代表网页服务启动，不证明光学／硬件就绪。不自动曝光、不运行硬件自检、不重启树莓派、不安装 Python／系统依赖。更改用户服务模板、系统热点脚本／服务／安装脚本的 Release 会被拒绝，要求 SSH 部署。依赖、操作系统、设备权限变化也必须走 SSH 部署和现场验收。

OTA 和 SSH 部署共用维护锁。更新期间不要手动运行硬件程序或替换文件。请为备份预留空间，工具不会自动清理旧备份。

## 制作并发布后续版本（维护者）

先人工更新 `VERSION`、CHANGELOG，完成测试并审阅待发布内容。附件由当前工作区生成，必须确保对应源码提交与标签一致。不要把未审核的本地文件发布出去。

```powershell
# 示例使用下一版本，先更新 VERSION 并选择新目录。
python deploy/prepare_release.py --output-dir .temp/ota-v0.6
```

生成 `wise-dlp-update.zip` 和 `wise-dlp-update.zip.sha256`，同一个 Release 必须同时上传两者。工具只在本地打包，**不会**提交／推送／发布。发布前核对包内 VERSION、源码提交、清单和测试；准备好标签并推送正确源码后，可由维护者明确授权执行，例如：

```powershell
gh release create v0.6 .temp/ota-v0.6/wise-dlp-update.zip .temp/ota-v0.6/wise-dlp-update.zip.sha256 --repo Howardhuang98/OpenDLP --verify-tag --title "OpenDLP v0.6" --notes "已审核的版本说明"
```

每个版本的标签、源码和附件应一致。已发布版本如需修改，递增版本号后重新构建。

## 失败、断电与 SSH 恢复

事务位于 `~/.local/state/wise-dlp/ota/<事务ID>/`，总体状态是同级 `status.json`。旧版本在 `old-app/`，启动失败的新版本通常保留为 `failed-app/`；自动恢复成功后，旧目录已移回安装位置。首次 SSH 部署的备份位于独立的 `deployments/`。

```bash
systemctl --user status wise-dlp-ota.service --no-pager
journalctl --user -u wise-dlp-ota.service -n 100 --no-pager
cat "$HOME/.local/state/wise-dlp/ota/status.json"
systemctl --user status dlp-control.service --no-pager
```

临时服务完成后会被回收，`status` 显示 unit not found 不一定是失败，以更新记录和日志核对。断电／强制杀进程不会在重启后自动续装或自动解除维护锁，页面可能持续显示维护中；不要直接删状态文件解除曝光限制。

恢复必须在现场确认关光后，由人或获授权的 SSH 部署 AI：

1. 确认更新器不再运行，停止网页服务；若更新器仍活跃，先检查所处阶段，不要盲目重复安装。
2. 读取事务记录，核对 `~/dlp-test`、`old-app`、`new-app`、`failed-app` 实际存在的目录及版本；不要凭目录名猜测。
3. 保留当前完整应用／配置，再将已验证旧版本恢复到 `~/dlp-test`。若没有旧备份，用已验证的完整 SSH 部署包恢复。不得覆盖或删除唯一配置副本。
4. 备份 `status.json`，确认安装目录和配置均正确后，将状态写为 `{"phase":"failed","message":"已由人工恢复并核验"}`，再启动网页服务并检查版本、HTTP、标定和网络连接。此步骤是人工恢复确认，不提供网页强制解锁按钮。
5. 后续硬件验证需单独授权。记录保留路径和恢复结果，不自动清理备份。

实机验收仍需在实验室完成：下载、独立用户服务启动、80 端口、更新／回退、配置保留、热点连续性、断电恢复，以及硬件再次使用前的检查。本机模拟及 mock 测试不能替代这些验收。
