-- One row per tagged article: the article plus its tags.
-- Non-fashion articles stay here with is_fashion = false; downstream models filter them.

select
    a.article_id,
    a.source,
    a.title,
    a.link,
    a.published_at_utc,
    a.published_week,
    t.is_fashion,
    t.news_type,
    t.region,
    t.summary_en,
    t.brands,
    t.garments,
    t.colours,
    t.materials
from {{ ref('stg_articles') }} as a
inner join {{ ref('stg_article_tags') }} as t
    on a.article_id = t.article_id
