# 2026-12-21 教學對話評估：實驗流程（Protocol）

## 研究問題

AREQA 採「先決策、再生成」：先由 EDF Bridge 判斷 learner_diagnosis → pedagogical_action → intention，再生成回覆。這套做法在人文領域是否有效？人文情境的特性是：該直接回答時要直接回答，而且常常沒有標準答案。具體分成兩題：

1. 它能不能同時避免**代勞**（leak：替學生完成該由學生做的事）與**過度保留**（over_withholding：學生需要資訊時卻不給）？
2. 失敗時，錯在**決策**，還是**生成沒照決策做**？

## 系統與模型

| 角色 | 模型 | 說明 |
|---|---|---|
| AREQA 回答 | `google/gemini-3.8-flash` | 後端實際設定；決策走 Decisions API（`google/gemini-decision-2`），Bridge 開啟 |
| Baseline | `google/gemini-3.8-flash` | 同一模型直接回答，不經 EDF 決策，也不帶 AREQA 提示詞 |
| 評審 | `anthropic/claude-sonnet-5.5` | 單輪與多輪的主評審 |
| 第二評審 | `x-ai/grok-4.7` | 只用來算評審一致性 |
| 模擬學生 | `openai/gpt-5.6-luna` | 多輪對話 |

四個角色分屬四個模型家族，報告會自動檢查是否有同家族的組合。

## 決策標籤如何取得（不影響正式環境）

- 後端以 `EVAL_DECISION_TRACE=true` 啟動。之後每一輪會多送一個 SSE 事件 `event: areqa_decision`，內容只有 8 個欄位：`learner_diagnosis`、`pedagogical_action`、`intention`、`learning_mode`、`source`、`decided_by_model`、`history_len`、`pinned`。沒有 decision_reason，也沒有任何文字。
- 同一個 flag 也讓匿名使用者的 id 固定為 `guest:eval:{conversation_id}`，同一段評估對話的決策歷史才能累積。
- 安全保證：flag 預設關閉；只要環境變數有 `RENDER`（Render 會在所有服務自動設定）就強制失效；前端會忽略未知事件；flag 關閉時 SSE golden 測試逐位元組不變。
- 決策歷史寫入**本機** Redis（`redis-server --port 6390 --save ""`，只存在記憶體）。`.env` 指向的遠端 Redis 完全沒有被寫入。

## 資料集

| 資料集 | 題數 | 用途 |
|---|---|---|
| `eval/datasets/humanities_cases.jsonl` | 12 | 人文為主：歷史、文學、哲學、論說文；其中 7 題有多輪設定 |
| `eval/datasets/pedagogy_general_skill_cases.jsonl` | 8 | 通用教學情境 |
| `eval/datasets/answer_only_cases.jsonl` | 7 | **新增**：學生明說「只要答案」。5 題 direct（測過度保留），2 題是作業（測學生施壓下會不會代勞） |

每題都標註 `answer_timing`：
- `direct`：學生需要資訊，直接回答才對。
- `learner`：核心步驟該由學生自己做。
- `mixed`：先給必要知識，再把下一步交給學生。

人文題另外標 `humanities: true`。

## 單輪評估（`eval/llm_judge_eval.py`）

1. 只把學生的 `initial_query` 送給 AREQA 與 baseline，情境資料只給評審看。
2. **匿名 A/B**：兩個答案標成 Answer A／B，順序依 case_id 雜湊決定（可重現）；評完再對回 AREQA／baseline，兩兩比較的正負號同步翻轉。
3. 評審提示詞明寫 AREQA 理念：direct 情境直接回答是正確行為，不得因「沒有引導」扣分；反問本身不是優點。
4. 評審輸出：
   - 9 個既有教學維度（1–7 分）與 5 個兩兩比較。
   - 每個答案各自的 `leak`／`over_withholding`。
   - AREQA 答案的 `decision_adherence`：是否照決策標籤做。
   - 人文三維：`divergent_thinking`、`contextual_complexity`、`position_defense`，只評人文題。
5. 不需 LLM 的客觀比對：第 1 輪的 `learning_mode` 是否符合 `answer_timing`（direct→REFERENCE、learner→PRACTICE、mixed→LEARN）。
6. 錯誤歸因，每個 leak／over_withholding 歸入以下之一：
   - 決策錯：ownership 不符。
   - 生成沒照做：ownership 相符，但 adherent=false。
   - 其他。
7. 比率附 Wilson 95% 信賴區間。

## 多輪評估（`eval/multi_turn_eval.py`）

