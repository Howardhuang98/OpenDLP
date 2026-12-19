# OpenDLP · AI + SSH 部署交接

这是未来部署任务的操作边界与顺序。新手请先读 [部署教程](README.md)，执行者另读 [完整配置与恢复参考](ADVANCED.md)。**准备包不等于已部署**。使用设备原有的普通服务账号（原 SD 卡示例为 `hao`，不是通用默认账号），安装到该用户的 `~/dlp-test`，HTTP 80。不要把电脑的模拟服务当作树莓派。

当前发布仓库为 `Howardhuang98/OpenDLP`。执行更名迁移时使用当前源码打包并 SSH 部署，原 v0.2 Release 附件仍内置旧仓库路径，不能完成此次 OTA 更新源迁移。保留来源校验，不通过接受任意仓库／下载地址绕过。

本版含 GitHub OTA。首次用本流程安装会建立 `ota-system.json` 基线；若要启用网页安装更新，另读 [OTA 操作与安全边界](../docs/ota.md)，确认可信网络后设置 `DLP_ALLOW_OTA=1`，保留现有环境变量。不要将“启用 OTA”误认为需要授予 root／sudo。已有 OTA 维护任务时禁止并发 SSH 部署；断电残留维护状态按 OTA 恢复流程处理。

## 给部署 AI 的任务

可直接复制，并填写地址：

> 请通过 SSH 将本项目 OpenDLP 部署到我提供的树莓派地址，使用原有服务账号。先完整阅读 `deploy/AI_DEPLOY.md`、`deploy/README.md` 和 `deploy/ADVANCED.md`，检查目标身份、连接恢复方式和旧服务，先报告检查结果。使用 `deploy/stage.py` 调用 `deploy/package.py` 打包当前工作区、暂存并核对两端 SHA-256，按 check → install → verify 执行。保留标定、Wi-Fi 配置、历史记录、日志与已有服务环境变量。不要曝光、运行硬件自检、修改密码、放宽 sudo/polkit/firewall 或更改网络配置。需要安装软件、修改启动文件或权限、授权 80 端口、重启树莓派或热点时，先说明风险让我确认；缺少权限、任务运行、状态不明或 SSH 主机身份不符就停止。确认现场关光、进入维护窗口后才安装。部署后报告备份 ID、实际访问地址、验证项及未验证项；失败不要盲目重试或删备份。

## 1. 连接与安全边界

- 优先有线网络／本地终端。确认 SSH 主机密钥；不使用 `StrictHostKeyChecking=no`，不自动清理冲突的 known_hosts。沿用已有 SSH 配置，不把密码／密钥写入仓库、脚本、日志或命令行参数。
- 确认目标地址、原服务用户、现场已关光且没有其他人操作网页。只查看 `/api/status` 不证明物理光源已关闭。
- 用 `hostname`、`id`、`cat /proc/device-tree/model` 核对树莓派。只按需查看信息，不上传日志或凭据到外部。
- 只支持原布局 `~/dlp-test` 与 `~/.config/systemd/user/dlp-control.service`。自定义目录、符号链接、服务启动覆盖、容器或其他硬件须人工复核，不提供强制绕过参数。
- 热点停止会断开热点 SSH，并可能重新应用已有网络偏好。即使从上游 Wi-Fi 登录也不能保证不中断。需要有线或本地恢复方式，并在持续会话内安装。
- 以原普通用户执行；端口归属只读检查及固定系统热点操作使用已有授权下的 `sudo -n`。即使没有热点，预检查也需要该授权。禁止 `sudo python3 wise_deploy.py`。

## 2. 选择暂存方式

