# Raspberry Pi hat for Elegoo Mars 4 DLP board 

## 中文使用入口

本项目包含硬件设计、树莓派 DLP 驱动、网页曝光控制台和无线热点配置。日常操作从使用说明书开始；下方保留原项目的硬件介绍与装配说明。

| 需求 | 文件 |
| --- | --- |
| 使用网页控制台、上传图案、设置曝光 | [中文使用说明书](docs/web-control.md) |
| 同时连接 Wi-Fi 与开启 DLP-Control 热点 | [无线连接说明](docs/concurrent-wifi.md) |
| 安装系统依赖和启用 I²C/SPI | [原项目系统配置说明](docs/software-setup.md) |
| 部署程序、安装开机服务和更新软件 | [部署说明](deploy/README.md) |
| 了解各个脚本用途、运行模拟测试 | [软件目录说明](src/README.md) |
| 了解 DLP 启动检测和超时处理 | [启动流程说明](docs/startup.md) |
| 查看电路板设计 | [PCB 说明](PCB/README.md) |
| 查看外壳与装配 | [外壳说明](enclosure/README.md) |

### 项目目录

```text
.
├── docs/                 使用说明、无线配置和系统配置文档
├── src/                  网页控制台、曝光程序、测试与底层驱动
│   ├── UV_projector/     DLPC1438 / FPGA 通信及图像转换
│   └── network/          并发热点程序、服务及安装/撤销脚本
├── deploy/               网页服务配置与部署说明
├── PCB/                  KiCad 工程、电路图 PDF 和元件模型
├── enclosure/            FreeCAD 工程及 STEP 外壳模型
├── media/                项目照片、装配图片和示例投影图案
├── README.md             项目入口
└── LICENSE               原项目许可证
```

当前部署的网页入口为 `http://192.168.3.100:8080/`；连接无密码热点 **DLP-Control** 后使用 `http://192.168.50.1:8080/`。地址和服务维护方法见上方文档。

仓库中的 `src/` 对应树莓派上的 `/home/hao/dlp-test/`，两者不是同一目录结构。移动本地文档或服务模板不会自动修改树莓派正在运行的程序。运行产生的 `control_data/` 不属于源文件。

## Original project documentation

A hat for the raspberry pi that allows a resin 3D printer's **UV light** projector to be controlled. Note that this is (in direct form) only suitable for the projector in the Mars 4 DLP. If you have other boards check out the repository for the [Anycubic Photon Ultra](https://github.com/openMLA/photon-ultra-controller), or get in touch for modifications needed. 

![banner image showing custom image being displayed on the UV projector](media/banner_image.jpg)

The designs in this repository then allow you to project arbitrary **2560x1440** images with UV light on a surface. The native projected pixel size is **50μm**, making PCB fabrication an interesting application. All you would need is a bit of glue code to convert the Gerber files to a rasterised image and then you could easily use the existing 3D printer frame to expose PCB boards. Since you have all the files and access to the code, you can easily tune it to whatever production needs you have.

The UV projector of the Elegoo Mars 4 DLP is [developed and produced by Anhua (D63ZS50B)](https://www.anhuaoe.com/en/industriause/info.aspx?itemid=2694), and seems to be this variety. Under the hood it uses the Texas Instruments DLP300s or DLP301s digital micromirror array.


> [!NOTE]  
> While PCB fabrication is the most straightforward application for this board, this is actually developed as part of an effort towards an open hardware photolithography system. Check out the [openMLA organisation](https://github.com/openMLA/) for more info.

> If you have a projector using the DLPC1438 that uses the parallel video interface (rather than SPI) then you can check out the [PCB design and implementation for the Anycubic Photon Ultra](https://github.com/openMLA/photon-ultra-controller) projector.

### 🚀 At a glance

Running an SPI clock of ~125MHz it takes:

* ~0.75s to send a full 1440p image to the projector
* ~0.18s to send a 720p image to projector

Arbitrary sections of the display can be updated for even shorter transfer times. Note the maximum framerate (below) and that due to technical reasons the smallest image block that can be sent (in terms of transfer size) is 128x2 pixels. 

The image is stored in a buffer in the FPGA, so you can incrementally build or update an image, if that saves you time or makes your life easier.

The max achievable framerate seems to be about 10Hz (as there are some artefacts if you update faster). This is not a hard limit I suspect, and it may be possible to get closer to the display signal framerate of 60Hz.

### 💡 Sourcing the Projector

![the anhua projector taken from the Elegoo Mars 4 DLP](media/anhua_D63ZS50B.jpg)

The easiest and cheapest way to source the projector is to buy a Elegoo Mars 4 DLP. At the time of writing (2024-02-02) the resin printer can be purchased in the EU for 275 euro (discounted).

Alternatively, the projector can be purchased directly from Anhua; but there may be small differences in the heatsink, LED source and other items. Also expect to pay a premium due to shipping, broker cost etc.

### 📃 Project BOM

The total costs for the project consists of 3 parts:

| Expense Description        | Cost  |
| -------------------------- | ----- |
| Elegoo Mars 4 DLP          | 274   |
| Electronics/PCB            | 52.38 |
| Enclosure/3D printed parts | -     |

_The PCB costs are further broken down [in the BOM in the PCB directory](./PCB/README.md)_

### 🎁 3D printable enclosure

A basic 3D printable enclosure is available in the enclosure directory. 

### 🛠 Disassembly 

Disassembly of the printer is not difficult, but I suggest you take a look at the points below before starting.

1. Make sure the projector is working properly by running the display test functions on the original elegoo board.
2. Raise the Z axis all the way to the top. It will only get in the way otherwise. You can also completely remove it later.
3. Remove the front panel. You will need allen keys and philips head screwdrivers. Carefully disconnect the display ribbon cable. Now you should be able to reach the connectors on the mainboard.
4. Disconnect all the connectors on the elegoo mainboard (the one not on top of the projector unit).
5. Undo the screws holding the bottom section of the printer enclosure in place. Now you carefully try to slide it forward and out of the way of the projector. This can be a bit tricky.
6. [optional] If don't want to use the projector in the original elegoo enclosure, you can remove it from the case with the 4 philips head screws holding it in place.

### 🛠 Assembly 

Assembly of the board is pretty straightforward. For completeness, here are the steps you will need to take.

1. Solder headers onto raspberry pi zero.
2. Assembly the custom PCB
3. Flash Raspberry Pi OS Lite onto an micro SD card. You can use [the raspberry pi imager](https://www.raspberrypi.com/software/) for this. Make sure to configure the wireless connection and ssh access in this step.
4. Attach the custom PCB to the raspberry pi zero header.
5. Plug in the 2 pico-claps connectors that were connected to the original elegoo mainboard
6. Plug in the original elegoo power supply to the barrel jack on the custom PCB.
7. Follow the more detailed [software setup](docs/software-setup.md) to get the Pi up and running.
8. [optional] if you want to use the projector inside the original enclosure, you can check out the instructions in [the enclosure directory](./enclosure/README.md)

### ✅ Future plans

2. Polish package with proper debug level logging and maybe proper formatted python documentation.
3. Add CRC16 checks. (low priority)
