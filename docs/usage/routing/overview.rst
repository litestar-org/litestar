========
Overview
========

Registering Routes
-------------------

At the root of every Litestar application there is an instance of the :class:`Litestar <litestar.app.Litestar>` class,
on which the root level :class:`controllers <.controller.Controller>`, :class:`routers <.router.Router>`,
and :class:`route handler <.handlers.BaseRouteHandler>` functions are registered using the
:paramref:`~litestar.config.app.AppConfig.route_handlers` :term:`kwarg <argument>`:

.. code-block:: python
    :caption: Registering route handlers

    from litestar import Litestar, get


    @get("/sub-path")
    def sub_path_handler() -> None: ...


    @get()
    def root_handler() -> None: ...


    app = Litestar(route_handlers=[root_handler, sub_path_handler])

Components registered on the app are appended to the root path. Thus, the ``root_handler`` function will be called for
the path ``"/"``, whereas the ``sub_path_handler`` will be called for ``"/sub-path"``.

You can also declare a function to handle multiple paths, e.g.:

.. code-block:: python
    :caption: Registering a route handler for multiple paths

    from litestar import get, Litestar


    @get(["/", "/sub-path"])
    def handler() -> None: ...


    app = Litestar(route_handlers=[handler])

To handle more complex path schemas you should use :class:`controllers <.controller.Controller>` and
:class:`routers <.router.Router>`

Registering routes dynamically
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Occasionally there is a need for dynamic route registration. Litestar supports this via the
:paramref:`~.app.Litestar.register` method exposed by the Litestar app instance:

.. code-block:: python
    :caption: Registering a route handler dynamically with the :paramref:`~.app.Litestar.register` method

    from litestar import Litestar, get


    @get()
    def root_handler() -> None: ...


    app = Litestar(route_handlers=[root_handler])


    @get("/sub-path")
    def sub_path_handler() -> None: ...


    app.register(sub_path_handler)

Since the app instance is attached to all instances of :class:`~.connection.base.ASGIConnection`,
:class:`~.connection.request.Request`, and :class:`~.connection.websocket.WebSocket` objects, you can in
effect call the :meth:`~.router.Router.register` method inside route handler functions, middlewares, and even
injected dependencies. For example:

.. code-block:: python
    :caption: Call the :meth:`~.router.Router.register` method from inside a route handler function

    from typing import Any
    from litestar import Litestar, Request, get


    @get("/some-path")
    def route_handler(request: Request[Any, Any]) -> None:
       @get("/sub-path")
       def sub_path_handler() -> None: ...

       request.app.register(sub_path_handler)


    app = Litestar(route_handlers=[route_handler])

In the above we dynamically created the ``sub_path_handler`` and registered it inside the ``route_handler`` function.

.. caution:: Although Litestar exposes the :meth:`register <.router.Router.register>` method, it should not be abused.
    Dynamic route registration increases the application complexity and makes it harder to reason about the code.
    It should therefore be used only when absolutely required.

:class:`Routers <.router.Router>`
---------------------------------

:class:`Routers <.router.Router>` are instances of the :class:`~.router.Router`,
class which is the base class for the :class:`Litestar app <.app.Litestar>` itself.

A :class:`~.router.Router` can register :class:`Controllers <.controller.Controller>`,
:class:`route handler <.handlers.BaseRouteHandler>` functions, and other routers, similarly to the Litestar constructor:

.. code-block:: python
    :caption: Registering a :class:`~.router.Router`

    from litestar import Litestar, Router, get
    from litestar.params import FromPath


    @get("/{order_id:int}")
    def order_handler(order_id: FromPath[int]) -> None: ...


    order_router = Router(path="/orders", route_handlers=[order_handler])
    base_router = Router(path="/base", route_handlers=[order_router])
    app = Litestar(route_handlers=[base_router])

Once ``order_router`` is registered on ``base_router``, the handler function registered on ``order_router`` will
become available on ``/base/orders/{order_id}``.

:class:`Controllers <.controller.Controller>`
---------------------------------------------

:class:`Controllers <.controller.Controller>` are subclasses of the :class:`Controller <.controller.Controller>` class.
They are used to organize endpoints under a specific sub-path, which is the controller's path.
Their purpose is to allow users to utilize Python OOP for better code organization and organize code by logical concerns.

.. dropdown:: Click to see an example of registering a controller

    .. code-block:: python
        :caption: Registering a :class:`~.controller.Controller`

        from litestar.plugins.pydantic import PydanticDTO
        from litestar.controller import Controller
        from litestar.dto import DTOConfig, DTOData
        from litestar.handlers import get, post, patch, delete
        from litestar.params import FromPath, JSONBody
        from pydantic import BaseModel, UUID4


        class UserOrder(BaseModel):
           user_id: int
           order: str


        class PartialUserOrderDTO(PydanticDTO[UserOrder]):
           config = DTOConfig(partial=True)


        class UserOrderController(Controller):
           path = "/user-order"

           @post()
           async def create_user_order(self, data: JSONBody[UserOrder]) -> UserOrder: ...

           @get(path="/{order_id:uuid}")
           async def retrieve_user_order(self, order_id: FromPath[UUID4]) -> UserOrder: ...

           @patch(path="/{order_id:uuid}", dto=PartialUserOrderDTO)
           async def update_user_order(
               self, order_id: FromPath[UUID4], data: JSONBody[DTOData[PartialUserOrderDTO]]
           ) -> UserOrder: ...

           @delete(path="/{order_id:uuid}")
           async def delete_user_order(self, order_id: FromPath[UUID4]) -> None: ...

