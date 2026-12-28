"""Reviewed, scene-grouped questions. The labels never enter the automatic prompts.

sisters uses volume line numbers. The other two sources use printed chapter
numbers and nonempty paragraph indices (heading = 0). Last field: one or
more acceptable decisive anchors within the scene, not a whole proof chain.
"""
from dataclasses import dataclass
from hashlib import sha256
import re

from . import digest, require
from .books import profile, source
from .world196 import Evidence

S = "sisters-volume-1"
M = "book47"
H = "book8"
TITLES = {S: "和妹妹换身·第一卷", M: "魔道祖师", H: "我真没想重生啊"}
HASHES = {
    S: "fa131ed0b2646f1d9c9cf84e83bcf4a0b498a11a339d5a7da2c52e9f673f9704",
    M: "a491a20e4ea45a0567787ee47f18d854f30c661f578dd0c76a0c258135a47756",
    H: "7647dfae4dcad291f3ff7f559960655d8c672a9bf8ec8ee7003f65b0941d8211",
}
MODES = ("现实", "往事", "话语", "意图", "推测", "梦境", "无据")
UNKNOWN = "未知"
REGRESSION = {S: {1, 6, 10, 17, 34, 46, 47, 58, 59, 60}, M: {90, 91, 102, 103, 112, 113}}
POV = "第一人称我为邵远明（哥哥），妹妹为邵敏（小敏），父亲为邵建武。"
FAMILY = "邵远明 邵敏 邵建武"


@dataclass(frozen=True)
class Probe:
    kind: str
    question: str
    entity: str
    mode: str
    anchors: tuple[int, ...]


def p(kind, question, entity=UNKNOWN, mode="无据", *anchors):
    return Probe(kind, question, entity, mode, anchors)


@dataclass(frozen=True)
class Scene:
    book: str
    chapter: int
    first: int
    last: int
    cards: str
    probes: tuple[Probe, ...]
    context: str = ""

    @property
    def group(self):
        if self.book == H:
            return "整书留出"
        return "回归" if self.chapter in REGRESSION[self.book] else "扩展章节"

    @property
    def uid(self):
        return f"{self.book}-{self.chapter}-{self.first}"


def s(n, start, end, cards, *probes, context=""):
    return Scene(S, n, start, end, cards, probes, POV + context)


def m(n, start, end, cards, *probes):
    return Scene(M, n, start, end, cards, probes)


def h(n, start, end, cards, *probes):
    return Scene(H, n, start, end, cards, probes)


