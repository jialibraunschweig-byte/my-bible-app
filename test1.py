import streamlit as st
import json
import os
import re
import sys
import subprocess
import spacy
import requests

from concurrent.futures import ThreadPoolExecutor


# ==================================================
# 1. 页面配置
# ==================================================

st.set_page_config(
    page_title="德语翻译器",
    layout="wide"
)


# ==================================================
# 2. DeepL API 配置
# ==================================================

# 在这里填写你原来的完整 API Key
# 不需要重新申请密钥

DEEPL_API_KEY = "b5b43291-f654-4a84-a0b1-c1d862852987:fx"

# 如果配置了 Streamlit Secrets，则优先使用

try:
    DEEPL_API_KEY = st.secrets.get(
        "DEEPL_API_KEY",
        DEEPL_API_KEY
    )
except Exception:
    pass

DEEPL_API_URL = "https://api-free.deepl.com/v2/translate"


# ==================================================
# 3. spaCy 语言模型加载
# ==================================================

@st.cache_resource
def get_nlp(lang_code):

    model_name = (
        "en_core_web_sm"
        if lang_code == "en"
        else "de_core_news_sm"
    )

    try:
        return spacy.load(model_name)

    except OSError:

        subprocess.run(
            [
                sys.executable,
                "-m",
                "spacy",
                "download",
                model_name
            ],
            check=True
        )

        return spacy.load(model_name)


# ==================================================
# 4. 安全表格显示
# 使用 Markdown，避免 PyArrow 错误
# ==================================================

def safe_table(data):

    if not data:
        st.info("没有找到相关词汇")
        return

    headers = list(data[0].keys())

    def clean_cell(value):

        return (
            str(value)
            .replace("|", "｜")
            .replace("\n", " ")
            .replace("\r", " ")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(
            ["---"] * len(headers)
        ) + " |"
    ]

    for row in data:

        lines.append(
            "| " + " | ".join(
                clean_cell(row.get(header, ""))
                for header in headers
            ) + " |"
        )

    st.markdown("\n".join(lines))


# ==================================================
# 5. 本地词典管理
# ==================================================

class BibleWebApp:

    def __init__(self, dict_path="my_dict.json"):

        self.dict_path = dict_path
        self.my_dict = {}

        if os.path.exists(self.dict_path):

            try:

                with open(
                    self.dict_path,
                    "r",
                    encoding="utf-8"
                ) as f:

                    loaded_data = json.load(f)

                    if isinstance(loaded_data, dict):
                        self.my_dict = loaded_data

            except (json.JSONDecodeError, OSError):

                self.my_dict = {}

    def save_dict(self):

        temp_path = self.dict_path + ".tmp"

        with open(
            temp_path,
            "w",
            encoding="utf-8"
        ) as f:

            json.dump(
                self.my_dict,
                f,
                ensure_ascii=False,
                indent=4
            )

        os.replace(temp_path, self.dict_path)


app = BibleWebApp()


# ==================================================
# 6. 判断翻译结果是否有效
# ==================================================

def valid_translation(value):

    if not isinstance(value, str):
        return False

    value = value.strip()

    if not value:
        return False

    invalid_words = [
        "暂无译文",
        "获取失败",
        "网络交互重试中",
        "too many requests",
        "api限流",
        "错误码",
        "将德语单词",
        "翻译成中文"
    ]

    if value.lower() == "failed":
        return False

    return not any(
        word.lower() in value.lower()
        for word in invalid_words
    )


# ==================================================
# 7. DeepL 高速批量翻译
# ==================================================

