# 把 OpenDLP 安装到树莓派

目标是在同一局域网打开 `http://树莓派IP/`，退出 SSH 后仍能使用。以下步骤适用于当前源码，电脑可用 macOS 或 Windows。树莓派端以 **Pi Zero 2 W、Raspberry Pi OS Lite 64 位（Debian 13 / Trixie）、Python 3.13、Mars 4 DLP 标准接线**为例。

| 你的情况 | 从哪里开始 |
| --- | --- |
| 新卡，或已决定清空旧卡 | [烧录系统](#烧录系统)，再按第 1～7 步操作 |
| 系统已装好，首次安装 OpenDLP | 第 1 步。首次系统准备完成后通常只需重启一次 |
| 已装 OpenDLP 或旧版 WISE DLP | 第 1、2 步确认设备，跳到第 3 步。保留原用户、运行数据和网络，按检查结果补缺项 |
| 网页能开，曝光报 `GPIO busy` | 先看[GPIO 7 冲突](#gpio-7-冲突)，无需重装系统或程序 |
| 只有电脑，想先看界面 | [本机预览](../docs/local-preview.md)，不连接硬件 |

**安全范围**　接线时断电。部署前确认光源关闭、没有曝光、自检或更新任务、无人操作，并准备本地键盘和显示器等恢复入口。网页没有账户认证，HTTP 不加密，只在可信、受控的局域网使用。部署命令不会自动曝光、自检、重启树莓派或新建热点。

## 烧录系统

**在电脑上操作。已有系统升级请跳过本节。**

1. 旧卡若有需要保留的标定、历史、Wi-Fi 或密钥，先备份。如果要保留整机状态，备份整卡。普通源码包不含这些数据。核对读卡器和容量，拔掉无关移动盘。Mac 可用 `diskutil list external physical` 辅助核对，磁盘编号每次可能变化。
2. 安装[官方 Raspberry Pi Imager](https://www.raspberrypi.com/software/)。设备选择实际型号，系统选 **Raspberry Pi OS Lite (64-bit)**，核对 Trixie 版本。存储设备选择目标 SD 卡。**写入会覆盖原分区**。普通重装直接写镜像即可，省去格式化和整卡写零。需要安全销毁旧数据时请另按介质管理规范处理。
3. 在 Imager 自定义设置里填下表。只在本机输入密码。将卡交给别人前，注意启动分区可能含联网凭据。
4. 开始写入，完成 Imager 自带的校验后安全弹出。Mac 如提示无法读取 Linux 分区，选择忽略，切勿初始化。若手工写卡后 macOS 已在启动分区创建索引或写入配置，整段哈希可能改变。校验异常应先排查，不能仅凭出现索引目录就判定无误。
5. 断电插卡、上电，首次启动等待几分钟完成扩容和配置。仅把卡插在电脑上还不能完成 SSH 部署。

| Imager 设置 | 怎么填 |
| --- | --- |
| 主机名 | 例如 `opendlp`，同一网络内保持唯一 |
| 用户 | 例如 `hao`，设置独立强密码。后续使用实际用户名 |
| Wi-Fi | Zero 2 W 只支持 **2.4 GHz**。填可互访的个人 Wi-Fi 名称和密码，注意大小写。实测使用 WPA2。访客隔离、校园认证或门户网络可能阻止 SSH |
| 地区和时间 | 按所在地设置无线监管区域和时区。中国大陆示例为 `CN`、`Asia/Shanghai` |
| 远程访问 | 开启 SSH，选择密码登录或已有公钥。使用公钥时仍需确认你能在设备上完成 sudo 授权 |

## 1. 找到设备，打开项目目录

**电脑**　进入含 `README.md`、`src/`、`deploy/` 的项目根目录。Mac 用“终端”，可输入 `cd ` 后拖入项目文件夹并回车。Windows 在文件资源管理器的项目目录地址栏输入 `powershell` 并回车。未下载项目时，可先在准备存放项目的目录运行：

```shell
git clone https://github.com/Howardhuang98/OpenDLP.git
cd OpenDLP
```

电脑需要 Python 3 和 OpenSSH 客户端。若使用已有源码，请确认它包含 `deploy/stage.py`。旧 v0.2 发布附件保留了原项目名和更新源，迁移时用当前源码。

在路由器的客户端列表按主机名找 IP，或在树莓派本地运行 `hostname -I`。下文用 `hao@192.168.1.25` 作示例，**换成你的账号和地址**。也可先试 `hao@opendlp.local`，若无法解析，改用实际 IP。Zero 2 W 没有板载网口，可用 Wi-Fi、兼容的 USB 网卡或本地终端。

## 2. 连接并确认身份

**电脑**　下面两组只执行适合你电脑的一组。保留这个终端窗口，后续继续用 `piTarget`。

**macOS 终端**

```bash
python3 --version
ssh -V
piTarget='hao@192.168.1.25'
ssh "$piTarget"
```

**Windows PowerShell**

```powershell
python --version
ssh -V
$piTarget = Read-Host '输入树莓派的 用户名@IP地址'
ssh $piTarget
```

首次连接先核对主机指纹，可在树莓派本地运行 `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` 比对 ED25519 指纹。确认后输入 `yes`。提示输入密码时，输入树莓派用户的密码并回车，屏幕不会显示字符。遇到主机密钥变更先停下核对，不要关闭校验。

**树莓派 SSH**　出现类似 `hao@opendlp:~ $` 的提示符后执行：

```bash
hostname
id
cat /proc/device-tree/model; echo
grep PRETTY_NAME /etc/os-release
/usr/bin/python3 --version
hostname -I
df -h "$HOME"
systemctl --user show dlp-control.service -p LoadState -p ActiveState -p FragmentPath
systemctl show dlp-hotspot.service -p LoadState -p ActiveState -p FragmentPath
```

首次安装通常两项都是 `LoadState=not-found`。刚烧录的系统可用 `cloud-init status --wait` 等待初始化完成。若返回错误，先处理系统配置问题。已有服务请确认运行用户和安装位置。使用其他账号、非标准目录、符号链接或自定义启动命令时先查[高级维护参考](ADVANCED.md)。

**旧版升级**　执行 `exit` 回到电脑，跳到[第 3 步](#3-打包上传并核对)。**新系统**　保持 SSH 登录，继续下一节。

## 首次系统准备

**以下命令在树莓派 SSH 中逐组执行。** 已完成的项目可以跳过。每次遇到报错都先停下排查。安装依赖、改设备权限和启动文件、授权端口及重启前，须取得设备管理员同意。

### 安装依赖，保留已有 GPIO 驱动

```bash
sudo apt update
sudo apt install --no-remove python3 python3-numpy python3-pil python3-smbus python3-spidev authbind gpiod ffmpeg
/usr/bin/python3 -c 'from importlib.util import find_spec; print(find_spec("RPi.GPIO") if find_spec("RPi") else None)'
```

看到 `ModuleSpec` 表示能找到 GPIO 模块。本次树莓派预装的 `python3-rpi-lgpio` 已提供 `RPi.GPIO`，保留即可。**仅在显示 `None` 时**，在上述 Trixie 环境执行 `sudo apt install --no-remove python3-rpi-lgpio`，再检查一次。已有可用的 `python3-rpi.gpio` 时也不要叠装。若 apt 要移除现有驱动，先停下核对。只在需要持续会话时安装 `tmux`。

### 备份启动文件

在启用接口之前备份两个原文件。以下操作针对本次使用的 `/boot/firmware` 路径，找不到文件时先核对系统，不要创建空文件。

```bash
boot_backup=$(mktemp -d "$HOME/opendlp-boot.XXXXXXXX") &&
cp /boot/firmware/config.txt /boot/firmware/cmdline.txt "$boot_backup/" &&
cmp /boot/firmware/config.txt "$boot_backup/config.txt" &&
cmp /boot/firmware/cmdline.txt "$boot_backup/cmdline.txt" &&
printf '启动配置备份：%s\n' "$boot_backup"
```

记下输出目录。它独立于后面的应用备份。**没有看到备份路径就不要继续改启动文件。**

### 一次配好接口和开机运行

```bash
grep -nE '^[[:space:]]*(\[|include|dtparam=(i2c_arm|spi)=|dtoverlay=.*spi)' /boot/firmware/config.txt
ls /boot/firmware/overlays/spi0-1cs.dtbo
id -nG
```

确认是标准接线，且没有其他设备使用 CS1。若已有定制 `spi0-*`、其他片选设备或引入的配置文件，先核对映射，避免覆盖或叠加。Zero 2 W 上 `[pi5]` 段的 `nospi10` 不对应 SPI0。启用缺少的接口和用户常驻服务：

```bash
sudo raspi-config nonint do_i2c 0
sudo raspi-config nonint do_spi 0
sudo loginctl enable-linger "$USER"
```

`id -nG` 缺少 `gpio`、`i2c` 或 `spi` 时再执行 `sudo usermod -aG gpio,i2c,spi "$USER"`，重新登录或重启后生效。常驻服务让网页在退出 SSH 后继续运行并支持开机启动。

### GPIO 7 冲突

OpenDLP 的 FPGA 使用 `/dev/spidev0.0`。默认双片选可能把 **BCM 7** 配成输出，而驱动要用同一根线读取 `SPI_RDY`。即使网页和 SPI 设备都正常，也可能在首次曝光时报 `lgpio.error: 'GPIO busy'`。

| 引脚 | 正确用途 | 空闲时用 `gpioinfo` 查看 |
| --- | --- | --- |
| BCM 7（排针 26） | FPGA 就绪信号 `SPI_RDY` | 输入，没有 `spi0 CS1` 或其他占用者 |
| BCM 8（排针 24） | SPI0 的片选 CS0 | `spi0 CS0`，保留设备 0 |

已装设备排障时先运行 `gpioinfo | grep -E '"(GPIO7|GPIO8|SPI_CE1_N|SPI_CE0_N)"'`，并核对报错在 `GPIO.setup(self.SPI_RDY, GPIO.IN)`。如果是其他引脚或其他占用者，先查对应设备或进程，不要强制改引脚。只修复此冲突时也要先关光、确认空闲、[备份启动文件](#备份启动文件)并确认没有其他 CS1 设备。

仅修复此问题时，完成本段后直接前往[重启并核对](#重启一次并核对)。

标准接线使用默认双片选时，运行 `sudo nano /boot/firmware/config.txt`。保留全局 `dtparam=i2c_arm=on` 和 `dtparam=spi=on`。在最后一个 `[all]` 段中加入下列设置，已有同一行则不重复。若末尾是其他型号的条件段，先另起一行写 `[all]`。

```ini
dtoverlay=spi0-1cs,cs0_pin=8
```

用 `Ctrl+O`、回车保存，`Ctrl+X` 退出。该配置只保留片选 CS0。不要照搬 Photon Ultra 并行视频板的禁用 SPI、切换 DPI 或批量改写 GPIO 步骤。这里使用的是 [Mars 4 SPI 接口](https://github.com/openMLA/elegoo-mars-4-dlp-controller/blob/HEAD/software-setup.md)。

### SPI 缓冲区

运行 `cat /boot/firmware/cmdline.txt`。如果已有 `spidev.bufsiz=65536`，跳过编辑。若已有其他值先核对，不要重复追加。若没有，执行：

```bash
sudo nano /boot/firmware/cmdline.txt
```

在**原有单行末尾**添加一个空格和 `spidev.bufsiz=65536`，保存退出。不要换行、替换整行或照抄其他卡的 `root=PARTUUID`。首次扩容后磁盘标识可能更新，以当前卡的启动文件为准。使用 `cat -n /boot/firmware/cmdline.txt` 确认只有一条非空参数行。

### 授权网页使用 80 端口

运行 `sudo ss -H -ltnp 'sport = :80'`。有输出时先核对监听者，不能直接停止其他程序。首次安装、端口空闲且获准后，给当前普通用户授权：

```bash
if sudo test -e /etc/authbind/byport/80 || sudo test -L /etc/authbind/byport/80; then
    sudo ls -l /etc/authbind/byport/80
else
    sudo install -o "$USER" -g "$(id -gn)" -m 0500 /dev/null /etc/authbind/byport/80
fi
test -x /etc/authbind/byport/80 && echo '80 端口授权已就绪'
```

已有文件或链接先核对归属，不覆盖。此授权允许该用户的程序绑定 80 端口。不要用 root 运行网页，也不要放开全局权限。

### 重启一次并核对

接口、组权限和启动配置都处理完，确认现场允许重启后再执行 `sudo reboot`。SSH 断开属正常现象。等设备重新联网，在电脑上运行 `ssh "$piTarget"`。若超时，等待 Wi-Fi 恢复并重新核对路由器分配的 IP；地址改变时按第 2 步更新变量。

**重新登录树莓派后**，检查实际生效值：

```bash
ls -l /dev/i2c-1 /dev/spidev0.0
cat /sys/module/spidev/parameters/bufsiz
gpioinfo | grep -E '"(GPIO7|GPIO8|SPI_CE1_N|SPI_CE0_N)"'
loginctl show-user "$USER" -p Linger
```

两个设备都应存在，缓冲区应为 `65536` 或更大，GPIO 7 空闲、GPIO 8 保留 CS0，且显示 `Linger=yes`。在标准单片选配置下 `/dev/spidev0.1` 消失是预期结果。遇到冲突先解决，不能用曝光试错。

首次安装执行 `exit` 回到电脑。已上传的设备可直接回到本次 `bundle` 目录重新运行检查。仅修复已有服务的启动配置时，按第 7 步验证原服务即可，不需要重复安装。

## 3. 打包上传并核对

**电脑项目根目录**　确认当前文件可信，未提交的改动也会打进包中。使用第 2 步已核对并记录主机密钥的同一地址。

**macOS**

```bash
python3 deploy/stage.py "$piTarget"
```

**Windows PowerShell**

```powershell
python deploy/stage.py $piTarget
```

`stage.py` 调用 `package.py` 在本机 `.temp/` 创建新 ZIP，通过一次 SSH 连接写入树莓派新建的私有目录，核对 SHA-256 后才解压。校验值用于发现传输损坏，无法为不可信源码背书。它不安装依赖、不改运行目录、不重启服务。登录密码只在终端的 SSH 提示中输入。

## 4. 记录结果并重新登录

本段命令应正常退出。看到以下三项才继续。示例路径每次都不同：

```text
SHA256: …（本机安装包的 64 位十六进制校验值）
release.zip: OK
STAGE OK: /home/hao/wise-stage.A1b2C3d4/bundle
```

保存 SHA-256 和 **STAGE OK 后的整条路径，包含末尾的 `/bundle`**。上传失败时不要使用残缺目录。若需手动上传、使用旧版发布包或分步排查，见[手动打包与校验](ADVANCED.md#4-上传与校验)。

仍在电脑上，Mac 和 PowerShell 都可执行：

```shell
ssh "$piTarget"
```

## 5. 预检查

**树莓派 SSH**　先单独执行第一行，按提示粘贴完整路径并回车，再执行下面两行。手动上传时使用解压后的 `bundle` 目录。

```bash
read -r -p '粘贴 STAGE OK 后的完整路径：' bundle_dir
cd -- "$bundle_dir" || exit 1
sudo -v && python3 deploy/wise_deploy.py check
```

`sudo -v` 可能再次要求输入树莓派密码，用于检查端口归属。安装始终使用普通账号。看到 `BLOCKED/FAILED` 时先解决提示的问题。若提示 `GPIO7 (SPI_RDY) ownership unverified`，即使有 `CHECK OK`，仍需核对 `gpiod`、用户权限和实际引脚归属。

看到 `CHECK OK` 且没有未处理警告，按同一行的 `hotspot installed` 选下一步。检查通过表示可以进入安装，不代表已完成安装或实机曝光验收。

## 6. 安装

**树莓派 SSH，仍在 `bundle` 目录。** 安装会短暂停止原服务。确认光源已关、设备空闲、无人使用、没有 OTA 维护后，再选择下列一个分支。`--confirm-idle` 表示你已完成现场确认。

### A. hotspot installed=False

```bash
python3 deploy/wise_deploy.py install --confirm-idle
```

### B. hotspot installed=True

即使现有热点已停用，也选此分支。更新热点可能断开 Wi-Fi 和 SSH，先确认允许网络重启，准备好有线或本地恢复入口。使用 `tmux new -s opendlp-deploy` 新建持续会话。若提示会话已存在，先用 `tmux attach -t opendlp-deploy` 检查原进度，不重复安装。缺少 tmux 时经批准执行 `sudo apt install tmux`，再创建会话。

新会话内重复第 5 步，包括粘贴完整路径、`sudo -v` 和检查。再次确认结果后执行：

```bash
python3 deploy/wise_deploy.py install --confirm-idle --allow-network-restart
```

### 保存恢复信息

记录 `Backup ID`、`Recovery` 和本次 `bundle` 路径。看到 `Installed.` 再继续。备份保存在 `~/.local/state/wise-dlp/deployments/<备份ID>/`。首次安装没有旧应用可以恢复。旧版升级保留原有标定、参数和历史。

断线后先查看原 tmux 会话或备份目录中的 `record.json`。失败不会自动回退，不要直接重装。参考[回退流程](ADVANCED.md#9-失败与回退)。应用回退不会撤销依赖、端口授权、用户常驻和启动文件修改。

## 7. 验证网页和开机服务

**树莓派 SSH，本次 `bundle` 目录**

```bash
python3 deploy/wise_deploy.py verify
systemctl --user is-enabled dlp-control.service
systemctl --user is-active dlp-control.service
cat "$HOME/dlp-test/VERSION"
hostname -I
```

应看到 `HTTP 80: OK; service online`、`enabled`、`active` 和版本号。若只是查看已安装服务，找不到原包可先运行其余四行和 `curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1/`，预期返回 200。不要为找回 `verify` 重装服务。

**电脑或手机**　在同一局域网打开 `http://192.168.1.25/`，使用实际 IP。已有 `DLP-Control` 热点的设备还要连接热点，单独试 `http://192.168.50.1/`。首次安装不会创建该热点。

- 确认标题为 OpenDLP，页面显示服务在线，能打开“投影”和“设置”。升级时检查标定、参数和历史是否保留。
- 退出 SSH 后刷新，确认仍能访问。`enabled` 表示已设为自启动。下一次获准重启后，再从电脑打开网页确认实际自启动结果。
- 软件验收至此结束。投影验证需在现场采取紫外光防护、确认可以安全关光后单独安排。不要以重复曝光判断网页是否可用。

## v0.4 相机与录像（可选）

只做普通投影，可以先跳过本节。相机接好后再按需要启用：

| 想使用的功能 | 还需要什么 |
| --- | --- |
| 工业相机预览、单拍 | Aravis 0.8、GI、NumPy、Pillow，以及服务用户的 USB 访问权限 |
| 三轮视觉标定、自动尺寸测量 | 支持 ChArUco 棋盘生成和检测的 OpenCV（`cv2.aruco`）；实机视觉试验还需管理员显式开启 `DLP_ALLOW_VISION=1` |
| 保存曝光视频 | FFmpeg 与 libx264 编码器；默认录制曝光前后各 5 秒 |

**在树莓派 SSH 中**检查录像工具，不会启动相机或光源：

```bash
ffmpeg -version
ffmpeg -encoders | grep libx264
```

应能看到 FFmpeg 版本和 `libx264`。未安装时，经管理员确认执行 `sudo apt install --no-remove ffmpeg`。其他相机依赖、局域网访问授权与操作步骤见[相机部署说明](../docs/camera.md#连接)，不要直接把电脑上的 pip 命令照搬到系统 Python。

升级后刷新网页。在「设置 → 曝光」调整前后录像时间；投影页勾选「保存曝光视频」，结束后到历史详情查看 MP4。视觉标定在「设置 → 标定」，工件拍照在投影页相机按钮；底图是单张照片，工件移动后点击「重拍」。

OTA 只换应用文件，不补装这些系统依赖。旧 v0.2 更新源需先通过 SSH 迁移。新增视觉与录像流程已做模拟测试，尚需在实际相机、树莓派与 DLP 上验收。

## 本次实机结果

Pi Zero 2 W 重启后网页自动上线。单片选配置下，SPI0.0 保持打开时 BCM 6、19、7、13 均能申请为输入。现场随后确认看到了投影图案。该次日志记录 2560 × 1440 图像分 60 次传输，约 0.414 秒，设定 900 帧（约 15 秒）。这些是单次记录，不是性能门槛或推荐曝光参数。

出现 `PRINT ACTIVE did not go high` 时要看后续记录。该次随后出现 `Exposure confirmed by PRINT_ACTIVE`，且任务已完成。信号只能说明程序曾读到高电平，未测量实际发光时长、剂量或关光安全性。详见[曝光日志判读](../docs/web-control.md#曝光日志判读)。

## 交给 AI 帮你部署

先按第 2 步确认能登录，密码只在终端输入。可复制下方文字并提供实际地址和账号。

> 请通过 SSH 部署当前 OpenDLP 源码。先读 deploy/README.md、deploy/AI_DEPLOY.md 和 deploy/ADVANCED.md。核对主机、原账号、设备型号、旧服务、空闲状态和恢复入口。先报告缺项，安装软件、修改权限、改启动文件或重启前征得确认。保留可用的 GPIO 驱动，核对 GPIO 7 与 SPI0 CS1 是否冲突，备份两个启动文件。使用 stage.py 暂存校验，按 check、install、verify 执行。保留标定、历史和网络，禁止自动曝光、自检或开启热点。报告实际访问地址、备份位置、版本、校验值、回退方法及未验证项。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 找不到 `python` 或 `ssh` | Mac 用 `python3`，Windows 可试 `py -3`，在可选功能安装 OpenSSH 客户端 |
| 找不到 `deploy/stage.py` | 确认当前在项目根目录且源码包含该脚本。旧包可按[手动上传流程](ADVANCED.md#4-上传与校验)操作 |
| `.local` 无法解析，或 SSH 超时 | 核对实际 IP、2.4 GHz Wi-Fi、SSH 开关、同一局域网和客户端隔离。路由器可为设备保留 DHCP 地址 |
| `Host key verification failed` | 用第 2 步的相同主机名或 IP 先交互核对指纹。若已记录的指纹不同，先查明更换原因 |
| `sudo -n` 失败 | 在同一 SSH 或 tmux 会话用 `sudo -v`，不要配置全局免密 |
| 缺少 Python 模块 | 在树莓派用系统 Python 检查并补依赖，见[首次系统准备](#首次系统准备) |
| `GPIO busy` 或 SPI 缓冲区只有 4096 | 核对[片选](#gpio-7-冲突)和[缓冲区](#spi-缓冲区)，重启后检查实际值 |
| 网页打不开或令牌失效 | 先检查服务和 IP。重启服务后刷新页面，重新获取请求令牌 |
| 网页网络按钮不可用 | 先完成基本部署，再按需要配置[热点](ADVANCED.md#7-可选首次建立热点)、[网页 Wi-Fi 与 OTA](ADVANCED.md#8-可选网页-wi-fi-与-ota) |

`wise_deploy.py`、`wise-stage`、`dlp-test` 等名称为兼容旧版而保留。更多诊断和恢复步骤见[高级维护参考](ADVANCED.md)。
