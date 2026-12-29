===============
Getting Started
===============

Installation
------------

.. code-block:: shell

   pip install 'litestar[standard]'

.. tip:: ``litestar[standard]`` includes commonly used extras like CLI, ``uvicorn`` and ``jinja2`` (for templating).
    To install Litestar without them, use ``pip install litestar``.

.. dropdown:: Extras
    :icon: star

    `Pydantic <https://docs.pydantic.dev/latest/>`_
        :code:`pip install 'litestar[pydantic]'`

    `Attrs <https://www.attrs.org>`_
        :code:`pip install 'litestar[attrs]'`

    `annotated-types <https://github.com/annotated-types/annotated-types>`_
        :code:`pip install 'litestar[annotated-types]'`

    :doc:`Testing </usage/testing>`
        :code:`pip install 'litestar[testing]'`

    :ref:`Brotli Compression Middleware <usage/middleware/builtin-middleware:brotli>`
        :code:`pip install 'litestar[brotli]'`

    :ref:`Zstd Compression Middleware <usage/middleware/builtin-middleware:zstd>`
        :code:`pip install 'litestar[zstd]'`

    :ref:`Cookie Based Sessions <usage/middleware/builtin-middleware:client-side sessions>`
        :code:`pip install 'litestar[cryptography]'`

    :doc:`JWT </usage/security/jwt>`
        :code:`pip install 'litestar[jwt]'`

    :doc:`RedisStore </usage/stores>`
        :code:`pip install 'litestar[redis]'`

    :doc:`ValkeyStore </usage/stores>`
        :code:`pip install 'litestar[valkey]'`

    :doc:`Prometheus Instrumentation </usage/metrics/prometheus>`
        :code:`pip install 'litestar[prometheus]'`

    :doc:`OpenTelemetry Instrumentation </usage/metrics/opentelemetry>`
        :code:`pip install 'litestar[opentelemetry]'`

    :doc:`SQLAlchemy </usage/databases/sqlalchemy/index>` (via `Advanced-Alchemy <https://advanced-alchemy.litestar.dev/latest/>`_)
        :code:`pip install 'litestar[sqlalchemy]'`

    :doc:`Piccolo </usage/databases/piccolo>`
        :code:`pip install 'litestar[piccolo]'`

    :doc:`Jinja Templating </usage/templating>`
        :code:`pip install 'litestar[jinja]'`

    :doc:`Mako Templating </usage/templating>`
        :code:`pip install 'litestar[mako]'`

    :doc:`MiniJinja Templating </usage/templating>`
        :code:`pip install 'litestar[minijinja]'`

    :ref:`Better OpenAPI examples generation <usage/openapi/schema_generation:Generating examples>` with `Polyfactory <https://github.com/litestar-org/polyfactory>`_
        :code:`pip install 'litestar[polyfactory]'`

    :doc:`HTMX plugin </usage/htmx>`
        :code:`pip install 'litestar[htmx]'`

    :ref:`OpenAPI YAML rendering <usage/openapi/ui_plugins:Using OpenAPI UI Plugins>`
        :code:`pip install 'litestar[yaml]'`

    :doc:`CLI </usage/cli>` (without an ASGI server):
        :code:`pip install 'litestar[cli]'`

    CLI with `Uvicorn <https://uvicorn.dev/>`_:
        :code:`pip install 'litestar[uvicorn]'`

    CLI with `Granian <https://github.com/emmett-framework/granian>`_ (via ``litestar-granian``; register ``GranianPlugin()`` to use ``litestar run``):
        :code:`pip install 'litestar[granian]'`

    Standard Installation (includes CLI, Uvicorn, and Jinja2 templating):
        :code:`pip install 'litestar[standard]'`

    Full Installation (recommended ready-to-go stack with one default per feature area: ``jinja``, ``sqlalchemy``, and ``redis`` alongside the other optional integrations):
        :code:`pip install 'litestar[full]'`

    .. note:: ``litestar[full]`` provides a ready-to-go stack with one recommended default per feature area rather than installing every optional extra in the repository. Install ``granian``, ``minijinja``, ``piccolo``, or ``valkey`` separately if you prefer those alternatives. ``mako`` is no longer listed directly in ``litestar[full]``, though ``sqlalchemy`` still pulls it in transitively through ``advanced-alchemy`` and ``alembic``; install ``litestar[mako]`` explicitly if you rely on it directly.

