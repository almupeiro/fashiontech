-- Reconciliation test: the weekly summary must not lose or invent brand mentions.
-- Total article_count must equal the number of (fashion article, brand) pairs in fct_article_tags.
-- A dbt test fails when it returns rows, so this returns a row only when the totals differ.

with summary as (
    select coalesce(sum(article_count), 0) as total
    from {{ ref('weekly_brand_summary') }}
),

detail as (
    select count(*) as total
    from {{ ref('fct_article_tags') }}
    where tag_type = 'brand'
      and is_fashion
)

select summary.total as summary_total, detail.total as detail_total
from summary, detail
where summary.total <> detail.total