The above is a simple example of a "CRUD" controller for a model called ``UserOrder``. You can place as
many :doc:`route handler methods </usage/routing/handlers>` on a controller,
as long as the combination of path+http method is unique.

The ``path`` that is defined on the :class:`controller <.controller.Controller>` is appended before the path that is
defined for the route handlers declared on it. Thus, in the above example, ``create_user_order`` has the path of the
:class:`controller <.controller.Controller>` - ``/user-order/``, while ``retrieve_user_order`` has the path
``/user-order/{order_id:uuid}"``.

.. note:: If you do not declare a ``path`` class variable on the controller, it will default to the root path of ``"/"``.

Generic controllers
^^^^^^^^^^^^^^^^^^^

A controller can be generic, which lets you declare route handlers once on a base class and reuse them for
different types. The type variables used in the annotations of the route handlers are replaced with the types the
base class is parametrised with, for validation as well as for the OpenAPI schema:

.. code-block:: python
    :caption: A generic :class:`~.controller.Controller`

    from dataclasses import dataclass
    from typing import Generic, TypeVar

    from litestar import Controller, Litestar, post
    from litestar.params import JSONBody

    T = TypeVar("T")


    @dataclass
    class User:
        name: str


    @dataclass
    class Order:
        item: str


    class CreateController(Controller, Generic[T]):
        @post()
        async def create(self, data: JSONBody[T]) -> T:
            return data


    class UserController(CreateController[User]):
        path = "/users"


    class OrderController(CreateController[Order]):
        path = "/orders"


    app = Litestar([UserController, OrderController])

The resolved types are available at runtime in
:attr:`~.controller.Controller.resolved_type_vars`, a mapping of each type variable to its type, for example to query
the model a controller is parametrised with:

.. code-block:: python

    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession

    from litestar import get


    class ReadController(Controller, Generic[T]):
        @get()
        async def list_items(self, session: AsyncSession) -> list[T]:
            model = self.resolved_type_vars[T]
            return list(await session.scalars(select(model)))

A type variable is not resolved, and is absent from ``resolved_type_vars``, if no class in the hierarchy binds it to a
type, if it is bound with a forward reference such as ``CreateController["User"]``, or if the hierarchy binds it to
different types. The latter happens when a class reuses the type variable of its base with another meaning, or when a
controller inherits from two generic bases that share a type variable, such as ``CreateController[User]`` and
``AuditMixin[Order]`` both declared with ``T``.

To set or override the type for a type variable explicitly, map the type variable to the type in the controller's
``signature_namespace``, for example ``signature_namespace = {T: User}``. An inferred type takes precedence over an
entry for the type variable in the ``signature_namespace`` of a router or the application; registering such a
controller emits a warning about the conflicting entries. ``resolved_type_vars`` only holds the inferred types and does
not reflect entries of ``signature_namespace``.

.. note:: Only the annotations of the route handlers are resolved this way. Values set on the controller, such as
    ``dto`` and ``return_dto``, are not: ``return_dto = DataclassDTO[T]`` is not supported on a generic controller.

Registering components multiple times
--------------------------------------

You can register both standalone route handler functions and controllers multiple times.

Controllers
^^^^^^^^^^^

.. code-block:: python
    :caption: Registering a controller multiple times

    from litestar import Router, Controller, get


    class MyController(Controller):
       path = "/controller"

       @get()
       def handler(self) -> None: ...


    internal_router = Router(path="/internal", route_handlers=[MyController])
    partner_router = Router(path="/partner", route_handlers=[MyController])
    consumer_router = Router(path="/consumer", route_handlers=[MyController])

In the above, the same ``MyController`` class has been registered on three different routers. This is possible because
what is passed to the :class:`router <.router.Router>` is not a class instance but rather the class itself.
The :class:`router <.router.Router>` creates its own instance of the :class:`controller <.controller.Controller>`,
which ensures encapsulation.

Therefore, in the above example, three different instances of ``MyController`` will be created, each mounted on a
different sub-path, e.g., ``/internal/controller``, ``/partner/controller``, and ``/consumer/controller``.

Route handlers
^^^^^^^^^^^^^^

You can also register standalone route handlers multiple times:

