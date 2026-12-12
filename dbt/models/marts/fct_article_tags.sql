-- One row per article and tag (brand, garment, colour or material).
-- Turns the list columns into rows, so "count articles per brand" is a plain GROUP BY.

with articles as (
    select * from {{ ref('fct_articles') }}
),

unpivoted as (
    select article_id, 'brand'    as tag_type, unnest(brands)    as tag_value from articles
    union all
    select article_id, 'garment'  as tag_type, unnest(garments)  as tag_value from articles
    union all
    select article_id, 'colour'   as tag_type, unnest(colours)   as tag_value from articles
    union all
    select article_id, 'material' as tag_type, unnest(materials) as tag_value from articles
),

keyed as (
    select
        article_id,
        tag_type,
        tag_value,
        lower(trim(tag_value)) as tag_key   -- groups "Nike" and "NIKE" together
    from unpivoted
    where trim(tag_value) <> ''
)

select
    k.article_id || '|' || k.tag_type || '|' || k.tag_key as article_tag_id,
    k.article_id,
    k.tag_type,
    k.tag_key,
    k.tag_value,
    a.source,
    a.published_at_utc,
    a.published_week,
    a.is_fashion,
    a.news_type,
    a.region
from keyed as k
inner join articles as a
    on k.article_id = a.article_id
