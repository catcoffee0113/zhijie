# 脱敏示例项目

这个目录只描述项目文件契约，不包含小说正文。

建议的项目结构如下。

```text
example-project/
  project.json
  world.json
  outline.json
  style-profile.json
  chapters/
  runs/
  checkpoints/
```

可以先运行

```powershell
python zhijie_cli.py init examples\synthetic_project\example-project
python zhijie_cli.py status examples\synthetic_project\example-project
python zhijie_cli.py validate examples\synthetic_project\example-project
```
