Prometheus
==========

Litestar includes optional Prometheus exporter that is exported from ``litestar.plugins.prometheus``. To use
this package, you should first install the required dependencies:

.. code-block:: bash
    :caption: as separate package

    pip install prometheus-client


.. code-block:: bash
    :caption: as a Litestar extra

    pip install 'litestar[prometheus]'

Once these requirements are satisfied, you can instrument your Litestar application:

.. literalinclude:: /examples/plugins/prometheus/using_prometheus_exporter.py
    :language: python
    :caption: Using the Prometheus Exporter

The metrics are served at ``/metrics``:

- ``litestar_requests_total``: Number of requests
- ``litestar_requests_error_total``: Number of requests with a status code of 500 or above
- ``litestar_request_duration_seconds``: Histogram of the request durations
- ``litestar_requests_in_progress``: Number of requests being processed

They are labeled with the path of the route handler, e.g. ``/users/{user_id}``, instead of the path of the request. This
keeps the number of time series low, and can be turned off with ``group_path=False``.

.. important::
    Anyone who can reach the application can read the metrics. To restrict access, set ``guards`` on a subclass of
    :class:`PrometheusController <litestar.plugins.prometheus.PrometheusController>`.

You can also customize the configuration:

.. literalinclude:: /examples/plugins/prometheus/using_prometheus_exporter_with_extra_configs.py
    :language: python
    :caption: Configuring the Prometheus Exporter

.. admonition:: Running with multiple workers
    :class: note

    Every worker process collects its own metrics, so ``/metrics`` only returns those of the worker that handled the
    request. To combine the metrics of all workers, set the ``PROMETHEUS_MULTIPROC_DIR`` environment variable to an
    existing directory, which has to be emptied before every start of the server, see
    `Multiprocess mode <https://prometheus.github.io/client_python/multiprocess/>`_.
