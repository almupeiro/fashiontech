-- One row per article, with the columns the rest of the project needs.
-- Dates are converted to UTC so the week does not depend on the machine's time zone.

with source as (
    select * from {{ source('raw', 'articles') }}
)

select
    article_id,
    source,
    title,
    link,
    summary,
    published_at at time zone 'UTC'                         as published_at_utc,
    cast(date_trunc('week', published_at at time zone 'UTC') as date) as published_week,
    last_seen_at at time zone 'UTC'                         as last_seen_at_utc
from source
