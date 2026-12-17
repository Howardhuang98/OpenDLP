# v0.1 安装、更新与回退

以下命令在树莓派 Linux 中执行。当前运行用户为 `hao`，安装目录为 `/home/hao/dlp-test`；文中的 `$HOME` 指树莓派当前用户的主目录。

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

也可以使用已经下载到树莓派的 v0.1 仓库根目录，后续步骤相同。

## 3. 备份并安装

先在网页结束任务并确认光源已关闭。在仓库根目录或上传暂存目录执行：

```bash
# 首次安装没有服务时跳过停止。
if systemctl --user cat dlp-control.service >/dev/null 2>&1; then
    systemctl --user stop dlp-control.service
fi

# 保留现有源码、参数、日志；备份目录名带时间。
if [ -d "$HOME/dlp-test" ]; then
    cp -a "$HOME/dlp-test" "$HOME/dlp-test.backup-$(date +%Y%m%d-%H%M%S)"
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

## 4. 验证

```bash
cat "$HOME/dlp-test/VERSION"
systemctl --user status dlp-control.service --no-pager
journalctl --user -u dlp-control.service -n 50 --no-pager
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/
cd "$HOME/dlp-test"
python3 -m unittest -v test_controller_startup.py test_exposure_worker.py test_web_diagnostic.py
```

版本文件应为 `v0.1`，页面应返回 HTTP 200。以上测试不实际曝光。随后从浏览器打开控制台，先运行不曝光自检，再按实验室步骤验证图案和曝光。

## 5. 可选热点

热点另需 NetworkManager、`iw` 与 `dnsmasq-base`。安装／更新步骤见 [热点说明](../docs/concurrent-wifi.md)。单纯复制 `src/network/` 不会替换 `/usr/local/lib/dlp-hotspot.py` 或系统服务文件。

## 6. 回退

找到需要恢复的 `$HOME/dlp-test.backup-时间戳`，先停止网页服务。将当前 `$HOME/dlp-test` 改名保留，再把选定备份复制为 `$HOME/dlp-test`，随后启动服务：

```bash
systemctl --user stop dlp-control.service
# 在树莓派上完成上面描述的目录恢复后：
systemctl --user start dlp-control.service
```

v0.1 没有改变网页服务的启动路径。热点是独立系统服务，回退程序目录不会自动回退热点；如需撤销热点，按热点说明操作。不要通过当前热点连接卸载热点后，仍假定 SSH 会保持连接。
