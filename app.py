import base64
import html
import json
import random
import re
import time
from typing import Literal
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
import streamlit as st
from streamlit_local_storage import LocalStorage

MODEL_NAME = "gemini-3.5-flash-lite"
UNKNOWN_OPTION = "わからない"
STORAGE_KEY = "nyushi_app_data_v3"
OLD_KEYS = ["nyushi_app_data_v2", "nyushi_review_data"]
NAV_POSITIONS = ["上部（横並び）", "下部（横並び）", "左サイドバー"]
CHOICE_LABELS = ["ア", "イ", "ウ", "エ"]
SUBJECT_LIST = ["国語", "数学", "英語", "理科", "社会"]
SVG_NS = "http://w3.org"

SUBJECT_UNITS = {
    "国語": [
        "漢字・語句・文法",
        "説明文・論説文の読解",
        "小説・物語文の読解",
        "対話文・実用的文章",
        "古文・漢文",
    ],
    "数学": [
        "正負の数・文字式・平方根",
        "方程式・連立方程式・二次方程式",
        "比例・反比例・一次関数",
        "関数 y=ax^2",
        "平面図形・空間図形・角度",
        "合同・相似・三平方の定理",
        "確率・箱ひげ図・標本調査",
    ],
    "英語": [
        "単語・熟語・語彙",
        "時制・助動詞・不定詞・動名詞",
        "受動態・現在完了・関係代名詞・分詞",
        "対話文・長文読解",
        "英作文・語順整序",
    ],
    "理科": [
        "光・音・力・圧力",
        "電流・磁界・仕事とエネルギー",
        "気体・水溶液・状態変化",
        "化学変化・イオン・酸とアルカリ",
        "植物・動物・細胞分裂と遺伝",
        "火山・地震・天気・天体",
    ],
    "社会": [
        "世界地理・日本地理",
        "歴史（古代〜近世）",
        "歴史（近現代）",
        "公民（人権・日本国憲法・政治）",
        "公民（経済・国際社会）",
    ],
}

NAGANO_TRENDS = {
    "国語": (
        "長野県公立高校入試（後期選抜）の出題傾向に合わせ、対話文・発表・実用的文章の読解、"
        "文脈に合う語句・表現、古典（古文・漢文）の現代仮名遣いや内容理解を重視する。"
    ),
    "数学": (
        "長野県公立高校入試（後期選抜）の出題傾向に合わせ、大問1相当の小問集合（数と式・方程式・関数・図形・資料の活用）、"
        "箱ひげ図や標本調査の読み取り、会話文での空所補充、一次関数・y=ax^2の利用、図形の合同・相似・角度・比を重視する。"
    ),
    "英語": (
        "長野県公立高校入試（後期選抜）の出題傾向に合わせ、やや長めの英文や対話文の情報処理、"
        "文脈に合う語句・文法判断、基本表現を使った英作文の組み立てを重視する。"
    ),
    "理科": (
        "長野県公立高校入試（後期選抜）の出題傾向に合わせ、水溶液・気体の実験手順と結果の理由、"
        "遺伝・細胞分裂の規則性、地震・天体などの地学分野、割合や比例を使った計算を重視する。"
    ),
    "社会": (
        "長野県公立高校入試（後期選抜）の出題傾向に合わせ、地理・歴史・公民の複数資料や数値の読み取り、"
        "歴史の出来事の並べ替えと背景・理由、近現代史や公民の重要用語を重視する。"
    ),
}

st.set_page_config(page_title="高校入試 AIクイズ（長野県対応）", layout="centered")
store = LocalStorage()


class QuizItem(BaseModel):
  subject: str = Field(description="教科名（国語・数学・英語・理科・社会）")
  unit: str = Field(description="単元名（例：小問集合、箱ひげ図、水溶液と気体、近現代史）")
  question: str = Field(description="長野県公立高校入試レベルの4択問題文")
  choices: list[str] = Field(
      description="重複のない4つの選択肢（先頭にア・イ等の記号は付けず本文のみ）",
      min_length=4,
      max_length=4,
  )
  answer_index: int = Field(description="正解のインデックス（0〜3）", ge=0, le=3)
  explanation: str = Field(description="中学生向けのわかりやすい解説")
  diagram_type: Literal["none", "boxplot", "bar", "line", "svg"] = Field(
      default="none",
      description="問題に付ける図の種類。箱ひげ図は boxplot、棒グラフは bar、折れ線や関数グラフは line、図形や実験図などは svg、不要なら none",
  )
  diagram_json: str = Field(
      default="",
      description="図を描くためのJSON文字列（diagram_typeがnoneなら空文字）。"
      'boxplot例: {"title":"得点分布","unit":"点","groups":[{"name":"A組","min":30,"q1":45,"median":60,"q3":75,"max":90}]} / '
      'bar例: {"title":"気温","unit":"℃","labels":["1月","4月"],"values":[2,12]} / '
      'line例: {"title":"移動距離","xlabel":"時間(秒)","ylabel":"距離(m)","points":[[0,0],[2,10],[4,20]]}',
  )
  diagram_svg: str = Field(
      default="",
      description='diagram_type が svg のときだけ入れる安全な <svg viewBox="0 0 420 220">...</svg> の文字列。scriptやon*属性は禁止',
  )


