import json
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
if "save_seq" not in st.session_state:
  st.session_state.save_seq = 0
if "page" not in st.session_state:
  st.session_state.page = "ホーム"
if "session_active" not in st.session_state:
  st.session_state.session_active = False
if "session_subject" not in st.session_state:
  st.session_state.session_subject = "おまかせ"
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


def save_all_data() -> None:
  st.session_state.storage_loaded = True
  st.session_state.save_seq += 1
  payload = {
      "review_items": st.session_state.review_items,
      "report_data": st.session_state.report_data,
      "chat_history": st.session_state.chat_history,
      "nav_position": st.session_state.nav_position,
  }
  store.setItem(
      STORAGE_KEY,
      json.dumps(payload, ensure_ascii=False),
      key=f"save_all_{st.session_state.save_seq}",
  )
  time.sleep(1.5)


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


def generate_quiz(subject: str, recent_questions: list[str]) -> dict:
  if subject == "おまかせ":
    trend_text = (
        "5教科からランダムに1教科を選び、次の長野県傾向を反映する：\n"
        + "\n".join(f"- {k}: {v}" for k, v in NAGANO_TRENDS.items())
    )
  else:
    trend_text = (
        f"教科は「{subject}」にし、次の傾向を反映する：{NAGANO_TRENDS[subject]}"
    )

  avoid_text = ""
  if recent_questions:
    samples = " / ".join(q[:35] for q in recent_questions[-6:])
    avoid_text = f"直前に出した次の問題とは単元・題材を重ねないこと：{samples}\n"

  prompt = (
      "日本の中学3年間の学習範囲から、長野県の公立高校入試（後期選抜）で出題されやすい良問を1問作ってください。\n"
      f"{trend_text}\n"
      f"{avoid_text}"
      "図やグラフがなくても文章・表・式だけで解ける問題にし、4つの選択肢は紛らわしくも明確に1つだけ正解になるよう作ってください。"
      "choices の各要素には「ア」「イ」などの記号を付けず、選択肢の文章だけを入れてください。"
  )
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
  response = get_client().models.generate_content(
      model=MODEL_NAME,
      contents=prompt,
      config=types.GenerateContentConfig(
          response_mime_type="application/json",
          response_schema=WeaknessReport,
      ),
  )
  return WeaknessReport.model_validate_json(response.text).model_dump()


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
      "あなたは長野県の公立高校入試を教える優しい先生です。"
      "中学生にもわかる言葉で、途中式や考え方のコツを省かずに答えてください。"
      "画像が添付されている場合は、画像の中の式・図・文章も丁寧に読み取って説明してください。\n"
      f"{context}生徒からの質問：{question_text}"
  )
  contents = [prompt]
  if image_bytes and image_mime:
    contents.append(types.Part.from_bytes(data=image_bytes, mime_type=image_mime))
  response = get_client().models.generate_content(
      model=MODEL_NAME,
      contents=contents,
  )
  return response.text



def load_next_question() -> None:
  with st.spinner("長野県入試レベルの問題を作成中..."):
    quiz = generate_quiz(
        st.session_state.session_subject, st.session_state.asked_questions
    )
  st.session_state.current_quiz = quiz
  st.session_state.asked_questions.append(quiz["question"])
  st.session_state.answered = False
  st.session_state.selected_option = None
  st.session_state.result_message = ""


def render_nav(location_tag: str) -> None:
  pages = ["ホーム", "クイズ", "復習リスト", "AI質問"]
  if st.session_state.nav_position == "左サイドバー":
    with st.sidebar:
      st.subheader("メニュー")
      for name in pages:
        btn_type = "primary" if st.session_state.page == name else "secondary"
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
      btn_type = "primary" if st.session_state.page == name else "secondary"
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
    if chosen_pos != st.session_state.nav_position:
      st.session_state.nav_position = chosen_pos
      save_all_data()
      st.rerun()

if st.session_state.nav_position in ("上部（横並び）", "左サイドバー"):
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
  if not st.session_state.session_active:
    subject = st.selectbox("出題する教科", ["おまかせ", "国語", "数学", "英語", "理科", "社会"])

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

    if st.button(f"{total_questions}問の連続クイズを始める", type="primary", use_container_width=True):
      st.session_state.session_active = True
      st.session_state.session_subject = subject
      st.session_state.session_total = total_questions
      st.session_state.session_index = 1
      st.session_state.session_correct = 0
      st.session_state.session_finished = False
      st.session_state.asked_questions = []
      load_next_question()
      st.rerun()

  elif st.session_state.session_finished:
    st.success(
        f"連続クイズ完了！ {st.session_state.session_total}問中 "
        f"{st.session_state.session_correct}問 正解でした。"
    )
    end_col1, end_col2 = st.columns(2)
    if end_col1.button("設定に戻ってもう一度やる", type="primary", use_container_width=True):
      st.session_state.session_active = False
      st.rerun()
    if end_col2.button("復習リストを見る", use_container_width=True):
      st.session_state.session_active = False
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
        st.write(f"**解説：** {quiz['explanation']}")
        next_label = "次の問題へ" if q_num < q_total else "結果を見る"
        if st.button(next_label, type="primary", use_container_width=True):
          if q_num < q_total:
            st.session_state.session_index += 1
            load_next_question()
          else:
            st.session_state.session_finished = True
          st.rerun()

    if st.button("途中でやめて問題数を選び直す"):
      st.session_state.session_active = False
      st.rerun()

elif st.session_state.page == "復習リスト":
  st.subheader(f"できなかった・わからなかった問題（{len(review_items)}問）")
  if not review_items:
    st.write("現在、復習リストに問題はありません。")
  for idx, item in enumerate(review_items):
    label = f"[{item['subject']} / {item['unit']}]（{item['reason']}）{item['question'][:28]}..."
    with st.expander(label):
      st.write(f"**問題：** {item['question']}")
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
  st.subheader("AIの先生に質問する")
  active_quiz = st.session_state.current_quiz
  if active_quiz:
    st.caption(
        f"質問中の問題：[{active_quiz['subject']} / {active_quiz['unit']}] {active_quiz['question']}"
    )
    render_quiz_diagram(active_quiz)
  else:
    st.caption("問題を指定せずに、中学3年間の勉強について何でも質問できます。")

  uploaded_img = st.file_uploader(
      "ノートや問題の画像を添付（任意）",
      type=["png", "jpg", "jpeg", "webp"],
      key="ai_question_image",
  )
  if uploaded_img is not None:
    st.image(uploaded_img, caption="送信する画像", width=280)

  if st.session_state.chat_history and st.button("チャット履歴を消す"):
    st.session_state.chat_history = []
    save_all_data()
    st.rerun()

  for role, text in st.session_state.chat_history:
    with st.chat_message(role):
      st.write(text)

  user_msg = st.chat_input("どこがわからなかったか入力してください")
  if user_msg:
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

    st.rerun()

  for role, text in st.session_state.chat_history:
    with st.chat_message(role):
      st.write(text)

  user_msg = st.chat_input("どこがわからなかったか入力してください")
  if user_msg:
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


if st.session_state.nav_position == "下部（横並び）":
  st.divider()
  render_nav("bottom")


