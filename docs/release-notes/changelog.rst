:orphan:

3.x Changelog
=============

.. changelog:: 3.0.0
    :date: 2364-01-27

    .. change:: Keep field metadata and defaults out of shared OpenAPI components
        :type: bugfix
        :pr: 5123
        :issue: 5121

        Field-level metadata and defaults are kept at the use site instead of mutating
        shared component schemas. This also applies to enum fields, whose descriptions
        and defaults previously could leak into a shared enum component.
