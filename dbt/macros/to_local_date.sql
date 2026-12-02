{# Calendar date in the company reporting timezone. Raw timestamps are UTC (anomaly E4). #}
{% macro to_local_date(ts) -%}
    date({{ ts }}, '{{ var("reporting_timezone") }}')
{%- endmacro %}