.. code-block:: python
    :caption: Registering a route handler multiple times

    from litestar import Litestar, Router, get


    @get(path="/handler")
    def my_route_handler() -> None: ...


    internal_router = Router(path="/internal", route_handlers=[my_route_handler])
    partner_router = Router(path="/partner", route_handlers=[my_route_handler])
    consumer_router = Router(path="/consumer", route_handlers=[my_route_handler])

    Litestar(route_handlers=[internal_router, partner_router, consumer_router])

When the handler function is registered, it's actually copied. Thus, each router has its own unique instance of
the route handler. Path behaviour is identical to that of controllers above, namely, the route handler
function will be accessible in the following paths: ``/internal/handler``, ``/partner/handler``, and ``/consumer/handler``.

.. attention:: You can nest routers as you see fit - but be aware that once a router has been registered it cannot be
   re-registered or an exception will be raised.

Mounting ASGI Apps
-------------------

Litestar support "mounting" ASGI applications on sub-paths, i.e., specifying a handler function that will handle all
requests addressed to a given path.

.. dropdown:: Click to see an example of mounting an ASGI app

    .. literalinclude:: /examples/routing/mount_custom_app.py
        :language: python
        :caption: Mounting an ASGI App

The handler function will receive all requests for ``/some/sub-path`` and any sub path under it, e.g,
``/some/sub-path``, ``/some/sub-path/abc``, ``/some/sub-path/123/another/sub-path``, etc. A request for a path that
merely starts with the same characters, e.g. ``/some/sub-path-other``, is not mounted.

.. admonition:: Technical Details
    :class: info

    If we are sending a request to the above with the url ``/some/sub-path``, the handler will be invoked and
    the value of ``scope["path"]`` will equal ``"/"``. If we send a request to ``/some/sub-path/abc``, it will also be
    invoked,and ``scope["path"]`` will equal ``"/abc/"``. For an application mounted at ``/``, ``scope["path"]`` is the
    path of the request with a trailing slash.

Route handlers can be registered below the path of a mounted application, including the root path ``/``, and take
precedence over it: a request for a path that is registered for a route handler is handled by Litestar, which
includes responding with a ``404 - Not Found`` if the value of a path parameter is not of the declared type, and with
a ``405 - Method Not Allowed`` if there is no route handler for the method of the request. All other requests below
the mount path are passed to the mounted application. A route handler whose path is the mount path followed by a
single path parameter, such as ``/{value:int}`` with an application mounted at ``/``, cannot be registered.

The mounted application receives a copy of the ASGI ``scope``, so it cannot add, replace or remove top-level scope keys
seen by the outer application - the path rewriting described above is performed by the router and is unaffected. The copy
is shallow, so nested values such as ``scope["state"]`` are still shared. Pass ``copy_scope=False`` if the mounted
application is meant to communicate with the outer application through the scope, for example by writing
``scope["user"]`` for outer middleware to read.

Pass ``copy_state=True`` to give the mounted application a shallow copy of ``scope["state"]`` as well, so the host application
does not see the values set by the mounted application.

Mounting is especially useful when you need to combine components of other ASGI applications - for example, for third
party libraries. The following example is identical in principle to the one above, but it uses
`Starlette <https://starlette.dev/>`_:

.. dropdown:: Click to see an example of mounting a Starlette app

    .. literalinclude:: /examples/routing/mounting_starlette_app.py
       :language: python
       :caption: Mounting a Starlette App

Running the lifespan of a mounted app
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Setting ``lifespan=True`` on the handler will run the ASGI lifespan protocol for the mounted application, as part of
the host application's lifespan.

.. literalinclude:: /examples/routing/mounting_litestar_app.py
    :language: python
    :caption: Mounting a Litestar app

The mounted application starts after the :paramref:`~litestar.app.Litestar.on_startup` hooks of the outer application
and shuts down before the outer application does.

Startup and shutdown failures of the mounted applications will be passed through, reporting as regular
``lifespan.startup.failed`` / ``lifespan.shutdown.failed`` events to the server.

Litestar will merge the ``state`` of the ``lifespan`` scope into the outer application's
state. To isolate state of mounted apps, set ``copy_state=True``, which will pass state
as a shallow copy.

.. admonition:: Why Litestar uses radix based routing

    The regex matching used by popular frameworks such as Starlette, FastAPI or Flask is very good at
    resolving path parameters fast, giving it an advantage when a URL has a lot of path parameters - what we can think
    of as ``vertical`` scaling. On the other hand, it is not good at scaling horizontally - the more routes, the less
    performant it becomes. Thus, there is an inverse relation between performance and application size with this
    approach that strongly favors very small microservices. The **trie** based approach used by Litestar is agnostic to
    the number of routes of the application giving it better horizontal scaling characteristics at the expense of
    somewhat slower resolution of path parameters.

    Litestar implements its routing solution that is based on the concept of a
    `radix tree <https://en.wikipedia.org/wiki/Radix_tree>`_ or *trie*.

    .. seealso:: If you are interested in the technical aspects of the implementation, refer to
       `this GitHub issue <https://github.com/litestar-org/litestar/issues/177>`_ - it includes
       an indepth discussion of the pertinent code.
