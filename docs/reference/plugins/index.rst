=======
plugins
=======

.. automodule:: litestar.plugins
    :members:
    :exclude-members: TypePlugin, PluginRegistry

.. autoclass:: litestar.plugins.PluginRegistry
    :exclude-members: __init__, get_configurable

.. autodata:: litestar.plugins.PluginProtocol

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
