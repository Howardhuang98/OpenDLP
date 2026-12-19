# GitHub OTA 更新

项目现名 OpenDLP。为保留更新包格式兼容性，附件继续使用 `wise-dlp-update.zip` / `.sha256`，清单中的 `software` 保留协议值 `WISE DLP`；`wise-dlp-ota.service` 和状态路径也不改名。用户界面名称与这些兼容标识相互独立。服务模板的旧 Description 同样保留，避免仅显示名称变化就触发系统组件基线不匹配。

**仓库更名迁移：**原仓库 `Howardhuang98/elegoo-mars-4-dlp-controller` 已改为 `Howardhuang98/OpenDLP`。旧版 v0.2 更新器严格匹配原仓库附件地址，即使请求成功跳转也会拒绝新路径。已经安装旧版的设备须按部署教程，通过 SSH 安装更名后的当前源码校验包；仅重新安装原 v0.2 Release 附件不会迁移更新源。迁移后可检查新仓库的正式 Release，更新包完整性与来源校验不放宽。

设置 → 固件更新 → **检查更新** → **安装更新** → 确认。此入口更新 OpenDLP 应用，不刷写 DLP/FPGA 固件。树莓派需能访问 GitHub，客户端只负责操作网页。不会自动安装，也不会定时查询。模拟模式只有内存演示，不连接 GitHub 或重启电脑。

v0.4 提供正式更新附件。录像需 FFmpeg/libx264，视觉识别需 NumPy 和带 ArUco 的 OpenCV，实机相机还需 Aravis/GI 与 USB 权限；这些依赖不会由 OTA 安装。启用前按[相机说明](camera.md)核对。已迁移到 OpenDLP 更新源且系统组件基线匹配的设备可安装；旧 v0.2 按上面的 SSH 迁移流程处理。

固定来源是 `Howardhuang98/OpenDLP` 的公开正式 Release，不跟踪开发分支、不接受自填仓库／下载地址、不需要 GitHub 密钥。没有 Release 时显示“仓库尚无正式发布”。仅支持 `v0.1`、`v0.2.0` 这样的数字版本，拒绝同版本覆盖、降级和预发行版。

## 首次部署与启用

必须先通过 [AI + SSH 部署流程](../deploy/AI_DEPLOY.md) 安装这版代码。`wise_deploy.py` 会在 `~/dlp-test/ota-system.json` 记录服务／热点组件的基线。仅复制网页、直接拉取源码或手工建立基线不等于完成部署。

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

更新占用的维护锁与 SSH 部署锁互斥。请不要同时手动执行硬件程序或改变文件。更新不会自动删除备份；空间不足会拒绝安装。已安装版本与 Release 相同（例如都是 v0.2）时，即使代码有变化也不视为可升级版本。

## 制作并发布后续版本（维护者）

先人工更新 `VERSION`、CHANGELOG，完成测试并审阅待发布内容。附件由当前工作区生成，必须确保对应源码提交与标签一致。不要把未审核的本地文件发布出去。

```powershell
# 后续版本示例：VERSION 已人工更新为 v0.5，目录必须尚不存在。
python deploy/prepare_release.py --output-dir .temp/ota-v0.5
```

生成 `wise-dlp-update.zip` 和 `wise-dlp-update.zip.sha256`，同一个 Release 必须同时上传两者。工具只在本地打包，**不会**提交／推送／发布。发布前核对包内 VERSION、源码提交、清单和测试；准备好标签并推送正确源码后，可由维护者明确授权执行，例如：

```powershell
gh release create v0.5 .temp/ota-v0.5/wise-dlp-update.zip .temp/ota-v0.5/wise-dlp-update.zip.sha256 --repo Howardhuang98/OpenDLP --verify-tag --title "OpenDLP v0.5" --notes "已审核的版本说明"
```

上述 v0.5 仅为后续发布模板，不表示已经发布或承诺该版本；制作更新包不会自动执行发布。不要使用 GitHub 自动生成的 Source code ZIP 代替更新附件；它没有本项目的部署清单。不要重新上传相同标签的不同内容。`main` 分支的部署文档可以继续修订，已发布标签和附件保持对应原提交，不随文档修订重打包。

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
