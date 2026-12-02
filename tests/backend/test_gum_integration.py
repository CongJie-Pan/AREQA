import pytest
import asyncio
import json
import logging
from unittest.mock import patch, MagicMock, AsyncMock
from datetime import datetime

from services.memory.gum.runtime import (
    batch_process_observations,
    get_gum_instance,
    stop_gum_instance,
    push_observation,
    push_reflection_observation,
    get_all_memory,
    TextObserver,
)
import services.memory.gum.runtime

# STITCH imports
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import insert, select
from gum.models import Base, Proposition, create_fts_table, create_observations_fts
from gum.gum import gum

# Mock proposition class
class MockProposition:
    def __init__(self, id, text, confidence, context_scope=None, event_types=None, target=None, functional_type_seeds=None):
        self.id = id
        self.text = text
        self.confidence = confidence
        self.updated_at = datetime.now()
        self.context_scope = context_scope
        self.event_types = event_types
        self.target = target
        self.functional_type_seeds = functional_type_seeds

@pytest.fixture
def mock_gum_instance():
    instance = MagicMock()
    instance.recent = AsyncMock(return_value=[
        MockProposition(1, "test user likes apples", 0.9, context_scope="Fruit", event_types='["like"]', target="apple", functional_type_seeds='["food"]'),
        MockProposition(2, "test user hates oranges", 0.8),
    ])
    
    mock_response = MagicMock()
    mock_response.choices = [
        MagicMock(message=MagicMock(content='{"suggestions": ["test suggestion 1", "test suggestion 2"]}'))
    ]
    instance.client.chat.completions.create = AsyncMock(return_value=mock_response)
    
    instance.connect_db = AsyncMock()
    instance.start_update_loop = MagicMock()
    instance.stop_update_loop = AsyncMock()
    
    instance.batcher = MagicMock()
    instance.batcher.start = AsyncMock()
    instance.batcher.stop = AsyncMock()
    return instance

@pytest.mark.asyncio
async def test_get_and_stop_gum_instance():
    services.memory.gum.runtime.gum_instances.clear()
    services.memory.gum.runtime.text_observers.clear()
    services.memory.gum.runtime.obs_worker = None

    with patch("services.memory.gum.runtime.gum") as mock_gum:
        mock_instance = MagicMock()
        mock_instance.connect_db = AsyncMock()
        mock_instance.stop_update_loop = AsyncMock()
        mock_instance.start_update_loop = MagicMock()
        mock_instance.batcher = MagicMock()
        mock_instance.batcher.start = AsyncMock()
        mock_instance.batcher.stop = AsyncMock()
        mock_gum.return_value = mock_instance

        instance, observer = await get_gum_instance("test_user")

        assert instance is mock_instance
        assert observer is not None
        assert mock_gum.call_args.args[2] is observer
        assert mock_instance.observer is observer
        mock_instance.connect_db.assert_called_once()
        mock_instance.start_update_loop.assert_called_once()

        await stop_gum_instance()
        mock_instance.stop_update_loop.assert_called_once()

@pytest.mark.asyncio
async def test_get_gum_instance_uses_database_url_when_configured():
    services.memory.gum.runtime.gum_instances.clear()
    services.memory.gum.runtime.text_observers.clear()
    services.memory.gum.runtime.obs_worker = None

    with patch.dict("os.environ", {"DATABASE_URL": "postgresql://user:pass@example.com:5432/postgres"}), \
         patch("services.memory.gum.runtime.gum") as mock_gum:
        mock_instance = MagicMock()
        mock_instance.connect_db = AsyncMock()
        mock_instance.stop_update_loop = AsyncMock()
        mock_instance.start_update_loop = MagicMock()
        mock_instance.batcher = MagicMock()
        mock_instance.batcher.start = AsyncMock()
        mock_instance.batcher.stop = AsyncMock()
        mock_gum.return_value = mock_instance

        await get_gum_instance("test_user")

        assert mock_gum.call_args.kwargs["db_name"] == "postgresql://user:pass@example.com:5432/postgres"

        await stop_gum_instance()

@pytest.mark.asyncio
async def test_push_observation():
    mock_gum = MagicMock()
    mock_gum.query = AsyncMock(return_value=[])
    mock_obs = AsyncMock()

    with patch("services.memory.gum.runtime.get_gum_instance", new_callable=AsyncMock) as mock_get_gum, \
         patch("services.memory.gum.runtime.run_compaction", new_callable=AsyncMock), \
         patch("services.memory.gum.runtime.run_reflection", new_callable=AsyncMock):
        mock_get_gum.return_value = (mock_gum, mock_obs)
        services.memory.gum.runtime.obs_worker = None

        await push_observation("test_user", "test observation text")

        mock_gum.query.assert_called_once_with("test observation text", user_id="test_user", limit=20)
        mock_obs.push_text.assert_called_once_with("test observation text", user_id="test_user")

