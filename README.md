# OpenDLP

用树莓派控制 Elegoo Mars 4 DLP，在浏览器里编辑 **2560 × 1440 灰度图案**、标定投影尺寸、拍摄工件对位并控制曝光。普通投影无需相机。

[安装到树莓派](deploy/README.md) · [本机模拟](docs/local-preview.md) · [使用手册](https://github.com/Howardhuang98/OpenDLP/wiki) · [下载 v0.5](https://github.com/Howardhuang98/OpenDLP/releases/tag/v0.5) · [更新记录](CHANGELOG.md)

**v0.5** 支持把[曝光测试矩阵](docs/web-control.md#曝光测试矩阵)放在工件照片上对位。自动视觉标定加入[相机测光](docs/camera.md#自动测光)、ChArUco 去畸变和[迭代精修](docs/calibration-settings.md#迭代视觉标定)。升级后若提示旧映射缺少去畸变参数，请在原工作面重新标定。

## 快速开始

| 场景 | 操作 | 浏览器地址 |
| --- | --- | --- |
| 电脑上试用 | 在项目根目录运行下方命令 | [本机模拟](http://127.0.0.1:8081/) |
| 首次安装 | [烧录系统](deploy/README.md#烧录系统) → 配置接口 → 安装并验证服务 | `http://树莓派IP/` |
| 更新现有设备 | [部署源码](deploy/README.md#2-连接并确认身份) 或 [OTA 更新](docs/ota.md) | 刷新原页面 |
| 直连已配置的热点 | 连接 `DLP-Control`，详见[网络设置](docs/concurrent-wifi.md) | `http://192.168.50.1/` |

在独立的 Python 环境中运行模拟器。Windows 可将 `python3` 换成 `python`。

```bash
python3 -m pip install Pillow numpy
python3 src/simulate_control.py
```

模拟器使用合成相机图像，不操作投影硬件或系统网络。视觉标定另需支持 ChArUco 的 OpenCV，录像另需 FFmpeg 和 libx264。按 `Ctrl+C` 停止。

## 从图案到曝光

1. **准备图案**　在「投影」页从「图案」选择标准图案，从「图案库」选择神经探针，或导入图片。调整大小、中心偏移、角度和灰度。画布之外的内容会被裁掉。详见[图案编辑器](docs/pattern-editor.md)。
2. **按需标定**　只按像素定位可跳过。需要毫米尺寸或工件底图时，进入「设置 → 标定」，按下表选择流程。
3. **核对预览**　检查最终图案、曝光时间和 LED PWM。修改图案后，服务会重新生成预览。开始曝光时再次比对图像，避免把旧预览对应的参数送到设备。
4. **执行曝光**　确认现场防护和遮光罩就位后再启动。单次可设 0.1–600 秒，控制器按 60 帧/秒换算。PWM 范围为 0–1023，实际光强和剂量需要测量。长时间曝光前请确认光源允许连续工作的时长和散热条件。
5. **查看结果**　在「历史记录」查看任务状态、最终 PNG 和参数。启用[曝光录像](docs/camera.md#曝光录像)后可播放或下载 MP4。

**关闭网页或断网不会停止曝光。** 需要中止时点击「停止任务」并在现场确认关光。网页使用 HTTP，没有账户认证，只在可信局域网使用。

## 在同一块材料上比较时间和 PWM

在「投影 → 图案」选「曝光测试矩阵」，例如用 2 行 × 3 列的分辨率线组。选择「列时间 × 行 PWM」，起始时间 2 秒、步长 2 秒，起始 PWM 100、步长 50。预览中各格对应下表。每行同时点亮，分别在 2、4、6 秒熄灭，两组有效曝光共 12 秒（另加准备时间）。

| 行 | 第 1 列 | 第 2 列 | 第 3 列 |
| --- | --- | --- | --- |
| PWM 100 | 2 秒 | 4 秒 | 6 秒 |
| PWM 150 | 2 秒 | 4 秒 | 6 秒 |

按需拍摄工件底图，把整组移到材料上并锁定。完成尺寸标定后，单格宽高、间距、基础线宽和偏移可用 mm 输入。核对预览、防护和整组计划后再启动。同 PWM 的格同时开始、到时熄灭，不同 PWM 分组执行。开始前会测量传图速度，时间间隔太短会提示增大；运行中错过截止时间会停止并标记失败，不自动改为逐格执行。最多 4 × 4 格，各组最长曝光时间之和不超过 600 秒。以上数值仅演示排版，曝光参数需按材料和实测光强选择。

## 如何选择标定方式

| 目标 | 操作 | 得到什么 |
| --- | --- | --- |
| 按毫米设置图案宽高 | [手动尺寸标定](docs/calibration-settings.md)中投影标尺、量取两轴跨度并复核 | X、Y 每像素对应的毫米数 |
| 对准工件轮廓 | [视觉对位](docs/camera.md#视觉对位)中在工件等高处铺白纸，标定后换上工件拍照 | 与 DLP 画布重合的静态底图 |
| 用相机测量投影尺寸 | 先完成视觉对位，再放入已知间距的圆点板进行[尺寸测量](docs/calibration-settings.md) | 带物理单位的两轴比例 |

白纸提供平整的投影面。默认先单独投影一次棋盘，调整相机曝光和增益。随后 ChArUco 棋盘用编号确定相机看到的区域，用交点估算径向畸变。后续用方块拟合透视关系，再用独立十字检查对位误差。**校正只作用于相机照片**，底图和参考线都不会写入曝光图案。工件移动后需重拍，工作高度、焦距或光路变化后需重新标定。

## 开发与维护

- [程序架构与数据流](docs/architecture.md) · [硬件文件](hardware/README.md) · [网页操作与日志](docs/web-control.md)
- [部署与回退](deploy/ADVANCED.md) · [AI 部署清单](deploy/AI_DEPLOY.md) · [Wiki 维护](wiki/Wiki-Maintenance.md)
- 实机运行数据保存在 `~/dlp-test/control_data/`，模拟数据位于 `src/simulation_data/`。备份时先停止对应服务，保留完整目录。安装包排除运行数据、测试和硬件设计文件。

在 macOS 或 Linux 上安装 Python、Pillow、NumPy、支持 ChArUco 的 OpenCV、FFmpeg/libx264 与 Node.js 后，从项目根目录运行测试。

```bash
python3 -m unittest discover -s src
python3 -m unittest discover -s deploy
node --test src/test_*.js
```

模拟测试覆盖软件流程。实际光学精度、相机同步、剂量及关光保护需要在目标设备上单独验收。

底层驱动来自 [openMLA](https://github.com/openMLA/elegoo-mars-4-dlp-controller)，版权与许可见 [LICENSE](LICENSE)。