class WeaknessReport(BaseModel):
  weak_units: list[str] = Field(description="特に弱い単元トップ3")
  advice: str = Field(description="具体的な直し方と勉強の優先順位")


if "storage_loaded" not in st.session_state:
  st.session_state.storage_loaded = False
if "review_items" not in st.session_state:
  st.session_state.review_items = []
if "report_data" not in st.session_state:
  st.session_state.report_data = None
if "chat_history" not in st.session_state:
  st.session_state.chat_history = []
if "nav_position" not in st.session_state:
  st.session_state.nav_position = NAV_POSITIONS[0]
if "show_explanation" not in st.session_state:
  st.session_state.show_explanation = True
if "ai_name" not in st.session_state:
  st.session_state.ai_name = "AIの先生"
if "save_seq" not in st.session_state:
  st.session_state.save_seq = 0
if "page" not in st.session_state:
  st.session_state.page = "ホーム"
if "session_targets" not in st.session_state:
  st.session_state.session_targets = []
if "session_total" not in st.session_state:
  st.session_state.session_total = 10
if "session_index" not in st.session_state:
  st.session_state.session_index = 0
if "session_correct" not in st.session_state:
  st.session_state.session_correct = 0
if "session_finished" not in st.session_state:
  st.session_state.session_finished = False
if "current_quiz" not in st.session_state:
  st.session_state.current_quiz = None
if "answered" not in st.session_state:
  st.session_state.answered = False
if "selected_option" not in st.session_state:
  st.session_state.selected_option = None
if "result_message" not in st.session_state:
  st.session_state.result_message = ""
if "asked_questions" not in st.session_state:
  st.session_state.asked_questions = []


def parse_json_value(raw):
  if raw is None:
    return None
  try:
    return json.loads(raw) if isinstance(raw, str) else raw
  except json.JSONDecodeError:
    return None


if not st.session_state.storage_loaded:
  saved = parse_json_value(store.getItem(STORAGE_KEY))
  if isinstance(saved, dict):
    if isinstance(saved.get("review_items"), list):
      st.session_state.review_items = saved["review_items"]
    if isinstance(saved.get("report_data"), dict):
      st.session_state.report_data = saved["report_data"]
    if isinstance(saved.get("chat_history"), list):
      st.session_state.chat_history = saved["chat_history"]
    if saved.get("nav_position") in NAV_POSITIONS:
      st.session_state.nav_position = saved["nav_position"]
    if isinstance(saved.get("show_explanation"), bool):
      st.session_state.show_explanation = saved["show_explanation"]
    if isinstance(saved.get("ai_name"), str) and saved["ai_name"].strip():
      st.session_state.ai_name = saved["ai_name"].strip()
      st.session_state["ai_name_input"] = st.session_state.ai_name
    st.session_state.storage_loaded = True
  else:
    for old_key in OLD_KEYS:
      old_data = parse_json_value(store.getItem(old_key))
      if isinstance(old_data, dict):
        if isinstance(old_data.get("review_items"), list):
          st.session_state.review_items = old_data["review_items"]
        if isinstance(old_data.get("report_data"), dict):
          st.session_state.report_data = old_data["report_data"]
        if isinstance(old_data.get("chat_history"), list):
          st.session_state.chat_history = old_data["chat_history"]
        break
      if isinstance(old_data, list):
        st.session_state.review_items = old_data
        break
    st.session_state.storage_loaded = True


