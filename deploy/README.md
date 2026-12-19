# 把 OpenDLP 安装到树莓派：新手教程

安装完成后，你可以在电脑或手机的浏览器里打开 OpenDLP，不用每次连接 SSH 启动程序。

本教程面向 **Windows 电脑 + 已装好系统的树莓派**。首次安装和更新旧版都可以使用；不包含空白 SD 卡烧录。只有 SD 卡、树莓派还在实验室时，可以先[预览界面](../docs/local-preview.md)，等能连接树莓派后再安装。

你可以选一种方式：

- **让 AI 帮你装**：先完成下方准备和 SSH 登录，再把[交给 AI 的文字](#交给-ai-帮你部署)发给 AI。
- **自己操作**：按第 1～7 步进行。一次执行一个代码框，看到成功结果再继续。

## 1. 准备好这几样东西

- 树莓派已开机，SD 卡已插入，系统能正常启动。
- 电脑上已有本项目文件，能看到 `README.md`、`src` 和 `deploy` 文件夹。
- 电脑和树莓派接入同一个路由器。首次安装推荐给树莓派插网线；也可以连接设备已经配置好的热点。
- 知道树莓派的 **IP 地址、登录用户名和密码**。已有 SSH 密钥登录的可以继续使用。
- 现场设备没有正在曝光，光源已关闭；如网络断开，能通过网线或键盘、显示器重新连接。

不知道 IP？可在路由器的“已连接设备”中查看；也可以在树莓派自己的终端输入 `hostname -I`。如果使用本项目已配置的 `DLP-Control` 热点，默认地址是 `192.168.50.1`。没有配置过热点的设备，不会自动拥有这个地址。

用户名使用设备原来的账号，不一定叫 `pi` 或 `hao`。本教程会提示你输入，不需要修改命令里的用户名。

## 2. 先试着连接树莓派

**在 Windows 电脑上操作。** 打开项目文件夹，在文件资源管理器地址栏输入 `powershell`，按回车。这样打开的命令窗口已经位于项目文件夹。

先确认电脑有需要的命令：

```powershell
python --version
ssh -V
```

第一条应显示 Python 3 的版本，第二条应显示 OpenSSH 的版本。如果提示找不到命令，先处理文末的“常见问题”。

接着复制以下两行。提示出现时，输入你自己的地址，例如 `hao@192.168.1.25`；这个地址只是示例。

```powershell
$piTarget = Read-Host '输入树莓派的 用户名@IP地址'
ssh $piTarget
```

第一次连接可能询问是否信任这台设备。确认地址和设备身份正确后输入 `yes`。输入密码时**屏幕不显示文字，也不显示星号，这是正常的**，输入完按回车。如果提示主机身份发生变化，先核对设备，不要直接跳过警告。

**成功标志：**提示符从电脑上的 `PS C:\...>` 变成类似 `hao@raspberrypi:~ $`。现在输入的命令会在树莓派上运行。

再输入这两条，确认连接的是正确的树莓派和账号：

```bash
whoami
cat /proc/device-tree/model
```

新系统第一次部署，需要先完成文末的 [首次系统准备](#首次系统准备)。以前已经装过的设备，可以先继续；第 5 步会检查有没有缺项。

准备好后，在树莓派终端输入：

```bash
exit
```

看到 `PS C:\...>` 就回到了电脑。保留这个窗口，后面继续使用。

## 3. 在电脑上生成安装包

**在电脑 PowerShell 中执行：**

```powershell
$deployBundle = ".temp/opendlp-$(Get-Date -Format yyyyMMdd-HHmmss).zip"
python deploy/package.py --output $deployBundle
if ($LASTEXITCODE -ne 0) { throw '打包失败，请先处理错误，不要继续上传' }
Get-FileHash -Algorithm SHA256 $deployBundle
```

**成功标志：**显示安装包路径和一长串 `SHA256` 字符。它是文件的“指纹”，稍后用于确认上传没有损坏。保留这段输出。

安装包来自电脑上当前的项目文件，包括尚未提交的改动。使用你确认过的源码即可；不需要先创建 Release，也不要直接把整个项目复制到树莓派的运行文件夹。

## 4. 上传安装包

**仍然在同一个电脑 PowerShell 窗口执行：**

```powershell
$piStage = ssh $piTarget 'mktemp -d "$HOME/wise-stage.XXXXXXXX"'
if ($LASTEXITCODE -ne 0 -or -not $piStage) { throw '连接失败或未能创建上传目录，请先检查' }
$piStage = ($piStage | Select-Object -Last 1).Trim()
Write-Host "请记下树莓派上传目录：$piStage"
scp $deployBundle "${piTarget}:${piStage}/release.zip"
if ($LASTEXITCODE -ne 0) { throw '上传失败，请不要继续安装' }
ssh $piTarget
```

可能需要输入几次树莓派密码。上传完成后，你会再次进入树莓派终端。

**请记下刚才打印的目录**，类似 `/home/hao/wise-stage.A1b2C3d4`。每次都不同，下一步要粘贴你实际看到的那一个。

如果中途关闭了 PowerShell，新窗口不会记住前面的变量。尚未开始安装时，可从第 2 步重新连接、重新打包上传；已经开始安装时，先查看原安装结果，不要重复安装。

## 5. 解压并检查

**以下都在树莓派终端操作。**

```bash
read -r -p '粘贴刚才记下的上传目录：' stage_dir
cd -- "$stage_dir" || exit 1
sha256sum release.zip
```

将这串字符与第 3 步电脑显示的 SHA256 比较：**忽略字母大小写，所有字符必须相同**。不相同就停止，重新上传。

相同后，执行：

```bash
test ! -e bundle || { echo '这里已经解压过，请先确认之前做到哪一步'; exit 1; }
python3 -m zipfile -e release.zip bundle
cd bundle || exit 1
sudo -v
python3 deploy/wise_deploy.py check
```

`sudo -v` 可能要求输入树莓派密码，用于本次检查所需的管理员授权。安装命令本身仍用普通账号运行，不要加 `sudo python3`。

**成功标志：**出现 `CHECK OK`。这一步只是检查，还没有安装。同时看这一行中的 `hotspot installed`：

- `False`：没有安装本项目的热点服务，第 6 步选 A。
- `True`：已经有热点服务，第 6 步选 B；即使热点现在没开，也选 B。

出现 `BLOCKED/FAILED` 则先停下。把完整错误信息交给 AI，或者参考文末常见问题。

## 6. 开始安装

安装会短暂停止网页，并备份旧程序，保留已有标定、设置和曝光历史。确认没有人在使用设备后，按上一节的结果选 **一种** 方法。

### A. 没有热点服务

在刚才的树莓派终端执行：

```bash
python3 deploy/wise_deploy.py install --confirm-idle
```

### B. 已有热点服务

这次会同时更新热点组件，可能断开 Wi-Fi 或 SSH。先准备网线或本地键盘、显示器，并使用下面的持续会话；它能在 SSH 断开后保留正在执行的安装。

```bash
tmux new -s opendlp-deploy
```

如果提示找不到 `tmux`，先执行 `sudo apt install tmux`，成功后再运行上面的命令。如果提示会话已存在，用 `tmux attach -t opendlp-deploy` 查看此前进度，不要重复安装。

进入新会话后，重新输入第 4 步记录的上传目录，然后执行：

```bash
read -r -p '粘贴本次上传目录：' stage_dir
cd -- "$stage_dir/bundle" || exit 1
sudo -v
python3 deploy/wise_deploy.py check
```

再次看到 `CHECK OK`，并确认现在允许网络短暂中断后，再执行：

```bash
python3 deploy/wise_deploy.py install --confirm-idle --allow-network-restart
```

### 两种方法都要看结果

安装开始时会打印 `Backup ID`（备份编号）和 `Recovery`（恢复命令），**把这两行及上传目录一起保存下来**。

**成功标志：**最后出现 `Installed.`。如果 B 方法的 SSH 断开，重新连接树莓派后执行 `tmux attach -t opendlp-deploy`，查看原安装结果。A 方法意外断线时保留备份编号，先请 AI 检查安装记录，不要直接再装一次。

安装失败不会自动回退。保留错误信息和备份，恢复步骤见 [恢复参考](ADVANCED.md#9-失败与回退)。部署不会自动曝光，也不会自动重启树莓派。

## 7. 打开网页，确认安装成功

**在树莓派上、刚才的 `bundle` 文件夹中执行：**

```bash
python3 deploy/wise_deploy.py verify
hostname -I
```

**成功标志：**看到 `HTTP 80: OK; service online`。然后在**电脑或手机浏览器地址栏**中输入树莓派的地址：

| 你怎么连接树莓派 | 浏览器打开什么 |
| --- | --- |
| 电脑和树莓派在同一个路由器下 | 例如 `http://192.168.1.25/`，换成树莓派的实际 IP |
| 电脑连接已配置的 `DLP-Control` 热点 | 默认 `http://192.168.50.1/` |

不需要加 `:80`，也不使用电脑预览时的 `127.0.0.1:8081`。如果 `hostname -I` 显示多个地址，局域网访问优先使用刚才 SSH 能连接的地址。热点提示“无互联网”不影响打开本地控制页面。

最后检查三件事：

1. 页面标题是 **OpenDLP**，不是“模拟模式”。
2. “投影”和“设置”两页能打开；升级前已有的标定、设置和历史记录还在。
3. 如果之前使用热点，热点和局域网两种方式都能打开页面。

到这里，网页程序安装完成。投影是否正常，需要回到设备旁再做实机测试；不要用曝光按钮来检查网页有没有安装成功。

## 首次系统准备

只在第一次配置新系统，或第 5 步明确提示缺少相应项目时补做。**这些命令在树莓派 SSH 终端执行，不是在 Windows 上。** 项目当前部署基线为 Raspberry Pi OS / Debian 13、Python 3.13；其他系统或树莓派型号先请维护人员核对适配情况。

### 安装运行程序需要的软件

逐条执行，等待上一条成功结束；询问是否继续安装时确认列出的软件后输入 `Y`：

```bash
sudo apt update
sudo apt install python3 python3-numpy python3-pil python3-rpi.gpio python3-smbus python3-spidev authbind tmux
```

### 打开硬件接口和开机运行权限

I²C、SPI 是树莓派与投影板通信的接口。逐条执行：

```bash
sudo raspi-config nonint do_i2c 0
sudo raspi-config nonint do_spi 0
sudo usermod -aG gpio,i2c,spi "$USER"
sudo loginctl enable-linger "$USER"
```

最后一条用于让网页程序在你退出 SSH 后继续运行，并支持开机启动。

还需要检查 SPI 的启动设置：

```bash
cat /boot/firmware/cmdline.txt
```

如果这一行中已有 `spidev.bufsiz=65536`，不用再添加。如果没有，执行：

```bash
sudo nano /boot/firmware/cmdline.txt
```

用方向键到文件最后，在**原有内容的同一行末尾**加一个空格，再加 `spidev.bufsiz=65536`。不要删除原有内容，不要按回车另起一行。屏幕上的自动折行不算换行。按 `Ctrl+O`、回车保存，再按 `Ctrl+X` 退出。若已有其他数值，先请维护人员核对；若找不到该文件，停止并核对系统，不要新建一个空文件。

更改接口、组权限或启动参数后，需要在设备空闲、现场确认可以重启时执行：

```bash
sudo reboot
```

SSH 断开是正常的。等待设备重新启动，用第 2 步的 `ssh $piTarget` 再连接；地址可能需要重新查看。

### 让普通用户可以使用网页的 80 端口

80 是浏览器默认的 HTTP 端口，所以访问时不需要再写端口号。先检查是否已被其他程序占用：

```bash
sudo ss -ltnp 'sport = :80'
```

如果出现监听进程，先让 AI 或维护人员确认是不是旧版 OpenDLP，不要直接关闭它。然后按设备现有情况检查或建立授权：

```bash
if sudo test -e /etc/authbind/byport/80 || sudo test -L /etc/authbind/byport/80; then
    sudo ls -l /etc/authbind/byport/80
else
    sudo install -o "$USER" -g "$(id -gn)" -m 0500 /dev/null /etc/authbind/byport/80
fi
test -x /etc/authbind/byport/80 && echo '80 端口授权已就绪'
```

看到 `80 端口授权已就绪` 即可。没有看到这行时，把输出交给维护人员处理，不要把网页改成 root 运行。完成后回到第 2 步末尾退出 SSH，继续打包；如果是在第 5 步补做准备，则重新进入本次 `上传目录/bundle`，重新运行检查。

## 交给 AI 帮你部署

先按第 2 步确认能登录。然后在有本项目文件、可操作终端的 AI 工具中发送下面这段话，再提供真实地址和用户名。**密码只在 SSH 密码提示中输入，不发到聊天里。**

> 请帮我把当前 OpenDLP 项目安装到树莓派。我会提供实际 IP 和原有登录用户名。先读 deploy/README.md、deploy/AI_DEPLOY.md 和 deploy/ADVANCED.md，检查连接、系统和旧服务。按教程打包、上传、校验、安装和验证，保留标定、网络配置、历史记录及备份。需要安装系统软件、改权限或重启网络／树莓派时，先用简单的话解释并等我确认。不要曝光或运行硬件自检。完成后告诉我浏览器打开哪个地址、备份在哪里、失败如何恢复，并区分已检查和未检查的项目。

## 安装之后：需要时再开启

先让网页正常打开，再按需要添加以下功能；不是安装网页时全部都要做。

| 想做什么 | 去哪里看 |
| --- | --- |
| 让树莓派第一次创建自己的热点 | [首次建立热点](ADVANCED.md#7-可选首次建立热点)；已有热点不要重复创建 |
| 在网页搜索 Wi-Fi、输入密码并连接 | [网页 Wi-Fi 配置](ADVANCED.md#8-可选网页-wi-fi-与-ota)；需要系统权限和热点控制器配合 |
| 在网页更新程序 | 同上；OTA 读取正式 Release，不会跟随每次 Git 提交自动更新 |
| 安装失败，恢复旧程序 | [恢复参考](ADVANCED.md#9-失败与回退)，准备好备份编号 |

网页没有登录账户，HTTP 传输不加密。只在可信实验室网络使用，不把控制台开放到公网。

## 常见问题

| 看到的情况 | 怎么处理 |
| --- | --- |
| `python` 找不到，或弹出应用商店 | 电脑需要安装 Python 3 并加入 PATH，安装后重新打开 PowerShell；如果 `py --version` 正常，可将电脑命令里的 `python` 换成 `py` |
| `ssh` / `scp` 找不到 | 在 Windows 的“可选功能”中检查并安装 OpenSSH 客户端，或请维护人员协助 |
| 连接超时 / `Connection refused` | 核对树莓派已开机、IP 正确、网络互通、SSH 服务已启用；能打开网页不代表 SSH 已开启 |
| `Permission denied` | SSH 登录时出现就核对用户名和密码／密钥；运行安装命令时出现则保留具体错误交给维护人员 |
| `can't open file ... deploy/package.py` | PowerShell 没有在项目文件夹中打开；回到第 2 步，从含 `deploy` 的文件夹打开 |
| 缺少 PIL、numpy、RPi、smbus 或 spidev | 按“首次系统准备”安装树莓派系统依赖，装在电脑上没有作用 |
| `CHECK OK` 没有出现 | 不要安装，复制完整错误交给 AI；端口、设备接口或运行中的任务都可能阻止安装 |
| 网页打不开 | 先在树莓派运行第 7 步的 `verify`；成功则核对浏览器是否使用实际 IP、是否连对网络 |
| 更新后出现请求令牌错误 | 先记下未保存的编辑内容，再刷新网页 |
| 设置里的网络按钮不可用 | 网页已安装不等于网络权限已配置，按上面的“网页 Wi-Fi 配置”补做 |

程序中仍能看到 `wise_deploy.py`、`wise-stage` 等旧名称，这是保留的兼容名称，不需要改。更多异常和完整恢复命令见 [高级维护参考](ADVANCED.md)。
