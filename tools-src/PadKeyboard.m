// PadKeyboard: Liquid Glass touch virtual keyboard for OPD2513 macOS.
// - NEVER auto-pops on launch or focus; only toggled by user tapping the menu bar "键盘" item.
// - Built-in Pinyin engine with candidate strip + Unicode direct text injection (types Chinese without needing SCIM daemon).
// - Real ANSI virtual keycodes for English/passwords, liquid glass panel + rounded keycaps, draggable header.
#import <Cocoa/Cocoa.h>
#import <Carbon/Carbon.h>
#import <ApplicationServices/ApplicationServices.h>

static const CGFloat kKbW = 1520.0;
static const CGFloat kKbH = 372.0;
static const CGFloat kMargin = 13.0;

static const char *kPyDict[] = {
    @"a|阿啊呵腌", @"ai|爱哀矮艾哎挨隘蔼碍", @"an|安按暗案岸俺氨", @"ang|昂盎",
    @"ao|奥傲澳熬凹袄坳", @"ba|把吧爸八巴罢芭疤笆拔跋霸坝", @"bai|白百摆柏败拜掰", @"ban|半班般板办伴搬扮瓣拌绊",
    @"bang|帮棒旁绑榜膀磅蚌", @"bao|包报保宝抱暴爆薄杯北背悲倍备被辈", @"bei|北被倍备背悲杯碑贝辈狈焙", @"ben|本笨奔盆",
    @"beng|蹦崩绷甭泵", @"bi|比笔闭币必避毕壁臂彼鼻碧逼蔽弊毙鄙", @"bian|变便边遍辩辨鞭编扁匾辫", @"biao|表标彪镖",
    @"bie|别憋鳖", @"bin|宾滨彬斌鬓缤濒", @"bing|并病兵冰饼秉柄炳禀", @"bo|波播伯玻剥博迫脖泊勃驳菠舶膊卜",
    @"bu|不部步布补捕卜怖哺埠", @"ca|擦嚓", @"cai|才菜采财彩猜裁蔡睬", @"can|参餐残惨灿蚕惭",
    @"cang|藏仓苍舱沧", @"cao|草操槽曹噪", @"ce|策侧测厕册", @"ceng|层曾蹭",
    @"cha|查差茶插叉岔刹诧茬", @"chai|拆柴猜", @"chan|产单缠馋禅蝉铲阐颤谗", @"chang|常长场唱厂张昌肠偿畅尝倡敞",
    @"chao|超朝潮炒抄吵巢嘲绰", @"che|车扯撤彻澈", @"chen|沉陈晨尘臣趁衬辰忱", @"cheng|成城程称承诚呈乘盛撑惩澄橙骋",
    @"chi|吃持池迟尺齿赤翅斥驰耻炽匙痴", @"chong|重虫冲崇宠憧", @"chou|抽愁仇丑筹酬稠瞅臭", @"chu|出处初除楚触储础厨雏躇锄矗",
    @"chuai|揣踹", @"chuan|穿传船串川椽喘", @"chuang|窗床创闯疮", @"chui|吹垂炊捶",
    @"chun|春纯唇蠢淳", @"chuo|戳绰", @"ci|此次词刺辞磁瓷慈雌赐茨", @"cong|从聪丛匆葱囱",
    @"cou|凑", @"cu|粗促醋卒簇猝", @"cuan|窜篡攒蹿", @"cui|催脆崔翠衰摧淬",
    @"cun|存寸村", @"cuo|错搓挫措撮", @"da|大答打达搭呆歹怠", @"dai|带代待袋呆戴贷逮怠歹",
    @"dan|但单蛋担弹胆淡诞旦氮惮", @"dang|当党荡挡档宕", @"dao|到道岛刀导倒稻盗祷蹈捣", @"de|的得德",
    @"dei|得", @"deng|等灯登凳瞪蹬", @"di|的地第底低敌抵弟帝滴递缔笛迪堤蒂", @"dian|点电店典垫殿奠惦掂颠巅碘",
    @"diao|掉调钓吊雕刁貂碉", @"die|跌爹叠蝶碟迭谍", @"ding|定顶丁订钉鼎盯锭", @"diu|丢",
    @"dong|动东冬懂冻洞董栋咚", @"dou|都斗豆抖兜逗陡蚪", @"du|度独读都毒肚赌堵渡杜妒端", @"duan|段短断端锻缎",
    @"dui|对队堆兑", @"dun|吨顿盾钝蹲敦遁", @"duo|多夺朵躲堕舵惰剁", @"e|而二儿尔耳饿恶鹅额蛾娥讹遏扼厄鄂",
    @"en|恩摁", @"er|而二儿尔耳贰", @"fa|发法罚伐乏阀筏", @"fan|反饭翻范犯繁凡烦返泛番贩",
    @"fang|方放房防访仿芳妨纺", @"fei|非飞肥费废肺匪啡沸", @"fen|分份粉奋芬坟纷氛忿愤粪", @"feng|风封峰疯逢凤奉冯缝锋蜂枫",
    @"fo|佛", @"fou|否", @"fu|服福夫付复负富父附妇扶伏浮府符幅腹覆抚辅赋赴傅腐辐袱", @"ga|噶嘎咖",
    @"gai|改该盖概钙溉", @"gan|干感赶敢甘竿肝杆柑", @"gang|刚港钢岗纲缸扛", @"gao|高搞告稿糕膏羔镐",
    @"ge|个各歌哥隔格革阁割葛搁蛤胳鸽", @"gei|给", @"gen|跟根更", @"geng|更耕耿梗",
    @"gong|工公共功攻供宫弓巩贡躬恭", @"gou|够构狗勾购钩沟苟", @"gu|故古股鼓骨姑顾固孤估谷雇辜菇", @"gua|挂瓜刮寡卦",
    @"guai|怪拐乖", @"guan|关管观惯官馆冠贯罐", @"guang|光广逛", @"gui|规贵归鬼轨桂跪柜圭闺",
    @"gun|滚棍", @"guo|国过果锅裹郭", @"ha|哈蛤", @"hai|还海害孩亥嗨",
    @"han|汉汗寒含韩喊旱憾翰函", @"hang|航杭行", @"hao|好号毫豪耗浩郝皓", @"he|和何合河喝黑呵贺核荷盒赫",
    @"hei|黑嘿", @"hen|很恨狠痕", @"heng|横恒衡哼", @"hong|红洪宏虹轰鸿弘哄",
    @"hou|后候猴厚吼侯喉", @"hu|乎呼忽湖虎护互户胡狐壶糊弧蝴", @"hua|话花化画华划滑哗", @"huai|坏怀槐淮踝",
    @"huan|换还欢环幻缓患唤焕", @"huang|黄荒慌皇晃煌惶簧凰", @"hui|会回灰挥辉悔惠汇毁慧贿恢徽讳", @"hun|婚魂浑混昏",
    @"huo|或活火获货祸惑霍", @"ji|几机记及极己计基即集期系级鸡急积技继际济既季纪籍寄挤激吉剂迹寂妓", @"jia|家加价假架驾嫁甲佳夹嘉颊钾", @"jian|见间建件坚剑检简健渐践鉴箭煎剪减奸艰尖监兼舰",
    @"jiang|将讲江降浆疆酱蒋奖桨", @"jiao|教叫交脚角觉焦胶郊骄搅缴蕉娇嚼", @"jie|接节姐解界介借结街阶杰洁届揭戒皆劫", @"jin|今金进紧尽近仅斤禁筋浸",
    @"jing|经京精景竟境敬静惊镜晶警净径睛", @"jiong|窘炯", @"jiu|就九酒旧久救究纠舅鸠玖", @"ju|句据具局剧举居拒巨距俱惧锯聚鞠拘",
    @"juan|卷捐倦娟眷", @"jue|觉决绝角掘爵诀倔", @"jun|军君均菌俊钧骏", @"ka|卡咖啡喀",
    @"kai|开凯慨楷揩", @"kan|看刊堪砍勘坎", @"kang|康抗慷扛糠", @"kao|考靠烤拷",
    @"ke|可科克客课刻颗壳渴咳苛棵", @"ken|肯垦恳啃", @"keng|坑吭", @"kong|空控孔恐",
    @"kou|口扣寇抠", @"ku|苦哭库裤枯酷窟", @"kua|夸跨垮挎", @"kuai|快块筷会",
    @"kuan|款宽", @"kuang|况狂框矿旷", @"kui|亏愧溃葵魁窥盔", @"kun|困昆捆",
    @"kuo|扩阔括廓", @"la|拉啦落腊辣喇垃", @"lai|来莱赖", @"lan|蓝兰懒览栏拦滥篮澜缆",
    @"lang|浪狼郎朗廊", @"lao|老劳姥佬牢捞", @"le|了乐勒", @"lei|累泪类雷垒肋",
    @"leng|冷愣楞", @"li|里理力立利李历例礼丽厉粒隶梨黎璃篱狸厘栗漓", @"lia|俩", @"lian|联连练脸莲恋炼链廉帘怜",
    @"liang|两量亮良粮凉梁粱辆", @"liao|了料聊疗辽廖撩", @"lie|列烈裂猎劣", @"lin|林临邻淋凛琳霖",
    @"ling|领令另零灵龄岭凌铃玲陵", @"liu|流六留刘柳硫溜瘤", @"long|龙笼隆垄聋咙", @"lou|楼漏露搂陋",
    @"lu|路录陆露鲁卢炉鹿绿旅屡律滤率氯", @"luan|乱卵峦", @"lue|略掠", @"lun|论轮伦仑沦纶",
    @"luo|落罗络洛骆萝螺逻锣", @"ma|吗妈马嘛骂麻码玛", @"mai|买麦卖埋脉", @"man|满慢漫蛮瞒蔓馒",
    @"mang|忙茫盲氓芒", @"mao|毛猫冒帽矛贸茅貌锚", @"me|么麽", @"mei|没每美妹梅煤霉枚媒媚玫",
    @"men|们门闷", @"meng|梦猛蒙孟萌盟锰", @"mi|米密迷秘蜜眯弥觅幂泌", @"mian|面免棉眠绵勉冕缅",
    @"miao|秒苗妙庙描瞄渺", @"mie|灭蔑咩", @"min|民敏闽悯皿", @"ming|明名命鸣铭冥",
    @"miu|谬", @"mo|莫末摸模墨默陌抹沫漠寞蘑", @"mou|某谋牟", @"mu|目木母亩幕牧慕墓穆沐牡",
    @"na|那拿哪纳娜钠呐", @"nai|奶耐奈乃", @"nan|难男南", @"nang|囊",
    @"nao|脑闹恼挠瑙", @"ne|呢哪", @"nei|内哪那", @"nen|嫩",
    @"neng|能", @"ni|你泥尼呢逆拟倪匿腻溺", @"nian|年念粘捻撵蔫", @"niang|娘酿",
    @"niao|鸟尿袅", @"nie|捏聂孽", @"nin|您", @"ning|宁凝拧柠咛",
    @"niu|牛扭纽钮", @"nong|农浓弄脓", @"nou|耨", @"nu|怒努奴",
    @"nuan|暖", @"nue|虐疟", @"nuo|诺挪懦糯", @"nv|女",
    @"o|哦喔", @"ou|偶欧呕藕鸥殴", @"pa|怕爬趴帕啪耙", @"pai|牌排派拍徘湃",
    @"pan|判盘盼叛攀潘磐", @"pang|旁胖庞膀乓", @"pao|跑泡炮抛袍", @"pei|配陪培赔沛",
    @"pen|盆喷", @"peng|朋碰蓬捧棚澎彭鹏", @"pi|批皮疲屁辟匹僻啤脾披", @"pian|片篇便偏骗翩",
    @"piao|票漂飘瓢", @"pie|撇瞥", @"pin|品拼贫聘频", @"ping|平评瓶屏萍苹凭",
    @"po|破迫坡婆颇泼魄", @"pou|剖", @"pu|普铺扑谱朴瀑仆葡蒲", @"qi|其起期七气齐奇骑旗岂器企弃妻戚凄棋祈歧",
    @"qia|恰洽卡掐", @"qian|前钱千牵浅签欠歉乾铅潜遣谦", @"qiang|强枪墙抢腔锵", @"qiao|桥瞧巧敲悄翘俏壳窍",
    @"qie|且切窃茄怯", @"qin|亲琴勤秦侵寝禽擒", @"qing|请情轻青庆晴倾卿氢擎", @"qiong|穷琼穹",
    @"qiu|求球秋丘仇囚邱", @"qu|去取区趣曲屈驱渠趋娶躯", @"quan|全权泉圈拳劝犬", @"que|却确缺雀鹊瘸",
    @"qun|群裙", @"ran|然染燃冉", @"rang|让嚷壤瓤", @"rao|绕饶扰",
    @"re|热惹", @"ren|人任忍认仁韧", @"reng|仍扔", @"ri|日",
    @"rong|容荣融溶绒榕", @"rou|肉柔揉", @"ru|入如儒乳汝辱", @"ruan|软阮",
    @"rui|锐瑞蕊", @"run|润闰", @"ruo|若弱", @"sa|撒洒萨",
    @"sai|赛塞腮", @"san|三散伞叁", @"sang|桑嗓丧", @"sao|扫骚嫂",
    @"se|色涩塞瑟", @"sen|森", @"seng|僧", @"sha|杀沙傻纱砂刹啥",
    @"shai|晒筛", @"shan|山善删闪衫扇陕", @"shang|上商伤赏尚晌", @"shao|少烧稍邵绍哨捎",
    @"she|社设涉射舍蛇奢舌慑", @"shen|什身深神甚申伸肾沈审慎渗", @"sheng|生声省升胜盛圣剩绳", @"shi|是时事市十什师石食实识史使始式示士世势似诗失施湿狮",
    @"shou|手收首受售守寿授瘦狩", @"shu|书数属术树束输述熟署竖鼠舒殊蔬叔", @"shua|刷耍", @"shuai|帅摔甩衰",
    @"shuan|栓拴涮", @"shuang|双爽霜", @"shui|水睡谁税", @"shun|顺瞬",
    @"shuo|说硕朔烁", @"si|死四思司私丝似寺饲撕斯肆", @"song|送松宋颂诵耸", @"sou|搜艘嗽",
    @"su|速素诉苏俗肃宿塑溯粟", @"suan|算酸蒜", @"sui|虽随岁碎穗髓遂", @"sun|孙损笋",
    @"suo|所索锁缩唆", @"ta|他她它踏塔塌", @"tai|太台态抬泰汰胎苔", @"tan|谈探贪弹坦叹摊碳坛谭",
    @"tang|堂躺糖唐塘趟烫", @"tao|讨逃桃套淘萄涛", @"te|特忑", @"teng|疼腾藤",
    @"ti|体提题踢梯替惕涕剃蹄", @"tian|天田甜填添", @"tiao|条调跳挑迢", @"tie|贴铁帖",
    @"ting|听停庭挺厅亭艇廷", @"tong|同通统痛铜童桐筒瞳", @"tou|头投偷透", @"tu|土图突吐途徒涂屠",
    @"tuan|团湍", @"tui|推腿退褪", @"tun|吞屯豚", @"tuo|托脱妥拖拓驼椭",
    @"wa|挖娃瓦哇袜洼", @"wai|外歪", @"wan|万完晚玩弯碗湾顽挽", @"wang|往忘王网望旺亡妄",
    @"wei|为位未围微味伟危委尾胃谓威违慰", @"wen|文问闻温稳吻蚊瘟", @"weng|翁嗡", @"wo|我窝握卧喔涡沃蜗",
    @"wu|无物五务午舞吴雾污悟勿屋", @"xi|西息希习席洗喜系细戏吸惜溪析稀锡", @"xia|下夏吓虾狭峡侠霞", @"xian|先现线限县鲜贤显险献仙闲嫌",
    @"xiang|向想相象像香乡箱详响项享降", @"xiao|小笑消校肖销晓萧宵嚣", @"xie|些写谢鞋协血斜携歇邪屑", @"xin|心新信辛欣薪馨",
    @"xing|行性星形型兴醒幸姓杏", @"xiong|兄胸雄熊凶", @"xiu|修休秀袖绣朽羞", @"xu|需许虚续须徐序叙畜蓄",
    @"xuan|选宣悬玄旋喧", @"xue|学雪血穴靴", @"xun|寻讯询训巡迅逊循旬", @"ya|压牙呀亚芽鸭押崖哑雅",
    @"yan|眼言研演烟沿严盐炎颜验厌燕", @"yang|样养阳杨央洋氧仰扬痒", @"yao|要药摇腰邀遥窑钥", @"ye|也业夜页叶野爷耶",
    @"yi|一以已义意衣医依宜疑移艺议益异易亿翼忆毅译抑", @"yin|因音印引银阴饮隐姻吟", @"ying|应影英迎硬营赢盈映鹰樱", @"yo|哟唷",
    @"yong|用永勇拥庸涌咏泳", @"you|有又由友游尤油忧幼邮犹悠", @"yu|于与余鱼语育雨预域欲遇愈宇羽玉渔", @"yuan|原远元园员愿缘源怨援圆",
    @"yue|月越约乐阅跃岳悦", @"yun|云运允孕韵匀蕴", @"za|杂砸咋扎", @"zai|在再载灾仔宰",
    @"zan|咱暂赞攒", @"zang|脏葬藏", @"zao|早造遭枣燥灶澡", @"ze|则责择泽",
    @"zei|贼", @"zen|怎", @"zeng|增曾赠", @"zha|扎炸眨闸榨喳",
    @"zhai|摘窄债宅寨", @"zhan|战站展占沾斩盏崭", @"zhang|长张章掌账涨丈仗障胀", @"zhao|着找照招赵召罩",
    @"zhe|着这者折哲遮浙", @"zhen|真镇阵针珍振诊震贞", @"zheng|正证整争政症睁蒸挣", @"zhi|之只知直指至制志治值职纸置止执致质智织枝",
    @"zhong|中重种众终钟忠肿衷", @"zhou|周州舟昼皱轴肘粥", @"zhu|主住注助祝著驻珠株诸煮烛逐竹", @"zhua|抓爪",
    @"zhuai|拽", @"zhuan|转专传砖撰", @"zhuang|装状撞庄壮桩", @"zhui|追坠缀椎",
    @"zhun|准", @"zhuo|桌着捉卓啄浊酌", @"zi|子自字资紫姿滋仔籽", @"zong|总宗综踪纵棕",
    @"zou|走奏邹", @"zu|足组租祖阻族", @"zuan|钻", @"zui|最嘴罪醉",
    @"zun|尊遵", @"zuo|作做坐左座昨",
    NULL
};