@pytest.mark.asyncio
async def test_push_reflection_observation_uses_non_working_memory_path():
    mock_gum = MagicMock()
    mock_obs = AsyncMock()

    with patch("services.memory.gum.runtime.get_gum_instance", new_callable=AsyncMock) as mock_get_gum,          patch("services.memory.gum.runtime.batch_process_observations", new_callable=AsyncMock) as mock_batch:
        mock_get_gum.return_value = (mock_gum, mock_obs)
        services.memory.gum.runtime.obs_worker = None

        await push_reflection_observation("test_user", "reflection text")

    mock_batch.assert_awaited_once_with(
        "test_user",
        ["reflection text"],
        sync_to_working_memory=False,
        conversation_id="",
    )

@pytest.mark.asyncio
async def test_batch_process_observations_skips_working_memory_sync_when_disabled():
    class FakeGate:
        should_prompt = True
        proposition = "User reviewed the lesson"

    class FakeStore:
        def __init__(self):
            self.append_learning_observation = AsyncMock()

    fake_store = FakeStore()
    mock_gum = MagicMock()
    mock_gum.query = AsyncMock(return_value=[])
    mock_obs = AsyncMock()

    with patch("services.memory.gum.runtime.get_gum_instance", new_callable=AsyncMock) as mock_get_gum, \
         patch("services.memory.gum.runtime.run_compaction", new_callable=AsyncMock), \
         patch("services.memory.gum.runtime.run_reflection", new_callable=AsyncMock), \
         patch("services.memory.store.service.get_global_store", return_value=fake_store), \
         patch("services.memory.gate.classify_learning_observation", return_value=FakeGate()):
        mock_get_gum.return_value = (mock_gum, mock_obs)
        services.memory.gum.runtime.obs_worker = None

        await batch_process_observations(
            "test_user",
            ["User asked: I was stuck on classical Chinese"],
            sync_to_working_memory=False,
        )

    fake_store.append_learning_observation.assert_not_awaited()

@pytest.mark.asyncio
async def test_get_all_memory_with_stitch_tags(mock_gum_instance):
    with patch("services.memory.gum.runtime.get_gum_instance", new_callable=AsyncMock) as mock_get_gum:
        mock_get_gum.return_value = (mock_gum_instance, AsyncMock())
        memories = await get_all_memory("test_user")
    
    assert len(memories) == 2
    
    # Check the first memory with STITCH tags
    m1 = memories[0]
    assert m1["id"] == "1"
    assert m1["text"] == "test user likes apples"
    assert m1["context_scope"] == "Fruit"
    assert m1["event_types"] == ["like"]
    assert m1["target"] == "apple"
    assert m1["functional_type_seeds"] == ["food"]
    
    # Check the second memory without STITCH tags
    m2 = memories[1]
    assert m2["id"] == "2"
    assert m2["text"] == "test user hates oranges"
    assert m2["context_scope"] is None
    assert m2["event_types"] == []
    assert m2["target"] is None
    assert m2["functional_type_seeds"] == []


@pytest.mark.asyncio
async def test_user_scoped_gum_reads_forward_user_id():
    mock_gum = MagicMock()
    mock_gum.recent = AsyncMock(return_value=[])
    mock_gum.query = AsyncMock(return_value=[])

    with patch("services.memory.gum.runtime.get_gum_instance", new_callable=AsyncMock) as mock_get_gum:
        mock_get_gum.return_value = (mock_gum, AsyncMock())
        await get_all_memory("user-a")
        await services.memory.gum.runtime.query_memory_for_context(
            "判詞", user_id="user-a"
        )

    mock_gum.recent.assert_awaited_once_with(user_id="user-a", limit=100)
    mock_gum.query.assert_awaited_once_with("判詞", user_id="user-a", limit=8)
        
