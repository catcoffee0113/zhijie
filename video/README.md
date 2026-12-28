# 织界技术宣传片素材

> 当前发布候选为无旁白版本。成片使用原创氛围音乐和画面字幕，避免系统语音影响观看。

本目录包含织界架构宣传片的可复用素材和生成脚本。

## 文件

- `generate_video.py` 生成 1280×720、24 FPS 的画面轨道和缩略图
- `VIDEO_SCRIPT.md` 分镜、旁白、口径说明和发布文案
- `narration.txt` 中文旁白稿
- `zhijie_ambient_score.wav` 原创程序化氛围音乐
- `generate_music.py` 背景音乐生成脚本
- `zhijie_genesis_architecture.srt` 外挂字幕
- `zhijie_genesis_cinematic_caption.mp4` 无音频的电影感画面轨道
- `zhijie_genesis_cinematic.mp4` 无旁白、带原创氛围音乐的发布候选成片
- `zhijie_genesis_cinematic_thumbnail.png` 视频缩略图

## 生成方式

```powershell
python .\generate_video.py

$ffmpeg = 'C:\Program Files (x86)\Lenovo\LegionZone\3.0.1.12093\SEGamingAI\services\editor\ffmpeg.exe'
& $ffmpeg -y `
  -i '.\zhijie_genesis_cinematic_caption.mp4' `
  -i '.\zhijie_ambient_score.wav' `
  -c:v h264_mf -pix_fmt yuv420p -c:a aac -b:a 160k -shortest `
  '.\zhijie_genesis_cinematic.mp4'
```

## 口径

片中的 Genesis 会议标为“本地 Genesis 演示输出节选”。离线工程验证的 140 项通过来自确定性合成角色替身和工程协议测试，不能等同于所有题材的真实模型文学质量保证。设计目标、演示输出、真实连续生产记录和工程缺陷复盘分别标注。

视频没有展示 Cookie、CSRF、账号凭据、个人绝对路径、私有模型文件或私有运行日志。织界不是番茄小说官方产品，也不绕过验证码、人机验证、登录保护或访问控制。