static const char *kPyWords[] = {
    @"nihao|你好", @"nihaoma|你好吗", @"zaishuo|再说", @"shoudao|收到",
    @"xiexie|谢谢", @"ganxie|感谢", @"duibuqi|对不起", @"meiguanxi|没关系",
    @"zaijian|再见", @"huanying|欢迎", @"qingwen|请问", @"haode|好的",
    @"keyi|可以", @"bukeyi|不可以", @"haoma|好吗", @"shenme|什么",
    @"zenme|怎么", @"zenmeyang|怎么样", @"weishenme|为什么", @"women|我们",
    @"nimen|你们", @"tamen|他们", @"ziji|自己", @"dajia|大家",
    @"diannao|电脑", @"shouji|手机", @"pingban|平板", @"wangluo|网络",
    @"wifi|无线网", @"lanya|蓝牙", @"xianshi|显示", @"pingmu|屏幕",
    @"ruanjian|软件", @"chengxu|程序", @"yinyong|应用", @"xiazai|下载",
    @"anzhuang|安装", @"shijian|时间", @"xianzai|现在", @"jintian|今天",
    @"mingtian|明天", @"zuotian|昨天", @"xingqi|星期", @"yuefen|月份",
    @"riqi|日期", @"tianqi|天气", @"wendu|温度", @"wenjian|文件",
    @"wenjianjia|文件夹", @"wendang|文档", @"tupian|图片", @"zhaopian|照片",
    @"yingyue|音乐", @"shipin|视频", @"yule|娱乐", @"youxi|游戏",
    @"shangdian|商店", @"shurufa|输入法", @"jianpan|键盘", @"shubiao|鼠标",
    @"chongdian|充电", @"dianchi|电池", @"kaixin|开心", @"gaoxing|高兴",
    @"nanguo|难过", @"xihuan|喜欢", @"buxihuan|不喜欢", @"zhidao|知道",
    @"buzhidao|不知道", @"mingbai|明白", @"ganjue|感觉", @"juede|觉得",
    @"xuyao|需要", @"zhongguo|中国", @"jiangsu|江苏", @"nanjing|南京",
    @"shanghai|上海", @"beijing|北京", @"shangwu|上午", @"xiawu|下午",
    @"wanshang|晚上", @"zaoshang|早上", @"dengyi|第一", @"diyi|第一",
    @"haoyong|好用", @"liuchang|流畅", @"bug|BUG", @"daima|代码",
    @"cishi|此时",
    NULL
};