def build_boxplot_svg(data: dict) -> str:
  groups = data.get("groups", [])
  if not isinstance(groups, list) or not groups:
    return ""
  vals = []
  parsed = []
  for g in groups[:5]:
    try:
      nums = [float(g[k]) for k in ("min", "q1", "median", "q3", "max")]
    except (KeyError, TypeError, ValueError):
      continue
    nums.sort()
    vals.extend(nums)
    parsed.append((str(g.get("name", "")), nums))
  if not parsed:
    return ""
  lo, hi = min(vals), max(vals)
  span = (hi - lo) if hi > lo else 1.0
  pad = span * 0.1
  vmin, vmax = lo - pad, hi + pad
  w, left, right = 460, 82, 24
  h = 68 + len(parsed) * 48
  axis_y = h - 32

  def sx(v: float) -> float:
    return left + (v - vmin) / (vmax - vmin) * (w - left - right)

  parts = [
      f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="{SVG_NS}"'
      ' style="background:#ffffff;border-radius:8px;border:1px solid #d0d7de;">'
  ]
  title = html.escape(str(data.get("title", "箱ひげ図")))
  unit = html.escape(str(data.get("unit", "")))
  parts.append(
      f'<text x="{w / 2:.1f}" y="22" text-anchor="middle" font-size="14"'
      f' font-weight="bold" fill="#1f2328">{title}</text>'
  )
  parts.append(
      f'<line x1="{left}" y1="{axis_y}" x2="{w - right}" y2="{axis_y}"'
      ' stroke="#57606a" stroke-width="1.5"/>'
  )
  for step in range(6):
    tv = vmin + (vmax - vmin) * step / 5
    tx = sx(tv)
    parts.append(
        f'<line x1="{tx:.1f}" y1="34" x2="{tx:.1f}" y2="{axis_y}"'
        ' stroke="#eaeef2" stroke-width="1"/>'
    )
    parts.append(
        f'<text x="{tx:.1f}" y="{axis_y + 16}" text-anchor="middle"'
        f' font-size="11" fill="#57606a">{tv:g}{unit}</text>'
    )
  for idx, (name, (mn, q1, md, q3, mx)) in enumerate(parsed):
    cy = 54 + idx * 48
    x_mn, x_q1, x_md, x_q3, x_mx = (sx(x) for x in (mn, q1, md, q3, mx))
    parts.append(
        f'<text x="{left - 8}" y="{cy + 4}" text-anchor="end" font-size="12"'
        f' font-weight="bold" fill="#1f2328">{html.escape(name)}</text>'
    )
    parts.append(
        f'<line x1="{x_mn:.1f}" y1="{cy}" x2="{x_q1:.1f}" y2="{cy}"'
        ' stroke="#0969da" stroke-width="2"/>'
    )
    parts.append(
        f'<line x1="{x_q3:.1f}" y1="{cy}" x2="{x_mx:.1f}" y2="{cy}"'
        ' stroke="#0969da" stroke-width="2"/>'
    )
    parts.append(
        f'<line x1="{x_mn:.1f}" y1="{cy - 8}" x2="{x_mn:.1f}" y2="{cy + 8}"'
        ' stroke="#0969da" stroke-width="2"/>'
    )
    parts.append(
        f'<line x1="{x_mx:.1f}" y1="{cy - 8}" x2="{x_mx:.1f}" y2="{cy + 8}"'
        ' stroke="#0969da" stroke-width="2"/>'
    )
    bw = max(x_q3 - x_q1, 2.0)
    parts.append(
        f'<rect x="{x_q1:.1f}" y="{cy - 12}" width="{bw:.1f}" height="24"'
        ' fill="#b6e3ff" stroke="#0969da" stroke-width="2"/>'
    )
    parts.append(
        f'<line x1="{x_md:.1f}" y1="{cy - 12}" x2="{x_md:.1f}" y2="{cy + 12}"'
        ' stroke="#cf222e" stroke-width="2.5"/>'
    )
  parts.append("</svg>")
  return "".join(parts)


def build_bar_svg(data: dict) -> str:
  labels = data.get("labels", [])
  values = data.get("values", [])
  if not isinstance(labels, list) or not isinstance(values, list):
    return ""
  pairs = []
  for lb, vl in zip(labels[:8], values[:8]):
    try:
      pairs.append((str(lb), float(vl)))
    except (TypeError, ValueError):
      continue
  if not pairs:
    return ""
  vmax = max(max(v for _, v in pairs), 1.0) * 1.15
  vmin = min(min(v for _, v in pairs), 0.0)
  span = (vmax - vmin) if vmax > vmin else 1.0
  w, h, left, right, top, bot = 460, 230, 52, 20, 36, 38
  plot_h = h - top - bot
  zero_y = top + (vmax / span) * plot_h
  ns = "http://w3.org"
  parts = [
      f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="{ns}"'
      ' style="background:#ffffff;border-radius:8px;border:1px solid #d0d7de;">'
  ]
  title = html.escape(str(data.get("title", "グラフ")))
  unit = html.escape(str(data.get("unit", "")))
  parts.append(
      f'<text x="{w / 2:.1f}" y="22" text-anchor="middle" font-size="14"'
      f' font-weight="bold" fill="#1f2328">{title}</text>'
  )
  parts.append(
      f'<line x1="{left}" y1="{zero_y:.1f}" x2="{w - right}" y2="{zero_y:.1f}"'
      ' stroke="#57606a" stroke-width="1.5"/>'
  )
  slot = (w - left - right) / len(pairs)
  bw = min(slot * 0.56, 44.0)
  for i, (lb, v) in enumerate(pairs):
    cx = left + slot * (i + 0.5)
    vy = top + ((vmax - v) / span) * plot_h
    by = min(vy, zero_y)
    bh = max(abs(zero_y - vy), 1.0)
    parts.append(
        f'<rect x="{cx - bw / 2:.1f}" y="{by:.1f}" width="{bw:.1f}"'
        f' height="{bh:.1f}" fill="#54aeff" stroke="#0969da" stroke-width="1.2"/>'
    )
    parts.append(
        f'<text x="{cx:.1f}" y="{by - 5:.1f}" text-anchor="middle"'
        f' font-size="11" fill="#1f2328">{v:g}{unit}</text>'
    )
    parts.append(
        f'<text x="{cx:.1f}" y="{h - 14}" text-anchor="middle" font-size="11"'
        f' fill="#57606a">{html.escape(lb)}</text>'
    )
  parts.append("</svg>")
  return "".join(parts)


