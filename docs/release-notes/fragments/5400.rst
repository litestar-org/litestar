.. change:: DTO: Apply field filtering to nested models in fixed-length tuples
    :type: bugfix
    :breaking:
    :issue: 3342

    DTOs now filter and rename models nested in fixed-length tuples such as
    ``tuple[Model, int]``, and pass ``Model`` instances to handlers. Returning a tuple whose
    length differs from the annotation now fails with a ``500``.