@interface KbPanel : NSPanel
@end
@implementation KbPanel
- (BOOL)canBecomeKeyWindow  { return NO; }
- (BOOL)canBecomeMainWindow { return NO; }
@end

@interface KbHeaderView : NSView
@end
@implementation KbHeaderView
- (void)mouseDown:(NSEvent *)event {
    [self.window performWindowDragWithEvent:event];
}
@end

@interface KbKeyView : NSView
@property (nonatomic, copy) NSString *title;
@property (nonatomic, strong) NSColor *baseColor;
@property (nonatomic, strong) NSColor *textColor;
@property (nonatomic, assign) BOOL toggleOn;
@property (nonatomic, copy) void (^onTap)(void);
@property (nonatomic, assign) BOOL pressed;
@property (nonatomic, assign) CGFloat fontSize;
@property (nonatomic, assign) CGFloat alignLeft; // 0 center, 1 left aligned
@end

@implementation KbKeyView
- (instancetype)initWithFrame:(NSRect)frame {
    self = [super initWithFrame:frame];
    if (self) {
        self.wantsLayer = YES;
        _baseColor = [NSColor colorWithWhite:1.0 alpha:0.22];
        _textColor = [NSColor colorWithWhite:1.0 alpha:0.96];
        _title = @"";
        _fontSize = 17.0;
        _alignLeft = 0;
        self.layer.cornerRadius = 8.5;
        self.layer.masksToBounds = YES;
    }
    return self;
}
- (void)setTitle:(NSString *)t { _title = [t copy] ?: @""; [self setNeedsDisplay:YES]; }
- (void)setBaseColor:(NSColor *)c { _baseColor = c; [self setNeedsDisplay:YES]; }
- (void)setToggleOn:(BOOL)v { _toggleOn = v; [self setNeedsDisplay:YES]; }
- (void)setPressed:(BOOL)v { _pressed = v; [self setNeedsDisplay:YES]; }
- (void)drawRect:(NSRect)dirtyRect {
    (void)dirtyRect;
    NSColor *bg = self.baseColor ?: [NSColor colorWithWhite:1.0 alpha:0.22];
    if (self.toggleOn) {
        bg = [NSColor colorWithRed:0.22 green:0.54 blue:0.98 alpha:0.92];
    } else if (self.pressed) {
        CGFloat r = 1, g = 1, b = 1, a = 0.45;
        [bg getRed:&r green:&g blue:&b alpha:&a];
        bg = [NSColor colorWithRed:r green:g blue:b alpha:MIN(1.0, a + 0.24)];
    }
    [bg setFill];
    NSBezierPath *bp = [NSBezierPath bezierPathWithRoundedRect:self.bounds xRadius:8.5 yRadius:8.5];
    [bp fill];

    CGFloat fs = self.fontSize ?: 16.0;
    NSDictionary *attr = @{
        NSFontAttributeName: [NSFont systemFontOfSize:fs weight:NSFontWeightMedium],
        NSForegroundColorAttributeName: self.textColor ?: [NSColor whiteColor]
    };
    NSSize sz = [self.title sizeWithAttributes:attr];
    CGFloat tx = self.alignLeft ? 12.0 : (NSMidX(self.bounds) - sz.width * 0.5);
    [self.title drawAtPoint:NSMakePoint(tx, NSMidY(self.bounds) - sz.height * 0.5) withAttributes:attr];
}
- (void)mouseDown:(NSEvent *)e {
    (void)e;
    self.pressed = YES;
    if (self.onTap) self.onTap();
    [self setNeedsDisplay:YES];
}
- (void)mouseUp:(NSEvent *)e { (void)e; self.pressed = NO; [self setNeedsDisplay:YES]; }
@end