def build_line_svg(data: dict) -> str:
  raw_pts = data.get("points", [])
  pts = []
  if isinstance(raw_pts, list):
    for p in raw_pts[:25]:
      if isinstance(p, list) and len(p) == 2:
        try:
          pts.append((float(p[0]), float(p[1])))
        except (TypeError, ValueError):
          continue
  if len(pts) < 2:
    return ""
  xs = [p[0] for p in pts]
  ys = [p[1] for p in pts]
  xlo, xhi = min(xs), max(xs)
  ylo, yhi = min(ys), max(ys)
  xspan = (xhi - xlo) if xhi > xlo else 1.0
  yspan = (yhi - ylo) if yhi > ylo else 1.0
  w, h, left, right, top, bot = 460, 230, 56, 24, 36, 40
  ns = "http://w3.org"

  def px(x: float) -> float:
    return left + (x - xlo) / xspan * (w - left - right)

  def py(y: float) -> float:
    return top + (yhi - y) / yspan * (h - top - bot)

  poly = " ".join(f"{px(x):.1f},{py(y):.1f}" for x, y in pts)
  parts = [
      f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="{ns}"'
      ' style="background:#ffffff;border-radius:8px;border:1px solid #d0d7de;">'
  ]
  title = html.escape(str(data.get("title", "グラフ")))
  xlabel = html.escape(str(data.get("xlabel", "")))
  ylabel = html.escape(str(data.get("ylabel", "")))
  parts.append(
      f'<text x="{w / 2:.1f}" y="22" text-anchor="middle" font-size="14"'
      f' font-weight="bold" fill="#1f2328">{title}</text>'
  )
  parts.append(
      f'<line x1="{left}" y1="{top}" x2="{left}" y2="{h - bot}"'
      ' stroke="#57606a" stroke-width="1.5"/>'
  )
  parts.append(
      f'<line x1="{left}" y1="{h - bot}" x2="{w - right}" y2="{h - bot}"'
      ' stroke="#57606a" stroke-width="1.5"/>'
  )
  parts.append(
      f'<polyline fill="none" stroke="#0969da" stroke-width="2.5" points="{poly}"/>'
  )
  for x, y in pts:
    cx, cy = px(x), py(y)
    parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.5" fill="#cf222e"/>')
    parts.append(
        f'<text x="{cx:.1f}" y="{cy - 8:.1f}" text-anchor="middle"'
        f' font-size="10" fill="#1f2328">({x:g},{y:g})</text>'
    )
  if xlabel:
    parts.append(
        f'<text x="{w / 2:.1f}" y="{h - 10}" text-anchor="middle"'
        f' font-size="11" fill="#57606a">{xlabel}</text>'
    )
  if ylabel:
    parts.append(
        f'<text x="12" y="{top + 10}" font-size="10" fill="#57606a">{ylabel}</text>'
    )
  parts.append("</svg>")
  return "".join(parts)

def render_quiz_diagram(quiz: dict) -> None:
  import streamlit.components.v1 as components

  dtype = quiz.get("diagram_type", "none")
  svg_markup = ""
  if dtype in ("boxplot", "bar", "line"):
    data = parse_json_value(quiz.get("diagram_json"))
    if isinstance(data, dict):
      if dtype == "boxplot":
        svg_markup = build_boxplot_svg(data)
      elif dtype == "bar":
        svg_markup = build_bar_svg(data)
      elif dtype == "line":
        svg_markup = build_line_svg(data)
  elif dtype == "svg":
    raw_svg = str(quiz.get("diagram_svg", "")).strip()
    lower = raw_svg.lower()
    if (
        raw_svg.startswith("<svg")
        and "</svg>" in lower
        and "<script" not in lower
        and "foreignobject" not in lower
        and "javascript:" not in lower
    ):
      svg_markup = raw_svg
  if svg_markup:
    svg_ns = "http://w3.org"
    svg_markup = svg_markup.replace('xmlns="http://w3.org"', f'xmlns="{svg_ns}"')
    if "xmlns=" not in svg_markup:
      svg_markup = svg_markup.replace("<svg", f'<svg xmlns="{svg_ns}"', 1)
    components.html(
        f'<div style="display:flex;justify-content:center;padding:4px 0;">{svg_markup}</div>',
        height=260,
        scrolling=False,
    )
  elif "箱ひげ図" in str(quiz.get("question", "")) or "下の図" in str(
      quiz.get("question", "")
  ):
    st.warning("この問題の図データが空でした。「あきらめてホームに戻る」か次の問題で再生成できます。")





