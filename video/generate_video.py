from pathlib import Path
import math, textwrap, cv2, numpy as np
from PIL import Image, ImageDraw, ImageFont

OUT = Path(r'D:\geminiwork\zhijie\video')
OUT.mkdir(parents=True, exist_ok=True)
VIDEO = OUT / 'zhijie_genesis_cinematic_caption.mp4'
THUMB = OUT / 'zhijie_genesis_cinematic_thumbnail.png'
W, H, FPS = 1280, 720, 24
FONT = r'C:\Windows\Fonts\Noto Sans SC (TrueType).otf'
FONT_BOLD = r'C:\Windows\Fonts\Noto Sans SC Bold (TrueType).otf'

COLORS = {
    'bg': (8, 14, 28), 'panel': (16, 28, 48), 'panel2': (21, 39, 65),
    'white': (239, 246, 255), 'muted': (155, 177, 202),
    'cyan': (52, 211, 190), 'blue': (91, 151, 255),
    'amber': (255, 188, 82), 'red': (255, 102, 119), 'green': (119, 224, 155),
    'purple': (167, 129, 255), 'line': (45, 74, 111)
}

def font(size, bold=False):
    return ImageFont.truetype(FONT_BOLD if bold else FONT, size)

def wrap(text, width_chars):
    return '\n'.join(textwrap.wrap(text, width=width_chars, break_long_words=False, replace_whitespace=False))

def rounded(draw, xy, radius, fill, outline=None, width=1):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)

def draw_text(draw, xy, text, size=28, fill=COLORS['white'], bold=False, anchor=None, spacing=8):
    draw.multiline_text(xy, text, font=font(size, bold), fill=fill, anchor=anchor, spacing=spacing)

def panel(draw, box, fill=COLORS['panel'], outline=COLORS['line'], radius=20):
    rounded(draw, box, radius, fill, outline, 2)

def gradient(tone=(8,14,28), scene_no=0, phase=0.0):
    yy, xx = np.mgrid[0:H, 0:W]
    arr = np.zeros((H, W, 3), dtype=np.float64)
    # Deep blue-black base with a restrained cinematic vignette.
    arr[:, :, 0] = tone[0] + 5 * yy / H
    arr[:, :, 1] = tone[1] + 12 * yy / H
    arr[:, :, 2] = tone[2] + 26 * yy / H
    palette = [(45, 211, 190), (91, 151, 255), (167, 129, 255), (255, 188, 82)]
    c = palette[scene_no % len(palette)]
    centers = [(.16,.18),(.82,.14),(.66,.77),(.27,.72)]
    cx, cy = centers[scene_no % len(centers)]
    glow = np.exp(-(((xx-W*cx)/(W*.42))**2 + ((yy-H*cy)/(H*.58))**2))
    arr[:, :, 0] += glow * c[0] * .16
    arr[:, :, 1] += glow * c[1] * .22
    arr[:, :, 2] += glow * c[2] * .28
    # Aurora ribbons, faint enough to preserve typography.
    ribbon = np.exp(-((yy - (H*(.18 + .10*np.sin(xx/W*5.0 + phase*2.0))))/(H*.08))**2)
    arr[:, :, 1] += ribbon * 8
    arr[:, :, 2] += ribbon * 18
    # Tiny archival dust and stars.
    rng = np.random.default_rng(9000 + scene_no)
    stars = rng.random((H, W))
    star_mask = (stars > .9988).astype(float)
    arr[:, :, 0] += star_mask * 28
    arr[:, :, 1] += star_mask * 40
    arr[:, :, 2] += star_mask * 56
    # Vignette to center the eye.
    dist = ((xx-W*.5)/(W*.72))**2 + ((yy-H*.5)/(H*.78))**2
    vig = np.clip(1.0 - .38*np.maximum(dist-0.15, 0), .55, 1.0)
    arr *= vig[:, :, None]
    return np.clip(arr, 0, 255).astype(np.uint8)

def glass_panel(draw, box, fill=(15, 29, 51, 224), outline=(65, 109, 155), radius=24):
    # PIL RGB fallback keeps the glass effect crisp and portable.
    draw.rounded_rectangle(box, radius=radius, fill=fill[:3], outline=outline, width=2)
    x1,y1,x2,y2=box
    draw.line((x1+24,y1+2,x2-24,y1+2), fill=(130,205,220), width=1)