def deepl_batch_translate(
    texts,
    source_lang,
    target_lang
):

    if not texts:
        return []

    if (
        not DEEPL_API_KEY
        or "在这里粘贴" in DEEPL_API_KEY
    ):

        return [
            "暂无译文（请配置API密钥）"
        ] * len(texts)

    headers = {
        "Authorization":
            f"DeepL-Auth-Key {DEEPL_API_KEY}"
    }

    results = []

    # 每批最多50个文本
    # 同时控制请求体大小

    batches = []
    current_batch = []

    for text in texts:

        candidate = current_batch + [text]

        payload = {
            "text": candidate,
            "source_lang": source_lang.upper(),
            "target_lang": target_lang.upper()
        }

        payload_size = len(
            json.dumps(payload).encode("utf-8")
        )

        if current_batch and (
            len(candidate) > 50
            or payload_size > 120000
        ):

            batches.append(current_batch)
            current_batch = [text]

        else:

            current_batch = candidate

    if current_batch:
        batches.append(current_batch)

    # 使用 Session 复用网络连接

    with requests.Session() as session:

        for batch in batches:

            data = {
                "text": batch,
                "source_lang": source_lang.upper(),
                "target_lang": target_lang.upper()
            }

            try:

                response = session.post(
                    DEEPL_API_URL,
                    headers=headers,
                    json=data,
                    timeout=20
                )

                if response.status_code == 200:

                    translations = (
                        response.json()["translations"]
                    )

                    if len(translations) != len(batch):

                        raise ValueError(
                            "翻译数量不匹配"
                        )

                    batch_results = [
                        item["text"]
                        for item in translations
                    ]

                    results.extend(batch_results)

                elif response.status_code == 403:

                    results.extend(
                        [
                            "暂无译文（API密钥无效或无权限）"
                        ] * len(batch)
                    )

                elif response.status_code == 429:

                    results.extend(
                        [
                            "暂无译文（API限流）"
                        ] * len(batch)
                    )

                elif response.status_code == 456:

                    results.extend(
                        [
                            "暂无译文（翻译额度已用完）"
                        ] * len(batch)
                    )

                else:

                    results.extend(
                        [
                            f"暂无译文（错误码："
                            f"{response.status_code}）"
                        ] * len(batch)
                    )

            except requests.exceptions.Timeout:

                results.extend(
                    [
                        "暂无译文（网络请求超时）"
                    ] * len(batch)
                )

            except requests.exceptions.RequestException:

                results.extend(
                    [
                        "暂无译文（网络连接失败）"
                    ] * len(batch)
                )

            except (KeyError, ValueError, TypeError):

                results.extend(
                    [
                        "暂无译文（返回数据异常）"
                    ] * len(batch)
                )

    return results


# ==================================================
# 8. 清除输入内容
# ==================================================

def clear_text():

    st.session_state["input_sentence"] = ""

    st.session_state.pop(
        "analysis_result",
        None
    )


# ==================================================
# 9. 排除的代词和限定词
# ==================================================

EXCLUDE_WORDS = {

    "mein", "meine", "meines",
    "meiner", "meinem", "meinen",

    "dein", "deine", "deines",
    "deiner", "deinem", "deinen",

    "sein", "seine", "seines",
    "seiner", "seinem", "seinen",

    "unser", "unsere", "unseres",
    "unserer", "unserem", "unseren",

    "euer", "eure", "eures",
    "eurer", "eurem", "euren",

    "ihr", "ihre", "ihres",
    "ihrer", "ihrem", "ihren",

    "dieser", "dieses", "diese",
    "diesem", "diesen",

    "jener", "solcher", "welcher"
}


# ==================================================
# 10. 德语基础动词
# ==================================================

GERMAN_BASIC_VERBS = {

    "sein", "ist", "sind",
    "war", "gewesen",

    "haben", "hat", "hatte",
    "gehabt",

    "werden", "wird", "wurde",
    "geworden", "werdet",

    "müssen", "muss", "musste",
    "gemusst",

    "können", "kann", "konnte",
    "gekonnt",

    "wollen", "will", "wollte",
    "gewollt",

    "sollen", "soll", "sollte",
    "gesollt",

    "kommen", "kommt", "kam",
    "gekommen",

    "gehen", "geht", "ging",
    "gegangen"
}


# ==================================================
# 11. 英语基础动词
# ==================================================

ENGLISH_BASIC_VERBS = {

    "be", "is", "am", "are",
    "was", "were", "been",
    "being",

    "'s", "'re",
    "wasn't", "weren't",

    "have", "has", "had",
    "having", "'ve",

    "do", "does", "did", "done",

    "will", "would"
}


# ==================================================
# 12. 特殊德语动词原形修正
# ==================================================

SPECIAL_VERB_LEMMA_MAP = {

    "geschoren": "scheren",

    "herumliefe": "herumlaufen",

    "liefe": "laufen",

    "brichst": "brechen",

    "unterbricht": "unterbrechen"
}


