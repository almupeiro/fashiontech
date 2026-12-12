{#
  By default dbt names custom schemas "<profile schema>_<custom>" (analytics_staging).
  We want plain "staging" and "marts", so use the custom name as is when there is one.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