def draw_orbit(draw, cx, cy, rx, ry, color, width=2, angle=0):
    draw.ellipse((cx-rx, cy-ry, cx+rx, cy+ry), outline=color, width=width)
    px = cx + int(rx*math.cos(angle)); py = cy + int(ry*math.sin(angle))
    draw.ellipse((px-5,py-5,px+5,py+5), fill=color)

def base(scene_no, total, title, kicker='织界 Zhijie · 深海档案 / SINGLE-CARD LONGFORM'):
    img = Image.fromarray(gradient(scene_no=scene_no), 'RGB')
    d = ImageDraw.Draw(img)
    accent = [COLORS['cyan'], COLORS['blue'], COLORS['purple'], COLORS['amber']][scene_no % 4]
    # Museum-label top rail.
    d.line((42, 42, W-42, 42), fill=(59, 100, 143), width=1)
    d.line((42, 43, 260, 43), fill=accent, width=3)
    draw_text(d, (48, 16), kicker, 15, COLORS['muted'])
    draw_text(d, (48, 67), title, 34, COLORS['white'], True)
    draw_text(d, (W-48, 18), f'ARCHIVE / {scene_no+1:02d}', 14, accent, anchor='ra')
    # Fine orbit geometry behind the content.
    draw_orbit(d, 1080, 170, 150, 54, (35, 77, 111), 1, scene_no*.47)
    draw_orbit(d, 1080, 170, 218, 84, (25, 61, 92), 1, scene_no*.31+1.2)
    # Progress rail and compact repository mark.
    x1, x2, y = 48, W-48, H-28
    d.line((x1, y, x2, y), fill=(27, 52, 79), width=4)
    d.line((x1, y, x1 + (x2-x1)*(scene_no+1)/total, y), fill=accent, width=4)
    draw_text(d, (x1, H-19), f'{scene_no+1:02d} / {total:02d}', 14, COLORS['muted'], anchor='lm')
    draw_text(d, (x2, H-19), 'github.com/catcoffee0113/zhijie', 14, COLORS['muted'], anchor='rm')
    return img, d

def node(d, xy, label, color, sub=None, r=58):
    x,y=xy
    d.ellipse((x-r,y-r,x+r,y+r), fill=color, outline=COLORS['white'], width=2)
    draw_text(d, (x,y-4), label, 22, COLORS['bg'], True, anchor='mm')
    if sub: draw_text(d, (x,y+r+18), sub, 17, COLORS['muted'], anchor='ma')

def arrow(d, a, b, color=COLORS['cyan'], width=4):
    d.line((a[0],a[1],b[0],b[1]), fill=color, width=width)
    ang=math.atan2(b[1]-a[1], b[0]-a[0])
    ah=14
    p1=(b[0]-ah*math.cos(ang-math.pi/6), b[1]-ah*math.sin(ang-math.pi/6))
    p2=(b[0]-ah*math.cos(ang+math.pi/6), b[1]-ah*math.sin(ang+math.pi/6))
    d.polygon([b,p1,p2], fill=color)

