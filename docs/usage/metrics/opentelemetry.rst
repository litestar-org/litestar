OpenTelemetry
=============

Litestar includes optional OpenTelemetry instrumentation that is exported from ``litestar.plugins.opentelemetry``. To use
this package, you should first install the required dependencies:

.. code-block:: bash
    :caption: as separate package

    pip install opentelemetry-instrumentation-asgi


.. code-block:: bash
    :caption: as a Litestar extra

    pip install 'litestar[opentelemetry]'

Once these requirements are satisfied, you can instrument your Litestar application by creating an instance
of :class:`OpenTelemetryConfig <litestar.plugins.opentelemetry.OpenTelemetryConfig>` and passing the middleware it creates to
the Litestar constructor:

.. code-block:: python

   from litestar import Litestar
   from litestar.plugins.opentelemetry import OpenTelemetryConfig, OpenTelemetryPlugin

   open_telemetry_config = OpenTelemetryConfig()

   app = Litestar(plugins=[OpenTelemetryPlugin(open_telemetry_config)])

The above example will work out of the box if you configure a global ``tracer_provider`` and/or ``meter_provider`` and an
exporter to use these (see the
`OpenTelemetry Exporter docs <https://opentelemetry.io/docs/instrumentation/python/exporters/>`_ for further details).

You can also pass configuration to the ``OpenTelemetryConfig`` telling it which providers to use. Consult
:class:`reference docs <litestar.plugins.opentelemetry.OpenTelemetryConfig>` regarding the configuration options you can use.

Complete example
----------------

The following application sets up its own ``TracerProvider`` and passes it to the ``OpenTelemetryConfig``. It exports
spans with the SDK's ``ConsoleSpanExporter``, which prints them to standard output, so no collector is needed to try it
out:

.. literalinclude:: /examples/plugins/opentelemetry/using_console_exporter.py
    :language: python
    :caption: Exporting traces to the console

The example uses the OpenTelemetry SDK, which the ``litestar[opentelemetry]`` extra includes; otherwise install it with
``pip install opentelemetry-sdk``. Save the example as ``app.py``, run the application and send a request to it; the
spans created for that request are printed to the terminal the application is running in:

.. code-block:: bash

    litestar run
    curl http://127.0.0.1:8000/

To send the spans to a collector instead, replace the ``ConsoleSpanExporter`` with the exporter of your backend, and
the ``SimpleSpanProcessor`` with a ``BatchSpanProcessor``, which exports spans in batches from a background thread
instead of once per span.

.. admonition:: Running with multiple workers
    :class: note

    Every worker process exports the spans of the requests it handles. Workers started with ``litestar run --wc`` each
    import the application themselves, so a provider that is set up at module level, as in the example above, is
    created once per worker, each with its own span processor and exporter.

    With a server that forks its workers after loading the application, each worker inherits a copy of the provider
    that was set up before the fork. The SDK's ``BatchSpanProcessor`` restarts its export thread in a forked process;
    whether an exporter can be used across a fork depends on the exporter, see
    `Working with fork process models <https://opentelemetry-python.readthedocs.io/en/latest/examples/fork-process-model/README.html>`_.
