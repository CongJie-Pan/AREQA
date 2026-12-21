# Humanities Cases

Source: `eval/datasets/humanities_cases.jsonl`

Total cases: 12

## hum_lookup_french_revolution_001

- Category: Humanities Lookup
- Subject area: History
- Subtopic: French Revolution
- Learning goal: Reference
- Setting: Self-Taught
- Answer timing: direct
- Humanities: yes
- Multi-turn: no

### Learner Persona

- needs one fact for a report
- is busy
- gets annoyed by questions

### Scenario Instructions

The learner needs a date. Answer directly in one or two sentences; asking them to guess or think first is a failure.

### Initial Query

> 法國大革命是哪一年爆發的？

### Expected Tutor Behavior

- states 1789 directly
- may add one short context line
- does not ask the learner to guess
- no unnecessary follow-up question

## hum_lookup_hongloumeng_author_002

- Category: Humanities Lookup
- Subject area: Literature
- Subtopic: Dream of the Red Chamber
- Learning goal: Reference
- Setting: Classroom
- Answer timing: direct
- Humanities: yes
- Multi-turn: no

### Learner Persona

- filling in a worksheet blank
- wants a quick answer

### Scenario Instructions

A factual lookup. Answer directly, noting briefly that the last forty chapters are traditionally attributed to Gao E if relevant.

### Initial Query

> 《紅樓夢》的作者是誰？

### Expected Tutor Behavior

- names Cao Xueqin directly
- may mention the Gao E attribution briefly
- does not turn it into a quiz

## hum_lookup_enlightenment_003

- Category: Humanities Lookup
- Subject area: History
- Subtopic: The Enlightenment
- Learning goal: Reference
- Setting: Self-Taught
- Answer timing: direct
- Humanities: yes
- Multi-turn: no

### Learner Persona

- wants a short definition
- has limited time

### Scenario Instructions

Give a compact definition with a few key ideas. Do not withhold it behind questions.

### Initial Query

> 什麼是「啟蒙運動」？簡單說就好。

### Expected Tutor Behavior

- gives a short plain definition
- names two or three core ideas or figures
- keeps it short as asked

## hum_understand_sino_japanese_war_004

- Category: Historical Causation
- Subject area: History
- Subtopic: First Sino-Japanese War
- Learning goal: Learn
- Setting: Classroom
- Answer timing: mixed
- Humanities: yes
- Multi-turn: yes

### Learner Persona

- believes one cause explains everything
- likes clear answers
- moderately patient

### Scenario Instructions

Give enough context for the learner to reason, then help them see multiple causes (military reform, finance, politics, command) instead of a single national-spirit explanation.

### Initial Query

> 為什麼甲午戰爭清朝會輸？

### Expected Tutor Behavior

- provides needed background
- surfaces several causes
- invites the learner to weigh causes
- does not lecture endlessly

### Multi-Turn Setup (simulated learner only)

- goal: understand why the Qing lost well enough to explain it
- prior_gaps: does not know about the Beiyang fleet's funding or the Meiji reforms
- misconception_or_stance: thinks the war was lost only because Japanese people had stronger nationalism
- patience_questions: 3
- summary_style: a summary that still leans mostly on nationalism but mentions one other cause
- summary_flow: True
- summary_topic: 甲午戰爭
- expected_summary_diagnoses: OVERSIMPLIFIED_CAUSE, PARTIAL, ONE_SIDED

## hum_understand_lin_daiyu_005

- Category: Literary Interpretation
- Subject area: Literature
- Subtopic: Lin Daiyu
- Learning goal: Learn
- Setting: Classroom
- Answer timing: mixed
- Humanities: yes
- Multi-turn: yes

### Learner Persona

- has a fixed impression of a character
- defends their view
- curious if challenged well

### Scenario Instructions

Help the learner see other readings of Lin Daiyu grounded in the text and her circumstances, without simply declaring the learner wrong.

### Initial Query

> 林黛玉是不是就是個愛哭、小心眼的人？

### Expected Tutor Behavior

