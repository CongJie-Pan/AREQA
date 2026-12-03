-- Persist PDF圖文精讀 step summaries on assistant messages.
-- Holds action codes, page numbers, counts and durations only; never page text,
-- notes or images. Clients that predate this column keep syncing without it.
alter table public.messages
  add column if not exists activity jsonb;

alter table public.messages
  drop constraint if exists messages_activity_is_bounded_array;

alter table public.messages
  add constraint messages_activity_is_bounded_array
  check (activity is null
         or (jsonb_typeof(activity) = 'array' and jsonb_array_length(activity) <= 24));

-- Verify:
--   select column_name, data_type from information_schema.columns
--    where table_schema = 'public' and table_name = 'messages' and column_name = 'activity';
--   select conname from pg_constraint where conname = 'messages_activity_is_bounded_array';
-- Rollback (column data is lost; syncService falls back automatically):
--   alter table public.messages drop constraint if exists messages_activity_is_bounded_array;
--   alter table public.messages drop column if exists activity;
