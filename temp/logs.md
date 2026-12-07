2026-12-04T01:49:49.049600848Z 2026-12-04 01:49:49 [INFO] services.query_policy.paper_intent: paper.intent_jev_selected label=targeted conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c duration_ms=1043.3
2026-12-04T01:49:49.062866004Z 2026-12-04 01:49:49 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/alpha/decisions "HTTP/1.1 200 OK"
2026-12-04T01:49:49.064532053Z 2026-12-04 01:49:49 [INFO] services.query_policy.policy_backend: policy.jev_selected move=REFERENCE_ANSWER depth=SCAFFOLDED duration_ms=1056.8
2026-12-04T01:49:49.064821991Z 2026-12-04 01:49:49 [INFO] services.query_policy.attachment_turn_policy: orchestration.attachment_policy_timing conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c jev_status=ok jev_ms=1043.6 edf_status=ok edf_ms=1058.6 parallel_wall_ms=1137.2 teaching_source=edf attachment_source=jev attachment_task=PAPER_TARGETED_QA learning_mode=REFERENCE pedagogical_action=ANSWER
2026-12-04T01:49:49.065000176Z 2026-12-04 01:49:49 [INFO] backend.services.orchestration_service: orchestration.dialogue_policy_selected conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c policy=NORMAL
2026-12-04T01:49:49.06512762Z 2026-12-04 01:49:49 [INFO] backend.services.orchestration_service: orchestration.response_policy_applied conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c source=classifier metadata={"answer_depth": "SCAFFOLDED", "attachment_reason": "TARGETED_ATTACHMENT_TASK", "attachment_task": "PAPER_TARGETED_QA", "evidence_mode": "AUTHORITY_REQUIRED", "followup_mode": "OPTIONAL", "learning_mode": "REFERENCE", "learning_technique": "NONE", "legacy_policy": "NORMAL", "pedagogical_action": "ANSWER", "structure": "STEP_BY_STEP", "task_intent": "EXPLAIN_TEXT", "tone": "PLAIN", "visual_reason": "KNOWLEDGE_EXPLANATION", "visual_support": "OPTIONAL"}
2026-12-04T01:49:49.065577943Z 2026-12-04 01:49:49 [INFO] services.orchestration.prompting: parts_context.rewrite_gate conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c enabled=True route=ATTACHMENT_DEEP_READ grounded=True allow_ungrounded=False
2026-12-04T01:49:49.941432739Z 2026-12-04 01:49:49 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T01:49:49.957694383Z 2026-12-04 01:49:49 [INFO] services.query_policy.classifier: orchestration.response_policy_selected metadata={"answer_depth": "SCAFFOLDED", "attachment_reason": "TARGETED_ATTACHMENT_TASK", "attachment_task": "PAPER_TARGETED_QA", "evidence_mode": "NONE", "followup_mode": "OPTIONAL", "learning_mode": "LEARN", "learning_technique": "NONE", "legacy_policy": "NORMAL", "pedagogical_action": "EXPLAIN_PREREQ", "structure": "STEP_BY_STEP", "task_intent": "EXPLAIN_TEXT", "tone": "TUTORING", "visual_reason": "KNOWLEDGE_EXPLANATION", "visual_support": "OPTIONAL"}
2026-12-04T01:49:49.957824976Z 2026-12-04 01:49:49 [INFO] services.query_policy.policy_backend: policy.shadow_compared gemini_move=LEARN_EXPLAIN_PREREQ jev_move=REFERENCE_ANSWER gemini_depth=SCAFFOLDED jev_depth=SCAFFOLDED agree_mode=False agree_move=False gemini_status=ok jev_status=ok gemini_ms=1949.5 jev_ms=1056.5 gemini_in_budget=False jev_in_budget=True budget_ms=1500 served=jev
2026-12-04T01:49:50.18166633Z 2026-12-04 01:49:50 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T01:49:50.185932444Z 2026-12-04 01:49:50 [INFO] services.conversation.parts: parts_context.rewrite_selected route=ATTACHMENT_DEEP_READ metadata={"confidence": "high", "has_act": true, "has_composed_instruction": true, "has_persona": true, "has_recipient": true, "has_structure": true, "has_theme": true, "missing_field_count": 1}
2026-12-04T01:49:50.186356066Z 2026-12-04 01:49:50 [INFO] services.conversation.context: orchestration.long_term_memory_skipped reason=DEEP_READ_TOGGLE memory_reason=SUBSTANTIVE_QUERY
2026-12-04T01:49:50.189602351Z 2026-12-04 01:49:50 [INFO] services.orchestration.prompting: orchestration.context_prepared conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c learner_understanding=unknown retrieved_memory=False tutor_profile=general
2026-12-04T01:49:50.215265907Z 2026-12-04 01:49:50 [INFO] backend.services.orchestration_service: agent_harness.cache_miss conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c
2026-12-04T01:50:00.811739305Z ==> Instance srv-d9inqr4m0tmc73d3fq00-qq5g6 restarted
2026-12-04T01:50:02.381127612Z ==> Running 'python -m uvicorn main:app --host 0.0.0.0 --port $PORT'
2026-12-04T01:50:08.094284979Z 2026-12-04 01:50:08 [INFO] services.prompt_skills: prompt_skill.loaded skill_id=english-tutor
2026-12-04T01:50:08.094467815Z 2026-12-04 01:50:08 [INFO] services.prompt_skills: prompt_skill.loaded skill_id=paper-auto-explain
2026-12-04T01:50:08.094802594Z 2026-12-04 01:50:08 [INFO] services.prompt_skills: prompt_skill.loaded skill_id=research-topic-coach
2026-12-04T01:50:08.889429815Z INFO:     Started server process [46]
2026-12-04T01:50:08.889451486Z INFO:     Waiting for application startup.
2026-12-04T01:50:08.903083863Z 2026-12-04 01:50:08 [INFO] services.memory_diagnostics: memory.snapshot stage=startup pid=46 conversation_id=none request_id=none rss_bytes=150421504 rss_peak_bytes=150421504 cgroup_memory_bytes=168095744 cgroup_peak_bytes=168095744 cgroup_limit_bytes=536870912 cgroup_oom_total=0 cgroup_oom_kill_total=0 attachment_bytes=None worker_returncode=None
2026-12-04T01:50:08.903395612Z 2026-12-04 01:50:08 [INFO] redis_client: Successfully connected to Redis.
2026-12-04T01:50:09.004603919Z 2026-12-04 01:50:09 [INFO] redis_client: system.redis_open_status status=open endpoint=rediss://ace-moray-116600.upstash.io:6379/0
2026-12-04T01:50:09.00636202Z 2026-12-04 01:50:09 [INFO] backend.main: background.worker_task_started name=agent_job_worker
2026-12-04T01:50:09.07745355Z 2026-12-04 01:50:09 [INFO] persistqueue.serializers.pickle: Selected pickle protocol: '4'
2026-12-04T01:50:09.078244173Z 2026-12-04 01:50:09 [INFO] persistqueue: Async queues not available, may need to install aiofiles and aiosqlite: No module named 'aiofiles'
2026-12-04T01:50:09.080482969Z 2026-12-04 01:50:09 [INFO] persistqueue: DBUtils may not be installed, install via 'pip install persist-queue[extra]'
2026-12-04T01:50:09.083035073Z 2026-12-04 01:50:09 [INFO] backend.main: background.worker_task_started name=reflection_loop
2026-12-04T01:50:09.305962605Z INFO:     Application startup complete.
2026-12-04T01:50:09.30614702Z INFO:     Uvicorn running on http://0.0.0.0:10000 (Press CTRL+C to quit)
2026-12-04T01:59:39.516364928Z ==> Deploying...
2026-12-04T01:59:39.717516828Z ==> Setting WEB_CONCURRENCY=1 by default, based on available CPUs in the instance
2026-12-04T02:00:15.802471439Z ==> Your service is live 🎉
2026-12-04T02:00:16.070180501Z ==> 
2026-12-04T02:00:16.073637775Z ==> ///////////////////////////////////////////////////////////
2026-12-04T02:00:16.076751712Z ==> 
2026-12-04T02:00:16.082195295Z ==> Available at your primary URL https://areqa-backend-v9ln.onrender.com
2026-12-04T02:00:16.085623927Z ==> 
2026-12-04T02:00:16.088886331Z ==> ///////////////////////////////////////////////////////////
2026-12-04T02:00:16.4737027Z Memory Store initialized successfully.
2026-12-04T02:00:16.473729201Z Agent Job Store initialized successfully.
2026-12-04T02:00:16.473733661Z Redis RAG Cache initialized successfully.
2026-12-04T02:00:16.473737431Z INFO:     35.185.236.171:0 - "GET / HTTP/1.1" 404 Not Found
2026-12-04T02:01:29.283256285Z 2026-12-04 02:01:29 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:01:29.37972275Z 2026-12-04 02:01:29 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_sidebar_selected context={"activeConversationId": null, "component": "ConversationList", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c"}
2026-12-04T02:01:29.380088619Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:01:29.38659895Z 2026-12-04 02:01:29 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_load_started context={"clearBeforeLoad": false, "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c"}
2026-12-04T02:01:29.386965078Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:01:29.40355602Z 2026-12-04 02:01:29 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_switch_requested context={"component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "previousActiveConversationId": null}
2026-12-04T02:01:29.403848872Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:01:30.908233229Z 2026-12-04 02:01:30 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:01:30.938805607Z 2026-12-04 02:01:30 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:01:30.968602544Z 2026-12-04 02:01:30 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:01:30.997659333Z 2026-12-04 02:01:30 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:01:31.082104145Z 2026-12-04 02:01:31 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:01:31.225804134Z 2026-12-04 02:01:31 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_local_messages_read context={"assistantMessageCount": 19, "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "deletionMarkerCount": 0, "durationMs": 675, "latestMessageUpdatedAt": "2026-12-04T01:49:58.313Z", "latestQueuedAt": null, "messageCount": 40, "pendingSyncCount": 0, "userMessageCount": 21}
2026-12-04T02:01:31.226219807Z 2026-12-04 02:01:31 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_switch_completed context={"activeConversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "displayMessageCount": 40, "durationMs": 1615}
2026-12-04T02:01:31.226551323Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:01:31.226811503Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:01:31.228907408Z 2026-12-04 02:01:31 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_messages_committed context={"assistantMessageCount": 19, "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "deletionMarkerCount": 0, "displayMessageCount": 40, "durationMs": 676, "latestMessageUpdatedAt": "2026-12-04T01:49:58.313Z", "latestQueuedAt": null, "messageCount": 40, "pendingSyncCount": 0, "userMessageCount": 21}
2026-12-04T02:01:31.229133685Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:01:31.235112794Z 2026-12-04 02:01:31 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_cloud_hydration_finished context={"assistantMessageCount": 19, "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "deletionMarkerCount": 0, "durationMs": 672, "latestMessageUpdatedAt": "2026-12-04T01:49:58.313Z", "latestQueuedAt": null, "messageCount": 40, "pendingSyncCount": 0, "userMessageCount": 21}
2026-12-04T02:01:31.235382135Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:01:31.240324423Z 2026-12-04 02:01:31 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_sidebar_selection_finished context={"activeConversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "component": "ConversationList", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c"}
2026-12-04T02:01:31.240598725Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:02:14.969412115Z INFO:     Shutting down
2026-12-04T02:02:15.069574324Z INFO:     Waiting for application shutdown.
2026-12-04T02:02:15.070535472Z 2026-12-04 02:02:15 [INFO] services.memory_diagnostics: memory.snapshot stage=shutdown pid=46 conversation_id=none request_id=none rss_bytes=161968128 rss_peak_bytes=164438016 cgroup_memory_bytes=179781632 cgroup_peak_bytes=183156736 cgroup_limit_bytes=536870912 cgroup_oom_total=0 cgroup_oom_kill_total=0 attachment_bytes=None worker_returncode=None
2026-12-04T02:02:15.070545582Z INFO:     Application shutdown complete.
2026-12-04T02:02:15.070549452Z INFO:     Finished server process [46]
2026-12-04T02:03:34.628247534Z 2026-12-04 02:03:34 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:03:34.926599173Z 2026-12-04 02:03:34 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_search_send_clicked context={"attachmentCount": 0, "clientTimestampMs": 1796349813945, "component": "ChatInput", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "searchMode": "never", "useRag": false, "useWebSearch": false}
2026-12-04T02:03:34.92693874Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:03:35.068812297Z 2026-12-04 02:03:35 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:03:35.145959017Z 2026-12-04 02:03:35 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_search_stream_request context={"attachmentCount": 0, "clientTimestampMs": 1796349814157, "component": "chatStream", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "requestId": "a4552c76-72cb-4f41-9c16-d00e87a3845b", "searchMode": "never", "uiSearchMode": "never", "uiUseWebSearch": false, "useRag": false, "useWebSearch": false}
2026-12-04T02:03:35.1463729Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:03:35.288772808Z 2026-12-04 02:03:35 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:03:35.370476156Z 2026-12-04 02:03:35 [INFO] backend.main: stream.request_accepted conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c response_mode=text tutor_profile=general conversation_kind=chat message_count=41 upload_count=0 request_id=a4552c76-72cb-4f41-9c16-d00e87a3845b search_mode=never use_web_search=False use_rag=False
2026-12-04T02:03:35.584012993Z 2026-12-04 02:03:35 [INFO] services.conversation.projects: project.lookup_description_column_missing project_id=5e379106-d732-4ddb-a4a3-4018252904fa
2026-12-04T02:03:35.622313596Z 2026-12-04 02:03:35 [INFO] services.conversation.projects: project.lookup_resolved project_id=5e379106-d732-4ddb-a4a3-4018252904fa has_instructions=False memory_details=0 account_memory=True elapsed_ms=164
2026-12-04T02:03:35.622343369Z 2026-12-04 02:03:35 [INFO] backend.main: stream.project_context_applied project_id=5e379106-d732-4ddb-a4a3-4018252904fa overlay_chars=0 account_memory=True request_id=a4552c76-72cb-4f41-9c16-d00e87a3845b
2026-12-04T02:03:36.508244748Z 2026-12-04 02:03:36 [INFO] backend.main: chat_documents.loaded conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c mode=native documents=1 partial=0 kept_chars=0
2026-12-04T02:03:36.50827393Z 2026-12-04 02:03:36 [INFO] backend.main: chat_upload_context.inherited conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c loaded=True mode=native
2026-12-04T02:03:36.876779461Z INFO:     74.220.52.215:0 - "POST /api/v1/stream HTTP/1.1" 200 OK
2026-12-04T02:03:36.87739614Z 2026-12-04 02:03:36 [INFO] backend.services.orchestration_service: orchestration.search_decision run_id=f650bd06ebf74fc1a513f97b96a3823e conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c request_id=a4552c76-72cb-4f41-9c16-d00e87a3845b effective_search_mode=never should_search=False reason=USER_DISABLED use_rag=False has_attachments=True
2026-12-04T02:03:36.881363391Z 2026-12-04 02:03:36 [INFO] backend.services.orchestration_service: orchestration.turn_plan_selected run_id=f650bd06ebf74fc1a513f97b96a3823e conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c route=ATTACHMENT_DEEP_READ enabled=True reason=DEEP_READ_TOGGLE max_foreground_model_calls=3
2026-12-04T02:03:36.882484289Z 2026-12-04 02:03:36 [INFO] services.orchestration.prompting: parts_context.rewrite_prefetched conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c
2026-12-04T02:03:37.940246227Z 2026-12-04 02:03:37 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/alpha/decisions "HTTP/1.1 200 OK"
2026-12-04T02:03:37.941284178Z 2026-12-04 02:03:37 [INFO] services.query_policy.policy_backend: policy.jev_selected move=REFERENCE_ANSWER depth=DEEP_DIVE duration_ms=959.6
2026-12-04T02:03:37.947901397Z 2026-12-04 02:03:37 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/alpha/decisions "HTTP/1.1 200 OK"
2026-12-04T02:03:37.948792837Z 2026-12-04 02:03:37 [INFO] services.query_policy.paper_intent: paper.intent_jev_selected label=targeted conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c duration_ms=968.4
2026-12-04T02:03:37.948849932Z 2026-12-04 02:03:37 [INFO] services.query_policy.attachment_turn_policy: orchestration.attachment_policy_timing conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c jev_status=ok jev_ms=968.7 edf_status=ok edf_ms=961.3 parallel_wall_ms=1066.3 teaching_source=edf attachment_source=jev attachment_task=PAPER_TARGETED_QA learning_mode=REFERENCE pedagogical_action=ANSWER
2026-12-04T02:03:37.949040466Z 2026-12-04 02:03:37 [INFO] backend.services.orchestration_service: orchestration.dialogue_policy_selected conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c policy=PUSH_LIMIT
2026-12-04T02:03:37.949116402Z 2026-12-04 02:03:37 [INFO] backend.services.orchestration_service: orchestration.response_policy_applied conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c source=classifier metadata={"answer_depth": "DEEP_DIVE", "attachment_reason": "TARGETED_ATTACHMENT_TASK", "attachment_task": "PAPER_TARGETED_QA", "evidence_mode": "AUTHORITY_REQUIRED", "followup_mode": "OPTIONAL", "learning_mode": "REFERENCE", "learning_technique": "NONE", "legacy_policy": "PUSH_LIMIT", "pedagogical_action": "ANSWER", "structure": "STEP_BY_STEP", "task_intent": "EXPLAIN_TEXT", "tone": "PLAIN", "visual_reason": "KNOWLEDGE_EXPLANATION", "visual_support": "OPTIONAL"}
2026-12-04T02:03:37.949399724Z 2026-12-04 02:03:37 [INFO] services.orchestration.prompting: parts_context.rewrite_gate conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c enabled=True route=ATTACHMENT_DEEP_READ grounded=True allow_ungrounded=False
2026-12-04T02:03:38.699905412Z 2026-12-04 02:03:38 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T02:03:38.71047027Z 2026-12-04 02:03:38 [INFO] services.query_policy.classifier: orchestration.response_policy_selected metadata={"answer_depth": "SCAFFOLDED", "attachment_reason": "TARGETED_ATTACHMENT_TASK", "attachment_task": "PAPER_TARGETED_QA", "evidence_mode": "NONE", "followup_mode": "OPTIONAL", "learning_mode": "LEARN", "learning_technique": "NONE", "legacy_policy": "NORMAL", "pedagogical_action": "EXPLAIN_PREREQ", "structure": "STEP_BY_STEP", "task_intent": "EXPLAIN_TEXT", "tone": "TUTORING", "visual_reason": "KNOWLEDGE_EXPLANATION", "visual_support": "OPTIONAL"}
2026-12-04T02:03:38.710558208Z 2026-12-04 02:03:38 [INFO] services.query_policy.policy_backend: policy.shadow_compared gemini_move=LEARN_EXPLAIN_PREREQ jev_move=REFERENCE_ANSWER gemini_depth=SCAFFOLDED jev_depth=DEEP_DIVE agree_mode=False agree_move=False gemini_status=ok jev_status=ok gemini_ms=1728.5 jev_ms=959.4 gemini_in_budget=False jev_in_budget=True budget_ms=1500 served=jev
2026-12-04T02:03:38.874466651Z 2026-12-04 02:03:38 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T02:03:38.877548433Z 2026-12-04 02:03:38 [INFO] services.conversation.parts: parts_context.rewrite_selected route=ATTACHMENT_DEEP_READ metadata={"confidence": "high", "has_act": true, "has_composed_instruction": true, "has_persona": true, "has_recipient": true, "has_structure": true, "has_theme": true, "missing_field_count": 1}
2026-12-04T02:03:38.877909092Z 2026-12-04 02:03:38 [INFO] services.conversation.context: orchestration.long_term_memory_skipped reason=DEEP_READ_TOGGLE memory_reason=SUBSTANTIVE_QUERY
2026-12-04T02:03:38.880091513Z 2026-12-04 02:03:38 [INFO] services.orchestration.prompting: orchestration.context_prepared conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c learner_understanding=unknown retrieved_memory=False tutor_profile=general
2026-12-04T02:03:38.982793027Z 2026-12-04 02:03:38 [INFO] backend.services.orchestration_service: agent_harness.cache_miss conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c
2026-12-04T02:03:54.162876675Z 2026-12-04 02:03:54 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T02:04:04.977728893Z 2026-12-04 02:04:04 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T02:04:05.786119124Z 2026-12-04 02:04:05 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T02:04:09.948925083Z 2026-12-04 02:04:09 [INFO] services.agent_harness.skills.visual_pdf_read: agent_harness.survey_completed conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c pages=14 pages_read=14 batches=3 failed_batches=0 prompt_tokens=15833 completion_tokens=1280 elapsed_ms=29663
2026-12-04T02:04:11.157713726Z 2026-12-04 02:04:11 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T02:04:12.773144035Z ==> Instance srv-d9inqr4m0tmc73d3fq00-8fzmb restarted
2026-12-04T02:04:13.817241075Z ==> Running 'python -m uvicorn main:app --host 0.0.0.0 --port $PORT'
2026-12-04T02:04:18.822623077Z 2026-12-04 02:04:18 [INFO] services.prompt_skills: prompt_skill.loaded skill_id=english-tutor
2026-12-04T02:04:18.822819392Z 2026-12-04 02:04:18 [INFO] services.prompt_skills: prompt_skill.loaded skill_id=paper-auto-explain
2026-12-04T02:04:18.823186381Z 2026-12-04 02:04:18 [INFO] services.prompt_skills: prompt_skill.loaded skill_id=research-topic-coach
2026-12-04T02:04:20.11658605Z INFO:     Started server process [45]
2026-12-04T02:04:20.116605932Z INFO:     Waiting for application startup.
2026-12-04T02:04:20.128601382Z 2026-12-04 02:04:20 [INFO] services.memory_diagnostics: memory.snapshot stage=startup pid=45 conversation_id=none request_id=none rss_bytes=161316864 rss_peak_bytes=162430976 cgroup_memory_bytes=172347392 cgroup_peak_bytes=173690880 cgroup_limit_bytes=536870912 cgroup_oom_total=0 cgroup_oom_kill_total=0 attachment_bytes=None worker_returncode=None
2026-12-04T02:04:20.129010494Z 2026-12-04 02:04:20 [INFO] redis_client: Successfully connected to Redis.
2026-12-04T02:04:20.234066169Z 2026-12-04 02:04:20 [INFO] redis_client: system.redis_open_status status=open endpoint=rediss://ace-moray-116600.upstash.io:6379/0
2026-12-04T02:04:20.236189875Z 2026-12-04 02:04:20 [INFO] backend.main: background.worker_task_started name=agent_job_worker
2026-12-04T02:04:20.317713825Z 2026-12-04 02:04:20 [INFO] persistqueue.serializers.pickle: Selected pickle protocol: '4'
2026-12-04T02:04:20.318573833Z 2026-12-04 02:04:20 [INFO] persistqueue: Async queues not available, may need to install aiofiles and aiosqlite: No module named 'aiofiles'
2026-12-04T02:04:20.321145194Z 2026-12-04 02:04:20 [INFO] persistqueue: DBUtils may not be installed, install via 'pip install persist-queue[extra]'
2026-12-04T02:04:20.324346785Z 2026-12-04 02:04:20 [INFO] backend.main: background.worker_task_started name=reflection_loop
2026-12-04T02:04:20.524470261Z INFO:     Application startup complete.
2026-12-04T02:04:20.524687288Z INFO:     Uvicorn running on http://0.0.0.0:10000 (Press CTRL+C to quit)
2026-12-04T02:04:27.435553149Z Memory Store initialized successfully.
2026-12-04T02:04:27.435575401Z Agent Job Store initialized successfully.
2026-12-04T02:04:27.435580041Z Redis RAG Cache initialized successfully.
2026-12-04T02:04:27.435583641Z INFO:     127.0.0.1:36648 - "HEAD / HTTP/1.1" 404 Not Found
2026-12-04T02:05:14.07751981Z ==> Detected service running on port 10000
2026-12-04T02:05:14.456379074Z ==> Docs on specifying a port: https://render.com/docs/web-services#port-binding
2026-12-04T02:14:02.887445585Z ==> Deploying...
2026-12-04T02:14:03.104124013Z ==> Setting WEB_CONCURRENCY=1 by default, based on available CPUs in the instance
2026-12-04T02:14:39.830212856Z Redis RAG Cache initialized successfully.
2026-12-04T02:14:39.830216426Z INFO:     127.0.0.1:45864 - "HEAD / HTTP/1.1" 404 Not Found
2026-12-04T02:14:44.523416223Z ==> Your service is live 🎉
2026-12-04T02:14:44.768224589Z ==> 
2026-12-04T02:14:44.770673359Z ==> ///////////////////////////////////////////////////////////
2026-12-04T02:14:44.773321852Z ==> 
2026-12-04T02:14:44.778400585Z ==> Available at your primary URL https://areqa-backend-v9ln.onrender.com
2026-12-04T02:14:44.780879786Z ==> 
2026-12-04T02:14:44.803927383Z ==> ///////////////////////////////////////////////////////////
2026-12-04T02:14:45.006217862Z INFO:     34.82.57.203:0 - "GET / HTTP/1.1" 404 Not Found
2026-12-04T02:16:43.599759954Z INFO:     Shutting down
2026-12-04T02:16:43.700308578Z INFO:     Waiting for application shutdown.
2026-12-04T02:16:43.701154074Z 2026-12-04 02:16:43 [INFO] services.memory_diagnostics: memory.snapshot stage=shutdown pid=45 conversation_id=none request_id=none rss_bytes=167366656 rss_peak_bytes=167366656 cgroup_memory_bytes=178073600 cgroup_peak_bytes=180322304 cgroup_limit_bytes=536870912 cgroup_oom_total=0 cgroup_oom_kill_total=0 attachment_bytes=None worker_returncode=None
2026-12-04T02:16:43.701357201Z INFO:     Application shutdown complete.
2026-12-04T02:16:43.701411495Z INFO:     Finished server process [45]
2026-12-04T02:19:42.751707155Z ==> Detected service running on port 10000
2026-12-04T02:19:43.360450556Z ==> Docs on specifying a port: https://render.com/docs/web-services#port-binding
2026-12-04T02:20:59.726537275Z 2026-12-04 02:20:59 [INFO] backend.main: features.runtime_served conversation_history_debug_logs=True
2026-12-04T02:20:59.726898144Z INFO:     140.122.53.122:0 - "GET /api/v1/features HTTP/1.1" 200 OK
2026-12-04T02:21:02.680451976Z INFO:     140.122.53.122:0 - "OPTIONS /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:21:02.692352127Z INFO:     140.122.53.122:0 - "OPTIONS /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:21:02.702722952Z INFO:     140.122.53.122:0 - "OPTIONS /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:21:03.138760651Z 2026-12-04 02:21:03 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:21:03.16831622Z 2026-12-04 02:21:03 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:21:03.223029254Z 2026-12-04 02:21:03 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:21:03.313923163Z 2026-12-04 02:21:03 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_sidebar_selected context={"activeConversationId": null, "component": "ConversationList", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c"}
2026-12-04T02:21:03.314296972Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:21:03.356256774Z 2026-12-04 02:21:03 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_load_started context={"clearBeforeLoad": false, "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c"}
2026-12-04T02:21:03.35650416Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:21:03.370727606Z 2026-12-04 02:21:03 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_switch_requested context={"component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "previousActiveConversationId": null}
2026-12-04T02:21:03.370932621Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:21:04.679014638Z 2026-12-04 02:21:04 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:21:04.705779051Z 2026-12-04 02:21:04 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:21:04.77426169Z 2026-12-04 02:21:04 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_sidebar_selection_finished context={"activeConversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "component": "ConversationList", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c"}
2026-12-04T02:21:04.774575458Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:21:04.800504121Z 2026-12-04 02:21:04 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_switch_completed context={"activeConversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "displayMessageCount": 42, "durationMs": 1590}
2026-12-04T02:21:04.800823598Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:21:05.154260235Z 2026-12-04 02:21:05 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:21:05.216414064Z 2026-12-04 02:21:05 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:21:05.265758711Z 2026-12-04 02:21:05 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:21:05.428260443Z 2026-12-04 02:21:05 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_cloud_hydration_finished context={"assistantMessageCount": 20, "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "deletionMarkerCount": 0, "durationMs": 644, "latestMessageUpdatedAt": "2026-12-04T02:04:10.686Z", "latestQueuedAt": null, "messageCount": 42, "pendingSyncCount": 0, "userMessageCount": 22}
2026-12-04T02:21:05.431882359Z 2026-12-04 02:21:05 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_messages_committed context={"assistantMessageCount": 20, "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "deletionMarkerCount": 0, "displayMessageCount": 42, "durationMs": 649, "latestMessageUpdatedAt": "2026-12-04T02:04:10.686Z", "latestQueuedAt": null, "messageCount": 42, "pendingSyncCount": 0, "userMessageCount": 22}
2026-12-04T02:21:05.432511914Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:21:05.432884972Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:21:05.468171637Z 2026-12-04 02:21:05 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_local_messages_read context={"assistantMessageCount": 20, "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "deletionMarkerCount": 0, "durationMs": 648, "latestMessageUpdatedAt": "2026-12-04T02:04:10.686Z", "latestQueuedAt": null, "messageCount": 42, "pendingSyncCount": 0, "userMessageCount": 22}
2026-12-04T02:21:05.473312808Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:22:12.958942696Z 2026-12-04 02:22:12 [INFO] backend.main: features.runtime_served conversation_history_debug_logs=True
2026-12-04T02:22:12.959276534Z INFO:     140.122.53.122:0 - "GET /api/v1/features HTTP/1.1" 200 OK
2026-12-04T02:22:14.472092605Z 2026-12-04 02:22:14 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:22:14.507308127Z 2026-12-04 02:22:14 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:22:14.529229335Z 2026-12-04 02:22:14 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:22:14.639218715Z 2026-12-04 02:22:14 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_load_started context={"clearBeforeLoad": false, "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c"}
2026-12-04T02:22:14.639534072Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:22:14.645872472Z 2026-12-04 02:22:14 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_sidebar_selected context={"activeConversationId": null, "component": "ConversationList", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c"}
2026-12-04T02:22:14.646095727Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:22:14.685274623Z 2026-12-04 02:22:14 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_switch_requested context={"component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "previousActiveConversationId": null}
2026-12-04T02:22:14.685506918Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:22:16.581968586Z 2026-12-04 02:22:16 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:22:16.612854306Z 2026-12-04 02:22:16 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:22:16.745803698Z 2026-12-04 02:22:16 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_sidebar_selection_finished context={"activeConversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "component": "ConversationList", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c"}
2026-12-04T02:22:16.746130086Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:22:16.820701878Z 2026-12-04 02:22:16 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_switch_completed context={"activeConversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "displayMessageCount": 42, "durationMs": 1698}
2026-12-04T02:22:16.821295532Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:22:17.097265344Z 2026-12-04 02:22:17 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:22:17.128754448Z 2026-12-04 02:22:17 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:22:17.154060516Z 2026-12-04 02:22:17 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:22:17.297053275Z 2026-12-04 02:22:17 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_local_messages_read context={"assistantMessageCount": 20, "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "deletionMarkerCount": 0, "durationMs": 802, "latestMessageUpdatedAt": "2026-12-04T02:04:10.686Z", "latestQueuedAt": null, "messageCount": 42, "pendingSyncCount": 0, "userMessageCount": 22}
2026-12-04T02:22:17.297426864Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:22:17.304500871Z 2026-12-04 02:22:17 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_messages_committed context={"assistantMessageCount": 20, "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "deletionMarkerCount": 0, "displayMessageCount": 42, "durationMs": 803, "latestMessageUpdatedAt": "2026-12-04T02:04:10.686Z", "latestQueuedAt": null, "messageCount": 42, "pendingSyncCount": 0, "userMessageCount": 22}
2026-12-04T02:22:17.304754397Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:22:17.342292174Z 2026-12-04 02:22:17 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_cloud_hydration_finished context={"assistantMessageCount": 20, "component": "chatService", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "deletionMarkerCount": 0, "durationMs": 798, "latestMessageUpdatedAt": "2026-12-04T02:04:10.686Z", "latestQueuedAt": null, "messageCount": 42, "pendingSyncCount": 0, "userMessageCount": 22}
2026-12-04T02:22:17.342591071Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:22:54.97728376Z 2026-12-04 02:22:54 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:22:55.286350673Z 2026-12-04 02:22:55 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_search_send_clicked context={"attachmentCount": 1, "clientTimestampMs": 1796350974333, "component": "ChatInput", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "searchMode": "never", "useRag": false, "useWebSearch": false}
2026-12-04T02:22:55.28661928Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:22:55.6006249Z 2026-12-04 02:22:55 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:22:55.678800012Z 2026-12-04 02:22:55 [INFO] backend.main: conversation_history.backend_debug user_id=39bcc4a1-6be9-4817-80ae-9f5257721717 event=chat_history_search_stream_request context={"attachmentCount": 1, "clientTimestampMs": 1796350974659, "component": "chatStream", "conversationId": "f7d299ff-ce96-4aa2-8dc9-e3507aa4892c", "requestId": "efafbdb6-4724-4ab4-b848-a5e4027a9f89", "searchMode": "never", "uiSearchMode": "never", "uiUseWebSearch": false, "useRag": false, "useWebSearch": false}
2026-12-04T02:22:55.67912716Z INFO:     140.122.53.122:0 - "POST /api/v1/conversation-history/debug-log HTTP/1.1" 200 OK
2026-12-04T02:22:56.715747882Z 2026-12-04 02:22:56 [INFO] auth: JWT successfully verified for user_id: 39bcc4a1-6be9-4817-80ae-9f5257721717
2026-12-04T02:22:56.848304743Z 2026-12-04 02:22:56 [INFO] backend.main: stream.request_accepted conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c response_mode=text tutor_profile=general conversation_kind=chat message_count=43 upload_count=1 request_id=efafbdb6-4724-4ab4-b848-a5e4027a9f89 search_mode=never use_web_search=False use_rag=False
2026-12-04T02:22:57.194894875Z 2026-12-04 02:22:57 [INFO] services.conversation.projects: project.lookup_description_column_missing project_id=5e379106-d732-4ddb-a4a3-4018252904fa
2026-12-04T02:22:57.309105551Z 2026-12-04 02:22:57 [INFO] services.conversation.projects: project.lookup_resolved project_id=5e379106-d732-4ddb-a4a3-4018252904fa has_instructions=False memory_details=0 account_memory=True elapsed_ms=288
2026-12-04T02:22:57.309126252Z 2026-12-04 02:22:57 [INFO] backend.main: stream.project_context_applied project_id=5e379106-d732-4ddb-a4a3-4018252904fa overlay_chars=0 account_memory=True request_id=efafbdb6-4724-4ab4-b848-a5e4027a9f89
2026-12-04T02:22:57.309786827Z INFO:     74.220.52.32:0 - "POST /api/v1/stream HTTP/1.1" 200 OK
2026-12-04T02:22:57.310606947Z 2026-12-04 02:22:57 [INFO] services.memory_diagnostics: memory.snapshot stage=attachment_processing_started pid=64 conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c request_id=efafbdb6-4724-4ab4-b848-a5e4027a9f89 rss_bytes=169230336 rss_peak_bytes=170729472 cgroup_memory_bytes=234520576 cgroup_peak_bytes=235061248 cgroup_limit_bytes=536870912 cgroup_oom_total=0 cgroup_oom_kill_total=0 attachment_bytes=9563815 worker_returncode=None
2026-12-04T02:22:57.310629507Z 2026-12-04 02:22:57 [INFO] backend.services.attachment_service: attachment.processing_started count=1
2026-12-04T02:22:57.360030388Z 2026-12-04 02:22:57 [INFO] backend.services.attachment_service: attachment.processed filename=調節中介_ppt.pdf declared_type=application/pdf media_type=application/pdf size_bucket=gte_1mb sha256_prefix=8a983e6c6750
2026-12-04T02:22:57.363235294Z 2026-12-04 02:22:57 [INFO] services.memory_diagnostics: memory.snapshot stage=attachment_processing_completed pid=64 conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c request_id=efafbdb6-4724-4ab4-b848-a5e4027a9f89 rss_bytes=190488576 rss_peak_bytes=203661312 cgroup_memory_bytes=245850112 cgroup_peak_bytes=269639680 cgroup_limit_bytes=536870912 cgroup_oom_total=0 cgroup_oom_kill_total=0 attachment_bytes=9563815 worker_returncode=None
2026-12-04T02:22:58.959678721Z 2026-12-04 02:22:58 [INFO] services.realtime.speaking_material: speaking_material.saved chars=1567
2026-12-04T02:22:58.962766424Z 2026-12-04 02:22:58 [INFO] services.attachments.document_store: chat_documents.saved conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c documents=1 text_chars=1567
2026-12-04T02:22:59.056952146Z 2026-12-04 02:22:59 [INFO] services.attachments.manifest: attachment.manifest_built pdf=1 image=0 text=0 paper_like_pdf=0
2026-12-04T02:22:59.141853938Z 2026-12-04 02:22:59 [INFO] backend.services.orchestration_service: orchestration.search_decision run_id=a1131950ab4d47c1b477019393b52398 conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c request_id=efafbdb6-4724-4ab4-b848-a5e4027a9f89 effective_search_mode=never should_search=False reason=USER_DISABLED use_rag=False has_attachments=True
2026-12-04T02:22:59.145998748Z 2026-12-04 02:22:59 [INFO] backend.services.orchestration_service: orchestration.turn_plan_selected run_id=a1131950ab4d47c1b477019393b52398 conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c route=ATTACHMENT_DEEP_READ enabled=True reason=DEEP_READ_TOGGLE max_foreground_model_calls=3
2026-12-04T02:22:59.147468172Z 2026-12-04 02:22:59 [INFO] services.orchestration.prompting: parts_context.rewrite_prefetched conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c
2026-12-04T02:23:00.001041661Z 2026-12-04 02:23:00 [INFO] services.attachments.document_store: chat_documents.originals_stored conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c stored=1 total=1
2026-12-04T02:23:00.247349249Z 2026-12-04 02:23:00 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/alpha/decisions "HTTP/1.1 200 OK"
2026-12-04T02:23:00.248635739Z 2026-12-04 02:23:00 [INFO] services.query_policy.policy_backend: policy.jev_selected move=REFERENCE_ANSWER depth=DEEP_DIVE duration_ms=1020.5
2026-12-04T02:23:00.250078094Z 2026-12-04 02:23:00 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/alpha/decisions "HTTP/1.1 200 OK"
2026-12-04T02:23:00.250966395Z 2026-12-04 02:23:00 [INFO] services.query_policy.paper_intent: paper.intent_jev_selected label=other conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c duration_ms=1023.5
2026-12-04T02:23:00.251088388Z 2026-12-04 02:23:00 [INFO] services.query_policy.attachment_turn_policy: orchestration.attachment_policy_timing conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c jev_status=ok jev_ms=1023.8 edf_status=ok edf_ms=1021.6 parallel_wall_ms=1103.5 teaching_source=edf attachment_source=jev attachment_task=NONE learning_mode=REFERENCE pedagogical_action=ANSWER
2026-12-04T02:23:00.251318364Z 2026-12-04 02:23:00 [INFO] backend.services.orchestration_service: orchestration.dialogue_policy_selected conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c policy=PUSH_LIMIT
2026-12-04T02:23:00.251442756Z 2026-12-04 02:23:00 [INFO] backend.services.orchestration_service: orchestration.response_policy_applied conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c source=classifier metadata={"answer_depth": "DEEP_DIVE", "attachment_reason": "NOT_PAPER_TASK", "attachment_task": "NONE", "evidence_mode": "AUTHORITY_REQUIRED", "followup_mode": "OPTIONAL", "learning_mode": "REFERENCE", "learning_technique": "NONE", "legacy_policy": "PUSH_LIMIT", "pedagogical_action": "ANSWER", "structure": "STEP_BY_STEP", "task_intent": "EXPLAIN_TEXT", "tone": "PLAIN", "visual_reason": "KNOWLEDGE_EXPLANATION", "visual_support": "OPTIONAL"}
2026-12-04T02:23:00.251797395Z 2026-12-04 02:23:00 [INFO] services.orchestration.prompting: parts_context.rewrite_gate conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c enabled=True route=ATTACHMENT_DEEP_READ grounded=True allow_ungrounded=False
2026-12-04T02:23:00.938549033Z 2026-12-04 02:23:00 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T02:23:01.375978651Z 2026-12-04 02:23:01 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T02:23:01.395264031Z 2026-12-04 02:23:01 [INFO] services.conversation.parts: parts_context.rewrite_selected route=ATTACHMENT_DEEP_READ metadata={"confidence": "high", "has_act": true, "has_composed_instruction": true, "has_persona": true, "has_recipient": true, "has_structure": true, "has_theme": true, "missing_field_count": 1}
2026-12-04T02:23:01.39562954Z 2026-12-04 02:23:01 [INFO] services.conversation.context: orchestration.long_term_memory_skipped reason=DEEP_READ_TOGGLE memory_reason=SUBSTANTIVE_QUERY
2026-12-04T02:23:01.398101709Z 2026-12-04 02:23:01 [INFO] services.orchestration.prompting: orchestration.context_prepared conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c learner_understanding=unknown retrieved_memory=False tutor_profile=general
2026-12-04T02:23:01.418355072Z 2026-12-04 02:23:01 [INFO] backend.services.orchestration_service: agent_harness.cache_miss conversation_id=f7d299ff-ce96-4aa2-8dc9-e3507aa4892c
2026-12-04T02:23:02.518743291Z 2026-12-04 02:23:02 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T02:23:02.5212544Z 2026-12-04 02:23:02 [INFO] services.query_policy.classifier: orchestration.response_policy_selected metadata={"answer_depth": "SCAFFOLDED", "attachment_reason": "NOT_PAPER_TASK", "attachment_task": "NONE", "evidence_mode": "NONE", "followup_mode": "REQUIRED", "learning_mode": "LEARN", "learning_technique": "NONE", "legacy_policy": "PROBE_UNDERSTANDING", "pedagogical_action": "EXPLAIN_PREREQ", "structure": "STEP_BY_STEP", "task_intent": "EXPLAIN_TEXT", "tone": "TUTORING", "visual_reason": "KNOWLEDGE_EXPLANATION", "visual_support": "OPTIONAL"}
2026-12-04T02:23:02.521278031Z 2026-12-04 02:23:02 [INFO] services.query_policy.policy_backend: policy.shadow_compared gemini_move=LEARN_EXPLAIN_PREREQ jev_move=REFERENCE_ANSWER gemini_depth=SCAFFOLDED jev_depth=DEEP_DIVE agree_mode=False agree_move=False gemini_status=ok jev_status=ok gemini_ms=3291.3 jev_ms=1019.4 gemini_in_budget=False jev_in_budget=True budget_ms=1500 served=jev
2026-12-04T02:23:12.654466667Z 2026-12-04 02:23:12 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T02:23:15.90872812Z 2026-12-04 02:23:15 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T02:23:16.413263447Z 2026-12-04 02:23:16 [INFO] httpx2: HTTP Request: POST https://openrouter.ai/api/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-04T02:29:27.849779589Z 2026-12-04 02:29:27 [INFO] services.prompt_skills: prompt_skill.loaded skill_id=english-tutor
2026-12-04T02:29:27.849997275Z 2026-12-04 02:29:27 [INFO] services.prompt_skills: prompt_skill.loaded skill_id=paper-auto-explain
2026-12-04T02:29:27.850389494Z 2026-12-04 02:29:27 [INFO] services.prompt_skills: prompt_skill.loaded skill_id=research-topic-coach
2026-12-04T02:29:28.659316737Z INFO:     Started server process [46]
2026-12-04T02:29:28.659336557Z INFO:     Waiting for application startup.
2026-12-04T02:29:28.67245239Z 2026-12-04 02:29:28 [INFO] services.memory_diagnostics: memory.snapshot stage=startup pid=46 conversation_id=none request_id=none rss_bytes=153210880 rss_peak_bytes=153210880 cgroup_memory_bytes=209797120 cgroup_peak_bytes=209797120 cgroup_limit_bytes=536870912 cgroup_oom_total=0 cgroup_oom_kill_total=0 attachment_bytes=None worker_returncode=None
2026-12-04T02:29:28.672801149Z 2026-12-04 02:29:28 [INFO] redis_client: Successfully connected to Redis.
2026-12-04T02:29:28.764392731Z 2026-12-04 02:29:28 [INFO] redis_client: system.redis_open_status status=open endpoint=rediss://ace-moray-116600.upstash.io:6379/0
2026-12-04T02:29:28.765862376Z 2026-12-04 02:29:28 [INFO] backend.main: background.worker_task_started name=agent_job_worker
2026-12-04T02:29:28.843794192Z 2026-12-04 02:29:28 [INFO] persistqueue.serializers.pickle: Selected pickle protocol: '4'
2026-12-04T02:29:28.846138998Z 2026-12-04 02:29:28 [INFO] persistqueue: Async queues not available, may need to install aiofiles and aiosqlite: No module named 'aiofiles'
2026-12-04T02:29:28.854068677Z 2026-12-04 02:29:28 [INFO] persistqueue: DBUtils may not be installed, install via 'pip install persist-queue[extra]'
2026-12-04T02:29:28.85630013Z 2026-12-04 02:29:28 [INFO] backend.main: background.worker_task_started name=reflection_loop
2026-12-04T02:29:28.947969374Z INFO:     Application startup complete.
2026-12-04T02:29:28.948309213Z INFO:     Uvicorn running on http://0.0.0.0:10000 (Press CTRL+C to quit)