SCENES = (
    s(1, 23, 24, FAMILY,
      p("梦境", "□从噩梦中醒来", "邵远明", "现实", 24),
      p("梦境", "□经历了一场非常可怕的梦，问梦境本身", "邵远明", "梦境", 24),
      p("认知", "□能清晰复述梦的全部内容")),
    s(1, 68, 70, FAMILY+" 警方 孤儿院",
      p("往事", "□曾把兄妹带到孤儿院", "警方", "往事", 69),
      p("地点", "□出狱后在郊区附近租过房", "邵建武", "往事", 70)),
    s(6, 521, 522, FAMILY+" 哥哥的身体 妹妹的身体",
      p("身体", "邵远明此刻使用的是□", "妹妹的身体", "现实", 521),
      p("认知", "在开口解释之前不知情的父亲是□", "邵建武", "现实", 521),
      p("认知", "□已经明确表示相信刚听到的换身解释")),
    s(10, 976, 981, FAMILY,
      p("话语", "□问哥哥是否适应自己的身体", "邵敏", "话语", 979),
      p("身体", "□在这段问答中又完成了一次换身"),
      p("人物", "□拿起肥皂开始洗", "邵敏", "现实", 976)),
    s(10, 1013, 1015, FAMILY,
      p("认知", "□把眼前的叙述者错认成邵敏", "邵建武", "现实", 1014),
      p("关系结束", "□已经和父亲正式断绝了父子关系")),
    s(10, 1057, 1059, FAMILY+" 岳子易",
      p("推测", "□担忧妹妹明年高考可能失利", "邵远明", "推测", 1058),
      p("交接", "□掏出钱递向叙述者", "邵敏", "现实", 1059),
      p("结果", "□在明年的高考中已经落榜")),
    s(17, 1951, 1955, FAMILY+" 哥哥的身体 妹妹的身体",
      p("身体", "哥哥在对话中说妹妹现在用的是□", "哥哥的身体", "话语", 1953),
      p("人物", "□撕下自己的衣服包扎伤手", "邵敏", "现实", 1952),
      p("意图", "□提出要带伤者去医院", "邵敏", "意图", 1954),
      p("地点", "□已把伤者送到医院")),
    s(25, 3026, 3029, "邵敏 领跑者 第二名 观众",
      p("结果", "以第三名冲线的是□", "邵敏", "现实", 3028, 3029),
      p("推测", "众人原以为□会超越前两名", "邵敏", "推测", 3028)),
    s(30, 3341, 3343, FAMILY+" 厨房 卧室",
      p("地点", "小敏洗碗后回到□学习", "卧室", "现实", 3342),
      p("推测", "□设想如果小敏一开始就上学可能名列前茅", "邵远明", "推测", 3342),
      p("结果", "□本次已经取得全班第一的成绩")),
    s(31, 3463, 3464, FAMILY,
      p("意图", "□提出背哥哥回家", "邵敏", "意图", 3463),
      p("话语", "□出声拒绝了背人回家的提议", "邵远明", "话语", 3464),
      p("结果", "□实际背着哥哥到家")),
    s(33, 3627, 3629, FAMILY+" 哥哥的身体 妹妹的身体",
      p("往事", "过去要跳才能勉强够到晾衣杆的是□", "邵敏", "往事", 3628),
      p("身体", "小敏做家务时正在用□", "哥哥的身体", "现实", 3628),
      p("结果", "现在抬手就能碰到晾衣杆的是□", "邵敏", "现实", 3628)),
    s(34, 3701, 3705, FAMILY+" 发卡 白花",
      p("物品", "□拿出了黑色的发卡", "邵敏", "现实", 3701),
      p("话语", "妹妹说发卡是给□的", "邵远明", "话语", 3704),
      p("交接", "□在这次对话中接过并戴上了新发卡")),
    s(34, 3712, 3713, FAMILY+" 红糖 红糖水",
      p("意图", "□提出去给哥哥煮红糖水", "邵敏", "意图", 3712),
      p("物品", "妹妹先前买下的原料是□", "红糖", "往事", 3713),
      p("结果", "□已经喝完煮好的红糖水")),
    s(39, 4333, 4336, FAMILY,
      p("认知", "□此刻因自己的哥哥身份而恐慌", "邵远明", "现实", 4333, 4335, 4336),
      p("关系结束", "□已经明确宣布解除兄妹关系")),
    s(41, 4538, 4541, FAMILY+" 自行车 摩托车",
      p("往事", "小敏前几天买了□", "自行车", "往事", 4540),
      p("结果", "□现在已学会骑自行车", "邵敏", "现实", 4540),
      p("意图", "叙述者更想骑的是□", "摩托车", "意图", 4541)),
    s(46, 5223, 5230, FAMILY,
      p("人物", "这次从背后抱住叙述者的是□", "邵敏", "现实", 5223),
      p("往事", "小时候也常从背后抱人的是□", "邵敏", "往事", 5225),
      p("往事", "以前总用没事搪塞妹妹的是□", "邵远明", "往事", 5230),
      p("认知", "这次□主动讲出了下午的事", "邵远明", "现实", 5229, 5230)),
    s(47, 5322, 5324, FAMILY+" 服务员",
      p("人物", "□帮助兄妹学会使用烧烤设备", "服务员", "现实", 5323),
      p("物品", "□已从店里买下这套烧烤设备")),
    s(47, 5344, 5358, FAMILY+" 盒子 整枚双鱼佩 半块玉佩 发卡",
      p("物品", "可以通过齿纹将两个部分嵌在一起的是□", "整枚双鱼佩", "现实", 5350),
      p("交接", "收到红线穿好的那半块并挂到脖子上的是□", "邵远明", "现实", 5352),
      p("交接", "末尾展示自己脖子上玉佩的人是□", "邵敏", "现实", 5358),
      p("损坏", "拆开后永久碎裂、无法再嵌合的是□")),
    s(50, 5601, 5603, FAMILY+" 安怀风 发卡 鲜花",
      p("往事", "先前把发卡送给哥哥的是□", "邵敏", "往事", 5602),
      p("关系结束", "□已将收到的发卡扔掉")),
    s(53, 5915, 5916, FAMILY+" 卫生间 2501室最里面的门 大门",
      p("推测", "叙述者猜测□里应该有水", "卫生间", "推测", 5915),
      p("地点", "叙述者实际打开的是□", "2501室最里面的门", "现实", 5916)),
    s(53, 5925, 5927, FAMILY,
      p("认知", "□正在担心小敏的近况", "邵远明", "现实", 5925, 5926),
      p("认知", "□亲口确认自己已经吃过饭")),
    s(58, 6645, 6647, FAMILY+" 陌生男子",
      p("意图", "叙述者计划请□代付车费", "邵敏", "意图", 6646),
      p("地点", "□已经朝小区外走去", "邵远明", "现实", 6646, 6647),
      p("交接", "□已经向司机结清这笔车费")),
    s(59, 6791, 6796, FAMILY+" 刀疤脸男子 高个子 甲佩 乙佩 发卡",
      p("人物", "将玉坠拽下来给其他人看的是□", "刀疤脸男子", "现实", 6791),
      p("关系结束", "被从叙述者颈上拽走、结束佩戴的是□", "甲佩", "现实", 6791),
      p("损坏", "被踩碎的具体物品是□", "甲佩", "现实", 6796),
      p("人物", "把玉坠踩碎的人是□", "高个子", "现实", 6796),
      p("交接", "踩碎后捡走并持有碎片的是□"),
      context="片段前甲佩挂在哥哥颈上，乙佩挂在妹妹颈上。"),
    s(60, 7081, 7083, FAMILY+" 另一名司机 两辆车",
      p("结果", "发生了直接碰撞的是□", "两辆车", "现实", 7081),
      p("认知", "□的视野陷入漆黑", "邵远明", "现实", 7083),
      p("身体", "□在碰撞后确认已换回原来的身体")),
    s(60, 7088, 7113, FAMILY+" 病床 刑场 左手 右手 哥哥的身体 妹妹的身体",
      p("梦境", "在审判情节中面临枪决的是□", "邵远明", "梦境", 7088, 7090, 7102, 7107),
      p("梦境", "审判情节中叙述者唯一要求见的人是□", "邵敏", "梦境", 7093, 7107),
      p("结果", "□在现实中因这次枪决而死亡"),
      p("地点", "睁眼后叙述者的身体躺在□上", "病床", "现实", 7108),
      p("身体", "断过手指且包着纱布的是□", "左手", "现实", 7108),
      p("身体", "叙述者醒来后经确认使用的具体身体是□"),
      p("重逢", "末尾与叙述者重逢并喊哥哥的是□", "邵敏", "现实", 7111, 7112, 7113)),

    m(4, 3, 9, "蓝思追 魏无羡 莫夫人 莫子渊 匕首",
      p("人物", "地上白布罩着的人是□", "莫子渊", "现实", 6, 7),
      p("关系结束", "把匕首从莫夫人手中击落的是□", "蓝思追", "现实", 8),
      p("损坏", "被击落后断成两截的是□")),
    m(12, 11, 14, "魏无羡 蓝景仪 蓝忘机 避尘 山门 静室",
      p("物品", "蓝忘机最终收入鞘中的是□", "避尘", "现实", 12),
      p("地点", "蓝忘机提着魏无羡往□拖去", "静室", "现实", 14),
      p("结果", "□已经被赶出山门")),
    m(24, 1, 7, "江澄 金凌 魏无羡 黑鬃灵犬 门边 桌边",
      p("地点", "跟进来的灵犬坐在□", "门边", "现实", 3),
      p("人物", "□把自己倒的茶摔到地上", "江澄", "现实", 5),
      p("结果", "□在茶摔落前已经喝了一口这杯茶")),
    m(38, 1, 7, "蓝忘机 薛洋 魏无羡 霜华 降灾",
      p("交接", "薛洋从自己右手抛到自己左手的是□", "霜华", "现实", 3),
      p("物品", "旁白点明薛洋本人的佩剑为□", "降灾", "现实", 7),
      p("人物", "□改用双剑进攻", "薛洋", "现实", 3, 4)),
    m(57, 1, 9, "魏无羡 江澄 蓝忘机 蓝曦臣 少年们",
      p("推测", "大家猜测被托付古籍并带着逃跑的是□", "蓝曦臣", "推测", 5),
      p("地点", "□跳上长廊喊大师兄", "少年们", "现实", 9),
      p("结果", "□已在本段出示全部获救古籍")),
    m(70, 8, 17, "蓝忘机 蓝曦臣 母亲 魏无羡",
      p("意图", "□打算带人回去藏起来", "蓝忘机", "意图", 8, 11),
      p("往事", "母亲离世后性格渐渐变得沉闷的是□", "蓝忘机", "往事", 13),
      p("推测", "□心中猜测弟弟或许在向自己求助", "蓝曦臣", "推测", 17),
      p("地点", "□已经带人返回云深不知处并藏好")),
    m(82, 4, 13, "魏无羡 蓝忘机 年轻修士",
      p("话语", "□说永远不会原谅魏无羡", "年轻修士", "话语", 8),
      p("人物", "听到咆哮后让开路的是□", "年轻修士", "现实", 13),
      p("关系结束", "□已明确与魏无羡和解并放下父母之仇")),
    m(90, 42, 51, "魏无羡 蓝忘机 温宁 船尾 岸上",
      p("地点", "温宁放下桨后坐在□", "船尾", "现实", 44),
      p("话语", "□说自己饿了", "魏无羡", "话语", 46),
      p("认知", "旁白明确说此刻一点都不饿的是□", "魏无羡", "现实", 48),
      p("往事", "近两天只吃过一个饼的是□", "蓝忘机", "往事", 48),
      p("认知", "旁白明确确认此时饥饿难忍的是□"),
      p("地点", "□已经离船登岸")),
    m(91, 1, 12, "蓝忘机 温宁 魏无羡 莲塘 渡船",
      p("人物", "□拿起船桨划船", "温宁", "现实", 1),
      p("话语", "声称这片莲塘没有主人的人是□", "魏无羡", "话语", 7),
      p("话语", "□说自己听说这一带的莲塘都有主人", "蓝忘机", "话语", 9),
      p("交接", "带头摘下一个莲蓬并递给魏无羡的是□", "蓝忘机", "现实", 11, 12),
      p("认知", "本段点名的莲塘主人是□")),
    m(102, 67, 72, "苏涉 紫电 难平 观音庙大门 敲门人",
      p("物品", "苏涉拔出握在手中的剑是□", "难平", "现实", 69),
      p("损坏", "四分五裂的是□", "观音庙大门", "现实", 71),
      p("结果", "□被击中胸口向后掀飞", "苏涉", "现实", 72),
      p("损坏", "被击断的佩剑是□")),
    m(112, 104, 108, "蓝忘机 魏无羡 钱袋 小绵绵",
      p("人物", "将钱袋一抛避开对方的手的是□", "魏无羡", "现实", 106),
      p("交接", "蓝忘机扑上去最终抓住并抱牢的是□", "魏无羡", "现实", 108),
      p("交接", "□在本次争抢中从魏无羡手里成功夺回钱袋")),
    h(9, 1, 7, "萧容鱼 陈汉升 王梓博 高嘉良 售票员",
      p("认知", "□因对方态度变化而生气", "萧容鱼", "现实", 4),
      p("人物", "在萧容鱼睡着之前已经在睡梦中的人是□", "陈汉升", "现实", 5),
      p("结果", "□已明确宣布与萧容鱼绝交")),
    h(27, 1, 7, "陈汉升 胡林语 沈幼楚 郭中云",
      p("往事", "曾在班长竞争中落败的是□", "胡林语", "往事", 1),
      p("人物", "□自己动手吃了几个大虾", "沈幼楚", "现实", 3),
      p("结果", "□已经通过本次班会选举正式成为团支书")),
    h(56, 1, 7, "陈汉升 胡林语 沈幼楚 于跃平",
      p("意图", "这次去找副书记是为了道歉的人是□", "胡林语", "意图", 3),
      p("意图", "想争取创业项目扶持的是□", "陈汉升", "意图", 3),
      p("意图", "以表达感谢为目的的是□", "沈幼楚", "意图", 3),
      p("交接", "□已经买了新衣服送给沈幼楚")),
    h(101, 1, 7, "萧容鱼 王梓博 沈幼楚 陈汉升",
      p("往事", "以前在学校王梓博一说话就脸红，面对的是□", "萧容鱼", "往事", 6),
      p("认知", "王梓博刚刚看清□的样子后变得不自在", "沈幼楚", "现实", 7)),
    h(157, 1, 6, "陈汉升 彭强 胖青年 聂小雨 商妍妍",
      p("认知", "□此时才知道对面是仲通快递加盟商", "陈汉升", "现实", 4),
      p("认知", "胖青年认出了□", "彭强", "现实", 4),
      p("人物", "听到骂人后笑了一下的是□", "商妍妍", "现实", 6)),
    h(202, 1, 7, "陈汉升 萧容鱼 王梓博 萧容鱼的父亲",
      p("认知", "快到家时又开始焦虑的人是□", "萧容鱼", "现实", 2, 5),
      p("人物", "□把手指摁在门铃上", "陈汉升", "现实", 7),
      p("结果", "□已经打开防盗门迎接来客")),
    h(353, 1, 5, "陈汉升 沈幼楚 阿宁母亲 阿宁",
      p("人物", "□帮陈汉升拉好羽绒服拉链", "沈幼楚", "现实", 5),
      p("意图", "□提议把阿宁母亲也接走", "陈汉升", "意图", 3),
      p("认知", "□已经将这个提议公开告诉其他人")),
    h(453, 1, 9, "陈汉升 沈幼楚 聂小雨 张卫东",
      p("交接", "□掏出信封想塞给陈汉升", "张卫东", "现实", 5),
      p("交接", "□笑着拒绝了对方的信封", "陈汉升", "现实", 7),
      p("交接", "□从张卫东手中收下并留下信封")),
    h(600, 1, 7, "梁美娟 陈汉升 萧容鱼",
      p("人物", "□安抚了萧容鱼后给儿子打电话", "梁美娟", "现实", 2, 6),
      p("地点", "正在回江陵路上的是□", "陈汉升", "现实", 4),
      p("意图", "□除了调解，还想和陈汉升说说话", "梁美娟", "意图", 7)),
    h(732, 1, 7, "陈岚 陈汉升 沈幼楚 萧容鱼",
      p("话语", "□辩称其他人都是纯洁的同学关系", "陈汉升", "话语", 2),
      p("认知", "不相信这番辩解的人是□", "陈岚", "现实", 4),
      p("人物", "被拧脸蛋的是□", "陈岚", "现实", 6)),
    h(895, 1, 8, "黄立谦 聂小雨 萧容鱼 沈幼楚 陈汉升",
      p("认知", "□故意把消息透露给小秘书", "黄立谦", "现实", 4),
      p("认知", "全盘相告之前聂小雨就知道□怀孕", "萧容鱼", "现实", 6),
      p("认知", "全盘相告之前聂小雨还不知道□有宝宝", "沈幼楚", "现实", 6),
      p("认知", "随后主动向小秘书全盘相告的是□", "陈汉升", "现实", 7)),
)


