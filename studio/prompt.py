"""Local-only text rewriting. Never return a partially matched dictionary prompt."""

import http.client
import json
import re


_MODEL = 'qwen2.5:3b-instruct'
_WORDS = {
    '一只': 'one', '一个': 'one', '一位': 'one', '两只': 'two', '两个': 'two',
    '女性': 'woman', '女人': 'woman', '女生': 'woman', '男性': 'man', '男人': 'man',
    '人物': 'people', '行人': 'pedestrians', '路人': 'passersby', '人': 'people',
    '橘猫': 'orange cat', '小猫': 'kitten', '猫咪': 'cat', '猫': 'cat', '狗': 'dog',
    '小狗': 'puppy', '黑色长发': 'long black hair', '黑长发': 'long black hair',
    '长发': 'long hair', '短发': 'short hair', '卷发': 'curly hair',
    '黑色': 'black', '黑': 'black', '白色': 'white', '红色': 'red', '蓝色': 'blue', '绿色': 'green',
    '黄色': 'yellow', '金色': 'golden', '灰色': 'gray', '粉色': 'pink',
    '穿着': 'wearing', '穿': 'wearing', '风衣': 'trench coat', '外套': 'jacket',
    '连衣裙': 'dress', '衬衫': 'shirt', '牛仔裤': 'jeans', '眼镜': 'glasses',
    '伞': 'umbrella',
    '站在': 'standing', '坐在': 'sitting', '趴在': 'lying face down', '躺在': 'lying',
    '站着': 'standing', '坐着': 'sitting', '微笑': 'smiling', '看镜头': 'looking at the camera',
    '卧室窗边': 'by the bedroom window', '窗边': 'by the window', '窗台上': 'on the windowsill',
    '卧室': 'bedroom', '沙发上': 'on a sofa', '床上': 'on a bed', '海边': 'seaside',
    '雨夜的街道': 'street on a rainy night', '雨夜': 'rainy night', '街道': 'street',
    '夜晚': 'night', '傍晚': 'evening', '日落': 'sunset', '阳光': 'sunlight',
    '傍晚的阳光': 'evening sunlight', '柔和光线': 'soft lighting', '柔和的光线': 'soft lighting',
    '自然光': 'natural light', '逆光': 'backlighting', '全身': 'full body', '全身照': 'full body shot',
    '半身': 'waist-up shot', '特写': 'close-up', '写实': 'photorealistic', '水彩': 'watercolor',
    '像手机随手拍的': 'casual smartphone snapshot', '手机随手拍': 'casual smartphone snapshot',
    '文字': 'text', '水印': 'watermark', '背景': 'background', '衣服': 'clothing',
    '背景不变': 'unchanged background', '脸不变': 'unchanged face', '姿势不变': 'unchanged pose',
}
_TOKEN = re.compile(r'([0-9]+)岁|' + '|'.join(sorted(_WORDS, key=len, reverse=True))
                    + r'|[ -~]+|\s+')
_NEG = re.compile(r'^(?:请)?(?:不要|别|没有|不带|去掉|移除|无)(?:出现|添加|加上|加|有)?')
_EDIT = re.compile(r'^(?:把|将)?(背景|衣服|服装|发型|颜色)(?:换成|改成|替换为|改为|换为)')
_FIELDS = {'背景': 'background', '衣服': 'outfit', '服装': 'outfit', '发型': 'hairstyle', '颜色': 'color'}
_PEOPLE = re.compile(r'\b(?:people|person|humans?|wom[ae]n|m[ae]n|girls?|boys?|female|male|1girl|1boy|she|he)\b', re.I)


def _translate(part: str) -> str:
    negative = _NEG.match(part)
    edit = _EDIT.match(part)
    prefix = negative or edit
    pos = prefix.end() if prefix else 0
    words = []
    while pos < len(part):
        match = _TOKEN.match(part, pos)
        if not match:
            raise ValueError(part)
        token = match[0].strip()
        if token:
            words.append(match[1] + '-year-old' if match[1] else _WORDS.get(token, token))
        pos = match.end()
    if not words:
        raise ValueError(part)
    phrase = ' '.join(words)
    if negative:
        return 'no ' + phrase
    if edit:
        return _FIELDS[edit[1]] + ': ' + phrase
    return phrase


_SCENE_SYSTEM = (
    '你是 Stable Diffusion SDXL 的提示词翻译器。把用户中文翻成英文提示词，逗号分隔短语。'
    '规则：只说用户提到的内容，绝不添加没说的穿着、角度、性别、人数、动作；'
    '逐项保留颜色、数量、年龄、姿势、光线和否定；只输出一行英文提示词，不要解释。'
)
_EDIT_SYSTEM = (
    '你是 Stable Diffusion SDXL 的提示词翻译器。用户是在要求修改一张已有图片。'
    '把用户中文翻成英文，只输出“要改成什么”的属性短语，逗号分隔：背景、服装、发型、颜色等。'
    '不要描述人物是谁，不要编造人数、性别、姿势或任何用户没说的内容；'
    '逐项保留颜色、数量、否定；只输出一行英文，不要解释。'
)
_SCENE_SHOTS = [
    ('一只橘猫趴在窗台上，傍晚的阳光，像手机随手拍的',
     'an orange cat lying on the windowsill, evening sunlight, casual phone snapshot'),
]
_EDIT_SHOTS = [
    ('把背景换成雨夜的街道，衣服换成红色风衣', 'rainy night street background, red trench coat'),
]
_COLORS = [('黑', r'black'), ('白', r'white'), ('红', r'red'), ('蓝', r'blue'), ('绿', r'green'),
           ('黄', r'yellow'), ('金', r'gold(?:en)?|blonde?'), ('灰', r'gr[ae]y'), ('粉', r'pink'), ('橘|橙', r'orange')]
