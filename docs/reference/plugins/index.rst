=======
plugins
=======

.. automodule:: litestar.plugins
    :members:
    :exclude-members: TypePlugin, PluginRegistry

.. autoclass:: litestar.plugins.PluginRegistry
    :exclude-members: __init__, get, get_configurable

    .. py:method:: get(type_)

        Return the registered plugin of ``type_``, a plugin class or the name of one. Raises a :exc:`KeyError` if there
        is none.

.. py:data:: PluginProtocol
    :value: CLIPlugin | InitPluginProtocol | OpenAPISchemaPlugin | ReceiveRoutePlugin | SerializationPlugin | DIPlugin

    The plugins that can be passed to the ``plugins`` parameter of :class:`~litestar.app.Litestar`.

.. toctree::
    :maxdepth: 1
    :hidden:

    attrs
    flash_messages
    htmx
    jinja
    mako
    minijinja
    opentelemetry
    problem_details
    prometheus
    pydantic