def save_all_data() -> None:
  st.session_state.storage_loaded = True
  st.session_state.save_seq += 1
  payload = {
      "review_items": st.session_state.review_items,
      "report_data": st.session_state.report_data,
      "chat_history": st.session_state.chat_history,
      "nav_position": st.session_state.nav_position,
      "show_explanation": st.session_state.show_explanation,
      "ai_name": st.session_state.ai_name,
}
  store.setItem(
      STORAGE_KEY,
      json.dumps(payload, ensure_ascii=False),
      key=f"save_all_{st.session_state.save_seq}",
  )
  time.sleep(1.5)

def extract_new_ai_name(text: str) -> str | None:
  patterns = [
      r"(?:あなたの)?名前を[「『\"']?([^」』\"'\n。！!？?]{1,20})[」』\"']?に(?:して|変えて|変更して)",
      r"(?:今日から|これから)[「『\"']?([^」』\"'\n。！!？?]{1,20})[」』\"']?(?:って呼んでいい|と呼ぶね|って呼ぶね|になって)",
  ]
  for pat in patterns:
    m = re.search(pat, text.strip())
    if m:
      candidate = m.group(1).strip()
      if candidate:
        return candidate[:20]
    return None


def add_to_review(
    quiz: dict, selected: str, reason: Literal["わからない", "不正解"]
) -> None:
  items = list(st.session_state.review_items)
  if any(item["question"] == quiz["question"] for item in items):
    return
  items.append({**quiz, "selected": selected, "reason": reason})
  st.session_state.review_items = items
  save_all_data()


@st.cache_resource
def get_client() -> genai.Client:
  return genai.Client()


def generate_quiz(
    targets: list[tuple[str, str]], recent_questions: list[str]
) -> dict:
  if targets:
    subj, unit = random.choice(targets)
  else:
    subj = random.choice(SUBJECT_LIST)
    unit = random.choice(SUBJECT_UNITS[subj])

  trend_text = (
      f"教科は必ず「{subj}」、単元は必ず「{unit}」から出題し、"
      f"次の傾向を反映する：{NAGANO_TRENDS[subj]}"
  )

  avoid_text = ""
  if recent_questions:
    samples = " / ".join(q[:35] for q in recent_questions[-6:])
    avoid_text = f"直前に出した次の問題とは題材や数値を重ねないこと：{samples}\n"

  prompt = (
      "日本の中学3年間の学習範囲から、長野県の公立高校入試（後期選抜）で出題されやすい良問を1問作ってください。\n"
      f"{trend_text}\n"
      f"{avoid_text}"
      "箱ひげ図・資料の比較・関数や実験のグラフ・図形・実験装置など図がある問題では、必ず diagram_type を設定して図と問題文・正解の数値を完全に一致させてください。\n"
      "箱ひげ図は diagram_type='boxplot' にして diagram_json に groups(name,min,q1,median,q3,max) を入れます。"
      "棒グラフは 'bar'、折れ線や関数は 'line'、図形（三角形・円・角度・辺の長さなど）や理科の装置図は 'svg'（白背景・viewBox='0 0 420 220'）を使ってください。\n"
      "4つの選択肢は明確に1つだけ正解になるよう作り、choices の各要素には「ア」「イ」などの記号を付けず本文だけを入れてください。"
  )
  last_err = None
  for attempt in range(3):
    try:
      response = get_client().models.generate_content(
          model=MODEL_NAME,
          contents=prompt,
          config=types.GenerateContentConfig(
              response_mime_type="application/json",
              response_schema=QuizItem,
              temperature=1.0,
          ),
      )
      return json.loads(response.text)
    except Exception as e:
      last_err = e
      if attempt < 2:
        time.sleep(1.5 * (attempt + 1))
  raise last_err


def analyze_weakness(items: list[dict]) -> dict:
  summary = [
      {
          "教科": item["subject"],
          "単元": item["unit"],
          "理由": item["reason"],
          "問題": item["question"],
      }
      for item in items
  ]
  prompt = (
      "以下は長野県の公立高校入試を目指す中学生が間違えた・わからないと答えた問題の一覧です。"
      "長野県の入試傾向も踏まえて、苦手な単元と具体的な直し方をわかりやすく助言してください。\n"
      f"{json.dumps(summary, ensure_ascii=False)}"
  )
  last_err = None
  for attempt in range(3):
    try:
      response = get_client().models.generate_content(
          model=MODEL_NAME,
          contents=prompt,
          config=types.GenerateContentConfig(
              response_mime_type="application/json",
              response_schema=WeaknessReport,
          ),
      )
      return WeaknessReport.model_validate_json(response.text).model_dump()
    except Exception as e:
      last_err = e
      if attempt < 2:
        time.sleep(1.5 * (attempt + 1))
  raise last_err