@interface KbController : NSObject <NSApplicationDelegate>
@property (strong) KbPanel *panel;
@property (strong) NSStatusItem *statusItem;
@property (strong) NSView *keysContainer;
@property (strong) NSView *candContainer;
@property (strong) KbKeyView *topLangView;
@property (strong) KbKeyView *langKeyView;
@property (strong) NSTextField *pinyinLabel;
@property (assign) CGEventSourceRef eventSource;
@property (assign) BOOL shiftLatch;
@property (assign) BOOL capsOn;
@property (assign) BOOL ctrlLatch;
@property (assign) BOOL optLatch;
@property (assign) BOOL cmdLatch;
@property (assign) BOOL cnMode;
@property (strong) NSMutableString *pinyinBuf;
@property (strong) NSArray *curCands;
@property (assign) NSInteger candPage;
@property (assign) NSInteger page; // 0 = ABC, 1 = 123, 2 = #+=
@property (assign) NSTimeInterval manualHideUntil;
@property (assign) BOOL userMoved;
@end

@implementation KbController

- (CGEventFlags)currentFlags {
    CGEventFlags f = 0;
    if (self.shiftLatch) f |= kCGEventFlagMaskShift;
    if (self.ctrlLatch) f |= kCGEventFlagMaskControl;
    if (self.optLatch) f |= kCGEventFlagMaskAlternate;
    if (self.cmdLatch) f |= kCGEventFlagMaskCommand;
    return f;
}

- (void)postKey:(CGKeyCode)code flags:(CGEventFlags)flags {
    if (!self.eventSource) self.eventSource = CGEventSourceCreate(kCGEventSourceStateCombinedSessionState);
    CGEventRef down = CGEventCreateKeyboardEvent(self.eventSource, code, true);
    CGEventRef up   = CGEventCreateKeyboardEvent(self.eventSource, code, false);
    if (down) { CGEventSetFlags(down, flags); CGEventPost(kCGHIDEventTap, down); }
    if (up)   { CGEventSetFlags(up, flags);   CGEventPost(kCGHIDEventTap, up); }
    if (down) CFRelease(down);
    if (up)   CFRelease(up);
}

- (void)typeUnicodeString:(NSString *)str {
    if (!str.length) return;
    if (!self.eventSource) self.eventSource = CGEventSourceCreate(kCGEventSourceStateCombinedSessionState);
    NSUInteger n = str.length;
    if (n > 128) n = 128;
    unichar *buf = (unichar *)calloc(n, sizeof(unichar));
    if (!buf) return;
    [str getCharacters:buf range:NSMakeRange(0, n)];
    CGEventRef down = CGEventCreateKeyboardEvent(self.eventSource, 0, true);
    CGEventRef up = CGEventCreateKeyboardEvent(self.eventSource, 0, false);
    if (down && up) {
        CGEventKeyboardSetUnicodeString(down, (UniCharCount)n, buf);
        CGEventKeyboardSetUnicodeString(up, (UniCharCount)n, buf);
        CGEventSetFlags(down, 0);
        CGEventSetFlags(up, 0);
        CGEventPost(kCGSessionEventTap, down);
        CGEventPost(kCGSessionEventTap, up);
    }
    if (down) CFRelease(down);
    if (up) CFRelease(up);
    free(buf);
}

- (BOOL)charToBaseCode:(unichar)lc code:(CGKeyCode *)outCode shift:(BOOL *)outShift {
    struct Pair { unichar ch; CGKeyCode code; BOOL sh; };
    static const struct Pair table[] = {
        {'a',0,0},{'s',1,0},{'d',2,0},{'f',3,0},{'h',4,0},{'g',5,0},{'z',6,0},{'x',7,0},{'c',8,0},{'v',9,0},
        {'b',11,0},{'q',12,0},{'w',13,0},{'e',14,0},{'r',15,0},{'y',16,0},{'t',17,0},
        {'1',18,0},{'2',19,0},{'3',20,0},{'4',21,0},{'6',22,0},{'5',23,0},{'=',24,0},{'9',25,0},{'7',26,0},
        {'-',27,0},{'8',28,0},{'0',29,0},{']',30,0},{'o',31,0},{'u',32,0},{'[',33,0},{'i',34,0},{'p',35,0},
        {'l',37,0},{'j',38,0},{'\'',39,0},{'k',40,0},{';',41,0},{'\\',42,0},{',',43,0},{'/',44,0},{'n',45,0},
        {'m',46,0},{'.',47,0},{'`',50,0},{' ',49,0},
        {'!',18,1},{'@',19,1},{'#',20,1},{'$',21,1},{'^',22,1},{'%',23,1},{'+',24,1},{'(',25,1},{'&',26,1},
        {'_',27,1},{'*',28,1},{')',29,1},{'}',30,1},{'{',33,1},{'"',39,1},{':',41,1},{'|',42,1},{'<',43,1},
        {'?',44,1},{'>',47,1},{'~',50,1},
    };
    for (size_t i = 0; i < sizeof(table)/sizeof(table[0]); ++i) {
        if (table[i].ch == lc) { *outCode = table[i].code; *outShift = table[i].sh; return YES; }
    }
    return NO;
}