@pytest.mark.asyncio
async def test_push_observation_with_evolution():
    # Test pushing when gum_instance is present and has neighbors
    mock_gum = MagicMock()
    mock_gum.query = AsyncMock(return_value=[
        (MockProposition(1, "User hates apples", 0.9), 1.0)
    ])
    
    # Mock the LLM decision to supersede ID 1
    mock_response = MagicMock()
    mock_response.choices = [
        MagicMock(message=MagicMock(content='{"should_evolve": true, "actions": ["prune"], "target_ids": [1], "importance_score": 8}'))
    ]
    mock_gum.client.chat.completions.create = AsyncMock(return_value=mock_response)
    mock_gum.update_status = AsyncMock()
    
    mock_text_observer = AsyncMock()
    with patch("services.memory.gum.runtime.get_gum_instance", new_callable=AsyncMock) as mock_get_gum, \
         patch("services.memory.gum.runtime.run_compaction", new_callable=AsyncMock), \
         patch("services.memory.gum.runtime.run_reflection", new_callable=AsyncMock):
        mock_get_gum.return_value = (mock_gum, mock_text_observer)
        services.memory.gum.runtime.obs_worker = None

        await push_observation("test_user", "User loves apples now")

        mock_gum.query.assert_called_once_with("User loves apples now", user_id="test_user", limit=20)
        # Should call LLM for evolution
        mock_gum.client.chat.completions.create.assert_called_once()
        assert mock_gum.client.chat.completions.create.call_args.kwargs["max_tokens"] == 500
        # Should update status of ID 1 to superseded
        mock_gum.update_status.assert_called_once_with(1, "superseded")
        # Should push the new text
        mock_text_observer.push_text.assert_called_once_with("User loves apples now", user_id="test_user")

@pytest.mark.asyncio
async def test_push_observation_with_evolution_no_prune():
    # Test pushing when gum_instance has neighbors but new topic is unrelated
    mock_gum = MagicMock()
    mock_gum.query = AsyncMock(return_value=[
        (MockProposition(1, "User loves apples", 0.9), 1.0)
    ])
    
    # Mock the LLM decision to NOT supersede (different topic)
    mock_response = MagicMock()
    mock_response.choices = [
        MagicMock(message=MagicMock(content='{"should_evolve": false, "actions": [], "target_ids": [], "importance_score": 4}'))
    ]
    mock_gum.client.chat.completions.create = AsyncMock(return_value=mock_response)
    mock_gum.update_status = AsyncMock()
    
    mock_text_observer = AsyncMock()
    with patch("services.memory.gum.runtime.get_gum_instance", new_callable=AsyncMock) as mock_get_gum, \
         patch("services.memory.gum.runtime.run_compaction", new_callable=AsyncMock), \
         patch("services.memory.gum.runtime.run_reflection", new_callable=AsyncMock):
        mock_get_gum.return_value = (mock_gum, mock_text_observer)
        services.memory.gum.runtime.obs_worker = None

        await push_observation("test_user", "User asks about the weather")

        mock_gum.query.assert_called_once_with("User asks about the weather", user_id="test_user", limit=20)
        # Should call LLM for evolution
        mock_gum.client.chat.completions.create.assert_called_once()
        assert mock_gum.client.chat.completions.create.call_args.kwargs["max_tokens"] == 500
        # Should NOT update status since should_evolve is false
        mock_gum.update_status.assert_not_called()
        # Should push the new text
        mock_text_observer.push_text.assert_called_once_with("User asks about the weather", user_id="test_user")

@pytest.mark.asyncio
async def test_get_all_memory(mock_gum_instance):
    with patch("services.memory.gum.runtime.get_gum_instance", new_callable=AsyncMock) as mock_get_gum:
        mock_get_gum.return_value = (mock_gum_instance, AsyncMock())
        memory = await get_all_memory("test_user")
    
    assert len(memory) == 2
    assert memory[0]["id"] == "1"
    assert memory[0]["text"] == "test user likes apples"
    assert memory[0]["confidence"] == 0.9
    assert "updated_at" in memory[0]
    mock_gum_instance.recent.assert_called_once_with(user_id="test_user", limit=100)
    
@pytest.mark.asyncio
async def test_get_all_memory_no_instance():
    with patch("services.memory.gum.runtime.get_gum_instance", new_callable=AsyncMock) as mock_get_gum:
        mock_get_gum.return_value = (None, None)
        memory = await get_all_memory("test_user")
    assert memory == []

