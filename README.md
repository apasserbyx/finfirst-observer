# 首创观察 · FinFirst

关注经济金融创新、政策与先行试点的独立公开报道索引。采用博客一致的黑白极简阅读风格。按实际网页发布日期或首次观察日期浏览，保留来源、摘要、收藏、搜索、静态日报。

- [独立网站](https://apasserbyx.github.io/finfirst-observer/)
- [漫游实验室博客](https://apasserbyx.github.io/)
- [原仓库固定基准证据（历史快照）](https://github.com/apasserbyx/apasserbyx.github.io/tree/47b2ef0225f804faffe6053a013de4d48ed7ea5a/finfirst)

## 目录

- `finfirst/`：完整静态读者站、数据快照、历史日报（Pages artifact 根目录）
- `_finfirst/`：公开来源采集、文号与日期校验、原文确认、去重、报告生成及测试
- `.github/workflows/finfirst.yml`：07:00、12:00、18:00（北京时间）主计划及每班第37分钟补查，外部备用时钟入口
- `.github/workflows/pages.yml`：从 main 验证快照后显式上传 Pages artifact 并发布

## 本地验证

```sh
python3 -m unittest discover -s _finfirst -p 'test*.py'
python3 _finfirst/validate_events.py finfirst/feed.json
python3 _finfirst/verify_details.py finfirst/details.json finfirst/feed.json
python3 _finfirst/verify_coverage.py
python3 _finfirst/verify_reports.py finfirst/reports finfirst/feed.json
node --check finfirst/app.js
python3 -m http.server 8000 --directory finfirst
```

访问 http://localhost:8000/。无需商业 API、数据库或密钥；仅从公开网站提取来源和有限摘要，遇到受限或不可读正文保留待核状态。收藏仅保存在当前浏览器，不存用户账户信息。研究资料不代表独立认证或投资建议。

## 发布与安全迁移

1. 新仓 Settings → Pages → Build and deployment → Source 选择 **GitHub Actions**。
2. Actions → Publish FinFirst reader site → Run workflow（main），或等待公开文件的推送构建。先核实线上首页、历史日期、原文和日报。
3. 首次导入 `_finfirst/rollout.json` 的 `collection_enabled: false`，有意防止旧仓和新仓两套采集同时运行。旧站迁出后再将本字段设为 true。注意：单独 Pages 发布可运行，采集不会在迁移未启用时执行。
4. 将独立备用时钟目标仓库切换为本仓；检查工作流和最近采集 `finfirst/last-run.json`，确认当班结果，不把部署成功当采集成功。保留旧基线及历史报告，不重写采集时间。主站只链接到独立网址，旧分享地址可保留重定向。
5. 任何时刻只留一个负责采集的仓库；若新站采集失败，先回退新仓 collection_enabled，再启用旧仓，保留历史有效快照。

更多数据口径及维护信息：[数据与维护](./_finfirst/README.md)。

迁移源：原公开博客仓库提交 `8b724e612d58c841c5416682a274fd954e052046`（本站静态读者版）。仅迁出首创观察项目，未复制其他博文、私密配置、账户资料或密钥。