// Compute candidates for current pinyinBuf (exact syllable words + exact syllable chars + prefix words)
- (NSArray *)computeCandidates {
    NSString *py = self.pinyinBuf ?: [NSMutableString string];
    if (!py.length) return @[];
    NSMutableArray *out = [NSMutableArray array];
    // 1. Exact word matches first (high-frequency multi-char phrases)
    for (const char **p = kPyWords; *p; ++p) {
        NSString *item = [NSString stringWithUTF8String:*p];
        NSArray *kv = [item componentsSeparatedByString:@"|"];
        if (kv.count == 2 && [kv[0] isEqualToString:py]) {
            if (![out containsObject:kv[1]]) [out addObject:kv[1]];
        }
    }
    // 2. Exact syllable single characters
    for (const char **p = kPyDict; *p; ++p) {
        NSString *item = [NSString stringWithUTF8String:*p];
        NSRange r = [item rangeOfString:@"|"];
        if (r.location == NSNotFound) continue;
        NSString *k = [item substringToIndex:r.location];
        if ([k isEqualToString:py]) {
            NSString *chars = [item substringFromIndex:r.location + 1];
            for (NSUInteger i = 0; i < chars.length; ++i) {
                NSString *s = [chars substringWithRange:NSMakeRange(i, 1)];
                if (![out containsObject:s]) [out addObject:s];
            }
            break;
        }
    }
    // 2.5 Jianpin (initial acronym) match, e.g. "nh" -> nihao -> 你好
    if (py.length >= 2) {
        for (const char **p = kPyWords; *p; ++p) {
            NSString *item = [NSString stringWithUTF8String:*p];
            NSArray *kv = [item componentsSeparatedByString:@"|"];
            if (kv.count != 2) continue;
            NSString *full = kv[0];
            NSMutableString *acro = [NSMutableString string];
            // take first letter of each syllable separated by apostrophe or use simple known syllable splits
            // For common words in our table, match if full starts with py[0] and remaining letters form initials:
            if (![full hasPrefix:[py substringToIndex:1]]) continue;
            // Check simple syllable-initial match via greedy syllable dictionary prefix
            NSUInteger pos = 0; BOOL okMatch = YES; NSUInteger pi = 0;
            while (pos < full.length && pi < py.length) {
                unichar wantC = [py characterAtIndex:pi];
                if ([full characterAtIndex:pos] != wantC) { okMatch = NO; break; }
                // find end of this syllable in full by matching next initial char or consuming valid syllable length
                NSUInteger nextPos = pos + 1;
                // try longest syllable match from pos..end that is in dict OR matches until next py initial
                NSUInteger bestEnd = nextPos;
                for (NSUInteger testEnd = pos + 2; testEnd <= full.length && testEnd <= pos + 6; ++testEnd) {
                    NSString *sub = [full substringWithRange:NSMakeRange(pos, testEnd - pos)];
                    NSString *kPre = [sub stringByAppendingString:@"|"];
                    BOOL foundSyl = NO;
                    for (const char **dp = kPyDict; *dp; ++dp) {
                        if (strncmp(*dp, [sub UTF8String], sub.length) == 0 && (*dp)[sub.length] == '|') { foundSyl = YES; break; }
                    }
                    if (foundSyl) bestEnd = testEnd;
                    (void)kPre;
                }
                pos = bestEnd;
                pi++;
            }
            if (okMatch && pos == full.length && pi == py.length) {
                if (![out containsObject:kv[1]]) [out addObject:kv[1]];
            }
        }
    }
    // 3. Prefix phrase matches (e.g. ni -> nihao 你好)
    if (out.count < 24 && py.length >= 2) {
        for (const char **p = kPyWords; *p; ++p) {
            NSString *item = [NSString stringWithUTF8String:*p];
            NSArray *kv = [item componentsSeparatedByString:@"|"];
            if (kv.count == 2 && [kv[0] hasPrefix:py] && ![kv[0] isEqualToString:py]) {
                if (![out containsObject:kv[1]]) [out addObject:kv[1]];
            }
        }
    }
    return out;
}

- (void)refreshCandidates {
    self.curCands = [self computeCandidates];
    if (self.pinyinLabel) {
        NSString *s = (self.pinyinBuf.length ? [self.pinyinBuf uppercaseString] : (self.cnMode ? @"输入拼音选字" : @"中文模式未开启"));
        self.pinyinLabel.stringValue = s;
        self.pinyinLabel.textColor = self.pinyinBuf.length ? [NSColor colorWithRed:0.4 green:0.78 blue:1.0 alpha:1.0] : [NSColor colorWithWhite:1.0 alpha:0.55];
    }
    if (!self.candContainer) return;
    for (NSView *v in [self.candContainer.subviews copy]) [v removeFromSuperview];

    CGFloat leftLabelW = 118.0, navW = 36.0, gap = 7.0;
    CGFloat avail = kKbW - kMargin * 2.0 - leftLabelW - 2.0 * (navW + gap) - gap;
    CGFloat cw = (avail - 7.0 * gap) / 8.0;
    CGFloat x = kMargin + leftLabelW + gap;

    NSInteger page = self.candPage;
    if (page < 0) page = 0;
    NSInteger totalPages = MAX(1, (NSInteger)((self.curCands.count + 7) / 8));
    if (page >= totalPages) { page = totalPages - 1; self.candPage = page; }

    for (int i = 0; i < 8; ++i) {
        NSInteger idx = page * 8 + i;
        NSString *word = (idx < (NSInteger)self.curCands.count) ? self.curCands[idx] : nil;
        KbKeyView *kv = [[KbKeyView alloc] initWithFrame:NSMakeRect(x, 0, cw, 31)];
        if (word.length) {
            kv.title = [NSString stringWithFormat:@"%d %@", i + 1, word];
            kv.fontSize = 15.0;
            kv.alignLeft = 0;
            kv.baseColor = (i == 0) ? [NSColor colorWithRed:0.22 green:0.54 blue:0.98 alpha:0.85] : [NSColor colorWithWhite:1.0 alpha:0.26];
            __weak typeof(self) ws = self;
            kv.onTap = ^{ [ws pickCandidate:idx]; };
        } else {
            kv.title = @"";
            kv.baseColor = [NSColor colorWithWhite:1.0 alpha:0.05];
        }
        [self.candContainer addSubview:kv];
        x += cw + gap;
    }
    // Prev / Next buttons
    __weak typeof(self) ws2 = self;
    KbKeyView *prev = [[KbKeyView alloc] initWithFrame:NSMakeRect(x, 0, navW, 31)];
    prev.title = @"<"; prev.fontSize = 15; prev.baseColor = [self modKeyColor];
    prev.onTap = ^{ ws2.candPage = MAX(0, ws2.candPage - 1); [ws2 refreshCandidates]; };
    [self.candContainer addSubview:prev];
    x += navW + gap;
    KbKeyView *next = [[KbKeyView alloc] initWithFrame:NSMakeRect(x, 0, navW, 31)];
    next.title = @">"; next.fontSize = 15; next.baseColor = [self modKeyColor];
    next.onTap = ^{
        NSInteger tp = MAX(1, (NSInteger)((ws2.curCands.count + 7) / 8));
        ws2.candPage = MIN(tp - 1, ws2.candPage + 1);
        [ws2 refreshCandidates];
    };
    [self.candContainer addSubview:next];
}

- (void)pickCandidate:(NSInteger)idx {
    if (idx < 0 || idx >= (NSInteger)self.curCands.count) return;
    NSString *w = self.curCands[idx];
    [self typeUnicodeString:w];
    [self.pinyinBuf setString:@""];
    self.candPage = 0;
    self.shiftLatch = NO;
    [self refreshCandidates];
}

