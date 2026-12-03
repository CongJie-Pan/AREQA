# AREQA 對話紀錄

### 👤 您
請分析我附加的檔案。

---

### 🤖 AREQA
這份簡報主要探討在學生使用生成式 AI（GenAI）協同學習時，如何透過「後設認知鷹架」來減少「認知卸載」（意即學生不過腦、直接把思考全盤外包給 AI），進而促進批判性思考。以下為您整理這份研究的核心架構與重點：

---

### 1. 研究動機與目的

當生成式 AI 展現出流暢且具權威感的語氣時，學生很容易切換成「心理自動導航」模式，全盤接收 AI 的輸出，導致深度反思受損並產生嚴重的「認知卸載（Cognitive Offloading）」（p. 6）。過去傳統的後設認知鷹架大多針對「人人互動（Dyadic）」而設計，缺乏引導學生如何面對「非人類知識代理人（GenAI）」的機制（p. 7）。

因此，本研究的核心目的在於建構一套整合進學習平台的後設認知鷹架，將互動模式拓展為「學習者–同儕–生成式 AI」的三元架構，引導學生從「被動接收答案者」轉變為「演算法審核者（Algorithmic Auditor）」，檢驗鷹架能否有效提升學生的批判性思考能力、認知投入深度與對話審查行為（p. 8, p. 11）。

---

### 2. 研究方法與模型架構

在學習過程中，單純讓學生自由發問很容易演變成單向索取答案，因此需要建立一套包含「計畫、監控、反思」的遞迴循環，讓系統引導學生有策略地向 AI 提問與審核。研究奠基於 Zimmerman（2002）的自我調節學習理論，將傳統由教師提供的介入轉換為系統自動嵌入的即時調節回饋（p. 10）。

下圖是一張後設認知鷹架循環流程圖，呈現學習者在與 GenAI 協作時所經歷的認知調節歷程。你可以先看圖中的「1 · PLAN」、「2 · MONITOR」與「3 · REFLECT」三個依序展開的矩形方塊，再依照箭頭方向與下方循環迴圈（Recursive metacognitive routine）來讀圖，理解系統如何引導學生在提問前預設邊界、互動時主動交叉比對，並在最後反思自身的認知慣性。



這套循環不僅規範個人的思考歷程，更重塑了小組與 AI 的互動本質。藉由強制要求學生共同檢視 AI 的回答邏輯，AI 不再是權威解答者，而是成為引發認知衝突與批判論證的探究對象。

下圖是一張三元共享調節模型示意圖，呈現學習者、同儕與 GenAI 之間的動態關係。你可以先看圖中連結三者的三角形結構，以及右側標註的「BEFORE」與「AFTER」對比框，再依照三角形邊上的「Co-audit AI outputs」與「Calibrate epistemic stance」讀圖，理解後設認知鷹架如何將傳統的同儕互動延伸至共同審查 AI 輸出的歷程。



透過這套三元機制，學習任務促使學生主動質疑 AI 的論點，並在同儕對話中逐步形成共識與批判性判斷。

---

### 3. 實驗設計與資料集

為了檢驗這套機制的效果，研究者不能只觀察學生的自我感覺，而是必須把學生置於容易出錯的 AI 情境中，觀察他們是否真的具備除錯與審核的警覺心。本研究採用準實驗設計，以小學六年級 85 名學生（實驗組 42 人、對照組 43 人）為對象，在為期 8 週的演算法實作課程中進行檢驗，後台串接豆包（Doubao）大語言模型 API（p. 4, p. 23）。

下圖是一張協作 AI 審查任務設計表，呈現研究如何在演算法任務中刻意設計認知摩擦（Epistemic Friction）。你可以先看圖中最左側的「Planning」、「Monitoring」、「Reflection」三階段橫列，以及第三欄列出的「Cognitive risk」，再依照各階段具體的引導提問（Example prompt）讀圖，理解教學設計如何透過提供「看似合理但暗藏缺陷」的演算法輸出，迫使學生啟動批判思考。