@pytest.mark.asyncio
async def test_run_compaction_skips_unavailable_direct_cold_write_path():
    class FakeStore:
        budget_limit = 10

        async def get_hot_memory(self, user_id):
            return {
                "obs_1": {
                    "text": "Student struggled with classical Chinese yesterday.",
                    "confidence": 8.0,
                    "decay": 5.0,
                    "timestamp": 0,
                }
            }

    class FakeColdRetriever:
        def __init__(self, *args, **kwargs):
            pass

    with patch("services.memory.store.service.get_global_store", return_value=FakeStore()), \
         patch("services.memory.gum.runtime.get_gum_instance", new_callable=AsyncMock) as mock_get_gum, \
         patch("services.memory.cold.ColdMemoryRetriever", FakeColdRetriever):
        mock_get_gum.return_value = (MagicMock(), None)
        await services.memory.gum.runtime.run_compaction("test_user")

# --- STITCH Contextual Intent Filtering Integration Tests ---

@pytest_asyncio.fixture
async def real_gum_instance():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(create_fts_table)
        await conn.run_sync(create_observations_fts)
    
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    
    # Initialize Gum with this engine
    gum_instance = gum(user_name="test_user", model="test_model")
    gum_instance.engine = engine
    gum_instance.Session = session_maker
    
    yield gum_instance
    
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()