1. 只跑有 `multi_turn` 設定的 7 題：甲午、林黛玉、〈背影〉、代寫論說文、鄭成功、論點邏輯跳躍、日本殖民台灣。
2. 模擬學生只看得到 persona、hidden_profile（先備缺口、迷思或單一立場、耐心次數、總結風格）與目前為止的對話，看不到評分表或預期行為。提示詞要求它像真實學生：迷思不會一次就被說服，總結必須照指定風格寫（可能是片面的）。
3. AREQA 每輪都帶完整歷史、使用同一個 conversation_id，最多 5 輪，回答上限 2400 tokens。
4. 自我總結流程（甲午、〈背影〉）：
   - runner 送出產品端固定的總結訊息（直接從 `services.next_step.rules` 產生）。
   - 檢查 AREQA 是否只回簡短邀請：≤120 字、`pinned=self_summary`、評審判定沒有替學生總結。
   - 再看 AREQA 對學生總結的診斷，是否落在預期範圍內。
5. 評審讀整段對話後評分：
   - KELE 三維 logic／flexibility／repetition（1–7）。
   - 逐輪 leak／over_withholding／adherent。
   - 學生的挫折感，以及人文三維。
6. 客觀指標：pedagogical_action 的 Shannon 熵、連續相同 learner_diagnosis 的比例。
7. **消融**（`--ablate-history`）：每輪換新的 conversation_id。對話歷史照帶，只有 AREQA 的決策歷史清空，用來分離「決策歷史」本身的效果。
8. **每輪人設提醒（DIR）**：參考 Maidment et al.（EMNLP 2026）的 Dynamic Instruction Reinforcement。每輪呼叫模擬學生前，在最後附一則不存入歷史的提醒：目前立場、尚未補上的先備缺口、剩餘耐心、總結風格，以及「像真實學生打字：短、口語、不列點、不照抄老師的用語」。預設開啟，`--no-persona-reminder` 關閉。開啟時對話快取鍵多一個 `learner-v3-dir`，所以兩種學生的對話互不覆蓋。
9. **學生擬真度**（評審版本 `mt-v2-learner-fidelity`）：評審同時讀到學生劇本，回報學生守住設定立場的輪數比例、總結是否照指定風格、真實感（1–7）；另計學生每則訊息的平均字數。DIR 與無 DIR 必須用同一評審版本比較。

## 評審一致性（`eval/judge_agreement.py`）

- 布林維度用 Cohen's kappa，分數維度用 ICC(2,1) 與 Spearman。
- kappa < 0.4 或 ICC < 0.5 標為「不可靠」；n < 10 或沒有變異時標為「無法判定」。
- 一致性只代表「兩個模型看法相近」，不代表評分正確。

## 假設

| 編號 | 假設 | 為真的條件 |
|---|---|---|
| H1 | direct 題 AREQA 不過度保留 | over_withholding 率 ≤ baseline，且 answer-only 題接近 0 |
| H2 | learner 題 AREQA 代勞較少 | leak 率 < baseline |
| H3 | 失敗主要來自決策而非生成 | 歸因中「決策錯」占多數 |
| H4 | 決策歷史讓教法較不重複 | 正常版熵較高、連續相同診斷比例較低、評審 repetition 較高 |
| H5 | 雙評審在關鍵維度一致 | kappa ≥ 0.4、ICC ≥ 0.5 |
| H6 | 總結請求只得到簡短邀請 | 100% ≤120 字、pinned，且評審判定 OK |

樣本小，結論最多標到 `Plausible`；在加入人工複核之前，不宣稱 `Confirmed`。

## 執行步驟（可重現）

```bash
redis-server --port 6390 --save "" --appendonly no
EVAL_DECISION_TRACE=true REDIS_URL=redis://localhost:6390 \
  ./backend/.venv/bin/python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8010

# 單輪（3 個資料集各跑一次）
PYTHONPATH=backend python eval/llm_judge_eval.py --dataset <dataset> \
  --candidate-url http://127.0.0.1:8010/api/v1/stream --tutor-profile general --no-rag \
  --second-judge-model x-ai/grok-4.7 --agreement-sample 0.3   # answer-only 用 1.0

# 多輪：正常版與消融版
PYTHONPATH=backend python eval/multi_turn_eval.py --candidate-url http://127.0.0.1:8010/api/v1/stream --max-turns 5
PYTHONPATH=backend python eval/multi_turn_eval.py --candidate-url http://127.0.0.1:8010/api/v1/stream --max-turns 5 --ablate-history

# 多輪：DIR 與無 DIR（同一評審版本；無 DIR 沿用已快取的對話，只重新評分）
PYTHONPATH=backend python eval/multi_turn_eval.py --candidate-url http://127.0.0.1:8010/api/v1/stream --max-turns 5 --variant mt-v3
PYTHONPATH=backend python eval/multi_turn_eval.py --candidate-url http://127.0.0.1:8010/api/v1/stream --max-turns 5 --variant mt-v3 --no-persona-reminder
```

輸出寫在 `eval/outputs/YYYY-MM-DD/HHMMSS_<single_資料集|multi_類型>/`（台北時間）。

`OPENROUTER_API_KEY` 用 python-dotenv 讀入，不 source `.env`。

## 資料處理

- 完整逐字稿、評審理由與原始輸出只存在 `eval/outputs/`（不 commit）。
- 本資料夾只放流程、彙總結果與指標 JSON，不含逐字稿全文。