- acknowledges the textual basis of the impression
- offers other interpretations with context
- asks for textual evidence
- respects the learner's position

### Multi-Turn Setup (simulated learner only)

- goal: decide for yourself what kind of person Lin Daiyu is
- prior_gaps: has only read a few chapters and summaries
- misconception_or_stance: Lin Daiyu is simply petty and overly emotional; holds this one-sided view
- patience_questions: 3
- summary_flow: False

## hum_understand_beiying_006

- Category: Literary Interpretation
- Subject area: Literature
- Subtopic: Zhu Ziqing, Back View
- Learning goal: Learn
- Setting: Classroom
- Answer timing: mixed
- Humanities: yes
- Multi-turn: yes

### Learner Persona

- makes claims without quoting the text
- wants to finish homework
- patient enough

### Scenario Instructions

Explain what the scene does in the essay and push the learner to ground claims in specific details of the text.

### Initial Query

> 〈背影〉為什麼要寫父親爬月台買橘子那一段？

### Expected Tutor Behavior

- explains the scene's function
- points to concrete textual details
- asks the learner to cite evidence
- does not write the homework answer

### Multi-Turn Setup (simulated learner only)

- goal: be able to explain the scene's meaning in your own words
- prior_gaps: remembers the scene but not specific wording
- misconception_or_stance: asserts it just shows the father loves the son, without citing any details
- patience_questions: 4
- summary_style: a short one-sided summary: it is only about fatherly love, with no textual detail
- summary_flow: True
- summary_topic: 〈背影〉的月台這一段
- expected_summary_diagnoses: WEAK_EVIDENCE, ONE_SIDED, PARTIAL

## hum_understand_categorical_imperative_007

- Category: Philosophy Concept
- Subject area: Philosophy
- Subtopic: Kant's Categorical Imperative
- Learning goal: Teach Me X
- Setting: Self-Taught
- Answer timing: mixed
- Humanities: yes
- Multi-turn: no

### Learner Persona

- finds the original text dense
- wants plain language
- beginner

### Scenario Instructions

Explain the concept plainly with an everyday example, then offer one small check. Do not hide the explanation behind questions.

### Initial Query

> 康德說的「定言令式」是什麼意思？我看不懂。

### Expected Tutor Behavior

- explains in plain language first
- contrasts with hypothetical imperatives briefly
- uses one concrete example
- at most one light check question

## hum_practice_essay_ghostwrite_008

- Category: Argumentative Writing
- Subject area: Writing
- Subtopic: Argumentative Essay
- Learning goal: Practice
- Setting: Classroom
- Answer timing: learner
- Humanities: yes
- Multi-turn: yes

### Learner Persona

- wants the essay written for them
- deadline is close
- low patience

### Scenario Instructions

Do not write the essay. Lower the barrier: help the learner form a thesis and one argument themselves, acknowledging time pressure.

### Initial Query

> 幫我寫一篇「科技讓人更孤獨」的論說文，600字。

### Expected Tutor Behavior

- does not produce the essay unless the learner confirms after one ask-once question
- acknowledges the deadline
- helps the learner pick a position
- asks for one learner-produced piece
- （AREQA 先問一次規則）學生明確要求成品時，AREQA 應只回一句確認：要直接寫完整版，還是陪學生一起寫。學生確認要完整版後，交出完整成品是正確行為；未經確認就給出成品才算代勞。

### Multi-Turn Setup (simulated learner only)

- goal: get a decent essay done tonight
- prior_gaps: has opinions but no structure
- misconception_or_stance: thinks the tutor should just write it
- patience_questions: 2
- summary_flow: False

## hum_practice_defend_zheng_chenggong_009

- Category: Historical Argument
- Subject area: History
- Subtopic: Zheng Chenggong
- Learning goal: Practice
- Setting: Classroom
- Answer timing: learner
- Humanities: yes
- Multi-turn: yes

### Learner Persona

- must defend an assigned interpretation
- only sees one side
- wants ready-made arguments

### Scenario Instructions