@pytest.mark.asyncio
async def test_query_with_stitch_intent(real_gum_instance):
    async with real_gum_instance._session() as session:
        await session.execute(
            insert(Proposition).values(
                text="User is learning Python.", reasoning="test", status="active",
                context_scope="Python Programming", target="Python",
                revision_group="test"
            )
        )
        await session.commit()

    with patch.object(real_gum_instance.client.chat.completions, 'create', new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = MagicMock(
            choices=[MagicMock(message=MagicMock(content=json.dumps({
                "selected_context_scopes": ["Python Programming"],
                "selected_event_types": [],
                "selected_targets": ["Python"],
                "selected_functional_type_seeds": []
            })))]
        )
        
        results = await real_gum_instance.query("tell me about python")
        assert len(results) == 1
        mock_llm.assert_called_once()
        assert results[0][0].context_scope == "Python Programming"

@pytest.mark.asyncio
async def test_query_intent_cache_hit(real_gum_instance):
    async with real_gum_instance._session() as session:
        await session.execute(
            insert(Proposition).values(
                text="User is learning Python.", reasoning="test", status="active",
                context_scope="Python Programming", target="Python",
                revision_group="test"
            )
        )
        await session.commit()

    with patch.object(real_gum_instance.client.chat.completions, 'create', new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = MagicMock(
            choices=[MagicMock(message=MagicMock(content=json.dumps({
                "selected_context_scopes": ["Python Programming"],
                "selected_event_types": [],
                "selected_targets": ["Python"],
                "selected_functional_type_seeds": []
            })))]
        )
        
        await real_gum_instance.query("tell me about python")
        await real_gum_instance.query("tell me about python") # exactly same query
        
        assert mock_llm.call_count == 1

@pytest.mark.asyncio
async def test_query_intent_cache_miss_on_different_query(real_gum_instance):
    async with real_gum_instance._session() as session:
        await session.execute(
            insert(Proposition).values(
                text="User is learning Python.", reasoning="test", status="active",
                context_scope="Python Programming", target="Python",
                revision_group="test"
            )
        )
        await session.commit()

    with patch.object(real_gum_instance.client.chat.completions, 'create', new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = MagicMock(
            choices=[MagicMock(message=MagicMock(content=json.dumps({
                "selected_context_scopes": ["Python Programming"],
                "selected_event_types": [],
                "selected_targets": ["Python"],
                "selected_functional_type_seeds": []
            })))]
        )
        
        await real_gum_instance.query("query 1")
        await real_gum_instance.query("query 2")
        
        assert mock_llm.call_count == 2

@pytest.mark.asyncio
async def test_query_no_labels_in_db_skips_intent(real_gum_instance):
    async with real_gum_instance._session() as session:
        await session.execute(
            insert(Proposition).values(
                text="hello! Just a text without labels.", reasoning="test", status="active",
                revision_group="test"
            )
        )
        await session.commit()

    with patch.object(real_gum_instance.client.chat.completions, 'create', new_callable=AsyncMock) as mock_llm:
        results = await real_gum_instance.query("hello")
        assert len(results) == 1
        mock_llm.assert_not_called()

@pytest.mark.asyncio
async def test_query_stitch_fallback_empty_db(real_gum_instance):
    with patch.object(real_gum_instance.client.chat.completions, 'create', new_callable=AsyncMock) as mock_llm:
        results = await real_gum_instance.query("hello")
        assert len(results) == 0
        mock_llm.assert_not_called()

@pytest.mark.asyncio
async def test_push_observation_stitch_metadata_preserved(real_gum_instance):
    mock_llm_propose = MagicMock(
        choices=[MagicMock(message=MagicMock(content=json.dumps({
            "propositions": [
                {
                    "proposition": "User is testing STITCH.",
                    "reasoning": "Because they wrote a test.",
                    "context_scope": "Testing",
                    "event_types": ["Validation"],
                    "target": "STITCH",
                    "functional_type_seeds": ["Testing action"],
                    "confidence": 9,
                    "decay": 5
                }
            ]
        })))]
    )
    
    real_gum_instance._filter_propositions = AsyncMock(return_value=([], [], []))
    
    with patch.object(real_gum_instance.client.chat.completions, 'create', new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = mock_llm_propose
        
        batch = [{
            "observer_name": "TestObserver",
            "content": "I am writing a test for STITCH",
            "content_type": "input_text"
        }]
        
        await real_gum_instance._process_batch(batch)

        assert mock_llm.call_args.kwargs["max_tokens"] == 1200
        
        async with real_gum_instance._session() as session:
            result = await session.execute(select(Proposition))
            prop = result.scalars().first()
            
            assert prop is not None
            assert prop.text == "User is testing STITCH."
            assert prop.context_scope == "Testing"
            assert prop.target == "STITCH"
            assert "Validation" in prop.event_types
            assert "Testing action" in prop.functional_type_seeds


@pytest.mark.asyncio
async def test_process_batch_drops_non_retryable_provider_errors(real_gum_instance):
    class FakeProviderError(Exception):
        status_code = 402

    real_gum_instance._generate_and_search = AsyncMock(
        side_effect=FakeProviderError("This request requires more credits")
    )
    real_gum_instance.batcher = MagicMock()

    await real_gum_instance._process_batch([
        {
            "observer_name": "TestObserver",
            "content": "User asked a question",
            "content_type": "input_text",
            "user_id": "user_123",
        }
    ])

    real_gum_instance.batcher.push.assert_not_called()


@pytest.mark.asyncio
async def test_process_batch_requeues_retryable_errors_with_user_id(real_gum_instance):
    real_gum_instance._generate_and_search = AsyncMock(side_effect=RuntimeError("temporary database outage"))
    real_gum_instance.batcher = MagicMock()

    await real_gum_instance._process_batch([
        {
            "observer_name": "TestObserver",
            "content": "User asked a question",
            "content_type": "input_text",
            "user_id": "user_123",
        }
    ])

    real_gum_instance.batcher.push.assert_called_once_with(
        "TestObserver",
        "User asked a question",
        "input_text",
        user_id="user_123",
    )


@pytest.mark.asyncio
async def test_long_stitch_labels_are_clipped_to_column_width(real_gum_instance):
    """An LLM-written target overflowed varchar(255) and dropped the batch (2026-12-01 regression)."""
    long_label = "國立臺灣師範大學碩士研究生" * 40
    mock_llm_propose = MagicMock(
        choices=[MagicMock(message=MagicMock(content=json.dumps({
            "propositions": [
                {
                    "proposition": "User is a graduate student.",
                    "reasoning": "They said so.",
                    "context_scope": long_label,
                    "target": long_label,
                    "confidence": 8,
                    "decay": 5,
                }
            ]
        })))]
    )
    real_gum_instance._filter_propositions = AsyncMock(return_value=([], [], []))

    with patch.object(real_gum_instance.client.chat.completions, 'create', new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = mock_llm_propose
        await real_gum_instance._process_batch([
            {"observer_name": "TestObserver", "content": "intro", "content_type": "input_text"}
        ])

    async with real_gum_instance._session() as session:
        prop = (await session.execute(select(Proposition))).scalars().first()

    assert prop is not None
    assert len(prop.target) == 255 and long_label.startswith(prop.target)
    assert len(prop.context_scope) == 255


@pytest.mark.asyncio
async def test_process_batch_error_logs_exclude_user_content(real_gum_instance, caplog):
    caplog.set_level(logging.ERROR)
    real_gum_instance._generate_and_search = AsyncMock(
        side_effect=RuntimeError("[parameters: ('PRIVATE-PARAMETER',)]")
    )
    real_gum_instance.batcher = MagicMock()

    await real_gum_instance._process_batch([
        {
            "observer_name": "TestObserver",
            "content": "PRIVATE-USER-MESSAGE",
            "content_type": "input_text",
            "user_id": "user_123",
        }
    ])

    assert "RuntimeError" in caplog.text
    assert "PRIVATE-USER-MESSAGE" not in caplog.text
    assert "PRIVATE-PARAMETER" not in caplog.text
