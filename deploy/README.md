# v0.2 安装、更新与回退

以下命令在树莓派 Linux 中执行。当前运行用户为 `hao`，安装目录为 `/home/hao/dlp-test`；文中的 `$HOME` 指树莓派当前用户的主目录。

**AI + SSH 部署入口：**优先阅读 [AI 部署交接](AI_DEPLOY.md)，使用 `package.py` 打包、`wise_deploy.py check/install/verify/rollback` 执行可核对的部署。脚本保留原配置及备份，不自动安装依赖或扩大权限。下文提供环境准备和人工恢复说明；不要在同一次部署混用脚本与手工覆盖。

## 1. 环境与接口

当前基线来自 Raspberry Pi OS / Debian 13 的 SD 卡，Python 3.13。现有卡上的依赖已经核对；全新系统需要安装：

```bash
sudo apt update
sudo apt install python3 python3-numpy python3-pil python3-rpi.gpio python3-smbus python3-spidev
sudo raspi-config nonint do_i2c 0
sudo raspi-config nonint do_spi 0
```

使用本项目对应的 HAT 与树莓派配置，不假定任意树莓派型号都兼容现有 GPIO 库。

检查 `/boot/firmware/config.txt` 中的 `dtparam=i2c_arm=on`、`dtparam=spi=on`。在 `/boot/firmware/cmdline.txt` 的现有单行末尾加入 `spidev.bufsiz=65536`，已经存在时不要重复添加。旧系统的文件可能位于 `/boot/`。接口或启动参数变更后需要重启。

运行用户须有 `gpio`、`i2c`、`spi` 设备访问权限。首次配置可执行：

```bash
sudo usermod -aG gpio,i2c,spi "$USER"
```

重新登录或重启后生效。不要为了绕过设备权限而把网页服务整体改为 root 运行。

## 2. 从电脑传输项目

在 Windows 的本项目根目录打开 PowerShell，连接热点后执行：

```powershell
ssh hao@192.168.50.1 'mkdir -p /home/hao/dlp-upload'
scp -r .\src .\deploy .\docs .\VERSION hao@192.168.50.1:/home/hao/dlp-upload/
ssh hao@192.168.50.1
```

如使用局域网，把地址换成树莓派实际 IP。此步骤只传输到暂存目录；不会自动更新运行中的服务。重复 SCP 会保留目标目录中已有的多余文件，后续大版本更新宜使用新的暂存目录。

然后在树莓派执行：

```bash
cd /home/hao/dlp-upload
```

也可以使用已经下载到树莓派的 v0.2 仓库根目录，后续步骤相同。

## 3. 备份并安装

先在网页结束任务并确认光源已关闭。当前实机 HTTP 改为 80；首次安装及从旧版 8080 更新，都须先完成下面的端口授权。模拟服务不需要此配置。

### 80 端口的一次性授权

以运行网页服务的普通用户登录（本项目为 `hao`），不要在 root 登录会话执行整段安装。仅通过以下 `sudo` 命令配置授权：

```bash
sudo apt install authbind
# 若已有监听者，先查清用途，不要直接停止其他服务。
sudo ss -ltnp 'sport = :80'

# 仅新建不存在的授权文件；已有文件或符号链接不覆盖。
if sudo test -e /etc/authbind/byport/80 || sudo test -L /etc/authbind/byport/80; then
    sudo ls -l /etc/authbind/byport/80
    echo '已有 80 端口授权；请管理员确认当前服务用户有执行权限，再继续。'
else
    sudo install -o "$USER" -g "$(id -gn)" -m 0500 /dev/null /etc/authbind/byport/80
fi
```

确认 80 端口空闲且当前用户可执行 `/etc/authbind/byport/80` 后继续。`authbind` 仅授权这个用户绑定 80，不给 Python 解释器设置全局 capability，不放宽系统所有低端口权限；网页和曝光工作进程仍以原普通用户运行。此授权是用户级，不是只限定一个脚本。参考 Debian `authbind(1)` 手册。

在仓库根目录或上传暂存目录执行：

```bash
# 首次安装没有服务时跳过停止。
if systemctl --user cat dlp-control.service >/dev/null 2>&1; then
    systemctl --user stop dlp-control.service
fi

# 保留现有源码、参数、日志；备份目录名带时间。
if [ -d "$HOME/dlp-test" ]; then
    cp -a "$HOME/dlp-test" "$HOME/dlp-test.backup-$(date +%Y%m%d-%H%M%S)"
fi
if [ -f "$HOME/.config/systemd/user/dlp-control.service" ]; then
    cp -a "$HOME/.config/systemd/user/dlp-control.service" "$HOME/.config/systemd/user/dlp-control.service.backup-$(date +%Y%m%d-%H%M%S)"
fi

mkdir -p "$HOME/dlp-test" "$HOME/.config/systemd/user"
cp src/*.py src/control.html VERSION "$HOME/dlp-test/"
cp -R src/UV_projector src/network "$HOME/dlp-test/"
cp deploy/dlp-control.service "$HOME/.config/systemd/user/"
cp docs/web-control.md "$HOME/dlp-test/使用说明书.md"

systemctl --user daemon-reload
systemctl --user enable --now dlp-control.service
sudo loginctl enable-linger "$USER"
```