在具體評估上，研究採取了三層次的多維度資料分析（p. 24）：
一、**批判思考量表（RQ1）**：採前後測 20 題李克特量表，評估質疑與驗證、邏輯推理、反思與調整三向度。
二、**SOLO 認知投入分類（RQ2）**：分析兩組共 1,223 個對話語步，評估高階認知投入比例。
三、**行為序列與網絡分析（RQ3）**：採用認識網絡分析（ENA）與滯後序列分析（LSA），追蹤學生與 AI 互動的行為鏈。

---

### 4. 實驗結果與消融分析

實驗結果證實，具有後設認知鷹架的實驗組在各層面上皆顯著優於無鷹架的對照組（p. 26–p. 29）：

一、**批判思考後測表現**：實驗組在「質疑與驗證」（$d = 1.05$）、「邏輯推理」（$d = 0.78$）與「反思與調整」（$d = 0.70$）三個向度上均顯著高於對照組（$p < 0.01$）。
二、**高層次認知投入比例**：在 SOLO 分類中，實驗組在關聯與擴展抽象結構的高階對話比例達到 49.7%，顯著高於對照組的 27.3%（$\chi^2 = 118.63, p < 0.001$）。
三、**行為轉移特徵**：滯後序列分析（LSA）顯示，實驗組形成了完整的審核路徑（質疑 AI $\rightarrow$ 提取證據 $\rightarrow$ 邏輯分析 $\rightarrow$ 評價判斷 $\rightarrow$ 反思調整 $\rightarrow$ 建立共識）；對照組則主要陷入「直接借用（IB） $\rightarrow$ 表面同意（SA）」的依賴循環。

在消融與機制驗證方面，簡報的 SWOT 評析與改進提案（p. 15, p. 35）指出：原始研究將「AI 認知摩擦（提供錯誤輸出）」同時施加於兩組，僅對實驗組施加「後設認知鷹架」；結果顯示單純有認知摩擦不足以促成深度學習，必須搭配鷹架引導，才能將認知衝突有效轉化為具體的質疑與驗證行動。

---

### 5. 研究結論

作者主張，在生成式 AI 輔助的協同學習中，流暢的 AI 輸出極易引發學生的認知怠惰；若要發揮學習效益，必須透過系統化嵌入的後設認知鷹架，重構人機互動機制（p. 6, p. 30）。這項研究的主要貢獻在於將自我調節學習拓展至「人–同儕–AI」三元框架，並結合即時行為偵測，證實了演算法審查式鷹架能有效抑制認知卸載，促進學生的批判性思考與深度論證。

---

### 6. 局限與可延伸方向

簡報第七部分針對研究的不足提出了四項改進與未來方向（p. 30, p. 32–p. 36）：

| 改進面向 | 原研究局限 | 建議改進方案與延伸驗證 |
| :--- | :--- | :--- |
| **鷹架漸褪與遷移** | 僅測即時後測，未檢驗撤除鷹架後的延宕保留效果。 | 設計第 6–7 週逐步淡出鷹架，並於 4–6 週後實施無鷹架的新任務延宕遷移測驗。 |
| **觸發機制精準度** | 採用固定門檻（如 15 秒複製、5 輪未質疑），可能造成干擾。 | 導入語意與對話感知技術，僅在學生出現「表面借用」時分級提示，保持探索自主性。 |
| **成效評量客觀性** | 依賴自陳量表，且無法完全拆解 AI 錯誤摩擦與鷹架的獨立效果。 | 增設客觀的「AI 除錯測驗」，並採用 $2 \times 2$ 因子實驗設計（標準 AI vs 刻意出錯 AI $\times$ 有無鷹架）。 |
| **樣本外推性** | 僅單一學校六年級兩常態班，且可能存在新奇效應。 | 擴展至多校、跨年級（中學與大學），並跨足議題寫作或科學探究等非結構化任務。 |

---

💡 **關鍵思考引導**：
這篇研究透過「固定條件觸發（例如 15 秒內複製貼上就跳提示）」來迫使學生停下來思考。如果將這種設計直接應用於您平時的學習或寫作中，您認為這種「刻意打斷」會更能激發您的批判性審查，還是反而會打斷您的思考流暢度？

