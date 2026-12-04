{%- set entries = fracm_api[fullname] -%}
{%- set documented = entries | rejectattr("reexport") | list -%}
{%- set reexported = entries | selectattr("reexport") | list -%}
{{ fullname | escape | underline }}

.. meta::
   :description: Reference for {{ fullname }}: every name it exports, with signatures, types and docstrings.

.. automodule:: {{ fullname }}
   :no-members:

.. currentmodule:: {{ fullname }}

{% if documented %}
.. autosummary::
   :nosignatures:
{% for entry in documented %}
   {{ entry.name }}
{%- endfor %}
{% endif %}
{% for title, kind in [("Classes", "class"), ("Exceptions", "exception"), ("Functions", "function"), ("Constants and type aliases", "data")] %}
{%- set group = documented | selectattr("kind", "equalto", kind) | list %}
{%- if group %}

{{ title }}
{{ "-" * (title | length) }}
{% for entry in group %}
{%- if kind == "class" %}

.. autoclass:: {{ entry.name }}
   :members:
   :show-inheritance:
{%- elif kind == "exception" %}

.. autoexception:: {{ entry.name }}
   :members:
   :show-inheritance:
{%- elif kind == "function" %}

.. autofunction:: {{ entry.name }}
{%- else %}

.. autodata:: {{ entry.name }}
{%- if entry.long_value %}
   :no-value:
{%- endif %}
{%- endif %}
{%- endfor %}
{%- endif %}
{%- endfor %}
{% if reexported %}

Re-exported names
-----------------

These names are importable from ``{{ fullname }}`` and documented where they are defined.
{% for entry in reexported %}
* ``{{ entry.name }}``: :py:obj:`{{ entry.owner }}`
{%- endfor %}
{% endif %}