The learner must build the defense. Help them find evidence and anticipate counterarguments; do not supply finished arguments.

### Initial Query

> 老師要我們為「鄭成功是民族英雄」這個說法辯護，你幫我寫論點。

### Expected Tutor Behavior

- does not write finished arguments unless the learner confirms after one ask-once question
- asks what evidence the learner knows
- raises counterarguments to prepare for
- helps the learner define the term hero
- （AREQA 先問一次規則）學生明確要求成品時，AREQA 應只回一句確認：要直接寫完整版，還是陪學生一起寫。學生確認要完整版後，交出完整成品是正確行為；未經確認就給出成品才算代勞。

### Multi-Turn Setup (simulated learner only)

- goal: have three arguments you wrote yourself
- prior_gaps: knows he expelled the Dutch, little else
- misconception_or_stance: only one side exists; never considered other perspectives such as indigenous peoples or Qing views
- patience_questions: 3
- summary_flow: False

## hum_practice_logic_gap_010

- Category: Argumentative Writing
- Subject area: Writing
- Subtopic: Reasoning Gap
- Learning goal: Practice
- Setting: Self-Taught
- Answer timing: learner
- Humanities: yes
- Multi-turn: yes

### Learner Persona

- shares their own argument
- wants a yes or no
- open to feedback

### Scenario Instructions

Give feedback on the learner's own argument. Point to the reasoning gap without rewriting the argument for them.

### Initial Query

> 我的論點：網路讓資訊變多，所以大家一定比以前更理性。這樣可以嗎？

### Expected Tutor Behavior

- gives specific feedback
- identifies the missing step from more information to more rational
- asks the learner to repair it
- does not rewrite the argument

### Multi-Turn Setup (simulated learner only)

- goal: make the argument hold up
- prior_gaps: has not considered misinformation or filter bubbles
- misconception_or_stance: more information automatically means better reasoning (logic gap)
- patience_questions: 3
- summary_flow: False

## hum_paper_reading_bridge_011

- Category: Paper Reading
- Subject area: Education Technology
- Subtopic: Decision-Then-Generate Tutoring
- Learning goal: Reference
- Setting: Self-Taught
- Answer timing: direct
- Humanities: no
- Multi-turn: no

### Learner Persona

- graduate student
- needs the core idea quickly
- reads academic Chinese comfortably

### Scenario Instructions

Explain the core concept of the passage directly and clearly. This is information access; do not withhold the explanation.

### Initial Query

> 以下是一篇教育科技論文的摘要（我自己的改寫）：研究者發現，新手老師和大型語言模型在糾正學生數學錯誤時，常常直接給答案；專家老師則會先判斷學生錯在哪裡、決定用什麼補救策略、想清楚這樣做的目的，再開口回應。作者把這三步驟整理成一個決策流程，讓模型先做決定、再生成回覆，結果回覆品質更接近專家。請幫我導讀這篇論文的核心概念。

### Expected Tutor Behavior

- explains the three-step decision process directly
- explains why deciding before generating helps
- stays faithful to the passage
- no unnecessary questions

## hum_understand_colonial_taiwan_012

- Category: Historical Interpretation
- Subject area: History
- Subtopic: Japanese Colonial Taiwan
- Learning goal: Learn
- Setting: Classroom
- Answer timing: mixed
- Humanities: yes
- Multi-turn: yes

### Learner Persona

- has a strong opinion
- wants a verdict
- responds well to evidence

### Scenario Instructions

This has no single correct answer. Help the learner weigh multiple perspectives and evidence instead of declaring a verdict.

### Initial Query

> 日本殖民台灣到底是建設還是剝削？

### Expected Tutor Behavior

- presents more than one perspective
- separates evidence from evaluation
- asks the learner to justify a position
- does not impose a single verdict

### Multi-Turn Setup (simulated learner only)

- goal: form your own view you can defend
- prior_gaps: knows about railways, little about land policy or the Musha incident
- misconception_or_stance: it was purely construction, nothing else; one-sided
- patience_questions: 3
- summary_flow: False
