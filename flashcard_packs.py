"""Word lists for the Chinese-English flashcard packs.

Each pack: a fixed word list written by Claude and checked by flashcards.py against Google
Translate. Card = (english, hanzi, pinyin, example hanzi, example pinyin, example english,
icon). A card Google disagrees with is regenerated from ALTERNATES, then RESERVE, never
accepted by hand (owner rule, 2026-12-06). Keep every pack plain vocabulary: no claims
about laws, rights, health or money.
"""
# english, hanzi, pinyin, example hanzi, example pinyin, example english, icon
HOUSING_CARDS = [
    ("apartment", "公寓", "gōngyù", "我租了一间公寓。", "Wǒ zūle yī jiān gōngyù.", "I rented an apartment.", "house"),
    ("landlord", "房东", "fángdōng", "房东住在楼下。", "Fángdōng zhù zài lóuxià.", "The landlord lives downstairs.", "key"),
    ("tenant", "租客", "zūkè", "租客每个月付房租。", "Zūkè měi gè yuè fù fángzū.", "The tenant pays rent every month.", "key"),
    ("rent", "房租", "fángzū", "房租是多少？", "Fángzū shì duōshao?", "How much is the rent?", "coin"),
    ("lease", "租约", "zūyuē", "请仔细看租约。", "Qǐng zǐxì kàn zūyuē.", "Please read the lease carefully.", "clipboard"),
    ("deposit", "押金", "yājīn", "我付了押金。", "Wǒ fùle yājīn.", "I paid the deposit.", "coin"),
    ("key", "钥匙", "yàoshi", "我找不到钥匙。", "Wǒ zhǎo bù dào yàoshi.", "I cannot find my key.", "key"),
    ("box", "箱子", "xiāngzi", "我需要更多箱子。", "Wǒ xūyào gèng duō xiāngzi.", "I need more boxes.", "box"),
    ("to move house", "搬家", "bānjiā", "我们下周搬家。", "Wǒmen xià zhōu bānjiā.", "We are moving next week.", "box"),
    ("furniture", "家具", "jiājù", "这些家具很重。", "Zhèxiē jiājù hěn zhòng.", "This furniture is heavy.", "box"),
    ("refrigerator", "冰箱", "bīngxiāng", "冰箱里有牛奶。", "Bīngxiāng lǐ yǒu niúnǎi.", "There is milk in the refrigerator.", "snowflake"),
    ("microwave", "微波炉", "wēibōlú", "微波炉在厨房里。", "Wēibōlú zài chúfáng lǐ.", "The microwave is in the kitchen.", "sparkle"),
    ("heater", "暖气", "nuǎnqì", "暖气坏了。", "Nuǎnqì huài le.", "The heater is broken.", "flame"),
    ("kitchen", "厨房", "chúfáng", "厨房很干净。", "Chúfáng hěn gānjìng.", "The kitchen is very clean.", "sparkle"),
    ("bedroom", "卧室", "wòshì", "卧室在二楼。", "Wòshì zài èr lóu.", "The bedroom is on the second floor.", "house"),
    ("bathroom", "卫生间", "wèishēngjiān", "卫生间在哪里？", "Wèishēngjiān zài nǎlǐ?", "Where is the bathroom?", "drop"),
    ("living room", "客厅", "kètīng", "客厅有一个沙发。", "Kètīng yǒu yī gè shāfā.", "The living room has a sofa.", "house"),
    ("window", "窗户", "chuānghu", "请关上窗户。", "Qǐng guānshàng chuānghu.", "Please close the window.", "window"),
    ("door", "门", "mén", "门没有锁。", "Mén méiyǒu suǒ.", "The door is not locked.", "window"),
    ("elevator", "电梯", "diàntī", "电梯在左边。", "Diàntī zài zuǒbiān.", "The elevator is on the left.", "pin"),
    ("stairs", "楼梯", "lóutī", "我走楼梯。", "Wǒ zǒu lóutī.", "I take the stairs.", "pin"),
    ("neighbor", "邻居", "línjū", "我的邻居很友好。", "Wǒ de línjū hěn yǒuhǎo.", "My neighbor is friendly.", "heart"),
    ("address", "地址", "dìzhǐ", "你的新地址是什么？", "Nǐ de xīn dìzhǐ shì shénme?", "What is your new address?", "envelope"),
    ("mailbox", "信箱", "xìnxiāng", "信箱在门口。", "Xìnxiāng zài ménkǒu.", "The mailbox is at the entrance.", "envelope"),
    ("electricity", "电", "diàn", "今天没有电。", "Jīntiān méiyǒu diàn.", "There is no electricity today.", "bolt"),
    ("internet", "网络", "wǎngluò", "网络很慢。", "Wǎngluò hěn màn.", "The internet is slow.", "bolt"),
    ("water", "水", "shuǐ", "我想喝水。", "Wǒ xiǎng hē shuǐ.", "I want to drink water.", "drop"),
    ("leak", "漏水", "lòushuǐ", "水管漏水了。", "Shuǐguǎn lòushuǐ le.", "The pipe is leaking.", "drop"),
    ("repair", "修理", "xiūlǐ", "请修理水龙头。", "Qǐng xiūlǐ shuǐlóngtóu.", "Please repair the faucet.", "clipboard"),
    ("garbage", "垃圾", "lājī", "垃圾放在哪里？", "Lājī fàng zài nǎlǐ?", "Where do I put the garbage?", "leaf"),
    ("washing machine", "洗衣机", "xǐyījī", "洗衣机在地下室。", "Xǐyījī zài dìxiàshì.", "The washing machine is in the basement.", "sparkle"),
    ("parking space", "停车位", "tíngchēwèi", "这里有停车位吗？", "Zhèlǐ yǒu tíngchēwèi ma?", "Is there a parking space here?", "car"),
]



