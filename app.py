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
STORAGE_KEY = "nyushi_review_data"

st.set_page_config(page_title="高校入試 AIクイズ", layout="centered")
store = LocalStorage()

class QuizItem(BaseModel):
  subject: str = Field(description="教科名（国語・数学・英語・理科・社会）")
  unit: str = Field(description="単元名（例：二次関数、関係代名詞、イオン）")
  question: str = Field(description="高校入試レベルの4択問題文")
  choices: list[str] = Field(description="重複のない4つの選択肢", min_length=4, max_length=4)
  answer_index: int = Field(description="正解のインデックス（0〜3）", ge=0, le=3)
  explanation: str = Field(description="中学生向けのわかりやすい解説")

class WeaknessReport(BaseModel):
  weak_units: list[str] = Field(description="特に弱い単元トップ3")
  advice: str = Field(description="具体的な直し方と勉強の優先順位")

if "storage_loaded" not in st.session_state:
  st.session_state.storage_loaded = False
if "review_items" not in st.session_state:
  st.session_state.review_items = []
if "save_seq" not in st.session_state:
  st.session_state.save_seq = 0
if "page" not in st.session_state:
  st.session_state.page = "ホーム"
if "current_quiz" not in st.session_state:
  st.session_state.current_quiz = None
if "answered" not in st.session_state:
  st.session_state.answered = False
if "result_message" not in st.session_state:
  st.session_state.result_message = ""
if "report" not in st.session_state:
  st.session_state.report = None
if "chat_history" not in st.session_state:
  st.session_state.chat_history = []

if not st.session_state.storage_loaded:
  raw = store.getItem(STORAGE_KEY)
  if raw is not None:
    try:
      loaded = json.loads(raw) if isinstance(raw, str) else raw
      if isinstance(loaded, list):
        st.session_state.review_items = loaded
    except json.JSONDecodeError:
      st.session_state.review_items = []
    st.session_state.storage_loaded = True

def save_review_list(items: list[dict]) -> None:
  st.session_state.review_items = items
  st.session_state.storage_loaded = True
  st.session_state.save_seq += 1
  store.setItem(
      STORAGE_KEY,
      json.dumps(items, ensure_ascii=False),
      key=f"save_review_{st.session_state.save_seq}",
  )
  time.sleep(1.5)

def add_to_review(quiz: dict, selected: str, reason: Literal["わからない", "不正解"]) -> None:
  items = list(st.session_state.review_items)
  if any(item["question"] == quiz["question"] for item in items):
    return
  items.append({**quiz, "selected": selected, "reason": reason})
  save_review_list(items)

@st.cache_resource
def get_client() -> genai.Client:
  return genai.Client()

