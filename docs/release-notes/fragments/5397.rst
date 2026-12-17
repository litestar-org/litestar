.. change:: DTO: Fix slow startup for self-referential and deeply nested models
    :type: bugfix
    :issue: 4235

    Fix slow startup and high memory use for DTOs of self-referential or deeply nested
    models. A custom ``attribute_accessor`` now reads a nested model once instead of once
    per field.
