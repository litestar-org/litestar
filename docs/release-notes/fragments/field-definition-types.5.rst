.. change:: Fix error for DTOs of a model with a ``TypedDict`` or ``NamedTuple`` field
    :type: bugfix

    Fix a DTO failing at startup with ``'NoneType' object is not subscriptable`` for a
    model with a ``TypedDict``, ``NamedTuple``, or subclass of ``dict`` or ``list``
