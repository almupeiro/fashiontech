-- One row per week, brand and news type, fashion articles only.
-- This is the table the agent and the weekly brief read first.

with brand_tags as (
    select *
    from {{ ref('fct_article_tags') }}
    where tag_type = 'brand'
      and is_fashion
),

-- Display name: the spelling the model used most often for each brand, over all weeks,
-- so a brand is written the same way every week. Ties go to the alphabetically first.
display_names as (
    select tag_key, tag_value as brand
    from (
        select
            tag_key,
            tag_value,
            row_number() over (
                partition by tag_key
                order by count(*) desc, tag_value
            ) as rn
        from brand_tags
        group by tag_key, tag_value
    )
    where rn = 1
)

select
    b.published_week || '|' || b.tag_key || '|' || b.news_type as weekly_brand_id,
    b.published_week,
    b.tag_key                                  as brand_key,
    d.brand,
    b.news_type,
    count(distinct b.article_id)               as article_count,
    count(distinct b.source)                   as source_count,
    list(distinct b.source order by b.source)  as sources,
    list(distinct b.article_id)                as article_ids
from brand_tags as b
inner join display_names as d
    on b.tag_key = d.tag_key
group by b.published_week, b.tag_key, d.brand, b.news_type