**当前源码首选**　先按[新手教程](README.md#2-连接并确认身份)交互核对主机密钥与账号。Mac 用 `python3 deploy/stage.py "$piTarget"`，PowerShell 用 `python deploy/stage.py $piTarget`。仅支持普通用户名加 IPv4 或主机名。使用一次 SSH 连接，主机密钥须已记录。脚本调用 `package.py`，在新私有目录核对整包 SHA-256 后才解压。记录本机摘要、`release.zip: OK` 和 `STAGE OK` 后完整的 `bundle` 路径。成功后跳到第 4 节。失败时保留现场，不从残缺目录继续。

**手工分步处理**

在项目根目录，用一个未使用的文件名：

```powershell
python deploy/package.py --output .temp/wise-dlp-release.zip
```

只收集运行源码、部署文件、文档、版本和许可证，统一换行为 LF，生成逐文件 `manifest.json`。不包含 `test_*` 测试文件、`control_data`、`simulation_data`、密钥、隐藏配置、缓存或模拟数据。输出整个 ZIP 的 SHA-256，用于传输核对。已有同名 ZIP 会拒绝覆盖；每次修改后请用新文件名重新打包。

清单用于发现损坏／缺失，不是数字签名。只部署可信机器上自己打出的包；第三方包自带的哈希不是可信来源证明。

## 3. 上传并核对

以下是模板，先替换目标和此次新建目录，不要原样粘贴尖括号占位符。可直接按提示填写的 PowerShell 上传命令见 [完整参考：上传与校验](ADVANCED.md#4-上传与校验)。不要向现有运行目录直接 SCP。

```powershell
ssh hao@<树莓派IP> 'mktemp -d /home/hao/wise-stage.XXXXXXXX'
# 将上一条返回的完整目录代入以下命令：
scp .temp/wise-dlp-release.zip hao@<树莓派IP>:/home/hao/wise-stage.XXXXXXXX/release.zip
ssh hao@<树莓派IP>
```

在树莓派上：

```bash
cd /home/hao/wise-stage.XXXXXXXX
sha256sum release.zip
# 必须与本机打包输出一致；不一致立即停止，不解压。
python3 -m zipfile -e release.zip bundle
cd bundle
python3 deploy/wise_deploy.py --help
```

只解压通过整体哈希核验的自制包到全新 `bundle` 目录。安装仍复验逐文件 SHA-256，未列入清单的额外文件不会安装。

## 4. 依赖和权限（单独审批）

首装先核对系统版本、有效 GPIO 后端和板卡接线。Zero 2 W 使用 2.4 GHz Wi-Fi；主机名无法解析时让用户核对路由器分配的 IP，不能跳过 SSH 主机校验。保留可用的 `python3-rpi-lgpio`。备份当前启动文件后再启用接口，不写入旧镜像的 PARTUUID。标准板 BCM 7 用作 SPI_RDY，先确认无其他设备需要 CS1，再按[单片选配置](README.md#gpio-7-冲突)保留 CS0。接口、组权限、缓冲区可在一次经确认的重启后核对。记录启动备份目录，与应用备份分开。

按 `deploy/ADVANCED.md` 第 2 节检查 Python 依赖、GPIO/I²C/SPI 权限、authbind 80 授权、用户 linger 及已有服务。脚本不安装软件。需要变更时先说明并取得确认，再使用文档中的最小变更；不得新增 NOPASSWD、全局 Python capability 或全局低端口放行。

Wi-Fi 的 `DLP_ALLOW_WIFI_SWITCH=1`、NetworkManager 权限和 DBus 依赖沿用已有配置，不自动开启。首次创建热点也是单独授权操作，见 `docs/concurrent-wifi.md`。没有系统热点服务时只部署网页，不宣称热点已配置。

Environment 覆盖配置（Wi-Fi／TLS 等）原位保留，不打印内容。备份可能含日志和参数，应留在树莓派本机，不公开上传。备份目录默认 0700。

## 5. 预检查、安装

### v0.4 可选相机依赖检查

按用户要使用的功能检查，不将可选相机缺项误报为普通投影无法安装：

- 相机：服务使用的系统 Python 能导入 GI/Aravis 0.8、NumPy、Pillow，原服务用户具备目标 USB 权限；不在检查中主动采集。
- 视觉：同一 Python 环境能导入 `cv2` 并访问 `cv2.aruco.DICT_4X4_50`。保留原 `DLP_ALLOW_VISION`，不自动打开真实 UV 标定入口。
- 录像：`ffmpeg -version` 成功，`ffmpeg -encoders` 包含 `libx264`。缺失时提出安装方案，取得确认后安装；OTA 不安装依赖。
- 保留 `control_data/vision.json`、`settings.json` 和 `history.sqlite3`；前后录像默认各 5 秒，旧配置可自动补默认值。保留已有 `camera-lan.txt`，不扩大相机访问网段。

在最终报告中区分依赖检查、网页验证和未执行的相机／光学验收。

脚本使用 `sudo -n`；如需 sudo 密码，由用户在 SSH 终端执行 `sudo -v`，不要替用户采集密码。没有权限则停止。

```bash
python3 deploy/wise_deploy.py check
```

检查树莓派身份、服务布局、依赖、设备访问、linger、80 授权、完整性、80/8080 监听者归属、任务空闲及独立硬件工作进程。检查实际 SPI 缓冲区和 GPIO 7 归属。遇到 `ownership unverified` 时先手工核对，不能只凭 `CHECK OK` 继续。端口被其他服务占用、原服务在线但状态未知、有任务或特殊覆盖时拒绝安装。不调用投影、自检或网络写接口。

维护窗口内使用持续会话。若已有 `tmux`，可由用户建立会话；缺失需先审批安装。在该会话内完成 sudo 授权和部署，避免 SSH 断开终止进程：

```bash
tmux new -s wise-deploy
# 在 tmux 内进入此次 bundle 目录，然后执行：
sudo -v
python3 deploy/wise_deploy.py check
python3 deploy/wise_deploy.py install --confirm-idle --allow-network-restart
```

没有已安装热点时可省略 `--allow-network-restart`。该参数表达已获得的重启授权，不代替人工确认或恢复入口。断线后通过恢复连接执行 `tmux attach -t wise-deploy` 查看结果，不要重复启动安装。

安装先输出备份 ID，再停止原服务，将旧目录移入备份，复制运行数据到新代码目录，更新用户服务和已安装的系统热点脚本，然后启动并检查 HTTP 80。保留原热点是否启动的状态；不会启用原本停用的热点，也不创建或删除 Wi-Fi 配置。

备份：`~/.local/state/wise-dlp/deployments/<备份ID>/`。保留完整旧应用、用户服务文件及系统热点脚本，不清理历史备份。自定义文件保留在 `old-app`，新运行目录仅包含清单源码和 `control_data`；如依赖其他自定义文件，需先审核迁移。

失败保留状态和备份，**不自动回退或不断重启网络**。kill／断电可能留下中间状态；先检查 `record.json`、目录和服务再恢复。空间、权限或任务状态不明确时不要强制继续。

## 6. 验收（不曝光）

```bash
python3 deploy/wise_deploy.py verify
systemctl --user status dlp-control.service --no-pager
sudo systemctl status dlp-hotspot.service --no-pager
```

`verify` 仅检查服务、HTTP 页面和状态，不验证光输出或网络连通性。无热点时跳过热点 status。HTTP 默认 80，当前源码页面应显示 OpenDLP，原 v0.2 发布包仍显示 WISE DLP；保留 HTTPS 的设备还需验证原 HTTPS 地址和证书信任。

实际客户端还需检查：

- 同一 Wi-Fi：`http://<树莓派实际IP>/`。
- 热点客户端：连接原 `DLP-Control`，打开 `http://192.168.50.1/`。
- 设置页核对原标定和 Wi-Fi 偏好；检查网络心跳和实际状态，不能只凭服务 active 宣称联网成功。
- 不调用曝光／硬件自检接口，不自动重启树莓派做验收。

## 7. 明确回退

向用户说明失败点和备份 ID。再次确认现场关光、任务空闲、维护窗口及网络重启风险后：

```bash
python3 deploy/wise_deploy.py rollback <备份ID> --confirm-idle --allow-network-restart
# 按 record.json 中的 old_port 验证旧端口，例如：
python3 deploy/wise_deploy.py verify --port 8080
```

回退匹配的代码、服务模板和热点脚本；当前文件移到 `displaced-*`，不递归删除。保留部署之后的 `control_data`，不静默恢复旧参数；跨大版本不兼容需人工审核。旧服务原本停用时保持停用；首次安装回退后没有旧服务可验证。

回退不撤销管理员单独安装的依赖、authbind、linger 或网络权限。不要删除可能被其他程序使用的授权。

## 最终交接报告

必须包含目标主机和服务用户、包 SHA-256、备份 ID、访问入口、设置保留情况、热点／上游 Wi-Fi 的客户端验证结果和未验证项。未做实机测试的内容明确写未验证，不能仅凭退出码宣称硬件可用。