.. _minimal_example:

Minimal Example
---------------

At a minimum, make sure you have installed ``litestar[standard]``, which includes uvicorn.

First, create a file named ``app.py`` with the following contents:

.. literalinclude:: /examples/getting_started/minimal.py
   :language: python
   :caption: app.py

Then, run the following command:

.. code-block:: shell

    litestar run
    # Or you can run Uvicorn directly:
    uvicorn app:app --reload

You can now visit ``http://localhost:8000/`` and ``http://localhost:8000/books/1`` in your browser and
you should see the responses of your two endpoints:

.. code-block:: text

   Hello, world!

and

.. code-block:: json

   {"book_id": 1}

.. tip:: You can also check out the automatically generated OpenAPI-based documentation at
    ``http://localhost:8000/schema``. It is rendered with `Scalar <https://github.com/scalar/scalar>`_ by default;
    see :doc:`/usage/openapi/ui_plugins` for the other supported UIs.

You can check out a more in-depth tutorial in the :doc:`/tutorials/todo-app/index` section!

Expanded Example
----------------

The following application defines a data model, a :class:`Controller <litestar.controller.Controller>` that groups the
route handlers for it, and registers the controller on the application. Replace the contents of ``app.py`` with:

.. literalinclude:: /examples/getting_started/expanded.py
   :language: python
   :caption: app.py

Run it with ``litestar run``, and create a user:

.. code-block:: shell

   curl http://localhost:8000/users --json '{"first_name": "Ada", "last_name": "Lovelace"}'

The response contains the new user, with a generated ``id``:

.. code-block:: json

   {"first_name": "Ada", "last_name": "Lovelace", "id": "9d3c1e9b-5c0e-4b7a-8a2e-6f1f0d7c2b54"}

The data model is a dataclass here, but you can also use :class:`typing.TypedDict`, :class:`msgspec.Struct`,
`Pydantic <https://docs.pydantic.dev/latest/>`_ models or `attrs <https://www.attrs.org>`_ classes. To control which
fields are received and returned, see the :doc:`/tutorials/dto-tutorial/index`.


Philosophy
----------

- Litestar is a community-driven project. This means not a single author,
  but rather a core team of maintainers is leading the project, supported by a community
  of contributors. Litestar currently has 5 maintainers and is being very actively developed.
- Litestar draws inspiration from `NestJS <https://nestjs.com/>`_ - a contemporary TypeScript framework - which places
  opinions and patterns at its core.
- While still allowing for **function-based endpoints**, Litestar seeks to build on Python's powerful and versatile
  OOP, by placing **class-based controllers** at its core.
- Litestar is **not** a microframework. Unlike frameworks such as FastAPI, Starlette, or Flask, Litestar includes a lot
  of functionalities out of the box needed for a typical modern web application, such as ORM integration,
  client- and server-side sessions, caching, OpenTelemetry integration, and many more. It's not aiming to be "the next
  Django" (for example, it will never feature its own ORM), but its scope is not micro either.


Feature comparison with similar frameworks
------------------------------------------

.. csv-table:: Litestar vs. other frameworks
   :file: _static/tables/framework-comparison.csv
   :widths: 5, 35, 15, 15, 15, 15
   :header-rows: 1

Example Applications
--------------------

* `litestar-fullstack <https://github.com/litestar-org/litestar-fullstack>`_ : A fully-capable, production-ready fullstack
  Litestar web application configured with best practices. It includes SQLAlchemy 2.0, ReactJS, `Vite <https://vitejs.dev/>`_,
  `SAQ job queue <https://saq-py.readthedocs.io/en/latest/>`_, ``Jinja`` templates and more.
  `Read more <https://litestar-org.github.io/litestar-fullstack/latest/>`_.
* `litestar-hello-world <https://github.com/litestar-org/litestar-hello-world>`_: A bare-minimum application setup.
  Great for testing and POC work.
