# 织界可视化软件

这是仓库中的可运行静态可视化界面，用真实的《巨兽与恒温带》案例数据展示织界的核心状态

- 世界书
- 章节正文索引
- 章节事实与正文节选
- Genesis 生产时间线
- 角色、地点、生态实体与规则

## 运行

静态文件可以直接部署到 GitHub Pages、任意静态托管或本地 HTTP 服务。推荐使用本地 HTTP 服务避免浏览器限制 JSON 读取

```powershell
cd visualizer
python -m http.server 8080
```

然后打开 `http://localhost:8080/`。

界面默认加载 `data/case.json`。页面中的章节链接指向仓库内公开的章节正文文件。
