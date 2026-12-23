# -*- coding: utf-8 -*-
"""语言检测模块：langdetect + 字符集/常用词预判。

问题：langdetect 对短文本不可靠——中文"可以"被识别为韩语、英文
"Please quote us your best price" 被识别为法语。
修复：1) CJK 按字符集预判（汉字->zh、韩文音节->ko、假名->ja）；
     2) 拉丁语系按高频外贸词汇打分（en/es/fr/de/pt/it）；
     3) 其余回退 langdetect。
"""
import logging
import re

from langdetect import DetectorFactory, detect

logger = logging.getLogger("WeChatSalesTranslator")

# 固定种子，保证检测结果可复现
DetectorFactory.seed = 0

# langdetect 返回代码 -> 标准语言代码映射
LANG_MAP = {
    "zh-cn": "zh",
    "zh-tw": "zh",
    "zh": "zh",
    "en": "en",
    "es": "es",
    "fr": "fr",
    "de": "de",
    "ru": "ru",
    "pt": "pt",
    "it": "it",
    "ar": "ar",
    "ja": "ja",
    "ko": "ko",
}

# 悬浮窗下拉框支持的目标语言（对应 LANG_MAP 中的标准代码）
SUPPORTED_TARGETS = ["en", "es", "fr", "de", "ru", "pt", "it", "ar", "ja", "ko", "zh"]

# 拉丁语系高频外贸特征词（用于短文本消歧，覆盖支持的目标语言）
# 注意：不要放 MOQ/FOB/CIF 等国际贸易通用缩写（各语种都会用，会误判）
_LATIN_WORDS = {
    "en": ["please", "price", "quote", "your", "thank", "order", "delivery",
           "shipping", "would", "the", "and", "you", "we", "best", "discount",
           "for", "lead", "trial"],
    "es": ["hola", "gracias", "precio", "usted", "cuanto", "envio", "pedido", "buenos",
           "saludos"],
    "fr": ["bonjour", "merci", "prix", "vous", "votre", "commande", "livraison", "plait"],
    "de": ["hallo", "danke", "preis", "ihre", "lieferung", "bitte", "koennen", "können"],
    "pt": ["obrigado", "preco", "voce", "envio", "pedido", "ola"],
    "it": ["grazie", "prezzo", "spedizione", "ordine", "salve", "prezzi"],
}


def _char_counts(text: str):
    """统计文本中的汉字 / 韩文音节 / 日文假名数量。"""
    han = hangul = kana = 0
    for ch in text:
        code = ord(ch)
        if 0x3400 <= code <= 0x4DBF or 0x4E00 <= code <= 0x9FFF:
            han += 1                 # CJK 汉字（含扩展A）
        elif 0xAC00 <= code <= 0xD7AF:
            hangul += 1              # 韩文音节
        elif 0x3040 <= code <= 0x30FF:
            kana += 1                # 日文平假名/片假名
    return han, hangul, kana


def _latin_word_score(text: str):
    """按高频外贸特征词为拉丁语系打分，返回 (语言, 得分)；无匹配返回 (None, 0)。"""
    low = text.lower()
    best_lang, best_score = None, 0
    for lang, words in _LATIN_WORDS.items():
        score = 0
        for w in words:
            if re.search(r"\b" + re.escape(w), low):
                score += 1
        if score > best_score:
            best_lang, best_score = lang, score
    return best_lang, best_score


def _is_latin_text(text: str) -> bool:
    """判断文本是否基本为拉丁字母文本（不含 CJK/西里尔/阿拉伯/泰文等）。"""
    for ch in text:
        o = ord(ch)
        if ch.isalnum() and not (0x0041 <= o <= 0x024F):
            return False
    return True


def detect_language(text: str):
    """检测文本语言，返回标准语言代码；文本为空或检测失败返回 None。"""
    if not text or not text.strip():
        return None
    t = text.strip()
    han, hangul, kana = _char_counts(t)

    # 1) CJK 字符集预判
    if hangul > 0 and hangul >= han:
        return "ko"          # 韩文为主
    if kana > 0:
        return "ja"          # 含假名
    if han > 0:
        return "zh"          # 含汉字且无韩文/假名 -> 中文

    # 2) 拉丁语系高频词打分（纯拉丁文本）
    if _is_latin_text(t):
        lang, score = _latin_word_score(t)
        if lang is not None and score >= 1:
            return lang
        # 无特征词 + 短文本（≤2 个词）：人名/俚语/单个单词等，langdetect 必然误判
        # （实测 Messi->de、Cristiano Ronaldo->it、merde->nl、ok->sk 且置信度都很高）
        # -> 判定为不可靠，返回 None，调用方保持当前目标语言
        if len([w for w in t.split() if w.strip()]) <= 2:
            return None

    # 3) 回退 langdetect（≥3 个词的无特征词文本）
    try:
        raw = detect(t)
    except Exception as e:
        logger.warning("语言检测失败: %s", e)
        return None
    code = LANG_MAP.get(raw, raw)
    # 拉丁文本被识别为不支持的语言（如 sk/fi/nl）时，检测不可靠，回退英语
    if code not in SUPPORTED_TARGETS and _is_latin_text(t):
        return "en"
    return code

