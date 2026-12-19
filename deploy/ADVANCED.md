# OpenDLP 部署与恢复参考

第一次部署请先读 [新手部署教程](README.md)。本页保留完整系统配置、旧版本迁移、网络权限及回退细节，供维护人员与部署 AI 查阅。

适用于 v0.3。新卡从[烧录与首次登录](README.md#烧录系统)开始。本文补充手工上传、旧版升级、服务维护与恢复步骤。**准备好安装包不等于已经部署。**

OpenDLP 为新的项目名称。已发布的 v0.2 附件仍显示原 WISE DLP；按当前源码部署才会显示 OpenDLP。部署脚本 `wise_deploy.py`、systemd 服务及其 Description、安装／备份目录和 OTA 协议沿用原标识，不要手工改名，否则可能影响现有设备更新或恢复。

GitHub 仓库已更名为 `Howardhuang98/OpenDLP`。原 v0.2 附件内的 OTA 仍固定旧路径，仓库更名后会因附件来源校验而拒绝更新。首次部署或旧设备迁移建议选择第 3 节的“审核过的当前工作区”打包，通过 SSH 安装当前源码；不要把重新安装原 v0.2 附件当作完成更新源迁移。

唯一推荐安装路径是完整校验包中的 `wise_deploy.py`：**check → install → verify**。不要混用手工复制源码、直接覆盖运行目录或只更新 HTML。AI 代为操作前须阅读 [AI 部署交接](AI_DEPLOY.md)。

## 1. 先确认环境与恢复入口

| 项目 | 要求 |
| --- | --- |
| 系统 | 当前基线为 Raspberry Pi OS / Debian 13、Python 3.13；其他系统／树莓派型号需另行验证 |
| 硬件 | 对应 HAT 与 DLP；I²C、SPI、GPIO 权限和接线应已核对 |
| 账号 | 以原普通服务用户 SSH 登录，原 SD 卡示例为 `hao`；不要 `sudo python3` |
| 安装路径 | 该用户的 `~/dlp-test`；用户服务在 `~/.config/systemd/user/dlp-control.service` |
| 访问 | 实机 HTTP 80；模拟默认 8081，两者不是同一服务 |
| 安全 | 现场确认光源关闭、任务空闲、无人操作；部署不自动曝光或自检 |
| 恢复 | 优先有线 SSH 或本地键盘／显示器；更新热点可能断开热点和上游 Wi-Fi 连接 |

只有 SD 卡、没有可访问的树莓派时，可以本机打包和模拟，但无法完成下面的实机检查、安装与验收。

在树莓派 SSH 终端核对身份：

```bash
hostname
id
cat /proc/device-tree/model
systemctl --user status dlp-control.service --no-pager
systemctl status dlp-hotspot.service --no-pager
```

首次安装可能显示 unit not found；已有服务则记录运行账号、端口和热点状态。SSH 主机密钥不符时先核对，不关闭主机校验或自动删除旧记录。自定义安装目录、符号链接、服务启动覆盖需先人工审核，不强行套用此流程。

## 2. 一次性系统准备（树莓派 Bash）

已有环境先检查，只补缺项。安装依赖、改权限、改启动配置和重启须单独确认；部署脚本不会自动执行这些操作。

### 依赖与设备接口

按[首次系统准备](README.md#首次系统准备)的顺序操作。先检查，再补缺项。原有 `python3-rpi-lgpio` 已能提供 `RPi.GPIO` 时保留它。不要为解决片选占用而切换 GPIO 后端。系统包安装到树莓派的 `/usr/bin/python3` 环境。

1. 启用接口前备份当前卡的 `config.txt` 和 `cmdline.txt`，记下目录。采用 `/boot/firmware/` 路径的系统先核对 `findmnt /boot/firmware`。旧系统文件可能在 `/boot/`，切勿混写两套路径。
2. 核对 GPIO、I²C、SPI 组权限和用户常驻。标准板用 BCM 7 读取 `SPI_RDY`，BCM 8 作为 CS0。确认没有其他设备使用 CS1 或配置冲突后，在 `config.txt` 的全局 `[all]` 段设置 `dtoverlay=spi0-1cs,cs0_pin=8`。保留硬件 SPI 和 I²C。
3. 在 `cmdline.txt` 原有单行加入一次 `spidev.bufsiz=65536`。不要从镜像或别的卡复制根分区标识。首次扩容后若看到不同标识，用 `findmnt -no SOURCE /`、`lsblk -o NAME,PARTUUID,SIZE` 对照当前卡的启动文件，未核对前不改写。
4. 完成下方端口授权后，在获准的维护窗口统一重启。重新检查 `/dev/i2c-1`、`/dev/spidev0.0`、`/sys/module/spidev/parameters/bufsiz` 和 `gpioinfo`。设备 0 存在时仍可能有片选冲突，见[GPIO 7 冲突](README.md#gpio-7-冲突)。

如果修改后无法启动，先断电，使用读卡器核对同一张卡的启动分区，结合本地控制台或可读取 Linux 分区的恢复环境取回原备份。只恢复本次改动且已核对匹配的启动文件。若需要离机恢复，修改前把备份另存到受控电脑。应用回退不恢复启动文件。

### HTTP 80 端口授权

先检查监听者。若已有服务占用 80，确认其用途，不直接停止：

```bash
sudo ss -ltnp 'sport = :80'
```

在原普通服务用户的终端执行以下授权检查，不在 root 登录会话执行。已有授权文件或符号链接不覆盖：

```bash
if sudo test -e /etc/authbind/byport/80 || sudo test -L /etc/authbind/byport/80; then
    sudo ls -l /etc/authbind/byport/80
    echo '已有授权：请管理员确认当前服务用户有执行权限。'
else
    sudo install -o "$USER" -g "$(id -gn)" -m 0500 /dev/null /etc/authbind/byport/80
fi
test -x /etc/authbind/byport/80 && echo '当前用户具备 80 端口授权'
```

`authbind` 是用户级端口授权，不是只授权某个脚本。不要将网页改为 root、给 Python 设置全局 capability，或放开所有低端口。标准服务通过 `/usr/bin/authbind /usr/bin/python3` 启动；不成功时不会自动改回 8080。

## 3. 准备安装包

通常使用[自动暂存](README.md#3-打包上传并核对)，Mac 和 Windows 都支持。成功后在树莓派进入 `STAGE OK` 输出的完整目录，再执行第 5 节。下列第 3、4 节供手工传输或固定版本维护使用，勿重复解压。

两种来源选一种，不混用版本：

- **固定 v0.2 发布包**：从本项目 `Howardhuang98/OpenDLP` 的 v0.2 Release 下载 `wise-dlp-update.zip` 与 `wise-dlp-update.zip.sha256`，核对两者匹配。该 ZIP 也包含 SSH 部署工具。GitHub 自动生成的 Source code ZIP 不是校验部署包。
- **审核过的当前工作区（Windows PowerShell）**：在项目根目录执行下方打包命令。包包含当前磁盘内容，未提交改动也可能进入包；先审阅，不把它误认为固定标签源码。

```powershell
$deployBundle = ".temp/wise-dlp-$(Get-Date -Format yyyyMMdd-HHmmss).zip"
python deploy/package.py --output $deployBundle
if ($LASTEXITCODE -ne 0) { throw '打包失败，停止部署' }
Get-FileHash -Algorithm SHA256 $deployBundle
```

记录完整 SHA-256。脚本统一文本换行为 LF，并生成逐文件 `manifest.json`；不收集运行数据、模拟设置、隐藏文件、缓存及 `test_*` 测试文件。测试在源码仓库运行，安装包保留运行模块、部署／回退工具和说明文档。同名文件拒绝覆盖，每次重新打包使用新文件名。SHA-256 用于完整性检查，不是独立数字签名；只使用自己审核打出的包或信任的正式发布附件。

如果使用下载附件，把下面上传流程的 `$deployBundle` 设为实际下载的 ZIP 完整路径。发布包固定对应 v0.2 标签；`main` 上的教程可能有后续修订，不能因此覆盖同一标签的发布附件。

## 4. 上传与校验

**macOS 终端**　若尚未打包，在项目根目录运行以下命令。先按[第 2 步](README.md#2-连接并确认身份)设置并核对 `piTarget`。手动上传固定包时将 `deployBundle` 指向已核对来源的 ZIP，跳过打包命令。

```bash
deployBundle=".temp/opendlp-$(date +%Y%m%d-%H%M%S).zip"
python3 deploy/package.py --output "$deployBundle"
shasum -a 256 "$deployBundle"
```

确认上一步成功后执行下列命令，保留上传目录和校验值。随后跳到本节的树莓派 Bash 部分。

```bash
piStage=$(ssh "$piTarget" 'mktemp -d "$HOME/wise-stage.XXXXXXXX"') &&
printf '%s\n' "$piStage" | grep -Ex '/home/[a-zA-Z0-9_-]+/wise-stage\.[a-zA-Z0-9]{8}' &&
scp "$deployBundle" "${piTarget}:${piStage}/release.zip" &&
ssh "$piTarget"
```

**电脑 PowerShell**：按提示填写实际账号和 IP，不使用尖括号占位符。SSH 登录提示的主机身份须自行确认。

```powershell
$piTarget = Read-Host '输入树莓派 SSH 目标，例如 hao@192.168.50.1'
$piStage = ssh $piTarget 'mktemp -d "$HOME/wise-stage.XXXXXXXX"'
if ($LASTEXITCODE -ne 0) { throw '创建暂存目录失败' }
$piStage = ($piStage | Select-Object -Last 1).Trim()
Write-Host "树莓派暂存目录：$piStage"
scp $deployBundle "${piTarget}:${piStage}/release.zip"
if ($LASTEXITCODE -ne 0) { throw '上传失败，停止部署' }
ssh $piTarget
```

记下打印的暂存目录，后续恢复还要使用。上传不会修改运行目录。

**树莓派 Bash**：输入刚才的绝对路径，先比对哈希，匹配后才解压。

```bash
read -r -p '粘贴本次暂存目录绝对路径：' stage_dir
cd -- "$stage_dir" || exit 1
sha256sum release.zip
```

必须与电脑端 SHA-256 完全一致；不一致立即停止。核对成功后，确认此暂存目录内没有旧 `bundle`，再执行：

```bash
test ! -e bundle || { echo 'bundle 已存在，请检查，不覆盖'; exit 1; }
python3 -m zipfile -e release.zip bundle
cd bundle || exit 1
python3 deploy/wise_deploy.py --help
```

后续所有 `wise_deploy.py` 命令均在这个**完整解压包根目录**执行，不在 `~/dlp-test` 中执行。安装前还会核对逐文件清单。保留整个暂存目录，供回退使用。

## 5. 预检查与安装（树莓派 Bash）

### 先检查，不改服务

```bash
sudo -v
python3 deploy/wise_deploy.py check
```

`sudo -v` 由用户在 SSH 终端输入密码，脚本仅调用已有授权下的 `sudo -n`。即使没有热点，检查端口归属也需要该授权；不能新增 NOPASSWD 绕过。`check` 核对身份、布局、依赖、设备访问、linger、端口授权、清单、服务归属和任务状态，不发出曝光／自检命令。

当前源码还读取正在使用的 SPI 缓冲区，低于 65536 或无法读取时停止。用 `gpioinfo` 查询 GPIO 7 的所有者，不申请引脚。识别到 CS1、其他占用或输出模式时停止。出现 `ownership unverified` 时先核对工具、权限和引脚名称，不要把未知状态当作空闲。

只有输出 `CHECK OK`、退出码为 0 且没有未处理的警告才继续。遇到权限不足、端口被其他程序占用、状态不明或 OTA 维护中，先解决原因，不强制安装。

### 在维护窗口安装

需重启热点时，在有线／本地恢复条件下使用持续会话。已有 `tmux` 时可运行 `tmux new -s wise-deploy`，在新会话中重新进入刚才的 `bundle` 目录并执行 `sudo -v` 和 `check`。缺少 tmux 时，先获得安装批准，或使用本地终端。不要在可能断线的普通热点 SSH 会话中直接更新热点。

根据 `check` 输出的 `hotspot installed` 选择**其中一条**：

```bash
# False：没有安装系统热点服务
python3 deploy/wise_deploy.py install --confirm-idle
```

```bash
# True：已有系统热点服务，且已确认允许重启网络和恢复方式
python3 deploy/wise_deploy.py install --confirm-idle --allow-network-restart
```

`--confirm-idle` 表示已经人工确认现场关光、无人操作；`--allow-network-restart` 表示已经取得网络重启许可，不能代替授权。已有热点即使当前停止，也需要第二个参数。

安装过程会：

1. 输出 `Backup ID` 和回退命令，记录后再继续观察。
2. 备份旧应用、用户服务及已有系统热点组件；保留标定、默认设置、网络偏好和日志。
3. 安装完整运行代码、HTTP 80 用户服务及 `ota-system.json` 基线。
4. 更新**已安装**的系统热点脚本／服务，保持原热点运行状态，不创建 Wi-Fi 配置。
5. 启动网页并检查 HTTP；不曝光、不自检、不重启整机。

备份位置：`~/.local/state/wise-dlp/deployments/<备份ID>/`。完整旧应用在 `old-app`；新运行目录只接收清单中的源码、VERSION、LICENSE、OTA 基线和原 `control_data`。其他自定义文件留在备份，依赖它们时须先审核迁移。

**v0.1 升级到这里就完成了代码、端口和已有热点服务的统一迁移**，不要再执行旧教程的 `cp` 或重复更新热点。Environment 类型的 Wi-Fi／TLS 覆盖配置保留；不兼容的启动／安全覆盖会被阻止。

安装失败保留备份和记录，**不会自动回退**。断线后先恢复连接，使用 `tmux attach -t wise-deploy` 查看原安装会话；不要重复启动安装。

## 6. 验收与访问

**树莓派 Bash**：

```bash
python3 deploy/wise_deploy.py verify
cat "$HOME/dlp-test/VERSION"
systemctl --user status dlp-control.service --no-pager
journalctl --user -u dlp-control.service -n 50 --no-pager
curl --fail --silent --show-error -o /dev/null -w '%{http_code}\n' http://127.0.0.1/
hostname -I
```

安装当前源码时版本应为 `v0.3`、页面返回 200、验证报告 `HTTP 80: OK`。`hostname -I` 可能返回多个地址，按局域网／热点接口选择实际 IP。

**客户端浏览器**：

- 同一局域网：`http://<树莓派局域网IP>/`。
- 已有热点：连接 `DLP-Control`，打开 `http://192.168.50.1/`；“无互联网”不妨碍本地控制。
- 当前源码部署应显示 OpenDLP；原 v0.2 发布包仍显示 WISE DLP。核对包的对应版本、原标定与默认参数是否保留，确认不是“模拟模式”。
- 如果启用了热点，分别从热点和局域网验证，不只看服务 active。
- 旧的 `:8080` 入口不再使用；原有可选 HTTPS 仍须单独验证证书和入口。

`verify` 只验软件服务／HTTP，不触发自检，不证明网络切换、光输出或物理关光正常。硬件自检、测试曝光和断电测试均应在实验室防护及单独授权下进行。

## 7. 可选：首次建立热点

已有 SD 卡热点或 `check` 显示已安装时**跳过本节**。脚本安装步骤已负责更新它，不要卸载重装。只有确认没有现成系统热点服务／同名网络配置，网页 HTTP 80 可用、设备空闲并有恢复入口时，才执行：

```bash
sudo apt install network-manager iw dnsmasq-base
sudo bash "$HOME/dlp-test/network/install-hotspot.sh"
```

它创建 `dlp-concurrent-ap` 配置、`DLP-Control` 开放热点（192.168.50.1），并启用系统 `dlp-hotspot.service`。同名配置存在时会拒绝；先检查来源，不为了绕过错误而删除。并发运行要求网卡支持 managed + AP，当前实现由 `wlan0` 联网、`ap0` 同信道提供热点，不保证任意网卡都兼容。

```bash
systemctl status dlp-hotspot.service --no-pager
sudo journalctl -u dlp-hotspot.service -n 50 --no-pager
nmcli device status
```

首次建立的热点不在之前应用安装的旧系统备份中；应用回退不会替你撤销这项额外配置。维护与撤销见 [热点说明](../docs/concurrent-wifi.md)。

## 8. 可选：网页 Wi-Fi 与 OTA

### 准备 Wi-Fi 权限

热点／连接 Wi-Fi 的保存偏好默认均开启，但**网页网络写操作默认禁用**。若希望在网页搜索、填密码和连接网络，先配置：

```bash
sudo apt install network-manager python3-dbus
nmcli general permissions
```

管理员须确认原服务用户具备 NetworkManager 的 `settings.modify.system`、`network-control` 及 Wi-Fi 扫描权限；创建网络时仅接受 `GetPermissions` 的 `yes`，不接受 `auth`／`no`。权限不足交由管理员按设备策略处理，不设置所有用户可用的宽泛 polkit 规则，不把网页改成 root。

双开关／默认网络还需要系统热点控制器的新鲜 v2 心跳。未安装该控制器的纯局域网部署不能只设置环境变量就获得完整网络面板功能。

### 启用所需功能

在原服务用户终端编辑覆盖配置，**保留已有 Wi-Fi／TLS 环境变量**：

```bash
systemctl --user edit dlp-control.service
```

只加入确实需要的行；两项互相独立：

```ini
[Service]
Environment=DLP_ALLOW_WIFI_SWITCH=1
Environment=DLP_ALLOW_OTA=1
```

确认设备空闲后执行：

```bash
systemctl --user daemon-reload
systemctl --user restart dlp-control.service
```

保存浏览器草稿再刷新，获取新的请求令牌。

- **Wi-Fi**：设置 → 搜索 Wi-Fi → 选择网络、填密码 → 添加并连接 → 刷新确认 IP；需要默认连接时再“设为默认”。提交成功不等于已联网。暂不支持企业／802.1X 认证和门户网页登录。切换或关闭网络可能立刻断线，没有自动回退。
- **OTA**：设置 → 软件更新 → 检查更新 → 确认安装。固定抓取本项目 GitHub 正式 Release 的 ZIP 和校验附件，不跟随 `main`，不定时检查、不自动安装。只有正式发布的版本高于已安装版本时才可升级。
- OTA 仅更新兼容应用代码，不安装系统依赖、不修改系统服务／热点组件。基线不匹配时走 SSH，不手工伪造 `ota-system.json`。

HTTP 可直接提交 Wi-Fi 密码，但传输不加密；网页无账户认证，任何可访问控制台的人可能执行已启用的操作。仅在可信受控网络启用，不开放公网端口。HTTPS／SSH 隧道仍可选。细节见 [网络权限与传输说明](../docs/calibration-settings.md#实机一次性部署) 和 [OTA 说明](../docs/ota.md)。

## 9. 失败与回退

### SSH 部署失败／需回旧版

保留暂存包、备份和 `record.json`，先确认失败阶段及光源关闭。进入本次完整解压包根目录，输入安装时记录的真实备份 ID：

```bash
read -r -p '输入本次 Backup ID：' backup_id
cat "$HOME/.local/state/wise-dlp/deployments/$backup_id/record.json"
```

确认记录匹配本次部署、已有旧应用，且不处于 OTA 维护后，再执行**对应的一条**：

```bash
# 本次部署未包含系统热点
sudo -v
python3 deploy/wise_deploy.py rollback "$backup_id" --confirm-idle
```

```bash
# 本次部署包含系统热点，已确认允许网络重启且有恢复入口
sudo -v
python3 deploy/wise_deploy.py rollback "$backup_id" --confirm-idle --allow-network-restart
```

脚本成套恢复旧应用、用户服务和匹配的系统热点备份；替换下来的内容保留为 `displaced-*`。保留部署后产生的 `control_data`，不会静默恢复旧参数；配置跨版本兼容性需人工复核。

按记录中的 `old_port` 验证，例如旧版为 8080：

```bash
python3 deploy/wise_deploy.py verify --port 8080
```

旧版为 80 则用默认 `verify`；旧服务原本停止则保持停止，首次安装回退没有旧服务可验证。回退不撤销管理员另行安装的依赖、端口授权、linger 或网络配置，不自动删除历史备份。

### OTA 失败／断电后一直显示维护

这是另一种事务，不能当作 SSH 部署备份直接回退，也不要删除状态文件强行解锁。先查 `wise-dlp-ota.service` 日志和 `~/.local/state/wise-dlp/ota/status.json`，按 [OTA 人工恢复流程](../docs/ota.md#失败断电与-ssh-恢复) 核对应用与配置再恢复。

## 10. 常见问题

| 现象 | 检查与处理 |
| --- | --- |
| `sudo -n`／权限检查失败 | 原服务用户在同一终端运行 `sudo -v`；无既有权限请管理员处理，不新增免密规则 |
| `Failed to connect to bus` | 用原用户正常 SSH 登录，检查用户 systemd 与 linger；不要用 root／`sudo systemctl --user` 代替 |
| 80 端口 Permission denied／被占用 | 检查 authbind、授权文件及监听者归属；不要直接杀其他服务或启用 root 网页 |
| 找不到 PIL／GPIO／smbus／spidev | 检查系统 Python 的 apt 依赖；模拟环境或虚拟环境有包不代表实机服务有包 |
| GPIO busy，报错位于 SPI_RDY | 检查 GPIO 7 是否被 spi0 CS1 占用，参考[单片选设置](README.md#gpio-7-冲突) |
| I²C／SPI 不可访问 | 核对接口、设备节点、用户组；权限更新后重新登录，启动参数更新后安排重启 |
| 网络开关不可用／状态待应用 | 检查新版系统热点服务、v2 心跳（超过 90 秒视为失效）、网页空闲状态与修订应用结果 |
| 网络权限 `auth`／`no` | 核对服务用户权限和 DBus 依赖；网页不弹出系统授权，也不会提权 |
| 更新后请求令牌错误 | 先记录未保存草稿，再刷新页面；同版本重启也会更换令牌 |
| OTA 无新版本／需要 SSH | 检查正式 Release、数字版本和两个附件；版本相同不更新，系统基线改变必须 SSH |
| SSH 中断 | 从有线／本地入口恢复，先查看原 tmux 会话和备份记录，不重复安装或盲目切网 |
| 热点连上但网页打不开 | 先查网页服务和本机 HTTP，再查热点；电脑 `127.0.0.1` 不是树莓派地址 |

## 部署交接清单

- 目标主机、原服务用户、安装版本及包 SHA-256。
- 备份 ID、暂存包位置、回退命令及旧端口。
- 网页 HTTP 验证、实际局域网／热点访问结果。
- 原标定／参数是否保留，Wi-Fi 与 OTA 是否显式启用。
- 未完成的实机验收项目；不得仅凭 HTTP 200 宣称投影硬件可用。
