Dependency Injection
====================

Litestar has a simple but powerful dependency injection system that allows for declaring dependencies on all layers of
the application:

.. code-block:: python

   from litestar import Controller, Router, Litestar, get
   from litestar.di import NamedDependency


   async def bool_fn() -> bool: ...


   async def dict_fn() -> dict: ...


   async def list_fn() -> list: ...


   async def int_fn() -> int: ...


   class MyController(Controller):
       path = "/controller"
       # on the controller
       dependencies = {"controller_dependency": list_fn}

       # on the route handler
       @get(path="/handler", dependencies={"local_dependency": int_fn})
       async def my_route_handler(
           self,
           app_dependency: NamedDependency[bool],
           router_dependency: NamedDependency[dict],
           controller_dependency: NamedDependency[list],
           local_dependency: NamedDependency[int],
       ) -> None: ...


   # on the router
   my_router = Router(
       path="/router",
       dependencies={"router_dependency": dict_fn},
       route_handlers=[MyController],
   )

   # on the app
   app = Litestar(route_handlers=[my_router], dependencies={"app_dependency": bool_fn})

The above example illustrates how dependencies are declared on the different layers of the application.

.. note::

    Litestar needs the injected types at runtime which might clash with linter rules' recommendation to use ``TYPE_CHECKING``.

    .. seealso::

        :ref:`Signature namespace <signature_namespace>`

Dependencies can be either callables - sync or async functions, methods, or class instances that implement the
:meth:`object.__call__` method, or classes. The :func:`provide <.di.provide>` decorator sets options for a
dependency, such as ``sync_to_thread`` for a sync function.


.. include:: /admonitions/sync-to-thread-info.rst


Where a dependency runs, and whether it accepts ``sync_to_thread``, depends on what it is:

.. list-table::
   :header-rows: 1

   * - Dependency
     - Runs in
     - ``sync_to_thread``
   * - Async function or async generator
     - The event loop
     - Not accepted
   * - Sync function
     - The event loop, or a thread with ``sync_to_thread=True``
     - Required by ``provide``, which raises an exception without it
   * - Sync generator
     - A thread
     - Not accepted
   * - Class
     - The event loop, or a thread with ``sync_to_thread=True``
     - Optional. Without it, ``__init__`` must not block


Pre-requisites and availability
-------------------------------

The pre-requisites for dependency injection are these:

#. dependencies must be callables.
#. dependencies can receive kwargs and a ``self`` arg but not positional args.
#. the parameter receiving the dependency must be marked with
   :data:`~litestar.di.NamedDependency`, and its name must match the dependency key. Dependencies can also be
   `resolved by type <Resolving dependencies by type_>`_.
#. the dependency must be declared in ``dependencies``, as a callable under its key or with the ``provide``
   decorator.
#. the dependency must be available to the handler function.

Dependencies are **isolated** to the layer on which they are declared. Thus, in the
above example, the ``local_dependency`` can only be accessed within the specific route handler on which it was declared;
The ``controller_dependency`` is available only for route handlers on that specific controller; And the ``router
dependency`` is available only to the route handlers registered on that particular router. Only the ``app_dependency``
is available to all route handlers.

.. seealso::
    :doc:`/topics/explicit_declarations`

.. _dependency_scopes:

Dependency scopes
-----------------

The scope of a dependency defines how long its value is kept. It is set with ``provide(scope=...)``:

.. list-table::
   :header-rows: 1

   * - Scope
     - Created
     - Cleaned up
     - Use it for
   * - ``handler`` (default)
     - Once per request or websocket connection
     - After the handler function returns, **before** the response is sent
     - Database sessions and transactions
   * - ``request``
     - Once per request or websocket connection
     - After the response is sent
     - Values a streaming response or a background task still needs
   * - ``app``
     - Once per application
     - When the application shuts down
     - Connection pools, HTTP clients

A value is created when it is first needed, not at startup.

In this example, the connection is used while the response is being sent. In the default scope, it would already be
closed at that point:

.. literalinclude:: /examples/dependency_injection/dependency_scopes.py
    :caption: Keeping a dependency open for a streaming response
    :language: python

A dependency can only depend on values of its own or a longer-lived scope. An ``app`` dependency that depends on a
``handler`` one raises a :exc:`~litestar.di.exceptions.CaptiveDependencyError` at startup. The request, its
parameters and its body belong to the ``handler`` scope, so only dependencies of this scope can receive them.


.. _yield_dependencies:

Dependencies with yield (cleanup step)
--------------------------------------

In addition to simple callables, dependencies can also be (async) generator functions, which allows
to execute an additional cleanup step, such as closing a connection, after the handler function
has returned.

