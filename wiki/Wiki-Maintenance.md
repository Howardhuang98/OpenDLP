# Wiki 维护

文档源码在主项目 `wiki/`，GitHub Wiki 是独立 Git 仓库。更新应用、更新文档和发布 Release 是三件不同的事。

## 页面约定

`Home.md` 为首页，`_Sidebar.md` 为导航，`_Footer.md` 为页脚。页面间使用不带扩展名的 Markdown 链接，例如 `[标定](Calibration)`，由 GitHub Wiki 解析。

修改文档时先核对实际代码及已发布范围。尚未合入或发布的功能保留明确标记；功能发布后再更新版本说明。不要把模拟测试写成实机验收。

## 首次发布

1. 仓库设置启用 Wiki。
2. 仓库管理员登录 GitHub，在 Wiki 创建并保存第一张 `Home` 页面。
3. 克隆独立 Wiki 仓库，将本目录 Markdown 同步到其中，审阅后提交推送。

Git 地址：

```text
https://github.com/Howardhuang98/OpenDLP.wiki.git
```

首次页面未创建时，Git 操作可能返回 Repository not found。应先完成网页初始化，不要把它误当作主仓库不存在。

## 后续同步

在独立 Wiki 检出目录先 `git pull --ff-only`，再同步所修改的页面。检查 `git diff --check` 与 `git diff`，确认不覆盖他人的改动，再提交并推送当前分支。

保留未知页面，不使用强制推送或镜像删除。Wiki 推送不应夹带主项目的未提交源码改动，不改 VERSION、不创建标签或 Release。

主项目的 `wiki/` 不属于应用部署包白名单，因此不会安装到树莓派运行目录。`deploy/README.md` 是新手逐步教程，`deploy/ADVANCED.md` 保留系统配置与恢复细节，`deploy/AI_DEPLOY.md` 用于 AI 操作交接；Wiki 提供面向使用者的导航和流程。
