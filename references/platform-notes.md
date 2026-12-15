# Multi-Platform Technical Notes & Pitfalls（五平台实战踩坑备忘）

## 1. 抖音（Douyin Creator Center）
- **后台地址**：`https://creator.douyin.com/creator-micro/content/manage`
- **列表抓取**：监听 `item/list` / `work_list` JSON 响应，滚轮分页至时间早于窗口起点前 3 天即停止；自动过滤 0 播放私密/草稿重试件。
- **精确满 N 天（168h）累计数据**：通过登录后同源 `fetch` 调用 `metrics_trend`（`trend_type=2` 累计、`time_unit=2` 每小时）拉取 `view_count`、`like_count`、`comment_count`、`share_count`、`favorite_count` / `collect_count`，取 `<= create_time + N days` 的最后一个整点值。
- **按序自动截第 N 天曲线图**：打开作品详情页 -> 点击「累计」-> 定位左侧 `<canvas>` -> 二分查找 + 2px 精扫鼠标悬停，使悬浮气泡的时间刚好落到 `create_time + N days` 对应小时，再裁切截取高清大图。
- **自动裁组件/小手柄图**：直接从第 N 天高清截图顶部裁出头部信息条（默认 `(0, 0, min(1080, w), min(178, h))`），同时保留标题与「游戏｜xxx」组件标签，零额外页面请求。

## 2. B 站（Bilibili Member）
- **后台地址**：`https://member.bilibili.com/platform/home`
- **接口**：登录后直接同源 `fetch` `https://member.bilibili.com/x/web/archives?status=is_pubing,pubed,not_pubed&pn=...&ps=50&coop=1&interactive=1`。
- **话题还原**：B 站 `title` 通常不含 `#话题`，脚本会自动将 `Archive.tag`（逗号分隔）还原成 `#标签1 #标签2` 拼在文案末尾，并支持把 `bili_priority_tag` 置顶。

## 3. 微信视频号（WeChat Channels）
- **后台地址**：`https://channels.weixin.qq.com/platform/post/list`
- **核心坑点**：页面嵌套在 `<wujie-app>` 的 Shadow DOM 内，普通选择器找不到元素；所有 DOM 查询都必须先穿透 `document.querySelector('wujie-app')?.shadowRoot || document`。
- **可点击短链获取**：列表 `post_list` 接口默认不返回可外部打开的 `https://weixin.qq.com/sph/...` 短链。`fetch_wx_short_links.py` 会定位每条作品卡片的 `.more-actions` -> 点击「复制视频链接」-> 拦截 `get_object_short_link` 响应拿到精确 `shortUrl`。

## 4. 快手（Kuaishou Creator）
- **后台地址**：`https://cp.kuaishou.com/article/manage/video`
- **接口**：监听 `photo/list` 或 `works/v2/video` JSON 响应并点击下一页/滚轮翻页。
- **网页端限制**：快手网页后台不展示作品挂载的「游戏小手柄」视觉徽标，如需提交快手小手柄截图，请创作者在手机快手 App 截完后丢进本地目录，用 `run_recovery.py --manual-photos-dir`（或 `--rebuild-only`）一键按表格行序重命名整理。

## 5. 小红书（Xiaohongshu Creator · 默认开启纯只读拉数）
- **后台地址**：`https://creator.xiaohongshu.com/new/note-manager`
- **安全边界（重要）**：小红书封号风险来自**自动发视频/批量写操作**，而**纯只读打开创作者笔记管理页被动监听列表数据是安全可用的**。因此本 Skill 默认开启小红书纯只读拉数（`include_xhs: true`），只读获取 `note_id`、`xsec_token`、完整文案、话题与五维数据；若未登录会自动友好跳过不中断流程；**严禁在本 Skill 中加入任何发帖、编辑或删除脚本**。如需临时跳过小红书，传 `--skip-xhs` 即可。

## 6. 高分屏与云表粘贴防坑铁律
- **高分屏 DPI 锁定**：所有浏览器上下文强制 `viewport=1440×900` + `device_scale_factor=1`，杜绝 Windows 125%/150%/200% 缩放导致的坐标偏移或截图裁歪。
- **云表粘贴零错位**：往腾讯文档/WPS 在线表复制粘贴数据时，**绝对不要**直接复制带浮动图片的 Sheet（会导致行高炸裂、整表错位），也不要覆写已有下拉菜单的列（如平台列）。始终先复制「无浮动图 + 下拉列留白」的合并终版文字数据，再按 `01_`..`NN_` 顺序拖图。
