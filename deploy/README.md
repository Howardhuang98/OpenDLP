# 把 OpenDLP 安装到树莓派

适用于 Pi Zero 2 W、Raspberry Pi OS Lite 64 位（Debian 13 / Trixie）和 Mars 4 DLP 标准接线。安装完成后，在同一局域网访问 `http://树莓派IP/`，退出 SSH 后网页仍可用。

| 当前状态 | 从这里开始 |
| --- | --- |
| 新 SD 卡 | [烧录系统](#烧录系统)，然后按第 1–7 步操作 |
| 已装系统，首次部署 | 第 1、2 步 → [首次系统准备](#首次系统准备) → 第 3–7 步 |
| 更新已有设备 | 沿用原账号和系统，完成第 1、2 步，[核对生效值](#重启一次并核对)后转第 3 步 |
| 只想在电脑上试用 | [本机模拟](../docs/local-preview.md) |

**开始前**　断电接线。安装时确认 UV 已关、设备空闲、无人操作，并准备本地键盘和显示器等恢复入口。网页使用明文 HTTP，无账户认证，仅限可信网络。

## 烧录系统

写入会覆盖目标卡。先备份要保留的数据，核对读卡器和容量。已有系统升级无需重写卡。

1. 用[官方 Raspberry Pi Imager](https://www.raspberrypi.com/software/) 选择树莓派型号、Raspberry Pi OS Lite (64-bit) 和目标 SD 卡。
2. 在自定义设置中填入主机名、用户名和密码或公钥，开启 SSH。示例主机名 `opendlp`，用户名 `hao`。
3. 配置能与电脑互访的 **2.4 GHz Wi-Fi**，选择实际无线地区和时区。中国大陆可选 `CN`、`Asia/Shanghai`。
4. 写入并校验，安全弹出。断电插卡再上电，等待几分钟完成首次启动。

## 1. 找到设备，打开项目目录

**电脑**　从路由器客户端列表查树莓派 IP，或在树莓派本地执行 `hostname -I`。下文以 `hao@192.168.1.25` 为例，请换成实际账号和 IP。

准备 Python 3、OpenSSH 和项目源码。已有源码时进入含 `deploy/stage.py` 的项目根目录。首次下载可用 Git 执行以下命令。

```shell
git clone https://github.com/Howardhuang98/OpenDLP.git
cd OpenDLP
```

## 2. 连接并确认身份

**电脑**　按系统选择一组命令，保留终端窗口，后面还要使用 `piTarget`。

**macOS 终端**

```bash
piTarget='hao@192.168.1.25'
ssh "$piTarget"
```

**Windows PowerShell**

```powershell
$piTarget = Read-Host '输入树莓派的 用户名@IP地址'
ssh $piTarget
```

首次登录时，可在树莓派本地用 `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` 核对 ED25519 指纹，匹配后接受。指纹变化时先查明原因。密码输入时不显示字符。

**树莓派 SSH**　核对设备、账号、系统和服务。

```bash
hostname
id
cat /proc/device-tree/model; echo
grep PRETTY_NAME /etc/os-release
/usr/bin/python3 --version
df -h "$HOME"
systemctl --user show dlp-control.service -p LoadState -p ActiveState -p FragmentPath
systemctl show dlp-hotspot.service -p LoadState -p ActiveState -p FragmentPath
```

首次安装通常显示 `LoadState=not-found`。已有安装应使用运行 `~/dlp-test` 的普通账号。自定义目录或服务启动方式见[高级维护参考](ADVANCED.md)。

已配置的设备可直接[核对生效值](#重启一次并核对)，无需重复修改或重启。核对后执行 `exit` 回到电脑。

## 首次系统准备

以下命令均在**树莓派 SSH** 中执行。只补缺项，取得管理员授权后再安装软件、改启动文件、调整权限或重启。

### 安装依赖

```bash
sudo apt update
sudo apt install --no-remove python3 python3-numpy python3-pil python3-smbus python3-spidev authbind gpiod
/usr/bin/python3 -c 'from importlib.util import find_spec; print(find_spec("RPi.GPIO") if find_spec("RPi") else None)'
```

显示 `ModuleSpec` 就保留现有 GPIO 驱动。仅当显示 `None` 时，在上述 Trixie 系统执行 `sudo apt install --no-remove python3-rpi-lgpio` 并复查。相机与录像的依赖见[可选功能](#相机与录像)。

### 备份启动文件

```bash
boot_backup=$(mktemp -d "$HOME/opendlp-boot.XXXXXXXX") &&
cp /boot/firmware/config.txt /boot/firmware/cmdline.txt "$boot_backup/" &&
cmp /boot/firmware/config.txt "$boot_backup/config.txt" &&
cmp /boot/firmware/cmdline.txt "$boot_backup/cmdline.txt" &&
printf '启动配置备份：%s\n' "$boot_backup"
```

看到并记录备份路径后再继续。应用回退不会还原这两个文件。

### 配置投影接口

I²C 负责设置投影控制器，SPI0 通过 `/dev/spidev0.0` 传输图像。标准板只用一个片选，另一根引脚留给 FPGA 返回就绪信号。

| 引脚（BCM） | 排针 | 用途 |
| --- | --- | --- |
| 7 | 26 | `SPI_RDY` 输入，留给 OpenDLP 读取 |
| 8 | 24 | SPI0 的 CS0，选中 FPGA |

先检查已有配置。确认无其他设备使用 CS1，且没有重复或自定义的 SPI0 覆盖项。若有 `include`，一并检查引入的文件。

```bash
grep -nE '^[[:space:]]*(\[|include|dtparam=(i2c_arm|spi)=|dtoverlay=.*spi)' /boot/firmware/config.txt
ls /boot/firmware/overlays/spi0-1cs.dtbo
sudo nano /boot/firmware/config.txt
```

在全局 `[all]` 段中确保以下三项各生效一次。已有的行直接修改，不重复追加。若文件末尾是特定机型的配置段，先另起一行写 `[all]`。

```ini
dtparam=i2c_arm=on
dtparam=spi=on
dtoverlay=spi0-1cs,cs0_pin=8
```

按 `Ctrl+O`、回车保存，再按 `Ctrl+X` 退出。

### SPI 缓冲区

全幅灰度图分块传输，每块最多包含 2560 × 24 = 61,440 字节的像素数据。将 SPI 缓冲区设为至少 65,536 字节，给传输头留出空间。

```bash
sudo nano /boot/firmware/cmdline.txt
```

在**原有单行**末尾加一个空格和 `spidev.bufsiz=65536`。已有此参数时只调整数值，保留更大的有效值。不要换行或改动 `root=PARTUUID`。保存后用 `cat -n /boot/firmware/cmdline.txt` 核对。

### 配置服务权限

```bash
id -nG
sudo loginctl enable-linger "$USER"
sudo ss -H -ltnp 'sport = :80'
```

- 缺少 `gpio`、`i2c` 或 `spi` 组时，执行 `sudo usermod -aG gpio,i2c,spi "$USER"`。新权限在重新登录或重启后生效。
- `linger` 让用户服务随系统启动，退出 SSH 后继续运行。
- 若 80 端口已有监听者，先核对归属。首次安装且端口空闲时，用 `authbind` 授权普通账号绑定 80 端口，无需用 root 运行网页。

```bash
if sudo test -e /etc/authbind/byport/80 || sudo test -L /etc/authbind/byport/80; then
    sudo ls -l /etc/authbind/byport/80
else
    sudo install -o "$USER" -g "$(id -gn)" -m 0500 /dev/null /etc/authbind/byport/80
fi
test -x /etc/authbind/byport/80 && echo '80 端口授权已就绪'
```

### 重启一次并核对

改过启动配置时，确认现场允许后执行 `sudo reboot`。等 Wi-Fi 恢复，在电脑上运行 `ssh "$piTarget"`。仅核对现有配置时直接执行下方检查。

```bash
ls -l /dev/i2c-1 /dev/spidev0.0
cat /sys/module/spidev/parameters/bufsiz
gpioinfo | grep -E '"(GPIO7|GPIO8|SPI_CE1_N|SPI_CE0_N)"'
loginctl show-user "$USER" -p Linger
```

检查两项设备均存在、缓冲区 ≥ 65536、BCM 7 空闲且为输入、BCM 8 为 CS0、`Linger=yes`。单片选模式只需 `spidev0.0`。确认后执行 `exit` 回到电脑。

## 3. 打包上传并核对

**电脑项目根目录**　脚本会打包当前磁盘上的源码，包括未提交的修改。按系统选择一条命令。

```bash
# macOS
python3 deploy/stage.py "$piTarget"
```

```powershell
# Windows PowerShell
python deploy/stage.py $piTarget
```

脚本通过 SSH 上传到私有临时目录，校验 SHA-256 后解压。此时运行中的服务保持不变。使用固定版本安装包时，见[手动上传](ADVANCED.md#4-上传与校验)。

## 4. 记录结果并重新登录

**电脑**　确认输出包含以下内容。记下 SHA-256 和 `STAGE OK` 后的完整目录，每次路径都不同。

```text
SHA256: …
release.zip: OK
STAGE OK: /home/hao/wise-stage.A1b2C3d4/bundle
```

运行 `ssh "$piTarget"` 重新登录树莓派。

## 5. 预检查

**树莓派 SSH**　先单独执行第一条命令，粘贴上一步以 `/bundle` 结尾的路径。

```bash
read -r -p '粘贴 STAGE OK 后的完整路径：' bundle_dir
```

```bash
cd -- "$bundle_dir" || exit 1
sudo -v && python3 deploy/wise_deploy.py check
```

`sudo -v` 用于授权检查端口归属。部署工具由普通账号运行。确认 `CHECK OK` 且所有警告已处理后，按输出中的 `hotspot installed` 选择安装方式。若工具无法确认引脚归属，先用[上面的检查命令](#重启一次并核对)核实。

## 6. 安装

安装会短暂重启网页服务。确认光源已关、相机和投影任务空闲、无人操作且无 OTA 更新。以下两种方式只选一种。

**`hotspot installed=False`**　在当前 `bundle` 目录执行。

```bash
python3 deploy/wise_deploy.py install --confirm-idle
```

**`hotspot installed=True`**　已有热点服务即使停用也选此项。更新可能中断 Wi-Fi 和 SSH。先确认允许重启网络，准备有线或本地恢复入口。如缺少 tmux，经授权后运行 `sudo apt install --no-remove tmux`。用 `tmux new -s opendlp-deploy` 打开持续会话，在会话内重复[第 5 步](#5-预检查)后执行。

```bash
python3 deploy/wise_deploy.py install --confirm-idle --allow-network-restart
```

记录 `Backup ID`、`Recovery` 和 `bundle` 路径。安装程序备份原应用，保留 `control_data/` 中的设置、标定文件和历史。看到 `Installed.` 后继续。

断线后可用 `tmux attach -t opendlp-deploy` 查看原会话。安装失败时先检查 `~/.local/state/wise-dlp/deployments/<备份ID>/record.json`，按[回退流程](ADVANCED.md#9-失败与回退)恢复，避免重复安装。

## 7. 验证网页和开机服务

**树莓派 SSH**　在同一个 `bundle` 目录执行。

```bash
python3 deploy/wise_deploy.py verify
systemctl --user is-enabled dlp-control.service
systemctl --user is-active dlp-control.service
cat "$HOME/dlp-test/VERSION"
hostname -I
```

预期依次看到 `HTTP 80: OK; service online`、`enabled`、`active`、安装包版本和设备 IP。

如果安装最后一步等待网页超时，保留备份 ID 和安装日志。先等服务启动，再运行上面的验证命令。核对版本、设置、历史和原有热点状态，避免重复安装。若服务仍不可用或组件未恢复，按[失败与回退](ADVANCED.md#9-失败与回退)处理。

**电脑或手机**　在同一局域网打开 `http://树莓派IP/`。退出 SSH 后刷新，确认「投影」和「设置」可用，升级后检查原参数和历史。已有热点时再连接 `DLP-Control`，单独验证 `http://192.168.50.1/`。

至此完成软件部署。以上命令不触发自检或曝光。实机光输出、停止保护和对位精度须在具备 UV 防护的现场单独验收。

## 相机与录像

按需安装，普通投影可跳过。OTA 只更新应用文件。

| 功能 | 树莓派端准备 |
| --- | --- |
| 相机预览、单拍 | 运行 `sudo apt install --no-remove gir1.2-aravis-0.8 python3-gi`，确认服务账号有相机 USB 读写权限 |
| 视觉对位、自动测尺寸 | 完成相机配置后运行 `sudo apt install --no-remove python3-opencv`，再按下方命令检查 ChArUco 支持 |
| 曝光录像 | 运行 `sudo apt install --no-remove ffmpeg`，用 `ffmpeg -h encoder=libx264` 查看编码器信息 |

**检查视觉依赖**　安装 v0.5 后，在树莓派上用服务账号执行下列命令。它只在内存中生成并识别棋盘，不调用相机或光源。

```bash
cd "$HOME/dlp-test" || exit 1
/usr/bin/python3 - <<'PY'
import vision_geometry as g
board = g.targets('codes')[0]
frame = g.synthetic(board)
print(g.coarse(g.difference(frame, g.synthetic()))[2])
PY
```

能看到 `corners` 和 `k1` 后，如需启用视觉对位，确认设备空闲、UV 已关。在 `systemctl --user edit dlp-control.service` 中合并以下配置，保留已有环境变量。

```ini
[Service]
Environment=DLP_ALLOW_VISION=1
```

执行 `systemctl --user restart dlp-control.service` 后刷新网页。启用后，获准访问相机的用户可以发起真实 UV 标定。

升级后如提示旧标定缺少去畸变参数，在「设置 → 标定」用白纸[重新标定](../docs/camera.md#先去畸变再对位)。保存前原文件保留。

## 其他操作

[相机连接与局域网访问](../docs/camera.md#连接) · [首次配置热点](ADVANCED.md#7-可选首次建立热点) · [网页 Wi-Fi 和 OTA](ADVANCED.md#8-可选网页-wi-fi-与-ota) · [AI 部署清单](AI_DEPLOY.md) · [维护与回退](ADVANCED.md)