- (void)typeChar:(unichar)c {
    // Chinese mode on letter keys on page 0 -> buffer pinyin and show candidates instead of typing letters
    if (self.cnMode && self.page == 0) {
        unichar lc = c;
        if (lc >= 'A' && lc <= 'Z') lc = (unichar)(lc - 'A' + 'a');
        if (lc >= 'a' && lc <= 'z') {
            if (self.pinyinBuf.length < 24) [self.pinyinBuf appendFormat:@"%c", (char)lc];
            self.candPage = 0;
            [self refreshCandidates];
            return;
        }
        // Non-letter in Chinese mode: commit first candidate if any, then type symbol
        if (self.pinyinBuf.length) {
            if (self.curCands.count) [self pickCandidate:0];
            else { [self typeUnicodeString:self.pinyinBuf]; [self.pinyinBuf setString:@""]; [self refreshCandidates]; }
        }
    }
    unichar lc = c;
    if (c >= 'A' && c <= 'Z') lc = (unichar)(c - 'A' + 'a');
    CGKeyCode code = 0; BOOL baseSh = NO;
    if (![self charToBaseCode:lc code:&code shift:&baseSh]) return;
    BOOL isLetter = (lc >= 'a' && lc <= 'z');
    BOOL wantShift = isLetter ? (self.shiftLatch ^ self.capsOn) : (baseSh ^ self.shiftLatch);
    CGEventFlags flags = self.currentFlags;
    if (wantShift) flags |= kCGEventFlagMaskShift;
    else flags &= ~((CGEventFlags)kCGEventFlagMaskShift);
    [self postKey:code flags:flags];
    [self clearLatchesAndRebuild];
}

- (void)handleSpace {
    if (self.cnMode && self.pinyinBuf.length) {
        if (self.curCands.count) [self pickCandidate:0];
        else { [self typeUnicodeString:self.pinyinBuf]; [self.pinyinBuf setString:@""]; [self refreshCandidates]; }
        return;
    }
    [self typeChar:' '];
}

- (void)pressSpecial:(CGKeyCode)code {
    if (code == 51 && self.cnMode && self.pinyinBuf.length) {
        // Backspace in pinyin composition removes last letter only
        [self.pinyinBuf deleteCharactersInRange:NSMakeRange(self.pinyinBuf.length - 1, 1)];
        self.candPage = 0;
        [self refreshCandidates];
        return;
    }
    if (code == 36 && self.cnMode && self.pinyinBuf.length) {
        // Return commits raw pinyin letters
        [self typeUnicodeString:self.pinyinBuf];
        [self.pinyinBuf setString:@""];
        [self refreshCandidates];
        return;
    }
    if (code == 53) {
        [self.pinyinBuf setString:@""];
        [self refreshCandidates];
    }
    CGEventFlags flags = self.currentFlags;
    [self postKey:code flags:flags];
    [self clearLatchesAndRebuild];
}

- (void)sendComboKey:(CGKeyCode)code flags:(CGEventFlags)flags {
    [self postKey:code flags:flags];
    [self clearLatchesAndRebuild];
}

- (void)clearLatchesAndRebuild {
    self.shiftLatch = NO; self.ctrlLatch = NO; self.optLatch = NO; self.cmdLatch = NO;
    [self rebuildKeys];
}

- (NSColor *)normalKeyColor { return [NSColor colorWithWhite:1.0 alpha:0.23]; }
- (NSColor *)modKeyColor    { return [NSColor colorWithWhite:1.0 alpha:0.13]; }
- (NSColor *)pillColor      { return [NSColor colorWithWhite:1.0 alpha:0.15]; }

- (void)toggleCnMode {
    self.cnMode = !self.cnMode;
    [self.pinyinBuf setString:@""];
    self.candPage = 0;
    [self refreshLangLabel];
    [self refreshCandidates];
}

- (void)refreshLangLabel {
    if (self.topLangView) {
        self.topLangView.title = self.cnMode ? @"中 拼音" : @"英 ABC";
        self.topLangView.toggleOn = self.cnMode;
    }
    if (self.langKeyView) {
        self.langKeyView.title = self.cnMode ? @"中/英" : @"英/中";
        self.langKeyView.toggleOn = self.cnMode;
    }
}

- (KbKeyView *)makeKey:(NSString *)title fontSize:(CGFloat)fs baseColor:(NSColor *)c toggle:(BOOL)tg action:(void (^)(void))act {
    KbKeyView *v = [[KbKeyView alloc] initWithFrame:NSMakeRect(0, 0, 10, 10)];
    v.title = title; v.fontSize = fs; v.baseColor = c ?: [self normalKeyColor]; v.toggleOn = tg; v.onTap = act;
    return v;
}

- (void)layoutRowAtY:(CGFloat)y items:(NSArray *)kvList weights:(NSArray *)weights rowH:(CGFloat)rowH gap:(CGFloat)gap {
    CGFloat innerW = kKbW - kMargin * 2.0;
    CGFloat totalU = 0;
    for (NSNumber *w in weights) totalU += [w doubleValue];
    CGFloat avail = innerW - gap * (CGFloat)(kvList.count - 1);
    CGFloat unit = avail / totalU;
    CGFloat x = kMargin;
    for (NSUInteger i = 0; i < kvList.count; ++i) {
        KbKeyView *kv = kvList[i];
        CGFloat w = [weights[i] doubleValue] * unit;
        kv.frame = NSMakeRect(x, y, w, rowH);
        [self.keysContainer addSubview:kv];
        x += w + gap;
    }
}

- (NSString *)labelForChar:(NSString *)raw {
    if (self.page != 0 || raw.length != 1) return raw;
    unichar c = [raw characterAtIndex:0];
    BOOL sh = self.shiftLatch, caps = self.capsOn;
    if (c >= 'a' && c <= 'z') return (sh ^ caps) ? [raw uppercaseString] : [raw lowercaseString];
    if (!sh) return raw;
    switch (c) {
        case '1': return @"!"; case '2': return @"@"; case '3': return @"#"; case '4': return @"$";
        case '5': return @"%"; case '6': return @"^"; case '7': return @"&"; case '8': return @"*";
        case '9': return @"("; case '0': return @")"; case '-': return @"_"; case '=': return @"+";
        case '`': return @"~"; case '[': return @"{"; case ']': return @"}";
        case ';': return @":"; case '\'': return @"\""; case ',': return @"<"; case '.': return @">";
        case '/': return @"?";
    }
    return raw;
}

- (KbKeyView *)charKey:(NSString *)raw {
    NSString *lbl = [self labelForChar:raw];
    unichar ch = [raw characterAtIndex:0];
    return [self makeKey:lbl fontSize:18.0 baseColor:[self normalKeyColor] toggle:NO action:^{ [self typeChar:ch]; }];
}

