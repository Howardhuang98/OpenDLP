# 故障排查

先记录页面具体错误与发生时间，再查对应日志。不要把所有问题都归因于浏览器缓存。

| 现象 | 优先检查 |
| --- | --- |
| 页面打不开 | 电脑连接的网络、树莓派实际 IP、80 端口和用户服务 |
| 本机预览打不开 | 模拟终端是否运行、实际启动端口，不能直接打开 HTML |
| 找不到热点 | 网页状态接口是否可用，再查系统热点服务和网卡并发支持 |
| Wi-Fi 开关不可用 | 写权限、`DLP_ALLOW_WIFI_SWITCH`、热点 v2 心跳是否新鲜 |
| 添加 Wi-Fi 后断线 | 用另一个入口连接，刷新读取实际状态；超时也可能已创建配置 |
| 校园 Wi-Fi 无法加入 | 是否为未支持的 802.1X 或网页认证，而非个人 WPA2/WPA3 |
| HTTP 403 / 要求刷新 | 服务重启令牌变化，刷新页面 |
| 已有任务运行 / HTTP 409 | 等待曝光、自检或维护结束；需要时停止当前任务 |
| 预览失败 | 看预览标题下完整原因；检查格式、大小、变换后像素上限及前后端版本 |
| 图案消失 | 是否全部移出画布、阈值导致全黑；点居中检查，越界本身不是错误 |
| 标定保存冲突 | 其他页面修改了设置；记录测量值后重新加载并开始向导 |
| I²C / SPI 错误 | 接口启用、用户权限、接线、供电、SPI 缓冲区参数 |
| `GPIO busy` 出现在 `SPI_RDY` | 用 `gpioinfo` 查看 GPIO 7。若由 `spi0 CS1` 占用，核对[单片选配置](https://github.com/Howardhuang98/OpenDLP/blob/main/deploy/README.md#gpio-7-冲突)，保留 GPIO 8 的 CS0 |
| 启动时出现 PRINT ACTIVE 警告 | 看后续是否出现 `Exposure confirmed by PRINT_ACTIVE` 和最终完成状态。首次采样可能早于暗帧结束，详见[日志判读](https://github.com/Howardhuang98/OpenDLP/blob/main/docs/web-control.md#曝光日志判读) |
| 初始化超时 | 自检日志的寄存器响应、GPIO 状态与投影板供电 |
| 未观察到 PRINT_ACTIVE | 保留日志，在实验室检查状态信号；不能当作成功曝光 |
| OTA 没有新版本 | 是否发布正式 Release、版本是否更高、附件是否齐全、更新源是否已迁移 |
| 更新持续维护中 | 检查 OTA 事务和独立更新服务，按恢复流程处理，不直接删锁 |
| 历史写入失败 | 磁盘空间、目录权限、数据库是否被另一个服务占用 |
| 找不到 FFmpeg / 编码失败 | 服务 PATH 中是否有 FFmpeg，编码器列表是否含 libx264；检查空间与任务日志 |
| 后端不支持录像 | 更新整套应用并重启服务，再刷新网页；不能只更新 HTML |
| 视觉识别缺少依赖 | 服务的 Python 是否有 NumPy 与 `cv2.aruco`，不要混装多个 OpenCV 包 |
| 视觉标定无法开启 | 相机权限、访问网段、独占占用和 `DLP_ALLOW_VISION=1`；该实机试验入口默认关闭 |
| 找不到编码／验证超限 | 白纸高度、焦距、遮挡、过曝和有效视野；至少保证分散拟合点与内部验证点 |
| 工件照片不刷新 | 底图为单拍，移动工件后点击「重拍」；不是实时视频 |
| 超出青色有效区域 | 仅提示未验证区域，不禁止曝光；空图、过期底图和未更新预览需另外处理 |
| 曝光结束但任务仍忙 | 正在后置录像或编码入库，等待保存完成后再开始新任务 |

## 网页服务

以原普通服务用户执行：

```bash
systemctl --user status dlp-control.service --no-pager
journalctl --user -u dlp-control.service -n 80 --no-pager
curl -s http://127.0.0.1/api/status
hostname -I
```

最近的曝光与自检日志在 `~/dlp-test/control_data/`。固定日志可能在下一次同类任务时覆盖，先保存需要的片段。

## 热点服务

```bash
sudo systemctl status dlp-hotspot.service --no-pager
sudo journalctl -u dlp-hotspot.service -n 80 --no-pager
nmcli device status
/usr/sbin/iw dev
```

网页服务和系统热点服务不是同一个 systemd 实例。前者用 `systemctl --user`，后者用系统级命令。网页状态不可访问时，热点控制器可能暂缓网络调整。

## 报告问题时提供

版本与部署包／提交标识、模拟或实机、操作步骤、完整错误、相关日志片段、是否仍能通过另一网络入口访问。分享前移除密码、令牌和个人信息。涉及实际关光异常时先现场处置，停止软件排查中的重复曝光。

相关：[部署](Deployment) · [网络](Network) · [更新恢复](Updates)