`src/` 的内容对应运行目录，不是在运行目录下再套一层 `src/`。运行时的 `control_data/` 保留；复制不会删除旧版本多余文件。仓库整理没有自动修改 SD 卡上的安装目录。

`enable-linger` 让用户服务在没有 SSH 登录时仍能启动。服务实际启动 `%h/dlp-test/web_control.py`。

新版 `ExecStart` 使用 `/usr/bin/authbind /usr/bin/python3 -u ...`。已有 Wi-Fi／TLS 的 Environment 覆盖配置应保留；用 `systemctl --user cat dlp-control.service` 检查是否有自定义 `ExecStart` 覆盖了新模板。直接执行 `python3 web_control.py` 未经过 authbind，在限制低端口的系统上会失败；手动诊断需用 `authbind /usr/bin/python3 -u web_control.py`，且不能与服务同时运行。权限不足或端口占用时明确启动失败，不回退到 8080，也不自动提权。

**旧版升级还必须更新系统已安装的热点脚本**：新版检查 `http://127.0.0.1/api/status`，旧版仍检查 8080，混用会让网络控制无法正常工作。网页 80 端口验证成功后，按 [更新热点脚本](../docs/concurrent-wifi.md#更新热点脚本) 更新并重启热点服务。先备份 `/usr/local/lib/dlp-hotspot.py` 及服务文件；使用有线网络或本地终端完成切换，重启热点可能断开当前 SSH。不要只更新 HTML 或只复制 `src/network/` 就认为迁移完成。

## 4. 验证

```bash
cat "$HOME/dlp-test/VERSION"
systemctl --user status dlp-control.service --no-pager
journalctl --user -u dlp-control.service -n 50 --no-pager
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1/
cd "$HOME/dlp-test"
python3 -m unittest -v test_controller_startup.py test_exposure_worker.py test_web_diagnostic.py
```

版本文件应为 `v0.2`，页面应返回 HTTP 200。以上测试不实际曝光。随后从浏览器打开控制台，先运行不曝光自检，再按实验室步骤验证图案和曝光。

热点入口为 `http://192.168.50.1/`，局域网入口为 `http://<树莓派IP>/`，不再需要输入端口；旧的 `:8080` 地址不再提供服务。若有防火墙，只在可信实验网络开放 TCP 80，不向公网暴露。HTTPS 可选入口仍为 8443，HTTP 不会因更换端口变成加密连接。本机模拟默认 8081，现有 8086 演练不受影响。

## 5. 可选热点

新增的“网页添加 Wi-Fi”需一次性配置 `python3-dbus`、服务用户的 NetworkManager 权限及 `DLP_ALLOW_WIFI_SWITCH=1`；之后可直接在普通 HTTP 网页填写 SSID 和密码，不再要求 HTTPS／SSH 隧道。HTTP 密码传输不加密，仅用于可信受控网络；HTTPS／SSH 仍可选用。详见 [联网部署说明](../docs/calibration-settings.md#实机一次性部署)。本次源码更新不会自动修改系统权限、证书或网络。

热点另需 NetworkManager、`iw` 与 `dnsmasq-base`。安装／更新步骤见 [热点说明](../docs/concurrent-wifi.md)。单纯复制 `src/network/` 不会替换 `/usr/local/lib/dlp-hotspot.py` 或系统服务文件。

“自身热点／连接 Wi-Fi”两个开关与默认网络选择要求同步部署 `network_preferences.py` 并更新已安装的热点脚本。新脚本发布 v2 心跳；旧服务下页面明确禁用开关。开关默认均开启，实机选择持久化到 `control_data/network.json`，不保存密码。点击“搜索 Wi-Fi”还需服务用户具有扫描权限。首次实机验收请通过有线或本地终端验证两个开关、重启恢复、默认网络不可用及同信道热点并发，再用于实验。

## 6. 回退

新增的网页 OTA 需要先由 `wise_deploy.py` 安装本版代码建立基线，并在用户服务中显式启用；正式发布附件准备、使用和恢复步骤见 [OTA 说明](../docs/ota.md)。下面的旧版手动备份恢复不适用于未完成的 OTA 事务，遇到 OTA 维护状态请先按该说明恢复。

找到需要恢复的 `$HOME/dlp-test.backup-时间戳`，先停止网页服务。将当前 `$HOME/dlp-test` 改名保留，再把选定备份复制为 `$HOME/dlp-test`，随后启动服务：

```bash
systemctl --user stop dlp-control.service
# 在树莓派上完成上面描述的目录恢复后：
systemctl --user start dlp-control.service
```

v0.2 没有改变网页服务的启动路径。热点是独立系统服务，回退程序目录不会自动回退热点；如需撤销热点，按热点说明操作。不要通过当前热点连接卸载热点后，仍假定 SSH 会保持连接。

从 80 回退到旧版 8080 时，要成套恢复源码、用户服务模板和系统热点脚本，并执行用户／系统 `daemon-reload` 后重启对应服务；浏览器重新使用 `:8080`。保留 Wi-Fi／TLS 覆盖配置。80 授权不会随源码回退自动撤销；如不再使用，应由管理员核对授权文件确为本项目创建且无其他用途后撤销，不要删除已有共享授权。