- (void)rebuildKeys {
    if (!self.keysContainer) return;
    for (NSView *v in [self.keysContainer.subviews copy]) [v removeFromSuperview];

    CGFloat rowH = 45.0, gap = 7.5;
    CGFloat baseY = 8.0;
    CGFloat y0 = baseY + 4.0 * (rowH + gap);

    NSArray *r0, *r1, *r2, *r3;
    if (self.page == 0) {
        r0 = @[@"`",@"1",@"2",@"3",@"4",@"5",@"6",@"7",@"8",@"9",@"0",@"-",@"="];
        r1 = @[@"q",@"w",@"e",@"r",@"t",@"y",@"u",@"i",@"o",@"p",@"[",@"]",@"\\"];
        r2 = @[@"a",@"s",@"d",@"f",@"g",@"h",@"j",@"k",@"l",@";",@"'"];
        r3 = @[@"z",@"x",@"c",@"v",@"b",@"n",@"m",@",",@".",@"/"];
    } else if (self.page == 1) {
        r0 = @[@"1",@"2",@"3",@"4",@"5",@"6",@"7",@"8",@"9",@"0",@"-",@"="];
        r1 = @[@"@",@"#",@"$",@"%",@"^",@"&",@"*",@"(",@")"];
        r2 = @[@"!",@"~",@"`",@"'",@"\"",@";",@":",@"\\",@"|"];
        r3 = @[@"[",@"]",@"{",@"}",@"<",@">",@"?",@"/"];
    } else {
        r0 = @[@"1",@"2",@"3",@"4",@"5",@"6",@"7",@"8",@"9",@"0",@"(",@")"];
        r1 = @[@"!",@"@",@"#",@"$",@"%",@"^",@"&",@"*",@"-",@"_"];
        r2 = @[@"+",@"=",@"~",@"\\",@"|",@"{",@"}",@"[",@"]"];
        r3 = @[@"<",@">",@"?",@":",@";",@"'",@"\""];
    }

    NSMutableArray *row0 = [NSMutableArray array], *w0 = [NSMutableArray array];
    for (NSString *s in r0) { [row0 addObject:[self charKey:s]]; [w0 addObject:@1.0]; }
    [row0 addObject:[self makeKey:@"⌫" fontSize:18.0 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:51]; }]];
    [w0 addObject:@1.7];
    [self layoutRowAtY:y0 items:row0 weights:w0 rowH:rowH gap:gap];

    NSMutableArray *row1 = [NSMutableArray array], *w1 = [NSMutableArray array];
    [row1 addObject:[self makeKey:@"tab" fontSize:13.0 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:48]; }]];
    [w1 addObject:@1.5];
    for (NSString *s in r1) { [row1 addObject:[self charKey:s]]; [w1 addObject:@1.0]; }
    [row1 addObject:[self makeKey:@"清锁" fontSize:12.0 baseColor:[self modKeyColor] toggle:NO action:^{ self.shiftLatch=NO;self.ctrlLatch=NO;self.optLatch=NO;self.cmdLatch=NO;[self rebuildKeys]; }]];
    [w1 addObject:@1.2];
    [self layoutRowAtY:y0 - (rowH + gap) items:row1 weights:w1 rowH:rowH gap:gap];

    NSMutableArray *row2 = [NSMutableArray array], *w2 = [NSMutableArray array];
    [row2 addObject:[self makeKey:@"caps" fontSize:12.5 baseColor:[self modKeyColor] toggle:self.capsOn action:^{ self.capsOn = !self.capsOn; [self rebuildKeys]; }]];
    [w2 addObject:@1.8];
    for (NSString *s in r2) { [row2 addObject:[self charKey:s]]; [w2 addObject:@1.0]; }
    [row2 addObject:[self makeKey:@"return ↵" fontSize:13.0 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:36]; }]];
    [w2 addObject:@2.0];
    [self layoutRowAtY:y0 - 2.0 * (rowH + gap) items:row2 weights:w2 rowH:rowH gap:gap];

    NSMutableArray *row3 = [NSMutableArray array], *w3 = [NSMutableArray array];
    [row3 addObject:[self makeKey:@"⇧" fontSize:18.0 baseColor:[self modKeyColor] toggle:self.shiftLatch action:^{ self.shiftLatch = !self.shiftLatch; [self rebuildKeys]; }]];
    [w3 addObject:@2.2];
    for (NSString *s in r3) { [row3 addObject:[self charKey:s]]; [w3 addObject:@1.0]; }
    [row3 addObject:[self makeKey:@"⇧" fontSize:18.0 baseColor:[self modKeyColor] toggle:self.shiftLatch action:^{ self.shiftLatch = !self.shiftLatch; [self rebuildKeys]; }]];
    [w3 addObject:@1.4];
    [row3 addObject:[self makeKey:@"↑" fontSize:17.0 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:126]; }]];
    [w3 addObject:@1.0];
    [self layoutRowAtY:y0 - 3.0 * (rowH + gap) items:row3 weights:w3 rowH:rowH gap:gap];

    NSString *pgTitle = (self.page == 0) ? @"123" : (self.page == 1 ? @"#+=" : @"ABC");
    KbKeyView *kPg = [self makeKey:pgTitle fontSize:14.0 baseColor:[self modKeyColor] toggle:NO action:^{ self.page = (self.page + 1) % 3; [self rebuildKeys]; }];
    KbKeyView *kCtrl = [self makeKey:@"ctrl" fontSize:13.0 baseColor:[self modKeyColor] toggle:self.ctrlLatch action:^{ self.ctrlLatch = !self.ctrlLatch; [self rebuildKeys]; }];
    KbKeyView *kOpt = [self makeKey:@"option" fontSize:12.5 baseColor:[self modKeyColor] toggle:self.optLatch action:^{ self.optLatch = !self.optLatch; [self rebuildKeys]; }];
    KbKeyView *kCmd1 = [self makeKey:@"command" fontSize:12.0 baseColor:[self modKeyColor] toggle:self.cmdLatch action:^{ self.cmdLatch = !self.cmdLatch; [self rebuildKeys]; }];
    KbKeyView *kSpace = [self makeKey:@"空格" fontSize:14.0 baseColor:[self normalKeyColor] toggle:NO action:^{ [self handleSpace]; }];
    KbKeyView *kLang = [self makeKey:@"中/英" fontSize:14.0 baseColor:[self pillColor] toggle:self.cnMode action:^{ [self toggleCnMode]; }];
    KbKeyView *kLeft = [self makeKey:@"←" fontSize:17.0 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:123]; }];
    KbKeyView *kDown = [self makeKey:@"↓" fontSize:17.0 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:125]; }];
    KbKeyView *kRight = [self makeKey:@"→" fontSize:17.0 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:124]; }];
    self.langKeyView = kLang;
    [self layoutRowAtY:y0 - 4.0 * (rowH + gap) items:@[kPg,kCtrl,kOpt,kCmd1,kSpace,kLang,kLeft,kDown,kRight]
             weights:@[@1.2,@1.0,@1.1,@1.2,@4.9,@1.2,@1.0,@1.0,@1.0] rowH:rowH gap:gap];
}