_ADDITIONS = [
    (r'\b(?:fully )?(?:clothed|dressed)\b', r'穿|衣|衬衫|外套|裙|裤|制服|西装|比基尼|内衣|丝袜|女仆|戴'),
    (r'\b(?:nude|naked|topless|bare breasts)\b', r'裸|露出|露胸|一丝不挂|露点'),
    (r'\b(?:standing|stands?)\b', r'站|立'),
    (r'\b(?:sitting|sits?|seated)\b', r'坐'),
    (r'\b(?:lying|laying|lies|lying face down)\b', r'躺|趴|卧'),
    (r'\b(?:arms? (?:crossed|raised|above head)|hands? on hips)\b', r'抱臂|交叉|举起|手放|叉腰|举'),
    (r'\bumbrella\b', r'伞'),
    (r'\b(?:neon lights?|kitchen|beach|forest|garden|car)\b', r'霓虹|厨房|海滩|海|森林|花园|车'),
]
_CONCEPTS = [
    (r'卧[室房]', r'bedroom'), (r'窗', r'window'), (r'全身', r'full body'),
    (r'柔和.{0,2}光', r'soft lighting|soft light'), (r'猫', r'cat'), (r'狗', r'dog'),
    (r'街', r'street'), (r'雨', r'rain'), (r'霓虹', r'neon'), (r'电影', r'cinematic|film|cine'),
    (r'伞', r'umbrella'), (r'阳光', r'sunlight|sunshine|sun'), (r'咖啡', r'cafe|café|coffee'),
]


def _validate(src: str, dst: str) -> None:
    if not dst.isascii() or not re.search('[a-zA-Z]', dst):
        raise ValueError('not English')
    if len(dst) > 800:
        raise ValueError('too long')
    if _PEOPLE.search(dst) and not (_PEOPLE.search(src) or re.search('[人男女他她]', src)):
        raise ValueError('unexpected person')
    if re.search('不|别|没有|无|去掉|移除', src) and not re.search(r'\b(no|not|without|unchanged|keep|avoid|free)\b', dst, re.I):
        raise ValueError('lost negation')
    if not set(re.findall('[0-9]+', src)) <= set(re.findall('[0-9]+', dst)):
        raise ValueError('lost number')
    for cn, en in _COLORS:
        if re.search(cn, src) and not re.search(r'\b(?:' + en + r')\b', dst, re.I):
            raise ValueError('lost color')
    for en, cue in _ADDITIONS:
        if re.search(en, dst, re.I) and not re.search(cue, src):
            raise ValueError('added detail')
    for cn, en in _CONCEPTS:
        if re.search(cn, src) and not re.search(en, dst, re.I):
            raise ValueError('lost detail')


def _ollama(text: str, editing: bool) -> str:
    shots = _EDIT_SHOTS if editing else _SCENE_SHOTS
    msgs = [{'role': 'system', 'content': _EDIT_SYSTEM if editing else _SCENE_SYSTEM}]
    for cn, en in shots:
        msgs += [{'role': 'user', 'content': cn}, {'role': 'assistant', 'content': en}]
    msgs.append({'role': 'user', 'content': text})
    payload = {'model': _MODEL, 'stream': False, 'keep_alive': 0,
               'options': {'temperature': 0}, 'messages': msgs}
    # HTTPConnection neither consults proxy settings nor follows redirects.
    conn = http.client.HTTPConnection('127.0.0.1', 11434, timeout=60)
    try:
        conn.request('POST', '/api/chat', json.dumps(payload).encode(), {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError('HTTP status')
        data = json.loads(response.read(262144))
    finally:
        conn.close()
    if not isinstance(data, dict) or data.get('done') is not True or data.get('done_reason') == 'length':
        raise ValueError('incomplete generation')
    result = data['message']['content'].strip().strip('"').splitlines()[0].strip()
    _validate(text, result)
    return result


def rewrite(text: str, editing: bool = False) -> tuple[str, str]:
    """Return editable English and provenance; raise ValueError on unmatched input."""
    text = text.strip()
    if not re.search(r'[^\W_]', text):
        raise ValueError('请输入画面描述。')
    if text.isascii() and re.search('[a-zA-Z]', text):
        return text, '英文原文'
    parts = []
    for clause in re.split(r'[，,。；;\n！？]+', text):
        negative = _NEG.match(clause.strip())
        for index, item in enumerate(clause.split('、')):
            item = item.strip()
            if item:
                if index and negative and not _NEG.match(item):
                    item = '不要' + item
                parts.append(item)
    try:
        return _ollama(text, editing), '本机 Ollama · ' + _MODEL + '（请核对译文）'
    except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, RecursionError):
        pass
    translated, missing = [], []
    for part in parts:
        try:
            translated.append(_translate(part))
        except ValueError:
            missing.append(part)
    if missing or not re.search('[a-zA-Z]', ' '.join(translated)):
        raise ValueError('本机模型未返回有效结果，词典未译：' + '，'.join(missing or parts) + '。请改用英文。')
    return ', '.join(translated), '本机词典回退（请核对译文）'