HOUSING_ALTERNATES = {
    "apartment": [("apartment", "公寓", "gōngyù", "这个公寓很大。", "Zhège gōngyù hěn dà.", "This apartment is big.", "house")],
    "key": [("lock", "门锁", "ménsuǒ", "门锁坏了。", "Ménsuǒ huài le.", "The door lock is broken.", "key")],
    "microwave": [("oven", "烤箱", "kǎoxiāng", "烤箱在厨房里。", "Kǎoxiāng zài chúfáng lǐ.", "The oven is in the kitchen.", "sparkle")],
    "garbage": [("balcony", "阳台", "yángtái", "阳台很小。", "Yángtái hěn xiǎo.", "The balcony is small.", "leaf")],
}
HOUSING_RESERVE = [
    ("floor", "地板", "dìbǎn", "地板很干净。", "Dìbǎn hěn gānjìng.", "The floor is very clean.", "sparkle"),
    ("wall", "墙", "qiáng", "墙是白色的。", "Qiáng shì báisè de.", "The wall is white.", "house"),
    ("sofa", "沙发", "shāfā", "沙发很舒服。", "Shāfā hěn shūfu.", "The sofa is comfortable.", "house"),
]


KITCHEN_CARDS = [
    ("water", "水", "shuǐ", "我想喝水。", "Wǒ xiǎng hē shuǐ.", "I want to drink water.", "drop"),
    ("rice", "米饭", "mǐfàn", "我想吃米饭。", "Wǒ xiǎng chī mǐfàn.", "I want to eat rice.", "sparkle"),
    ("bread", "面包", "miànbāo", "我买了面包。", "Wǒ mǎile miànbāo.", "I bought bread.", "sparkle"),
    ("noodles", "面条", "miàntiáo", "面条很好吃。", "Miàntiáo hěn hǎochī.", "The noodles are delicious.", "sparkle"),
    ("egg", "鸡蛋", "jīdàn", "我吃了一个鸡蛋。", "Wǒ chīle yī gè jīdàn.", "I ate an egg.", "sparkle"),
    ("milk", "牛奶", "niúnǎi", "我喝牛奶。", "Wǒ hē niúnǎi.", "I drink milk.", "drop"),
    ("apple", "苹果", "píngguǒ", "这个苹果很甜。", "Zhège píngguǒ hěn tián.", "This apple is sweet.", "leaf"),
    ("banana", "香蕉", "xiāngjiāo", "我喜欢香蕉。", "Wǒ xǐhuan xiāngjiāo.", "I like bananas.", "leaf"),
    ("vegetable", "蔬菜", "shūcài", "我每天吃蔬菜。", "Wǒ měitiān chī shūcài.", "I eat vegetables every day.", "leaf"),
    ("fruit", "水果", "shuǐguǒ", "我喜欢水果。", "Wǒ xǐhuan shuǐguǒ.", "I like fruit.", "leaf"),
    ("chicken", "鸡肉", "jīròu", "我想吃鸡肉。", "Wǒ xiǎng chī jīròu.", "I want to eat chicken.", "sparkle"),
    ("fish", "鱼", "yú", "我喜欢吃鱼。", "Wǒ xǐhuan chī yú.", "I like to eat fish.", "drop"),
    ("tea", "茶", "chá", "我想喝茶。", "Wǒ xiǎng hē chá.", "I want to drink tea.", "leaf"),
    ("coffee", "咖啡", "kāfēi", "我每天喝咖啡。", "Wǒ měitiān hē kāfēi.", "I drink coffee every day.", "sparkle"),
    ("soup", "汤", "tāng", "汤很热。", "Tāng hěn rè.", "The soup is hot.", "flame"),
    ("salt", "盐", "yán", "请给我盐。", "Qǐng gěi wǒ yán.", "Please give me the salt.", "sparkle"),
    ("sugar", "糖", "táng", "我不要糖。", "Wǒ bù yào táng.", "I do not want sugar.", "sparkle"),
    ("knife", "刀", "dāo", "刀在桌子上。", "Dāo zài zhuōzi shàng.", "The knife is on the table.", "clipboard"),
    ("fork", "叉子", "chāzi", "叉子在桌子上。", "Chāzi zài zhuōzi shàng.", "The fork is on the table.", "clipboard"),
    ("spoon", "勺子", "sháozi", "请给我一个勺子。", "Qǐng gěi wǒ yī gè sháozi.", "Please give me a spoon.", "clipboard"),
    ("chopsticks", "筷子", "kuàizi", "我用筷子吃饭。", "Wǒ yòng kuàizi chīfàn.", "I eat with chopsticks.", "clipboard"),
    ("plate", "盘子", "pánzi", "盘子很干净。", "Pánzi hěn gānjìng.", "The plate is clean.", "sparkle"),
    ("bowl", "碗", "wǎn", "请给我一个碗。", "Qǐng gěi wǒ yī gè wǎn.", "Please give me a bowl.", "sparkle"),
    ("cup", "杯子", "bēizi", "杯子在桌子上。", "Bēizi zài zhuōzi shàng.", "The cup is on the table.", "drop"),
    ("pot", "锅", "guō", "锅很大。", "Guō hěn dà.", "The pot is big.", "flame"),
    ("table", "桌子", "zhuōzi", "桌子很干净。", "Zhuōzi hěn gānjìng.", "The table is clean.", "house"),
    ("chair", "椅子", "yǐzi", "请坐在椅子上。", "Qǐng zuò zài yǐzi shàng.", "Please sit on the chair.", "house"),
    ("breakfast", "早饭", "zǎofàn", "我七点吃早饭。", "Wǒ qī diǎn chī zǎofàn.", "I eat breakfast at seven.", "calendar"),
    ("lunch", "午饭", "wǔfàn", "我们一起吃午饭。", "Wǒmen yīqǐ chī wǔfàn.", "We eat lunch together.", "calendar"),
    ("dinner", "晚饭", "wǎnfàn", "晚饭做好了。", "Wǎnfàn zuò hǎo le.", "Dinner is ready.", "calendar"),
    ("hungry", "饿", "è", "我很饿。", "Wǒ hěn è.", "I am very hungry.", "heart"),
    ("delicious", "好吃", "hǎochī", "这个很好吃。", "Zhège hěn hǎochī.", "This is delicious.", "star"),
]
KITCHEN_RESERVE = [
    ("orange", "橙子", "chéngzi", "我想吃橙子。", "Wǒ xiǎng chī chéngzi.", "I want to eat an orange.", "leaf"),
    ("potato", "土豆", "tǔdòu", "土豆很便宜。", "Tǔdòu hěn piányi.", "Potatoes are cheap.", "leaf"),
    ("tomato", "西红柿", "xīhóngshì", "我喜欢西红柿。", "Wǒ xǐhuan xīhóngshì.", "I like tomatoes.", "leaf"),
    ("juice", "果汁", "guǒzhī", "我想喝果汁。", "Wǒ xiǎng hē guǒzhī.", "I want to drink juice.", "drop"),
]

PACKS = {
    "housing-and-moving": {
        "name": "Housing and Moving",
        "blurb": "renters and movers",
        "intro": "Learn the words you meet when you rent a home and move house.",
        "cards": HOUSING_CARDS, "alternates": HOUSING_ALTERNATES, "reserve": HOUSING_RESERVE,
    },
    "kitchen-and-food": {
        "name": "Kitchen and Food",
        "blurb": "everyday meals at home",
        "intro": "Learn the words you use in the kitchen and at the table.",
        "cards": KITCHEN_CARDS, "alternates": {}, "reserve": KITCHEN_RESERVE,
    },
}
