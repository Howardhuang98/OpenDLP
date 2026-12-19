# 部署到树莓派

用于已有 Raspberry Pi OS 的设备；不是 SD 卡烧录教程。当前部署基线为 Raspberry Pi OS / Debian 13、Python 3.13，其他组合需另行验证。

完整命令和系统准备以源码中的 `deploy/README.md` 为准；AI 交接模板见 `deploy/AI_DEPLOY.md`。以下给出部署主线。

## 1. 准备设备

使用原普通服务用户登录 SSH。目标应用为 `~/dlp-test`，用户服务为 `dlp-control.service`。先确认设备空闲、现场已关光，并准备有线或本地恢复入口。

首次安装需要：

- Python、NumPy、Pillow、RPi.GPIO、SMBus、spidev 和 authbind。
- 启用 I²C / SPI，服务用户具备相应设备组权限。
- 为服务用户启用 linger，以便开机运行用户服务。
- SPI 启动参数 `spidev.bufsiz=65536`；保留原启动参数，需重启时单独安排。
- 为该用户配置 authbind 的 80 端口权限，先检查端口占用。网页仍以普通用户运行，不改为 root。

已有热点还涉及系统服务更新，不能仅替换网页文件。

## 2. 在电脑打包

在项目根目录的 PowerShell 执行：

```powershell
$deployBundle = ".temp/wise-dlp-$(Get-Date -Format yyyyMMdd-HHmmss).zip"
python deploy/package.py --output $deployBundle
if ($LASTEXITCODE -ne 0) { throw '打包失败，停止部署' }
Get-FileHash -Algorithm SHA256 $deployBundle
```

包取自当前磁盘文件，包含尚未提交的源码修改；打包前确认内容。它排除运行数据和测试，包含逐文件校验清单。`wise-dlp` 是保留的兼容名称。

## 3. 上传到独立暂存目录

不要直接覆盖运行中的 `~/dlp-test`：

```powershell
$piTarget = Read-Host '树莓派 SSH 地址，例如 用户名@实际IP'
$piStage = ssh $piTarget 'mktemp -d "$HOME/wise-stage.XXXXXXXX"'
if ($LASTEXITCODE -ne 0 -or -not $piStage) { throw '暂存目录创建失败' }
$piStage = $piStage.Trim()
scp $deployBundle "${piTarget}:${piStage}/release.zip"
if ($LASTEXITCODE -ne 0) { throw '上传失败' }
```

记下返回的暂存路径。在树莓派 SSH 中进入该路径，先运行 `sha256sum release.zip`，与电脑结果逐字核对；一致后创建新的 `bundle` 目录并解压到其中。进入完整解压包根目录，不是在已安装应用内执行安装器。

## 4. 检查与安装

```bash
sudo -v
python3 deploy/wise_deploy.py check
```

预检查通过、现场确认空闲后：

```bash
python3 deploy/wise_deploy.py install --confirm-idle
```

若设备已有热点、安装器要求更新系统网络组件，先安排可恢复的维护窗口，再使用：

```bash
python3 deploy/wise_deploy.py install --confirm-idle --allow-network-restart
```

该选项允许重启网络组件，可能中断当前 SSH。首次安装不会自动创建热点，另见[网络与访问](Network)。

安装器备份旧程序和服务，保留 `control_data/`，建立 OTA 基线并检查网页。记录它打印的备份 ID 与回退命令。安装失败不会自动执行 SSH 回退。

## 5. 验收

```bash
python3 deploy/wise_deploy.py verify
systemctl --user status dlp-control.service --no-pager
journalctl --user -u dlp-control.service -n 50 --no-pager
hostname -I
```

从电脑访问 `http://<树莓派实际IP>/`，确认标定、默认参数和网络设置保留。实机默认 80 端口，不必写 `:80`。

网页可用只完成软件验收；自检、曝光及实际关光在实验室另行确认。安装本身不自动曝光、自检或重启树莓派。

## 交给 AI + SSH

可以将下面内容交给部署 AI，并提供实际 SSH 入口：

> 请按 OpenDLP 的 deploy/README.md 与 deploy/AI_DEPLOY.md 部署。先只读核对用户、设备、服务、端口和网络恢复方式。使用完整校验包执行 check → install → verify，保留 control_data 和备份。需要重启网络或系统时先问我，不主动自检或曝光。完成后给我部署包 SHA-256、备份 ID、回退命令、两种网络的实际访问地址和待实机验证项目。

回退与升级见[更新与恢复](Updates)。