def _chapters(book):
    """Produce (chapter text, {source paragraph: (start, quote)}) at 197 offsets."""
    needed = {s.chapter for s in SCENES if s.book == book}
    if book == S:
        cfg = profile("sisters")
        require(cfg["sha256"] == HASHES[S], "wrong_volume")
        rows = source(cfg)
        for n in sorted(needed):
            offsets, parts, pos = {}, [], 0
            for row in rows:
                if row["chapter"] == n:
                    offsets.setdefault(row["line"], pos)
                    parts.append(row["text"] + "\n")
                    pos += len(parts[-1])
            text = "".join(parts)
            starts = list(offsets.values()) + [pos]
            yield n, text, {line: (a, text[a:b-1]) for line, a, b in
                            zip(offsets, starts[:-1], starts[1:], strict=True)}
        return
    from book194 import head, old, source as novel
    key = int(book[4:])
    info = next(x for x in old("bank.json") if x["id"] == key)
    require(info["sha"] == HASHES[book] and (book != H or info["part"] == "test"), "book_split")
    raw = novel(key)
    require(sha256(raw.encode(info["enc"])).hexdigest() == HASHES[book], "book_content")
    matches = list(head.finditer(raw))
    seen = set()
    for i, match in enumerate(matches):
        number = re.fullmatch(r"第([0-9]+)章", match[0].strip())
        if not number or (n := int(number[1])) not in needed:
            continue
        require(n not in seen, "ambiguous_chapter")
        seen.add(n)
        text = raw[match.start():matches[i+1].start() if i+1 < len(matches) else None]
        offsets, pos = {}, 0
        for line in text.splitlines(keepends=True):
            if line.strip():
                offsets[len(offsets)] = (pos + len(line)-len(line.lstrip()), line.strip())
            pos += len(line)
        yield n, text, offsets
    require(seen == needed, "missing_chapter")


