-- An alias must be lowercase and must not point to another alias (they are applied once),
-- and no alias may be left as a brand of its own. Returns the rows that break this.

select alias_key, 'not lowercase and trimmed' as problem
from {{ ref('brand_aliases') }}
where alias_key <> lower(trim(alias_key))

union all

select a.alias_key, 'points to another alias'
from {{ ref('brand_aliases') }} as a
inner join {{ ref('brand_aliases') }} as b
    on lower(a.brand) = b.alias_key

union all

select distinct t.tag_key, 'alias still counted on its own'
from {{ ref('fct_article_tags') }} as t
inner join {{ ref('brand_aliases') }} as a
    on t.tag_key = a.alias_key
where t.tag_type = 'brand'
