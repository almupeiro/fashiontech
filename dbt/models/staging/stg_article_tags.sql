-- One row per tagged article, only tags made with the current schema version.
-- Older rows are left out because they lack fields (v1 has no is_fashion).

with source as (
    select * from {{ source('tagging', 'article_tags') }}
)

select
    article_id,
    is_fashion,
    news_type,
    brands,
    garments,
    colours,
    materials,
    region,
    summary_en,
    model         as tag_model,
    schema_version,
    cost_usd,
    tagged_at
from source
where schema_version = {{ var('tag_schema_version') }}