- (void)buildPanel {
    if (self.panel) return;
    self.pinyinBuf = [NSMutableString string];
    self.candPage = 0;
    self.curCands = @[];

    NSRect frame = NSMakeRect(0, 0, kKbW, kKbH);
    KbPanel *p = [[KbPanel alloc] initWithContentRect:frame
                                           styleMask:(NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel)
                                             backing:NSBackingStoreBuffered defer:NO];
    p.level = NSStatusWindowLevel;
    p.opaque = NO; p.backgroundColor = [NSColor clearColor]; p.hasShadow = NO;
    p.releasedWhenClosed = NO; p.hidesOnDeactivate = NO; p.movableByWindowBackground = NO; p.becomesKeyOnlyIfNeeded = NO;
    p.collectionBehavior = (NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary);

    NSVisualEffectView *ve = [[NSVisualEffectView alloc] initWithFrame:frame];
    ve.material = NSVisualEffectMaterialHUDWindow;
    ve.blendingMode = NSVisualEffectBlendingModeBehindWindow;
    ve.state = NSVisualEffectStateActive;
    ve.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
    ve.wantsLayer = YES; ve.layer.cornerRadius = 20.0; ve.layer.masksToBounds = YES;
    ve.layer.borderWidth = 1.0; ve.layer.borderColor = [[NSColor whiteColor] colorWithAlphaComponent:0.16].CGColor;
    p.contentView = ve;

    // Header row (top 40pt)
    CGFloat hdrH = 40.0, hdrY = kKbH - hdrH;
    KbHeaderView *hdr = [[KbHeaderView alloc] initWithFrame:NSMakeRect(0, hdrY, kKbW, hdrH)];
    [ve addSubview:hdr];
    CGFloat btnH = 27.0, btnY = hdrY + (hdrH - btnH) * 0.5;

    KbKeyView *topLang = [self makeKey:@"英 ABC" fontSize:13.0 baseColor:[self pillColor] toggle:NO action:^{ [self toggleCnMode]; }];
    topLang.frame = NSMakeRect(kMargin, btnY, 90, btnH);
    [ve addSubview:topLang];
    self.topLangView = topLang;

    CGFloat xL = kMargin + 98.0;
    NSArray *pills = @[@[@"esc", @48.0, @1], @[@"⌘C", @50.0, @3], @[@"⌘V", @50.0, @4], @[@"⌘Z", @50.0, @6]];
    for (NSArray *it in pills) {
        NSString *t = it[0]; CGFloat w = [it[1] doubleValue]; NSInteger k = [it[2] integerValue];
        KbKeyView *kv = [self makeKey:t fontSize:12.0 baseColor:[self pillColor] toggle:NO action:^{
            switch (k) {
                case 1: [self pressSpecial:53]; break;
                case 3: [self sendComboKey:8 flags:kCGEventFlagMaskCommand]; break;
                case 4: [self sendComboKey:9 flags:kCGEventFlagMaskCommand]; break;
                case 6: [self sendComboKey:6 flags:kCGEventFlagMaskCommand]; break;
            }
        }];
        kv.frame = NSMakeRect(xL, btnY, w, btnH);
        [ve addSubview:kv];
        xL += w + 8.0;
    }

    NSTextField *hint = [NSTextField labelWithString:@"按住顶部拖动 · 点菜单栏「键盘」收起"];
    hint.font = [NSFont systemFontOfSize:11.5 weight:NSFontWeightRegular];
    hint.textColor = [NSColor colorWithWhite:1.0 alpha:0.42];
    [hint sizeToFit];
    hint.frame = NSMakeRect(NSMidX(frame) - hint.frame.size.width * 0.5, btnY + 5.0, hint.frame.size.width, 18);
    [hdr addSubview:hint];

    CGFloat xr = kKbW - kMargin - 74.0;
    KbKeyView *hideBtn = [self makeKey:@"收起 ⌄" fontSize:12.5 baseColor:[self pillColor] toggle:NO action:^{ [self togglePanel]; }];
    hideBtn.frame = NSMakeRect(xr, btnY, 74, btnH); [ve addSubview:hideBtn];
    KbKeyView *quitBtn = [self makeKey:@"⌘Q" fontSize:12.0 baseColor:[self pillColor] toggle:NO action:^{ [self sendComboKey:12 flags:kCGEventFlagMaskCommand]; }];
    quitBtn.frame = NSMakeRect(xr - 56.0, btnY, 50, btnH); [ve addSubview:quitBtn];
    KbKeyView *closeWinBtn = [self makeKey:@"⌘W" fontSize:12.0 baseColor:[self pillColor] toggle:NO action:^{ [self sendComboKey:13 flags:kCGEventFlagMaskCommand]; }];
    closeWinBtn.frame = NSMakeRect(xr - 112.0, btnY, 50, btnH); [ve addSubview:closeWinBtn];

    // Candidate strip (34pt below header)
    CGFloat candY = hdrY - 38.0;
    self.pinyinLabel = [NSTextField labelWithString:@"中文模式未开启"];
    self.pinyinLabel.frame = NSMakeRect(kMargin, candY + 6.0, 118, 22);
    self.pinyinLabel.font = [NSFont systemFontOfSize:13.5 weight:NSFontWeightSemibold];
    self.pinyinLabel.lineBreakMode = NSLineBreakByTruncatingTail;
    [ve addSubview:self.pinyinLabel];

    self.candContainer = [[NSView alloc] initWithFrame:NSMakeRect(0, candY, kKbW, 33)];
    [ve addSubview:self.candContainer];

    self.keysContainer = [[NSView alloc] initWithFrame:NSMakeRect(0, 4, kKbW, candY - 8)];
    [ve addSubview:self.keysContainer];

    self.panel = p;
    [self rebuildKeys];
    [self refreshLangLabel];
    [self refreshCandidates];
}

- (void)positionBottomCenter {
    if (self.userMoved) return;
    NSScreen *scr = [NSScreen mainScreen];
    NSRect sf = scr ? scr.frame : NSMakeRect(0, 0, 1696, 1200);
    NSRect vf = scr ? scr.visibleFrame : sf;
    CGFloat w = MIN(kKbW, NSWidth(sf) * 0.90);
    if (w < 1100) w = NSWidth(sf) * 0.96;
    NSRect r = self.panel.frame; r.size.width = w; r.size.height = kKbH;
    [self.panel setFrame:r display:NO];
    CGFloat x = NSMinX(sf) + (NSWidth(sf) - w) * 0.5;
    CGFloat y = NSMinY(vf) + 4.0;
    if (y < NSMinY(sf) + 56.0) y = NSMinY(sf) + 56.0;
    [self.panel setFrameOrigin:NSMakePoint(x, y)];
}

- (void)togglePanel {
    if (!self.panel) [self buildPanel];
    if (self.panel.isVisible) {
        [self.panel orderOut:nil];
    } else {
        self.userMoved = NO;
        [self positionBottomCenter];
        [self.panel orderFrontRegardless];
        [self refreshLangLabel];
        [self refreshCandidates];
    }
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    (void)notification;
    self.eventSource = CGEventSourceCreate(kCGEventSourceStateCombinedSessionState);
    if (!self.eventSource) self.eventSource = CGEventSourceCreate(kCGEventSourceStateHIDSystemState);

    NSDictionary *opts = @{ (__bridge NSString *)kAXTrustedCheckOptionPrompt : @NO };
    (void)AXIsProcessTrustedWithOptions((__bridge CFDictionaryRef)opts);

    self.statusItem = [[NSStatusBar systemStatusBar] statusItemWithLength:NSVariableStatusItemLength];
    self.statusItem.button.title = @"键盘";
    self.statusItem.button.font = [NSFont systemFontOfSize:13.0 weight:NSFontWeightMedium];
    self.statusItem.button.toolTip = @"点击展开 / 收起触摸虚拟键盘（点「中」后输入拼音选字）";
    self.statusItem.button.target = self;
    self.statusItem.button.action = @selector(togglePanel);

    [self buildPanel];
    [self positionBottomCenter];
    // Never auto-show on launch (user explicitly requested manual toggle only).
    [self.panel orderOut:nil];
    printf("KB_READY_MANUAL_ONLY ax_trusted=%d\n", AXIsProcessTrusted() ? 1 : 0); fflush(stdout);
    [NSTimer scheduledTimerWithTimeInterval:5.0 repeats:NO block:^(NSTimer *t) {
        (void)t; printf("KB_AX_TRUSTED_5S=%d\n", AXIsProcessTrusted() ? 1 : 0); fflush(stdout);
    }];
}
@end

int main(int argc, const char *argv[]) {
    (void)argc; (void)argv;
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        KbController *ctrl = [[KbController alloc] init];
        app.delegate = ctrl;
        [app run];
    }
    return 0;
}