#### 圖片資訊

##### 圖片 1: Selected_paper_and_OutlinePPT_61508017E_潘驄杰.pdf 第 10 頁
![Selected_paper_and_OutlinePPT_61508017E_潘驄杰.pdf 第 10 頁](https://hualwtskrtbkgvnidckr.supabase.co/storage/v1/object/sign/areqa-pdf-visuals/conversations/9b5e4dcb-3eba-4f49-809a-ccd244a8a2f3/pdf-visuals/pdf_img_1-21b51bf0ddaa0ebd.png?token=eyJraWQiOiIyZDFjMWE4Yi1kZDdhLTQ0YTMtYjVlMi03Y2MwYTlmNDdmNGMiLCJhbGciOiJIUzI1NiJ9.eyJ1cmwiOiJhcmVxYS1wZGYtdmlzdWFscy9jb252ZXJzYXRpb25zLzliNWU0ZGNiLTNlYmEtNGY0OS04MDlhLWNjZDI0NGE4YTJmMy9wZGYtdmlzdWFscy9wZGZfaW1nXzEtMjFiNTFiZjBkZGFhMGViZC5wbmciLCJzY29wZSI6ImRvd25sb2FkIiwiaWF0IjoxNzk2MzA4Mjk4LCJleHAiOjE3OTg5MDAyOTh9.zUqMntU5KtdfKy8p6awqzsnfogJVSm6hYYmd8aW5kQY)
- 圖片 URL: https://hualwtskrtbkgvnidckr.supabase.co/storage/v1/object/sign/areqa-pdf-visuals/conversations/9b5e4dcb-3eba-4f49-809a-ccd244a8a2f3/pdf-visuals/pdf_img_1-21b51bf0ddaa0ebd.png?token=eyJraWQiOiIyZDFjMWE4Yi1kZDdhLTQ0YTMtYjVlMi03Y2MwYTlmNDdmNGMiLCJhbGciOiJIUzI1NiJ9.eyJ1cmwiOiJhcmVxYS1wZGYtdmlzdWFscy9jb252ZXJzYXRpb25zLzliNWU0ZGNiLTNlYmEtNGY0OS04MDlhLWNjZDI0NGE4YTJmMy9wZGYtdmlzdWFscy9wZGZfaW1nXzEtMjFiNTFiZjBkZGFhMGViZC5wbmciLCJzY29wZSI6ImRvd25sb2FkIiwiaWF0IjoxNzk2MzA4Mjk4LCJleHAiOjE3OTg5MDAyOTh9.zUqMntU5KtdfKy8p6awqzsnfogJVSm6hYYmd8aW5kQY
- 圖說: The Metacognitive Scaffolding Loop: A recursive process of planning, monitoring, and reflection designed to regulate student engagement with GenAI outputs.
- 來源: [uploaded PDF](#pdf-attachment-page-10)
- Provider: pdf_attachment
- 授權: user_provided_attachment
- 圖像理解摘要: This diagram illustrates a three-stage metacognitive regulatory loop—Plan, Monitor, and Reflect—designed to support learners during GenAI-mediated inquiry. It emphasizes a recursive process where regulation is embedded within the system rather than delivered by a teacher.
- 圖像理解信心: high
- 圖中可見元素:
  - Title: Metacognitive Scaffolding as a Regulatory Loop
  - Three-stage process flow (Plan, Monitor, Reflect)
  - Arrows indicating a recursive metacognitive routine
  - Text box explaining the interpretation based on Zimmerman (2002)
  - Footer with academic citations
- 讀圖方式:
  - Start by reading the title and the introductory sentence to understand the context of GenAI-mediated inquiry.
  - Follow the central flow from left to right, starting with '1. Plan', moving to '2. Monitor', and ending with '3. Reflect'.
  - Note the arrow underneath the boxes that loops back from 'Reflect' to 'Plan', indicating that this is a continuous, recursive process.
  - Review the bottom section to understand the theoretical basis and the distinction that this regulation is system-initiated.
- 圖像理解限制:
  - The specific content of the cited sources (Zhuo & Bai, 2026, etc.) is not provided in the image beyond the brief text snippets.

##### 圖片 2: Selected_paper_and_OutlinePPT_61508017E_潘驄杰.pdf 第 11 頁
![Selected_paper_and_OutlinePPT_61508017E_潘驄杰.pdf 第 11 頁](https://hualwtskrtbkgvnidckr.supabase.co/storage/v1/object/sign/areqa-pdf-visuals/conversations/9b5e4dcb-3eba-4f49-809a-ccd244a8a2f3/pdf-visuals/pdf_img_2-1a3ed92af2f5d13b.png?token=eyJraWQiOiIyZDFjMWE4Yi1kZDdhLTQ0YTMtYjVlMi03Y2MwYTlmNDdmNGMiLCJhbGciOiJIUzI1NiJ9.eyJ1cmwiOiJhcmVxYS1wZGYtdmlzdWFscy9jb252ZXJzYXRpb25zLzliNWU0ZGNiLTNlYmEtNGY0OS04MDlhLWNjZDI0NGE4YTJmMy9wZGYtdmlzdWFscy9wZGZfaW1nXzItMWEzZWQ5MmFmMmY1ZDEzYi5wbmciLCJzY29wZSI6ImRvd25sb2FkIiwiaWF0IjoxNzk2MzA4Mjk4LCJleHAiOjE3OTg5MDAyOTh9.xfH-TlK_cFc81RuluQhwLRoMjkBe0N4FMznhH-C3xqY)
- 圖片 URL: https://hualwtskrtbkgvnidckr.supabase.co/storage/v1/object/sign/areqa-pdf-visuals/conversations/9b5e4dcb-3eba-4f49-809a-ccd244a8a2f3/pdf-visuals/pdf_img_2-1a3ed92af2f5d13b.png?token=eyJraWQiOiIyZDFjMWE4Yi1kZDdhLTQ0YTMtYjVlMi03Y2MwYTlmNDdmNGMiLCJhbGciOiJIUzI1NiJ9.eyJ1cmwiOiJhcmVxYS1wZGYtdmlzdWFscy9jb252ZXJzYXRpb25zLzliNWU0ZGNiLTNlYmEtNGY0OS04MDlhLWNjZDI0NGE4YTJmMy9wZGYtdmlzdWFscy9wZGZfaW1nXzItMWEzZWQ5MmFmMmY1ZDEzYi5wbmciLCJzY29wZSI6ImRvd25sb2FkIiwiaWF0IjoxNzk2MzA4Mjk4LCJleHAiOjE3OTg5MDAyOTh9.xfH-TlK_cFc81RuluQhwLRoMjkBe0N4FMznhH-C3xqY
- 圖說: Triadic Shared Regulation: The model shifts from dyadic human-to-human interaction to a triad where GenAI is an object of inquiry and auditing.
- 來源: [uploaded PDF](#pdf-attachment-page-11)
- Provider: pdf_attachment
- 授權: user_provided_attachment
- 圖像理解摘要: This slide illustrates a 'Shared Regulation' model involving a triad of a learner, a peer, and Generative AI (GenAI). It contrasts the traditional view of GenAI as a passive information provider with a new perspective where it acts as a cognitive agent subject to co-auditing.
- 圖像理解信心: high
- 圖中可見元素:
  - Triangular diagram connecting 'LEARNER', 'PEER', and 'GenAI'
  - Text boxes labeled 'BEFORE' and 'AFTER' describing the role of GenAI
  - Arrows indicating 'Endogenous' cognition and 'metacognitive scaffolding'
  - Labels for interactions: 'Intersubjective', 'Calibrate epistemic stance', and 'Co-audit AI outputs'
  - Source citation at the bottom
  - Page number '11'
- 讀圖方式:
  - Start by reading the title to understand the core concept of 'Shared Regulation' in a triad.
  - Examine the triangular diagram to see how the Learner, Peer, and GenAI are interconnected.
  - Read the 'BEFORE' and 'AFTER' boxes to understand the shift in how GenAI and the learner's role are perceived.
  - Review the labels along the triangle edges to understand the specific types of interactions (e.g., co-auditing, calibrating stance) occurring between the three entities.
- 圖像理解限制:
  - The slide assumes prior knowledge of terms like 'metacognitive scaffolding' and 'epistemic stance' which are not defined in the image.

##### 圖片 3: Selected_paper_and_OutlinePPT_61508017E_潘驄杰.pdf 第 19 頁
![Selected_paper_and_OutlinePPT_61508017E_潘驄杰.pdf 第 19 頁](https://hualwtskrtbkgvnidckr.supabase.co/storage/v1/object/sign/areqa-pdf-visuals/conversations/9b5e4dcb-3eba-4f49-809a-ccd244a8a2f3/pdf-visuals/pdf_img_3-bda00c695a48f6c3.png?token=eyJraWQiOiIyZDFjMWE4Yi1kZDdhLTQ0YTMtYjVlMi03Y2MwYTlmNDdmNGMiLCJhbGciOiJIUzI1NiJ9.eyJ1cmwiOiJhcmVxYS1wZGYtdmlzdWFscy9jb252ZXJzYXRpb25zLzliNWU0ZGNiLTNlYmEtNGY0OS04MDlhLWNjZDI0NGE4YTJmMy9wZGYtdmlzdWFscy9wZGZfaW1nXzMtYmRhMDBjNjk1YTQ4ZjZjMy5wbmciLCJzY29wZSI6ImRvd25sb2FkIiwiaWF0IjoxNzk2MzA4Mjk4LCJleHAiOjE3OTg5MDAyOTh9.fl1-cnwb0CAB-yLQl1Zf4v3zOiDs0f1olAGL2mh0O84)
- 圖片 URL: https://hualwtskrtbkgvnidckr.supabase.co/storage/v1/object/sign/areqa-pdf-visuals/conversations/9b5e4dcb-3eba-4f49-809a-ccd244a8a2f3/pdf-visuals/pdf_img_3-bda00c695a48f6c3.png?token=eyJraWQiOiIyZDFjMWE4Yi1kZDdhLTQ0YTMtYjVlMi03Y2MwYTlmNDdmNGMiLCJhbGciOiJIUzI1NiJ9.eyJ1cmwiOiJhcmVxYS1wZGYtdmlzdWFscy9jb252ZXJzYXRpb25zLzliNWU0ZGNiLTNlYmEtNGY0OS04MDlhLWNjZDI0NGE4YTJmMy9wZGYtdmlzdWFscy9wZGZfaW1nXzMtYmRhMDBjNjk1YTQ4ZjZjMy5wbmciLCJzY29wZSI6ImRvd25sb2FkIiwiaWF0IjoxNzk2MzA4Mjk4LCJleHAiOjE3OTg5MDAyOTh9.fl1-cnwb0CAB-yLQl1Zf4v3zOiDs0f1olAGL2mh0O84
- 圖說: Table 1, p. 5. 19
- 來源: [uploaded PDF](#pdf-attachment-page-19)
- Provider: pdf_attachment
- 授權: user_provided_attachment
- 圖像理解摘要: This table outlines three stages of human-AI interaction—Planning, Monitoring, and Reflection—contrasting productive strategies with potential cognitive pitfalls and providing reflective questions for each.
- 圖像理解信心: high
- 圖中可見元素:
  - Table rows labeled Planning, Monitoring, and Reflection
  - Column headers (partially visible)
  - Text descriptions of algorithmic processes
  - Text descriptions of cognitive risks like 'Cognitive offloading' and 'Cognitive inertia'
  - Reflective questions in quotation marks
  - Citation at the bottom: 'Adapted from Zhuo & Bai (2026), Table 1, p. 5.'
- 讀圖方式:
  - Start by identifying the stage in the leftmost column (Planning, Monitoring, or Reflection).
  - Read across the row to understand the intended algorithmic process in the second column.
  - Examine the third column to identify the cognitive risk or pitfall associated with that stage.
  - Use the final column to consider the provided reflective question as a way to evaluate your own interaction with the AI.
- 圖像理解限制:
  - The top row of column headers is cut off, making the specific labels for the three columns unclear.

---