.. admonition:: Technical details
    :class: info

    In the default scope, the cleanup stage is executed **after** the handler function returns,
    but **before** the response is sent (in case of HTTP requests). To use the value while the
    response is sent, see :ref:`dependency scopes <dependency_scopes>`.


A basic example
~~~~~~~~~~~~~~~

.. literalinclude:: /examples/dependency_injection/dependency_yield_simple.py
    :caption: ``dependencies.py``
    :language: python


If you run the code you'll see that ``CONNECTION`` has been reset after the handler function
returned:

.. code-block:: python

   from litestar.testing import TestClient
   from dependencies import app, CONNECTION

   with TestClient(app=app) as client:
       print(client.get("/").json())  # {"open": True}
       print(CONNECTION)  # {"open": False}

Handling exceptions
~~~~~~~~~~~~~~~~~~~

If an exception occurs within the handler function, it will be raised **within** the
generator, at the point where it first ``yield`` ed. This makes it possible to adapt behaviour
of the dependency based on exceptions, for example rolling back a database session on error
and committing otherwise. Dependencies with the ``app`` scope outlive the handler and do not receive its exceptions.

.. literalinclude:: /examples/dependency_injection/dependency_yield_exceptions.py
    :caption: ``dependencies.py``
    :language: python


.. code-block:: python

   from litestar.testing import TestClient
   from dependencies import STATE, app

   with TestClient(app=app) as client:
       response = client.get("/John")
       print(response.json())  # {"John": "hello"}
       print(STATE)  # {"result": "OK", "connection": "closed"}

       response = client.get("/Peter")
       print(response.status_code)  # 500
       print(STATE)  # {"result": "error", "connection": "closed"}


.. admonition:: Best Practice
    :class: tip

    You should always wrap ``yield`` in a ``try``/``finally`` block, regardless of
    whether you want to handle exceptions, to ensure that the cleanup code is run even
    when exceptions occurred:

    .. code-block:: python

        def generator_dependency():
            try:
                yield
            finally:
                ...  # cleanup code


.. attention::

    Do not re-raise exceptions within the dependency. Exceptions caught within these
    dependencies will still be handled by the regular mechanisms without an explicit
    re-raise


.. important::

    An exception raised during the cleanup step of a dependency will be re-raised after all
    dependencies have been cleaned up, so it does not affect the cleanup of other dependencies.
    If more than one cleanup step raises, the exceptions are raised together in an
    :exc:`ExceptionGroup`. An exception raised by the handler function
    is replaced.



Dependency keyword arguments
----------------------------

As stated above dependencies can receive kwargs but no args. The reason for this is that dependencies are parsed using
the same mechanism that parses route handler functions, and they too - like route handler functions, can have data
injected into them.

In fact, you can inject the same data that you
can :ref:`inject into route handlers <handler-function-kwargs>`.

.. code-block:: python

   from litestar import Controller, patch
   from litestar.di import NamedDependency
   from litestar.params import FromPath
   from pydantic import BaseModel, UUID4


   class User(BaseModel):
       id: UUID4
       name: str


   async def retrieve_db_user(user_id: FromPath[UUID4]) -> User: ...


   class UserController(Controller):
       path = "/user"
       dependencies = {"user": retrieve_db_user}

       @patch(path="/{user_id:uuid}")
       async def get_user(self, user: NamedDependency[User]) -> User: ...

In the above example we have a ``User`` model that we are persisting into a db. The model is fetched using the helper
method ``retrieve_db_user`` which receives a ``user_id`` kwarg and retrieves the corresponding ``User`` instance.
The ``UserController`` class maps the ``retrieve_db_user`` provider to the key ``user`` in its ``dependencies`` dictionary. This
in turn makes it available as a kwarg in the ``get_user`` method.




Dependency overrides
--------------------

Because dependencies are declared at each level of the app using a string keyed dictionary, overriding dependencies is
very simple:

.. code-block:: python

   from litestar import Controller, get
   from litestar.di import NamedDependency


   async def bool_fn() -> bool: ...


   async def dict_fn() -> dict: ...


   class MyController(Controller):
       path = "/controller"
       # on the controller
       dependencies = {"some_dependency": dict_fn}

       # on the route handler
       @get(path="/handler", dependencies={"some_dependency": bool_fn})
       async def my_route_handler(
           self,
           some_dependency: NamedDependency[bool],
       ) -> None: ...

The route handler function declares a dependency with the same key as the one declared on the controller. The dependency
declared closest to the handler overrides the other one.


The ``provide`` decorator
-------------------------

The :func:`provide <.di.provide>` decorator sets options for a dependency, such as ``sync_to_thread`` for a sync
function:

.. code-block:: python

   from random import randint
   from litestar import get
   from litestar.di import NamedDependency, provide


   @provide(key="my_dep", sync_to_thread=False)
   def my_dependency() -> int:
       return randint(1, 10)


   @get("/some-path", dependencies=[my_dependency])
   async def my_handler(my_dep: NamedDependency[int]) -> None: ...

``dependencies`` takes decorated functions as a list. ``key`` is the key the dependency is declared under; without it,
the key is the name of the function.

``provide`` also sets the :ref:`scope <dependency_scopes>` of a dependency.


Dependencies within dependencies
--------------------------------

You can inject dependencies into other dependencies, exactly like you would into handler
functions:

.. code-block:: python

   from litestar import Litestar, get
   from litestar.di import NamedDependency
   from random import randint


   async def first_dependency() -> int:
       return randint(1, 10)


   async def second_dependency(injected_integer: NamedDependency[int]) -> bool:
       return injected_integer % 2 == 0


   @get("/true-or-false")
   async def true_or_false_handler(injected_bool: NamedDependency[bool]) -> str:
       return "it's true!" if injected_bool else "nope, it's false..."


   app = Litestar(
       route_handlers=[true_or_false_handler],
       dependencies={
           "injected_integer": first_dependency,
           "injected_bool": second_dependency,
       },
   )

.. note::

   The rules for `dependency overrides`_ apply here as well.


Marking dependencies
~~~~~~~~~~~~~~~~~~~~~~

A parameter that should receive an injected dependency is marked with the
:data:`~litestar.di.NamedDependency` generic. The parameter name is matched against the
keys of the available dependencies. The wrapped type is for type checkers, see
`Dependency values are not validated`_:

.. code-block:: python

   from litestar import get
   from litestar.di import NamedDependency


   async def my_dependency() -> int: ...


   @get("/", dependencies={"my_dep": my_dependency})
   async def handler(my_dep: NamedDependency[int]) -> None: ...

Resolving dependencies by type
++++++++++++++++++++++++++++++

A parameter marked with :data:`~litestar.di.TypeDependency` is resolved by its type instead of its name, and
the type is the key in ``dependencies``. Use ``NamedDependency`` by default. ``TypeDependency`` suits classes of which
the application has only one, such as its settings or a repository:

.. literalinclude:: /examples/dependency_injection/dependency_by_type.py
    :caption: Dependencies resolved by type
    :language: python

The type of the parameter must be the exact type used as the key, not a base class of it. With ``provide(kind="type")``,
the key is the return type of the function.


Exclude dependencies with default values from OpenAPI docs
+++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

Depending on your application design, it is possible to have a dependency declared in a handler or
dependency function that has a default value. If the dependency isn't provided for the route, the
default should be used by the function.

By declaring the parameter to be a dependency, Litestar knows to exclude it from the docs:

.. literalinclude:: /examples/dependency_injection/dependency_with_dependency_fn_and_default.py
    :caption: Dependency with default value
    :language: python


Early detection if a dependency isn't provided
++++++++++++++++++++++++++++++++++++++++++++++

A parameter marked with :data:`~litestar.di.NamedDependency` that has no default and no
provided dependency makes the application fail at startup, not at request time:

.. literalinclude:: /examples/dependency_injection/dependency_non_optional_not_provided.py
   :caption: Dependency not provided error
   :language: python



Dependency values are not validated
-----------------------------------

A dependency is passed to the handler as its provider returns it; the value is not checked
against the parameter's annotation. This handler receives a string:

.. literalinclude:: /examples/dependency_injection/dependency_validation_error.py
    :caption: A dependency value of another type than annotated
    :language: python


Errors at startup
-----------------

Litestar checks the dependencies of all handlers when the application is created.

``Missing declaration for parameter 'q'``
    The parameter does not declare where its value comes from. Mark it as a dependency with
    :data:`~litestar.di.NamedDependency`, or as request data, for example with :data:`~litestar.params.FromQuery`,
    :data:`~litestar.params.FromPath` or :data:`~litestar.params.JSONBody`.

``Registry ... has no provider for dependency 'name'``
    The dependency is not declared on the handler or a layer above it, or its key differs from the parameter name. See
    `Early detection if a dependency isn't provided`_.

``Provider 'name' with scope 'app' depends on 'other' with scope 'handler'``
    The dependency would outlive a value it depends on. Give the first one a shorter-lived
    :ref:`scope <dependency_scopes>`, or the second one a longer-lived one.

``Provider 'name' has different predecessors in registry ...``
    This is a warning. An ``app`` dependency depends on another one which is overridden for some of the handlers, so
    more than one value is created for it. Declare the overriding dependency under a different key, or, if this is
    intended, add the key named in the warning to ``di_check_graph_divergence_ignore`` of
    :class:`~litestar.app.Litestar`.