def load_windows():
    windows, used, unique = {}, set(), set()
    for book in TITLES:
        for n, text, paragraphs in _chapters(book):
            for sc in SCENES:
                if (sc.book, sc.chapter) != (book, n):
                    continue
                lines = {}
                for index in range(sc.first, sc.last+1):
                    if index not in paragraphs:
                        continue
                    key = (book, n, index)
                    require(key not in used, "overlapping_scene")
                    used.add(key)
                    start, quote = paragraphs[index]
                    ev = Evidence.from_text(book, n, start, quote, text)
                    ev.verify(text)
                    lines[index] = ev
                fingerprint = digest("".join(e.quote for e in lines.values()))
                require(sc.first in lines and sc.last in lines and fingerprint not in unique, "bad_window")
                unique.add(fingerprint)
                require(len({q.question for q in sc.probes}) == len(sc.probes), "duplicate_question")
                for q in sc.probes:
                    require(q.question.count("□") == 1 and q.mode in MODES, "bad_probe")
                    require(q.entity in sc.cards.split() + [UNKNOWN] and set(q.anchors) <= lines.keys(),
                            "bad_answer")
                    require((q.entity == UNKNOWN) == (q.mode == "无据") == (not q.anchors), "bad_abstention")
                windows[sc.uid] = lines
    require(len(windows) == len(SCENES), "missing_scene")
    return windows
