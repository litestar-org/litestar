.. change:: OpenAPI: Fix crashes of ``Final`` fields in DTOs
    :type: bugfix

    Fix the OpenAPI schema generation raising an exception when creating a schema for a
    handler with a DTO of a model that has field marked as ``Final``