# ==================================================
# 13. 本地硬编码精准词典
# ==================================================

HARDCODED_TRANSLATION_MAP = {

    # ---------- 动词 ----------

    "geben": (
        "给予、赐予",
        "give"
    ),

    "stammen": (
        "源自、出于",
        "come from / originate"
    ),

    "befähigen": (
        "赋能、使有能力",
        "enable / empower"
    ),

    "scheren": (
        "剪、剃（头发）",
        "shear / cut"
    ),

    "bewähren": (
        "证明、经受考验、站稳脚跟",
        "prove oneself / stand the test"
    ),

    "sagen": (
        "说、表达",
        "say / tell"
    ),

    "brauchen": (
        "需要",
        "need / require"
    ),

    "erscheinen": (
        "显得、出现、看来",
        "appear / seem"
    ),

    # ---------- 名词 ----------

    "auge": (
        "眼睛",
        "eye"
    ),

    "hand": (
        "手",
        "hand"
    ),

    "kopf": (
        "头、头部",
        "head"
    ),

    "fuß": (
        "脚、脚部",
        "foot"
    ),

    "teil": (
        "部分、部件、器官",
        "part / component"
    ),

    "körper": (
        "身体、肉体",
        "body"
    ),

    # ---------- 形容词和副词 ----------

    "leichtfertig": (
        "轻率、鲁莽、草率",
        "reckless / frivolous"
    ),

    "gedankenlos": (
        "不假思索、轻率、粗心",
        "thoughtlessly"
    ),

    "überflüssig": (
        "多余的、不必要的",
        "superfluous / redundant"
    ),

    "schwach": (
        "软弱的、微弱的",
        "weak"
    ),

    "unbedeutend": (
        "微不足道的、不重要的",
        "insignificant / minor"
    ),

    "wichtig": (
        "重要的",
        "important"
    )
}


# ==================================================
# 14. 本地缓存读取和清理
# ==================================================

def read_cache(cache_key, is_chinese=False):

    value = app.my_dict.get(cache_key)

    if not valid_translation(value):

        app.my_dict.pop(cache_key, None)

        return None

    if is_chinese:

        if (
            "translate" in value.lower()
            or "、手、" in value
        ):

            app.my_dict.pop(cache_key, None)

            return None

    return value


# ==================================================
# 15. 网页界面
# ==================================================

st.title("📖 德语经文精准解析器")

st.info(
    "支持德语和英语经文解析、"
    "DeepL高速批量翻译、"
    "词汇原形识别和固定搭配解析。"
)

lang_option = st.radio(
    "选择语言:",
    (
        "德语 (Deutsch)",
        "英语 (English)"
    ),
    horizontal=True
)

source_code = (
    "de"
    if "德语" in lang_option
    else "en"
)

target_aux_code = (
    "en"
    if source_code == "de"
    else "de"
)

aux_column_name = (
    "英文意思"
    if source_code == "de"
    else "德文意思"
)

sentence = st.text_area(
    "请粘贴经文内容:",
    key="input_sentence",
    height=150
)

col1, col2 = st.columns([1, 5])

with col1:

    parse_btn = st.button(
        "开始深度解析"
    )

with col2:

    st.button(
        "清除内容",
        on_click=clear_text
    )


# ==================================================
# 16. 经文解析
# ==================================================