def ask_ai_tutor(
    question_text: str,
    quiz: dict | None,
    image_bytes: bytes | None = None,
    image_mime: str | None = None,
) -> str:
  context = ""
  if quiz:
    context = (
        f"現在表示中の問題：\n"
        f"[{quiz['subject']} / {quiz['unit']}] {quiz['question']}\n"
        f"正解：{quiz['choices'][quiz['answer_index']]}\n"
        f"解説：{quiz['explanation']}\n\n"
    )
  prompt = (
            f"あなたの名前は「{st.session_state.ai_name}」で、長野県の公立高校入試を教える優しい先生です。名前を聞かれたら必ず「{st.session_state.ai_name}」と名乗ってください。"

      "中学生にもわかる言葉で、途中式や考え方のコツを省かずに答えてください。"
      "画像が添付されている場合は、画像の中の式・図・文章も丁寧に読み取って説明してください。\n"
      f"{context}生徒からの質問：{question_text}"
  )
  contents = [prompt]
  if image_bytes and image_mime:
    contents.append(types.Part.from_bytes(data=image_bytes, mime_type=image_mime))
    last_err = None
  for attempt in range(3):
    try:
      response = get_client().models.generate_content(
          model=MODEL_NAME,
          contents=contents,
      )
      return response.text
    except Exception as e:
      last_err = e
      if attempt < 2:
        time.sleep(1.5 * (attempt + 1))
  raise last_err



def load_next_question() -> None:
  with st.spinner("長野県入試レベルの問題と図を作成中..."):
    quiz = generate_quiz(
        st.session_state.session_targets, st.session_state.asked_questions
    )
  st.session_state.current_quiz = quiz
  st.session_state.asked_questions.append(quiz["question"])
  st.session_state.answered = False
  st.session_state.selected_option = None
  st.session_state.result_message = ""


def render_nav(location_tag: str) -> None:
  pages = ["ホーム", "クイズ", "復習リスト", "AI質問"]
  active_tab = (
      "クイズ" if st.session_state.page == "クイズ出題" else st.session_state.page
  )
  if st.session_state.nav_position == "左サイドバー":
    with st.sidebar:
      st.subheader("メニュー")
      for name in pages:
        btn_type = "primary" if active_tab == name else "secondary"
        if st.button(
            name,
            key=f"nav_{location_tag}_{name}",
            type=btn_type,
            use_container_width=True,
        ):
          st.session_state.page = name
          st.rerun()
  else:
    cols = st.columns(4)
    for col, name in zip(cols, pages):
      btn_type = "primary" if active_tab == name else "secondary"
      if col.button(
          name,
          key=f"nav_{location_tag}_{name}",
          type=btn_type,
          use_container_width=True,
      ):
        st.session_state.page = name
        st.rerun()



header_col, gear_col = st.columns([8, 1])
with header_col:
  st.title("高校入試 AIクイズ（長野県対応）")
with gear_col:
   with st.popover("⚙️"):
    st.write("**メニューを置く場所**")
    chosen_pos = st.radio(
        "配置を選択",
        NAV_POSITIONS,
        index=NAV_POSITIONS.index(st.session_state.nav_position),
        label_visibility="collapsed",
    )
    st.divider()
    chosen_expl = st.toggle(
        "答え合わせ後にAIの解説を表示する",
        value=st.session_state.show_explanation,
    )
    st.divider()
    if "ai_name" not in st.session_state:
      st.session_state.ai_name = "AIの先生"
    raw_name = st.text_input(
        "AIの名前",
        value=st.session_state.ai_name,
        max_chars=20,
    )
    chosen_name = raw_name.strip() or "AIの先生"
    if (
        chosen_pos != st.session_state.nav_position
        or chosen_expl != st.session_state.show_explanation
        or chosen_name != st.session_state.ai_name
    ):
      st.session_state.nav_position = chosen_pos
      st.session_state.show_explanation = chosen_expl
      st.session_state.ai_name = chosen_name
      save_all_data()
      st.rerun()



show_nav = st.session_state.page != "クイズ出題"
if show_nav and st.session_state.nav_position in ("上部（横並び）", "左サイドバー"):
  render_nav("top")
  if st.session_state.nav_position == "上部（横並び）":
    st.divider()

review_items = st.session_state.review_items

