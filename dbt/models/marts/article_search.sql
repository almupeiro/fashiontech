-- Text to search, one row per tagged article. The post-hook builds a BM25 full-text index
-- over title and summary_en, so the index is rebuilt every time the data is rebuilt.
-- The index lives in the schema fts_marts_article_search (created by DuckDB's fts extension).

{{ config(
    post_hook="pragma create_fts_index('{{ this }}', 'article_id', 'title', 'summary_en', overwrite=1)"
) }}

select
    article_id,
    source,
    published_week,
    is_fashion,
    news_type,
    title,
    summary_en,
    link
from {{ ref('fct_articles') }}