def scene_frame(i, t, total):
    # t in [0,1]
    if i == 0:
        img, d = base(i,total,'一张卡，如何写完一个会生长的世界', '织界 × Genesis · 技术架构实录')
        draw_text(d,(52,150),'单卡长线网文创作系统',54,COLORS['cyan'],True)
        draw_text(d,(55,230),'从世界创世，到章节事实，再到跨卷扩世。',30,COLORS['white'])
        panel(d,(55,330,1225,575),COLORS['panel2'])
        draw_text(d,(90,370),'长篇创作最难的，不是第一章。',34,COLORS['amber'],True)
        draw_text(d,(90,432),'而是让第一百章仍然记得第一章发生过什么。',36,COLORS['white'],True)
        draw_text(d,(90,510),'目标：一张 8GB 显存卡，支撑可恢复、可追踪、会继续生长的创作流程。',22,COLORS['muted'])
    elif i == 1:
        img,d=base(i,total,'长篇创作 = 连续状态管理')
        items=[('人物记忆','上一章发生了什么？',COLORS['cyan']),('世界规则','什么可以发生？',COLORS['blue']),('章节事实','什么已经发生？',COLORS['green']),('未来请求','下一卷需要什么？',COLORS['amber'])]
        for k,(a,b,c) in enumerate(items):
            x=85+k*290
            panel(d,(x,190,x+235,390),COLORS['panel2'],c)
            draw_text(d,(x+22,220),a,27,c,True)
            draw_text(d,(x+22,290),wrap(b,9),22,COLORS['white'])
            if k<3: arrow(d,(x+240,290),(x+280,290),COLORS['line'],3)
        draw_text(d,(85,470),'不是把整本书塞进一次请求，而是持续保存需要继续使用的状态。',30,COLORS['white'],True)
    elif i == 2:
        img,d=base(i,total,'织界整体架构')
        layers=[('创作目标','阅读体验 · 题材约束',COLORS['purple']),('Genesis','议题 · 决策 · 依赖',COLORS['amber']),('世界卡','实体 · 规则 · 认知',COLORS['cyan']),('生产协调','规划 · 写作 · 绑定 · 提交',COLORS['blue']),('知识库','事实 · 状态 · 版本 · 恢复',COLORS['green']),('发布工具','草稿 · 试填 · 排期 · 报告',COLORS['muted'])]
        for k,(a,b,c) in enumerate(layers):
            y=145+k*78
            panel(d,(100,y,1180,y+58),COLORS['panel2'],c,16)
            draw_text(d,(130,y+29),a,24,c,True,anchor='lm')
            draw_text(d,(420,y+29),b,22,COLORS['white'],anchor='lm')
            if k<5: arrow(d,(640,y+59),(640,y+77),COLORS['line'],3)
    elif i == 3:
        img,d=base(i,total,'单卡调度：把显存限制变成任务调度')
        panel(d,(90,160,1190,555),COLORS['panel2'])
        draw_text(d,(125,185),'8 GB 单卡 · 单槽位串行',30,COLORS['cyan'],True)
        stages=[('装载','4B',COLORS['blue']),('执行','Muse / Actor / Reader / Binder',COLORS['cyan']),('切换','9B',COLORS['amber']),('决策','AuthorMind',COLORS['purple']),('保存','结构化知识库',COLORS['green'])]
        for k,(a,b,c) in enumerate(stages):
            x=130+k*210
            y=320
            node(d,(x,y),a,c, None, 48)
            draw_text(d,(x,y+86),wrap(b,12),17,COLORS['white'],anchor='ma')
            if k<4: arrow(d,(x+55,y),(x+155,y),COLORS['cyan'],3)
        draw_text(d,(125,500),'4B 辅助角色 → 9B 作者决策 → 状态持久化 → 下一任务',22,COLORS['muted'])
    elif i == 4:
        img,d=base(i,total,'单卡路线的技术优势')
        left=(70,160,595,565); right=(685,160,1210,565)
        panel(d,left,COLORS['panel2'],COLORS['red']); panel(d,right,COLORS['panel2'],COLORS['green'])
        draw_text(d,(105,190),'一次性长上下文',28,COLORS['red'],True)
        for n,s in enumerate(['全文一起读','显存峰值高','中断后难恢复','信息难以分层']): draw_text(d,(110,270+n*58),'×  '+s,24,COLORS['white'])
        draw_text(d,(720,190),'按需状态流',28,COLORS['green'],True)
        for n,s in enumerate(['当前章 + 后果 + 规划','模型按槽位切换','提交日志可恢复','角色视图可裁剪']): draw_text(d,(725,270+n*58),'✓  '+s,24,COLORS['white'])
    elif i == 5:
        img,d=base(i,total,'Genesis：先让世界有规则')
        draw_text(d,(80,165),'议题',28,COLORS['amber'],True)
        panel(d,(80,220,1180,465),COLORS['panel2'],COLORS['amber'])
        draw_text(d,(115,255),wrap('游春兽不再经过某地，谁会改变生活？谁会因此获益？',22),40,COLORS['white'],True,spacing=14)
        draw_text(d,(115,420),'Issue ID · dependencies · accepted_refs · deferred',20,COLORS['muted'])
        draw_text(d,(80,520),'每一轮只讨论一个可以追踪的问题。',28,COLORS['cyan'],True)
    elif i == 6:
        img,d=base(i,total,'四角色会议：候选、反例、读者与决策')
        xs=[170,410,650,890,1120]; labels=[('Muse','机制',COLORS['blue']),('Actor','利益',COLORS['amber']),('Reader','场面',COLORS['purple']),('Author','采纳',COLORS['cyan']),('Coordinator','校验',COLORS['green'])]
        for k,(a,b,c) in enumerate(labels):
            node(d,(xs[k],305),a,c,b,50)
            if k<4: arrow(d,(xs[k]+55,305),(xs[k+1]-55,305),COLORS['cyan'],3)
        draw_text(d,(135,505),'上游发生变化，只重算受影响的下游议题。',28,COLORS['white'],True)
    elif i == 7:
        img,d=base(i,total,'本地 Genesis 演示输出节选｜游春兽创世会议')
        panel(d,(70,155,1210,575),COLORS['panel2'],COLORS['amber'])
        draw_text(d,(100,180),'用户基础设定',22,COLORS['amber'],True)
        draw_text(d,(100,220),wrap('游春兽释放特殊信息素，走到哪里，哪里开始萌发，当地人称之为“入春”。',33),25,COLORS['white'])
        draw_text(d,(100,315),'Muse 提出的三项设定',22,COLORS['cyan'],True)
        cards=[('花灵','依赖信息素的微型生物',COLORS['green']),('春商','依靠兽群路径贸易',COLORS['blue']),('春宴','用信息素制作食物和饮品',COLORS['purple'])]
        for k,(a,b,c) in enumerate(cards):
            x=100+k*350; panel(d,(x,365,x+300,500),COLORS['bg'],c,14); draw_text(d,(x+20,390),a,27,c,True); draw_text(d,(x+20,440),wrap(b,13),20,COLORS['white'])
    elif i == 8:
        img,d=base(i,total,'本地 Genesis 演示输出节选｜AuthorMind 的选择')
        panel(d,(75,155,1205,570),COLORS['panel2'],COLORS['cyan'])
        draw_text(d,(110,190),'世界核心是“入春”仪式。',32,COLORS['cyan'],True)
        draw_text(d,(110,260),wrap('游春兽群迁徙所释放的信息素唤醒沉睡植物，花灵附着植物提供养分。',30),26,COLORS['white'])
        draw_text(d,(110,365),wrap('放弃永久定居点的构想，接受生态系统的流动性；放弃把土地视为私有财产的观念，转而依赖游春兽的“过境权”。',36),27,COLORS['amber'],True)
        draw_text(d,(110,505),'候选 → 采纳 → 正式世界基线',22,COLORS['muted'])
    elif i == 9:
        img,d=base(i,total,'世界建卡：让决定进入可检查结构')
        labels=[('types','类型',COLORS['blue']),('entities','实体',COLORS['cyan']),('relations','关系',COLORS['green']),('methods','方法',COLORS['amber']),('visibility','可见条件',COLORS['purple']),('memories','初始认知',COLORS['muted'])]
        for k,(a,b,c) in enumerate(labels):
            x=80+(k%3)*390; y=170+(k//3)*170
            panel(d,(x,y,x+320,y+115),COLORS['panel2'],c,16); draw_text(d,(x+20,y+22),a,24,c,True); draw_text(d,(x+20,y+70),b,21,COLORS['white'])
        draw_text(d,(80,535),'Binder 只编译被采纳的内容。未采纳候选不进入正式事实源。',25,COLORS['white'],True)
    elif i == 10:
        img,d=base(i,total,'ObjectWorld：程序试演，而不是猜测')
        stages=[('前置条件',COLORS['amber']),('状态变化',COLORS['cyan']),('资源消耗',COLORS['blue']),('风险日',COLORS['red'])]
        for k,(a,c) in enumerate(stages):
            x=150+k*280; node(d,(x,300),a,c,None,64)
            if k<3: arrow(d,(x+72,300),(x+205,300),COLORS['cyan'],4)
        panel(d,(150,430,1110,535),COLORS['panel2'],COLORS['green'],14)
        draw_text(d,(180,462),'不可计算的政治、文化和叙事规则 → 保留为文字规则 / 隔离',22,COLORS['green'],True)
    elif i == 11:
        img,d=base(i,total,'一章如何接上下一章')
        labels=['卷级章纲','当前章计划','上章末尾镜头','Writer','Binder','提交','KnowledgeBase','下一章']
        xs=np.linspace(90,1190,len(labels))
        for k,a in enumerate(labels):
            node(d,(int(xs[k]),320),a,COLORS['cyan'] if k in [0,1,2,7] else COLORS['blue'],None,43)
            if k<len(labels)-1: arrow(d,(xs[k]+48,320),(xs[k+1]-48,320),COLORS['cyan'],3)
        draw_text(d,(90,500),'时间、地点、人物、物件和行动后果，随提交事实进入下一章输入。',27,COLORS['white'],True)
    elif i == 12:
        img,d=base(i,total,'角色视图隔离：秘密不会自动泄露')
        cols=[('Author','可看全局决定',COLORS['amber']),('Writer','只看当章可表现内容',COLORS['cyan']),('Actor','只看个人认知与授权信息',COLORS['purple'])]
        for k,(a,b,c) in enumerate(cols):
            x=80+k*390; panel(d,(x,190,x+330,430),COLORS['panel2'],c); draw_text(d,(x+25,225),a,28,c,True); draw_text(d,(x+25,310),wrap(b,12),26,COLORS['white']); draw_text(d,(x+25,390),'视图裁剪',20,COLORS['muted'])
        draw_text(d,(80,500),'作者知道，不等于角色已经知道；建卡，不等于人物已经出场。',28,COLORS['white'],True)
    elif i == 13:
        img,d=base(i,total,'连载中扩世：世界不会只在开篇建立一次')
        panel(d,(80,165,1200,550),COLORS['panel2'])
        draw_text(d,(115,195),'未来世界请求',25,COLORS['amber'],True)
        reqs=['新制度','远方人物','新生态','换卷舞台']
        for k,a in enumerate(reqs):
            x=120+k*260; node(d,(x,320),a,[COLORS['blue'],COLORS['purple'],COLORS['green'],COLORS['amber']][k],None,55)
            if k<3: arrow(d,(x+65,320),(x+195,320),COLORS['cyan'],3)
        draw_text(d,(115,455),'提交后入队 → 按纲目依赖调度 → 采纳后晋升正式世界定义',23,COLORS['white'])
        draw_text(d,(115,510),'设计目标与真实扩世复盘分开记录，问题可定位、可修复。',19,COLORS['muted'])
    elif i == 14:
        img,d=base(i,total,'换卷扩建：让故事真正向前走')
        panel(d,(80,160,570,560),COLORS['panel2'],COLORS['line']); panel(d,(710,160,1200,560),COLORS['panel2'],COLORS['cyan'])
        draw_text(d,(120,195),'旧舞台',28,COLORS['muted'],True); draw_text(d,(120,270),'退场地点\n退场 NPC\n旧意象冷却',28,COLORS['white'])
        draw_text(d,(750,195),'新舞台',28,COLORS['cyan'],True); draw_text(d,(750,270),'新地点\n阶段性同行者\n新生态奇观\n不可逆离场代价',28,COLORS['white'])
        arrow(d,(590,360),(690,360),COLORS['amber'],5)
        draw_text(d,(80,600),'不是反复微雕开篇道具，而是把下一卷的世界真正推开。',25,COLORS['white'],True)
    elif i == 15:
        img,d=base(i,total,'作者作品正文节选｜《巨兽与恒温带》第 1 章')
        panel(d,(70,150,1210,585),COLORS['panel2'],COLORS['purple'])
        draw_text(d,(100,175),'正文节选',18,COLORS['purple'],True)
        excerpt='“那是一条一百多米长的半透明恒温带，被一只比摩天楼还高的怪东西拖着走。那玩意儿浮在半空，肚皮上鼓着几个巨大的囊胞，里面灌的是超流体。”'
        draw_text(d,(105,240),wrap(excerpt,40),31,COLORS['white'],True,spacing=18)
        draw_text(d,(105,470),'世界规则进入镜头：恒温带、超流体、孢子云、迁徙巨兽。',22,COLORS['muted'])
    elif i == 16:
        img,d=base(i,total,'作者作品正文节选｜后续章节的状态回声')
        panel(d,(70,150,1210,585),COLORS['panel2'],COLORS['green'])
        draw_text(d,(100,175),'正文节选',18,COLORS['green'],True)
        excerpt='“别看后面，看脚下。”\n\n“荒原不讲情分，春气挥发越快，晶化就来得越狠。你想活命，就得学会把自己当成废材处理。”'
        draw_text(d,(105,235),wrap(excerpt,38),32,COLORS['white'],True,spacing=18)
        draw_text(d,(105,500),'长线优势：前面建立的规则，继续在后续章节产生后果。',22,COLORS['muted'])
    elif i == 17:
        img,d=base(i,total,'技术优势与工程验证')
        nums=[('127','基线回归',COLORS['blue']),('13','V4 验收',COLORS['cyan']),('140','全部通过',COLORS['green']),('0','失败 / 错误',COLORS['amber'])]
        for k,(a,b,c) in enumerate(nums):
            x=110+k*290; panel(d,(x,190,x+230,400),COLORS['panel2'],c); draw_text(d,(x+115,270),a,58,c,True,anchor='mm'); draw_text(d,(x+115,350),b,21,COLORS['white'],anchor='ma')
        draw_text(d,(110,470),'离线工程验证 · 确定性合成角色替身 · 不等同于文学质量保证',24,COLORS['muted'])
        draw_text(d,(110,520),'设计目标、演示输出与真实生产记录分别标注。',19,COLORS['amber'])
    elif i == 18:
        img,d=base(i,total,'鸣谢与开源目标')
        draw_text(d,(80,165),'感谢所有让长线创作基础设施变得可复用的人。',30,COLORS['white'],True)
        thanks=['织界 contributors','fanqie-uploader · kingxiaozhe','fanqie-writer-mcp · CommitByRyan','第三方依赖与开源社区']
        for k,a in enumerate(thanks):
            panel(d,(90,255+k*62,1190,305+k*62),COLORS['panel2'],[COLORS['cyan'],COLORS['blue'],COLORS['amber'],COLORS['muted']][k],14)
            draw_text(d,(120,280+k*62),a,24,COLORS['white'],anchor='lm')
    else:
        img,d=base(i,total,'让世界留下可继续的状态')
        draw_text(d,(80,190),'织界不是替作者写完世界。',40,COLORS['cyan'],True)
        draw_text(d,(80,285),'而是把世界的决定、事实、未知和代价留下来，',34,COLORS['white'])
        draw_text(d,(80,345),'让下一章有可继续的起点。',38,COLORS['amber'],True)
        panel(d,(80,465,1200,560),COLORS['panel2'],COLORS['line'],16)
        draw_text(d,(110,495),'非番茄官方产品 · 不绕过安全验证 · 作者拥有最终决定权',22,COLORS['muted'])
    return img

SCENE_DUR = [25,25,24,26,26,22,22,24,24,22,22,20,18,20,20,20,20,20,16,14]

def main():
    fourcc=cv2.VideoWriter_fourcc(*'mp4v')
    writer=cv2.VideoWriter(str(VIDEO),fourcc,FPS,(W,H))
    total=len(SCENE_DUR)
    for i,dur in enumerate(SCENE_DUR):
        frames=int(dur*FPS)
        for n in range(frames):
            progress=n/max(1,frames-1)
            img=scene_frame(i,progress,total)
            # Cinematic fade between archive cards, 0.7 s at each edge.
            fade_frames=max(1,int(FPS*.7))
            alpha=1.0
            if n < fade_frames:
                alpha=min(alpha, n/max(1,fade_frames))
            if n >= frames-fade_frames:
                alpha=min(alpha, (frames-1-n)/max(1,fade_frames-1))
            if alpha < 1.0:
                overlay=Image.new('RGB',(W,H),(2,5,12))
                img=Image.blend(overlay,img,float(alpha))
            arr=cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
            writer.write(arr)
    writer.release()
    thumb=scene_frame(0,0,total)
    thumb.save(THUMB)
    print(VIDEO)
    print(THUMB)
    print('seconds',sum(SCENE_DUR),'frames',sum(SCENE_DUR)*FPS)

if __name__=='__main__': main()