if st.session_state.page == "ホーム":
  st.subheader("学習状況")
  st.metric("復習リストの問題数", f"{len(review_items)} 問")

  col1, col2 = st.columns(2)
  if col1.button("新しい問題に挑戦する", type="primary", use_container_width=True):
    st.session_state.page = "クイズ"
    st.rerun()
  if col2.button("できなかった問題を見る", use_container_width=True):
    st.session_state.page = "復習リスト"
    st.rerun()

  st.subheader("AIによる弱点分析と直し方")
  if not review_items:
    st.info("まだ復習リストが空です。クイズで間違えるか「わからない」を選ぶと分析できます。")
  else:
    if st.button("弱点単元と改善アドバイスを表示"):
      with st.spinner("AIが苦手な単元を分析しています..."):
        st.session_state.report_data = analyze_weakness(review_items)
        save_all_data()

    if st.session_state.report_data:
      st.write("**特に弱い単元**")
      for unit in st.session_state.report_data.get("weak_units", []):
        st.write(f"- {unit}")
      st.write("**直し方のアドバイス**")
      st.write(st.session_state.report_data.get("advice", ""))
      if st.button("弱点分析レポートを消す"):
        st.session_state.report_data = None
        save_all_data()
        st.rerun()

elif st.session_state.page == "クイズ":
  st.subheader("出題する教科と単元を選ぶ")
  is_omakase = st.checkbox("おまかせ（5教科・全単元からランダム）", value=True)

  selected_targets: list[tuple[str, str]] = []
  if not is_omakase:
    selected_subjects = st.multiselect(
        "出題する教科（複数選択できます）",
        SUBJECT_LIST,
        default=["数学"],
    )
    for subj in selected_subjects:
      with st.expander(f"{subj}の単元を選ぶ", expanded=True):
        chosen_units = st.multiselect(
            f"{subj}の単元（未選択なら全単元）",
            SUBJECT_UNITS[subj],
            default=SUBJECT_UNITS[subj],
            key=f"units_{subj}",
        )
        unit_pool = chosen_units if chosen_units else SUBJECT_UNITS[subj]
        for u in unit_pool:
          selected_targets.append((subj, u))
  else:
    for subj, units in SUBJECT_UNITS.items():
      for u in units:
        selected_targets.append((subj, u))

  st.write("**問題数を選ぶ**")
  count_choice = st.radio(
      "問題数",
      ["10問", "20問", "30問", "40問", "50問", "カスタム"],
      horizontal=False,
      label_visibility="collapsed",
  )
  if count_choice == "カスタム":
    total_questions = int(
        st.number_input("やりたい問題数を入力", min_value=1, max_value=200, value=15, step=1)
    )
  else:
    total_questions = int(count_choice.replace("問", ""))

  can_start = is_omakase or len(selected_targets) > 0
  if not can_start:
    st.warning("教科を1つ以上選んでください。")

  if st.button(
      f"{total_questions}問の連続クイズを始める",
      type="primary",
      disabled=not can_start,
      use_container_width=True,
  ):
    st.session_state.session_targets = selected_targets
    st.session_state.session_total = total_questions
    st.session_state.session_index = 1
    st.session_state.session_correct = 0
    st.session_state.session_finished = False
    st.session_state.asked_questions = []
    st.session_state.page = "クイズ出題"
    load_next_question()
    st.rerun()

elif st.session_state.page == "クイズ出題":
  if st.session_state.session_finished:
    st.success(
        f"連続クイズ完了！ {st.session_state.session_total}問中 "
        f"{st.session_state.session_correct}問 正解でした。"
    )
    end_col1, end_col2 = st.columns(2)
    if end_col1.button("設定に戻ってもう一度やる", type="primary", use_container_width=True):
      st.session_state.page = "クイズ"
      st.rerun()
    if end_col2.button("復習リストを見る", use_container_width=True):
      st.session_state.page = "復習リスト"
      st.rerun()
  else:
    q_num = st.session_state.session_index
    q_total = st.session_state.session_total
    st.progress(
        q_num / q_total,
        text=f"第 {q_num} 問 / 全 {q_total} 問（現在の正解数：{st.session_state.session_correct}）",
    )

    quiz = st.session_state.current_quiz
    if quiz:
      st.caption(f"長野県入試対策 ｜ {quiz['subject']} ｜ 単元：{quiz['unit']}")
      with st.container(border=True):
        st.markdown(f"### {quiz['question']}")
        render_quiz_diagram(quiz)

      st.write("**選択肢を選んでください**")
      for i, choice_text in enumerate(quiz["choices"]):
        label = f"{CHOICE_LABELS[i]}.　{choice_text}"
        if st.button(
            label,
            key=f"choice_{q_num}_{i}",
            disabled=st.session_state.answered,
            use_container_width=True,
        ):
          correct_idx = quiz["answer_index"]
          correct_label = f"{CHOICE_LABELS[correct_idx]}. {quiz['choices'][correct_idx]}"
          st.session_state.answered = True
          st.session_state.selected_option = label
          if i == correct_idx:
            st.session_state.session_correct += 1
            st.session_state.result_message = f"正解です！（{correct_label}）"
          else:
            add_to_review(quiz, label, "不正解")
            st.session_state.result_message = (
                f"不正解（復習リストに自動保存しました）。正解は「{correct_label}」です。"
            )
          st.rerun()

      if st.button(
          f"？　{UNKNOWN_OPTION}（復習リストへ入れる）",
          key=f"choice_{q_num}_unknown",
          disabled=st.session_state.answered,
          use_container_width=True,
      ):
        correct_idx = quiz["answer_index"]
        correct_label = f"{CHOICE_LABELS[correct_idx]}. {quiz['choices'][correct_idx]}"
        st.session_state.answered = True
        st.session_state.selected_option = UNKNOWN_OPTION
        add_to_review(quiz, UNKNOWN_OPTION, "わからない")
        st.session_state.result_message = (
            f"復習リストに自動保存しました。正解は「{correct_label}」です。"
        )
        st.rerun()

      if st.session_state.answered:
        st.info(st.session_state.result_message)
        if st.session_state.show_explanation:
          st.write(f"**解説：** {quiz['explanation']}")
        next_label = "次の問題へ" if q_num < q_total else "結果を見る"
        if st.button(next_label, type="primary", use_container_width=True):
          if q_num < q_total:
            st.session_state.session_index += 1
            load_next_question()
          else:
            st.session_state.session_finished = True
          st.rerun()

  st.divider()
  if st.button("あきらめてホームに戻る", use_container_width=True):
    st.session_state.current_quiz = None
    st.session_state.answered = False
    st.session_state.session_finished = False
    st.session_state.page = "ホーム"
    st.rerun()