if parse_btn:

    if not sentence.strip():

        st.warning("请先输入需要解析的经文。")

    else:

        st.session_state.pop(
            "analysis_result",
            None
        )

        with st.spinner("正在解析和翻译经文..."):

            # --------------------------------------
            # 16.1 清除经文编号
            # --------------------------------------

            clean_sentence = re.sub(
                r'\[\d+\]',
                '',
                sentence
            )

            clean_sentence = re.sub(
                r'\b\d+\b',
                '',
                clean_sentence
            )

            clean_sentence = clean_sentence.strip()

            if not clean_sentence:

                st.warning("没有可解析的经文内容。")

                st.stop()

            # --------------------------------------
            # 16.2 加载语言模型
            # --------------------------------------

            try:

                nlp = get_nlp(source_code)

            except Exception:

                st.error(
                    "语言模型加载失败，"
                    "请检查spaCy模型安装。"
                )

                st.stop()

            doc = nlp(clean_sentence)

            processed_keys = set()

            token_tasks = []

            # 德语可分离动词前缀

            particles_map = {
                token.head.i: token.text.lower()
                for token in doc
                if token.dep_ == "svp"
            }

            # --------------------------------------
            # 16.3 语法分析和词汇提取
            # --------------------------------------

            for token in doc:

                raw_text_clean = re.sub(
                    r'\d+',
                    '',
                    token.text
                ).strip("[] .»«!¡?¿“” ")

                if (
                    not raw_text_clean
                    or token.is_punct
                    or token.is_space
                    or token.pos_ in [
                        "PRON",
                        "DET",
                        "CONJ",
                        "CCONJ",
                        "SCONJ",
                        "PART",
                        "ADP"
                    ]
                ):

                    continue

                if token.pos_ not in [
                    "VERB",
                    "AUX",
                    "ADJ",
                    "ADV",
                    "NOUN",
                    "PROPN"
                ]:

                    continue

                original_text_clean = re.sub(
                    r'\[\d+\]',
                    '',
                    token.text
                ).strip(". »«!¡?¿“” ")

                lower_raw = (
                    original_text_clean.lower()
                )

                # 特殊德语动词修正

                if (
                    source_code == "de"
                    and lower_raw
                    in SPECIAL_VERB_LEMMA_MAP
                ):

                    lemma = (
                        SPECIAL_VERB_LEMMA_MAP[
                            lower_raw
                        ]
                    )

                    current_pos = "VERB"

                else:

                    lemma = (
                        token.lemma_
                        if token.pos_ in [
                            "NOUN",
                            "PROPN"
                        ]
                        else token.lemma_.lower()
                    )

                    current_pos = token.pos_

                lemma = re.sub(
                    r'\[\d+\]',
                    '',
                    lemma
                ).strip(". »«!¡?¿“” ")

                if not lemma:
                    continue

                # 德语可分离动词处理

                if (
                    source_code == "de"
                    and current_pos == "VERB"
                ):

                    if (
                        lemma.endswith("een")
                        and not lemma.endswith("gehen")
                    ):

                        lemma = (
                            lemma.replace(
                                "een", "eten"
                            )
                            if "et" in lower_raw
                            else lower_raw
                        )

                    if token.i in particles_map:

                        prefix = (
                            particles_map[token.i]
                        )

                        if not lemma.startswith(prefix):

                            lemma = prefix + lemma

                        original_text_clean = (
                            f"{original_text_clean}"
                            f" ... {prefix}"
                        )

                # 排除基础动词

                if source_code == "de":

                    if lemma.lower() in GERMAN_BASIC_VERBS:

                        continue

                elif source_code == "en":

                    if (
                        lemma.lower()
                        in ENGLISH_BASIC_VERBS
                        or lower_raw
                        in ENGLISH_BASIC_VERBS
                    ):

                        continue

                # 排除代词和限定词

                if (
                    source_code == "de"
                    and current_pos == "ADJ"
                    and (
                        lemma.lower() in EXCLUDE_WORDS
                        or lower_raw in EXCLUDE_WORDS
                    )
                ):

                    continue

                # 避免重复词汇

                cache_key = (
                    f"{lemma}_{current_pos}"
                )

                if cache_key not in processed_keys:

                    token_tasks.append({

                        "original_text":
                            original_text_clean,

                        "lemma": lemma,

                        "pos": current_pos
                    })

                    processed_keys.add(cache_key)

            # --------------------------------------
            # 16.4 提取德语固定搭配
            # --------------------------------------

            phrase_tasks = []

            processed_phrases = set()

            if source_code == "de":

                for token in doc:

                    if token.pos_ != "VERB":

                        continue

                    v_lemma = (
                        SPECIAL_VERB_LEMMA_MAP.get(
                            token.text.lower(),
                            token.lemma_.lower()
                        )
                    )

                    if token.i in particles_map:

                        prefix = (
                            particles_map[token.i]
                        )

                        if not v_lemma.startswith(prefix):

                            v_lemma = prefix + v_lemma

                    if v_lemma in GERMAN_BASIC_VERBS:

                        continue

                    for child in token.children:

                        if (
                            child.dep_ in [
                                "prep",
                                "obl",
                                "prt",
                                "op",
                                "mo"
                            ]
                            and child.pos_ == "ADP"
                        ):

                            idiom = (
                                f"{child.text.lower()} "
                                f"etwas {v_lemma}"
                            )

                            if (
                                idiom
                                not in processed_phrases
                            ):

                                phrase_tasks.append(idiom)

                                processed_phrases.add(idiom)

            # --------------------------------------
            # 16.5 收集需要翻译的内容
            # --------------------------------------

            zh_requests = {}

            aux_requests = {}

            translation_results = {}

            # 全句翻译加入中文批量请求

            full_sentence_key = "__FULL_SENTENCE__"

            zh_requests[full_sentence_key] = (
                clean_sentence
            )

            # 固定搭配：优先读取缓存

            for idiom in phrase_tasks:

                ck_p = (
                    f"{source_code}_"
                    f"{idiom}_PHRASE_zh"
                )

                cached_value = read_cache(
                    ck_p,
                    is_chinese=True
                )

                if cached_value is not None:

                    translation_results[ck_p] = (
                        cached_value
                    )

                else:

                    zh_requests[ck_p] = idiom

            # 单词：优先读取硬编码词典和缓存

            for task in token_tasks:

                lemma = task["lemma"]

                lemma_lower = lemma.lower()

                ck_zh = (
                    f"{source_code}_"
                    f"{lemma}_"
                    f"{task['pos']}_zh"
                )

                ck_aux = (
                    f"{source_code}_"
                    f"{lemma}_"
                    f"{task['pos']}_aux"
                )

                task["ck_zh"] = ck_zh

                task["ck_aux"] = ck_aux

                # 第一优先级：硬编码词典

                if (
                    source_code == "de"
                    and lemma_lower
                    in HARDCODED_TRANSLATION_MAP
                ):

                    zh_trans, aux_trans = (
                        HARDCODED_TRANSLATION_MAP[
                            lemma_lower
                        ]
                    )

                    translation_results[ck_zh] = (
                        zh_trans
                    )

                    translation_results[ck_aux] = (
                        aux_trans
                    )

                    continue

                # 第二优先级：本地缓存

                cached_zh = read_cache(
                    ck_zh,
                    is_chinese=True
                )

                cached_aux = read_cache(
                    ck_aux
                )

                if (
                    cached_zh is not None
                    and cached_zh.lower()
                    == lemma_lower
                ):

                    app.my_dict.pop(ck_zh, None)

                    cached_zh = None

                if cached_zh is not None:

                    translation_results[ck_zh] = (
                        cached_zh
                    )

                else:

                    zh_requests[ck_zh] = lemma

                if cached_aux is not None:

                    translation_results[ck_aux] = (
                        cached_aux
                    )

                else:

                    aux_requests[ck_aux] = lemma

            # --------------------------------------
            # 16.6 高速并行批量翻译
            # --------------------------------------

            # 相同文本只翻译一次

            zh_texts = list(
                dict.fromkeys(
                    zh_requests.values()
                )
            )

            aux_texts = list(
                dict.fromkeys(
                    aux_requests.values()
                )
            )

            # 中文与辅助语言同时翻译

            with ThreadPoolExecutor(
                max_workers=2
            ) as executor:

                future_zh = executor.submit(

                    deepl_batch_translate,

                    zh_texts,

                    source_code,

                    "ZH"
                )

                future_aux = executor.submit(

                    deepl_batch_translate,

                    aux_texts,

                    source_code,

                    target_aux_code
                )

                zh_results = future_zh.result()

                aux_results = future_aux.result()

            # 建立原文与译文对应关系

            zh_lookup = dict(
                zip(
                    zh_texts,
                    zh_results
                )
            )

            aux_lookup = dict(
                zip(
                    aux_texts,
                    aux_results
                )
            )

            # --------------------------------------
            # 16.7 保存中文翻译结果
            # --------------------------------------

            for key, text in zh_requests.items():

                translated = zh_lookup.get(
                    text,
                    "暂无译文"
                )

                if key != full_sentence_key:

                    translated = translated.strip(
                        ' ."“”\'«»'
                    )

                    if (
                        translated.lower()
                        == text.lower()
                        or "translate"
                        in translated.lower()
                    ):

                        translated = "暂无译文"

                translation_results[key] = (
                    translated
                )

                # 全句不写入单词词典

                if (
                    key != full_sentence_key
                    and valid_translation(translated)
                ):

                    app.my_dict[key] = translated

            # --------------------------------------
            # 16.8 保存辅助语言翻译结果
            # --------------------------------------

            for key, text in aux_requests.items():

                translated = aux_lookup.get(
                    text,
                    "暂无译文"
                )

                translated = translated.strip(
                    ' ."“”\'«»'
                )

                translation_results[key] = (
                    translated
                )

                if valid_translation(translated):

                    app.my_dict[key] = translated

            # --------------------------------------
            # 16.9 获取全句中文翻译
            # --------------------------------------

            full_zh = translation_results.get(

                full_sentence_key,

                "暂无译文"
            )

            # --------------------------------------
            # 16.10 固定搭配数据组装
            # --------------------------------------

            phrase_data = []

            for idiom in phrase_tasks:

                ck_p = (
                    f"{source_code}_"
                    f"{idiom}_PHRASE_zh"
                )

                phrase_data.append({

                    "固定搭配": idiom,

                    "中文意思":
                        translation_results.get(
                            ck_p,
                            "暂无译文"
                        )
                })

            # --------------------------------------
            # 16.11 词汇分类数据组装
            # --------------------------------------

            verb_data = []

            noun_data = []

            adj_adv_data = []

            for task in token_tasks:

                zh_trans = translation_results.get(

                    task["ck_zh"],

                    "暂无译文"
                )

                aux_trans = translation_results.get(

                    task["ck_aux"],

                    "暂无译文"
                )

                row_base = {

                    "词原形": task["lemma"],

                    "中文意思": zh_trans,

                    aux_column_name: aux_trans
                }

                # 动词

                if task["pos"] in [
                    "VERB",
                    "AUX"
                ]:

                    verb_data.append({

                        "经文动词":
                            task["original_text"],

                        **row_base
                    })

                # 名词

                elif task["pos"] in [
                    "NOUN",
                    "PROPN"
                ]:

                    noun_data.append({

                        "经文名词":
                            task["original_text"],

                        **row_base
                    })

                # 形容词、副词

                else:

                    adj_adv_data.append({

                        "经文原词":
                            task["original_text"],

                        **row_base
                    })

            # --------------------------------------
            # 16.12 保存本地词典
            # --------------------------------------

            try:

                app.save_dict()

            except OSError:

                st.warning(
                    "翻译已完成，"
                    "但本地词典保存失败。"
                )

            # --------------------------------------
            # 16.13 保存页面解析结果
            # --------------------------------------

            st.session_state["analysis_result"] = {

                "sentence": sentence,

                "source_code": source_code,

                "full_zh": full_zh,

                "phrase_data": phrase_data,

                "verb_data": verb_data,

                "noun_data": noun_data,

                "adj_adv_data": adj_adv_data
            }


# ==================================================
# 17. 显示翻译结果
# 不显示词汇数量统计
# 不使用 PyArrow 表格
# ==================================================

result = st.session_state.get(
    "analysis_result"
)

if (
    result
    and result["sentence"] == sentence
    and result["source_code"] == source_code
):

    # ---------- 全句中文翻译 ----------

    st.subheader("📖 全句中文翻译")

    if valid_translation(result["full_zh"]):

        st.success(
            result["full_zh"]
        )

    else:

        st.warning(
            result["full_zh"]
        )

    # ---------- 固定搭配解析 ----------

    if result["phrase_data"]:

        st.subheader("🚀 固定搭配解析")

        safe_table(
            result["phrase_data"]
        )

    # ---------- 词汇分类解析 ----------

    st.subheader("📚 经文词汇解析")

    t1, t2, t3 = st.tabs([

        "动词解析",

        "名词解析",

        "形容词/副词"
    ])

    with t1:

        safe_table(
            result["verb_data"]
        )

    with t2:

        safe_table(
            result["noun_data"]
        )

    with t3:

        safe_table(
            result["adj_adv_data"]
        )
