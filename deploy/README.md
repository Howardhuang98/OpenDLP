# 树莓派部署与更新

以下命令用于树莓派 Linux，使用 `hao` 用户。现有安装目录为 `/home/hao/dlp-test`。本次文件整理只移动仓库内文档和服务模板，不改变设备上已部署的路径。

## 仓库与安装目录的对应关系

| 仓库位置 | 树莓派位置 |
| --- | --- |
| `src/*.py`、`src/control.html` | `/home/hao/dlp-test/` |
| `src/UV_projector/` | `/home/hao/dlp-test/UV_projector/` |
| `src/network/` | `/home/hao/dlp-test/network/` |
| `deploy/dlp-control.service` | `/home/hao/.config/systemd/user/dlp-control.service` |
| `docs/web-control.md` | 可选复制为 `/home/hao/dlp-test/使用说明书.md` |

## 系统依赖

先按 [系统配置说明](../docs/software-setup.md) 启用 I²C、SPI，并将 SPI 缓冲区设为 65536。新版 Raspberry Pi OS 的启动文件可能位于 `/boot/firmware/`，应以本机实际路径为准。

曝光程序需要 `RPi.GPIO`、`smbus`、`spidev`、NumPy、Pillow。当前树莓派的依赖已安装。热点脚本另需 NetworkManager、`iw` 和 `dnsmasq`；详见 [无线说明](../docs/concurrent-wifi.md)。

## 从树莓派上的仓库安装或更新

先在网页中结束曝光并确认光源关闭。以下命令假设当前目录是树莓派上的仓库根目录，不是在 Windows PowerShell 中执行。

```bash
systemctl --user stop dlp-control
mkdir -p /home/hao/dlp-test /home/hao/.config/systemd/user
cp src/*.py src/control.html /home/hao/dlp-test/
cp -R src/UV_projector src/network /home/hao/dlp-test/
cp deploy/dlp-control.service /home/hao/.config/systemd/user/
cp docs/web-control.md /home/hao/dlp-test/使用说明书.md
systemctl --user daemon-reload
systemctl --user enable --now dlp-control
```

首次安装时，停止尚不存在的服务可能提示找不到服务；可继续后续安装步骤。复制操作保留已有 `control_data/`，不要将其中的实验记录当作源文件覆盖。

需要在无人 SSH 登录时启动用户服务，首次配置时执行：

```bash
sudo loginctl enable-linger hao
```

若仓库只在 Windows 上，可通过 SCP 按上表上传文件，再在树莓派中安装服务模板。不要将整个仓库直接复制到运行目录并假定服务会从 `src/` 启动。

## 验证

```bash
systemctl --user status dlp-control --no-pager
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/
cd /home/hao/dlp-test
python3 -m unittest -v test_exposure_worker.py
```

预期 GET 返回 `200`，自动测试通过。刷新浏览器后再使用控制台。以上操作不会启动实际曝光。

热点服务需要单独安装；更新目录中的脚本不会自动替换系统已安装的热点程序。按 [无线说明](../docs/concurrent-wifi.md) 操作。
