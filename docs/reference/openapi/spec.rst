spec
====


.. automodule:: litestar.openapi.spec
    :members:
    :exclude-members: OpenAPIFormat, OpenAPIType


.. autoclass:: litestar.openapi.spec.OpenAPIFormat
    :undoc-members:
    :exclude-members: __new__

.. autoclass:: litestar.openapi.spec.OpenAPIType
    :undoc-members:
    :exclude-members: __new__

.. py:data:: SecurityRequirement
    :value: dict[str, list[str]]

    The security schemes required to execute an operation, as a mapping of the name of a scheme declared in
    :class:`~litestar.openapi.spec.Components` to the scopes it requires. All schemes of the mapping must be satisfied.
    In a list of requirements, only one has to be satisfied.
