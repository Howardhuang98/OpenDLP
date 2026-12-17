# v0.1 热点使用与维护

热点程序保留 `wlan0` 的现有 Wi-Fi 配置，通过虚拟接口 `ap0` 提供 `DLP-Control`。它依赖无线设备支持 managed + AP 并发；目前脚本按同一信道运行，不假定所有网卡都支持。

## 使用

树莓派启动网页服务和热点服务后，手机或电脑连接 **DLP-Control**，在浏览器输入 `http://192.168.50.1:8080/`。热点默认不设置密码。提示“无互联网”时保持连接；无需外网即可访问本机控制台。

网页没有账户登录，能连接热点的人可以打开控制台。浏览器断线不会主动停止曝光。

## 首次安装

先确保树莓派上的网页服务可访问、没有曝光或自检任务，再执行：

```bash
sudo apt install network-manager iw dnsmasq-base
sudo bash /home/hao/dlp-test/network/install-hotspot.sh
```

安装程序创建 `dlp-concurrent-ap` 连接配置，安装 `/usr/local/lib/dlp-hotspot.py` 和 `/etc/systemd/system/dlp-hotspot.service`，然后启用系统服务。已存在同名热点配置时，安装脚本会停止，避免覆盖。

已有 SD 卡已安装热点，无需重复执行首次安装。网页程序更新也不意味着系统中安装的热点脚本已更新。

## 更新热点脚本

确认无任务，在原 Wi-Fi 或本地终端中操作：

```bash
sudo systemctl stop dlp-hotspot.service
sudo install -m 755 /home/hao/dlp-test/network/dlp-hotspot.py /usr/local/lib/dlp-hotspot.py
sudo install -m 644 /home/hao/dlp-test/network/dlp-hotspot.service /etc/systemd/system/dlp-hotspot.service
sudo systemctl daemon-reload
sudo systemctl start dlp-hotspot.service
```

停止热点会断开通过热点建立的 SSH。更新脚本不会重新创建连接配置。

## 运行关系与限制

- 约每 10 秒检查 `wlan0` 信道和 `ap0` 状态。
- 仅在需要调整且 `GET /api/status` 返回 `active=false` 时建立或调整热点。
- 网页不可访问、状态未知或任务进行中时暂缓调整；因此网页服务失败也可能导致热点无法建立。
- 热点跟随上游 Wi-Fi 信道；无已知信道时首次使用信道 6，之后可沿用已记住的信道。
- 单无线设备共享带宽，漫游、信道切换或驱动限制可能造成热点断开。
- 未提供网页配网功能，新增上游 Wi-Fi 仍需在树莓派中配置。

v0.1 未在本次整理时连接实机。重启后的启动、客户端获取地址、上游 Wi-Fi 变化及图像传输时的网络表现，需要回实验室验证。

## 排查

```bash
systemctl --user status dlp-control.service --no-pager
curl -s http://127.0.0.1:8080/api/status
sudo systemctl status dlp-hotspot.service --no-pager
sudo journalctl -u dlp-hotspot.service -n 50 --no-pager
/usr/sbin/iw dev
nmcli device status
```

先确认网页状态接口正常，再排查热点。

## 撤销

在没有任务、确认光源关闭后，从原 Wi-Fi 或本地终端执行：

```bash
sudo bash /home/hao/dlp-test/network/uninstall-hotspot.sh
```

撤销会移除本脚本安装的服务、热点脚本和连接配置，保留原有 `wlan0` 配置。