elif st.session_state.page == "復習リスト":
  st.subheader(f"できなかった・わからなかった問題（{len(review_items)}問）")
  if not review_items:
    st.write("現在、復習リストに問題はありません。")
  for idx, item in enumerate(review_items):
    label = f"[{item['subject']} / {item['unit']}]（{item['reason']}）{item['question'][:28]}..."
    with st.expander(label):
      st.write(f"**問題：** {item['question']}")
      render_quiz_diagram(item)
      st.write(f"**あなたの回答：** {item['selected']}")
      correct_idx = item["answer_index"]
      st.write(f"**正解：** {CHOICE_LABELS[correct_idx]}. {item['choices'][correct_idx]}")
      st.write(f"**解説：** {item['explanation']}")
      btn_col1, btn_col2 = st.columns(2)
      if btn_col1.button("この問題をAIに質問する", key=f"ask_{idx}"):
        st.session_state.current_quiz = item
        st.session_state.page = "AI質問"
        st.rerun()
      if btn_col2.button("覚えたのでリストから消す", key=f"del_{idx}"):
        updated = list(review_items)
        updated.pop(idx)
        st.session_state.review_items = updated
        save_all_data()
        st.rerun()

elif st.session_state.page == "AI質問":
    st.subheader(f"{st.session_state.ai_name}に質問する")
    active_quiz = st.session_state.current_quiz
  if active_quiz:
    st.caption(
        f"質問中の問題：[{active_quiz['subject']} / {active_quiz['unit']}] {active_quiz['question']}"
    )
    render_quiz_diagram(active_quiz)
  else:
    st.caption("問題を指定せずに、中学3年間の勉強について何でも質問できます。")

  if st.session_state.chat_history and st.button("チャット履歴を消す"):
    st.session_state.chat_history = []
    save_all_data()
    st.rerun()

  for role, text in st.session_state.chat_history:
    with st.chat_message(role):
      st.write(text)

  submission = st.chat_input(
      "どこがわからなかったか入力してください",
      accept_file=True,
      file_type=["png", "jpg", "jpeg", "webp"],
  )
  if submission:
    files = submission.files
    uploaded_img = files[0] if files else None
    user_msg = submission.text.strip()
    if not user_msg and uploaded_img is not None:
      user_msg = "この画像の問題をわかりやすく解説してください。"

    
    if user_msg:
      new_name = extract_new_ai_name(user_msg)
      if new_name:
        st.session_state.ai_name = new_name
        st.session_state["ai_name_input"] = new_name
        reply = f"わかったよ！これからは「{new_name}」って呼んでね。設定画面の名前も変えておいたよ。"
        st.session_state.chat_history.append(["user", user_msg])
        st.session_state.chat_history.append(["assistant", reply])
        save_all_data()
        st.rerun()

      img_bytes = uploaded_img.getvalue() if uploaded_img is not None else None
      img_mime = uploaded_img.type if uploaded_img is not None else None
      display_msg = f"[画像あり] {user_msg}" if img_bytes else user_msg

      st.session_state.chat_history.append(["user", display_msg])
      with st.chat_message("user"):
        if img_bytes:
          st.image(img_bytes, width=240)
        st.write(user_msg)
      with st.chat_message("assistant"):
        with st.spinner("回答を作成中..."):
          reply = ask_ai_tutor(user_msg, active_quiz, img_bytes, img_mime)
          st.write(reply)
      st.session_state.chat_history.append(["assistant", reply])
      save_all_data()

if show_nav and st.session_state.nav_position == "下部（横並び）":
  st.divider()
  render_nav("bottom")