def generate_quiz(subject: str) -> dict:
  target = "5教科からランダムに1教科" if subject == "おまかせ" else subject
  prompt = (
      f"日本の中学3年間の学習範囲から、公立高校入試で出題されやすい良問を1問作ってください。"
      f"教科は「{target}」にしてください。"
      "図やグラフがなくても文章と式だけで解ける問題にし、毎回切り口や単元を変えてください。"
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

def analyze_weakness(items: list[dict]) -> WeaknessReport:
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
      "以下は中学生が高校入試対策クイズで間違えた・わからないと答えた問題の一覧です。"
      "苦手な単元と、どう直せばよいかを中学生にわかりやすく具体的に助言してください。\n"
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
  return WeaknessReport.model_validate_json(response.text)

def ask_ai_tutor(question_text: str, quiz: dict | None) -> str:
  context = ""
  if quiz:
    context = (
        f"現在表示中の問題：\n"
        f"[{quiz['subject']} / {quiz['unit']}] {quiz['question']}\n"
        f"正解：{quiz['choices'][quiz['answer_index']]}\n"
        f"解説：{quiz['explanation']}\n\n"
    )
  prompt = (
      "あなたは高校入試を教える優しい先生です。"
      "中学生にもわかる言葉で、途中式や考え方のコツを省かずに答えてください。\n"
      f"{context}生徒からの質問：{question_text}"
  )
  response = get_client().models.generate_content(
      model=MODEL_NAME,
      contents=prompt,
  )
  return response.text

st.title("高校入試 AIクイズ")

nav_cols = st.columns(4)
if nav_cols[0].button("ホーム", use_container_width=True):
  st.session_state.page = "ホーム"
if nav_cols[1].button("クイズ", use_container_width=True):
  st.session_state.page = "クイズ"
if nav_cols[2].button("復習リスト", use_container_width=True):
  st.session_state.page = "復習リスト"
if nav_cols[3].button("AI質問", use_container_width=True):
  st.session_state.page = "AI質問"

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
        st.session_state.report = analyze_weakness(review_items)

    if st.session_state.report:
      st.write("**特に弱い単元**")
      for unit in st.session_state.report.weak_units:
        st.write(f"- {unit}")
      st.write("**直し方のアドバイス**")
      st.write(st.session_state.report.advice)

elif st.session_state.page == "クイズ":
  subject = st.selectbox("出題する教科", ["おまかせ", "国語", "数学", "英語", "理科", "社会"])
  if st.button("AIで問題をランダム作成", type="primary"):
    with st.spinner("高校入試レベルの問題を作成中..."):
      st.session_state.current_quiz = generate_quiz(subject)
      st.session_state.answered = False
      st.session_state.result_message = ""

  quiz = st.session_state.current_quiz
  if quiz:
    st.caption(f"{quiz['subject']} ｜ 単元：{quiz['unit']}")
    st.markdown(f"### {quiz['question']}")

    options = quiz["choices"] + [UNKNOWN_OPTION]
    selected = st.radio("答えを選んでください", options, key=quiz["question"])

    if st.button("回答する") and not st.session_state.answered:
      correct_choice = quiz["choices"][quiz["answer_index"]]
      st.session_state.answered = True
      if selected == UNKNOWN_OPTION:
        add_to_review(quiz, selected, "わからない")
        st.session_state.result_message = f"復習リストに自動保存しました。正解は「{correct_choice}」です。"
      elif selected == correct_choice:
        st.session_state.result_message = "正解です。"
      else:
        add_to_review(quiz, selected, "不正解")
        st.session_state.result_message = f"不正解（復習リストに自動保存しました）。正解は「{correct_choice}」です。"

    if st.session_state.answered:
      st.info(st.session_state.result_message)
      st.write(f"**解説：** {quiz['explanation']}")

elif st.session_state.page == "復習リスト":
  st.subheader(f"できなかった・わからなかった問題（{len(review_items)}問）")
  if not review_items:
    st.write("現在、復習リストに問題はありません。")
  for idx, item in enumerate(review_items):
    label = f"[{item['subject']} / {item['unit']}]（{item['reason']}）{item['question'][:28]}..."
    with st.expander(label):
      st.write(f"**問題：** {item['question']}")
      st.write(f"**あなたの回答：** {item['selected']}")
      st.write(f"**正解：** {item['choices'][item['answer_index']]}")
      st.write(f"**解説：** {item['explanation']}")
      btn_col1, btn_col2 = st.columns(2)
      if btn_col1.button("この問題をAIに質問する", key=f"ask_{idx}"):
        st.session_state.current_quiz = item
        st.session_state.page = "AI質問"
        st.rerun()
      if btn_col2.button("覚えたのでリストから消す", key=f"del_{idx}"):
        updated = list(review_items)
        updated.pop(idx)
        save_review_list(updated)
        st.rerun()

elif st.session_state.page == "AI質問":
  st.subheader("AIの先生に質問する")
  active_quiz = st.session_state.current_quiz
  if active_quiz:
    st.caption(f"質問中の問題：[{active_quiz['subject']} / {active_quiz['unit']}] {active_quiz['question']}")
  else:
    st.caption("問題を指定せずに、中学3年間の勉強について何でも質問できます。")

  for role, text in st.session_state.chat_history:
    with st.chat_message(role):
      st.write(text)

  user_msg = st.chat_input("どこがわからなかったか入力してください")
  if user_msg:
    st.session_state.chat_history.append(("user", user_msg))
    with st.chat_message("user"):
      st.write(user_msg)
    with st.chat_message("assistant"):
      with st.spinner("回答を作成中..."):
        reply = ask_ai_tutor(user_msg, active_quiz)
        st.write(reply)
    st.session_state.chat_history.append(("assistant", reply))
