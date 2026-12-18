# v0.2 热点使用与维护

热点程序通过虚拟接口 `ap0` 提供 `DLP-Control`，`wlan0` 连接上游 Wi-Fi。两者初始默认开启，现有客户端配置保留；未设置默认网络时沿用原自动连接策略。网页可分别开关两种功能、选择默认 Wi-Fi，详见 [网络设置](calibration-settings.md#wi-fi)。它依赖无线设备支持 managed + AP 并发；目前脚本按同一信道运行，不假定所有网卡都支持。

## 使用

树莓派启动网页服务和热点服务后，手机或电脑连接 **DLP-Control**，在浏览器输入 `http://192.168.50.1/`。热点默认不设置密码。提示“无互联网”时保持连接；无需外网即可访问本机控制台。

网页没有账户登录，能连接热点的人可以打开控制台。浏览器断线不会主动停止曝光。

## 首次安装

先确保树莓派上的网页服务可访问、没有曝光或自检任务，再执行：

```bash
sudo apt install network-manager iw dnsmasq-base
sudo bash /home/hao/dlp-test/network/install-hotspot.sh
```

安装程序创建 `dlp-concurrent-ap` 连接配置，安装 `/usr/local/lib/dlp-hotspot.py` 和 `/etc/systemd/system/dlp-hotspot.service`，然后启用系统服务。已存在同名热点配置时，安装脚本会停止，避免覆盖。

已有 SD 卡已安装热点，无需重复执行首次安装。网页程序更新也不意味着系统中安装的热点脚本已更新。

当前网页使用 HTTP 80，热点空闲检查也使用 80。从旧版 8080 升级必须同步更新下方系统热点脚本，并按部署说明配置 authbind 和网页用户服务；新旧端口混用会导致状态查询失败，网络调整暂停。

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
- 从网页状态接口读取持久化的开关／默认网络意图，只有空闲时才应用；关闭客户端使用设备级自动连接开关，不使用会影响热点的全局无线电开关。
- 默认网络在启动或选择变更时尝试连接；失败保留原因，每个修订只尝试一次。热点维护独立运行，失败的客户端连接不会跳过热点启动；热点恢复仍取决于实际驱动和配置。
- 通过 `/run/dlp-network-state.json` 发布 v2 心跳、已应用修订及实际接口状态。缺失或超过 90 秒的心跳视为不可用；网页会显示原因，不假装开关成功。
- 仅在需要调整且 `GET /api/status` 返回 `active=false` 时建立或调整热点。
- 网页不可访问、状态未知或任务进行中时暂缓调整；因此网页服务失败也可能导致热点无法建立。
- 热点跟随上游 Wi-Fi 信道；无已知信道时首次使用信道 6，之后可沿用已记住的信道。
- 单无线设备共享带宽，漫游、信道切换或驱动限制可能造成热点断开。
- 开关与默认网络需要新版热点服务；新增网络／搜索还需要一次性启用网页联网及相应 NetworkManager 权限，不自动授予。

v0.2 发布前未连接实机。重启后的启动、客户端获取地址、上游 Wi-Fi 变化及图像传输时的网络表现，需要回实验室验证。

## 排查

```bash
systemctl --user status dlp-control.service --no-pager
curl -s http://127.0.0.1/api/status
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

撤销会移除本脚本安装的服务、热点脚本和连接配置，保留原有 `wlan0` 配置。若曾在网页关闭 Wi-Fi，请先重新开启并确认已连接；卸载不会替你恢复客户端设备自动连接或默认网络优先级。运行偏好文件也不会被删除。
