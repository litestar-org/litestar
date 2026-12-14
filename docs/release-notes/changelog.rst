:orphan:

3.x Changelog
=============

.. changelog:: 3.0.0
    :date: 2364-01-27

    .. change:: CLI: List a handler serving several HTTP methods once in ``HTTPRoute.route_handlers``
        :type: bugfix
        :pr: 5369

        Fix a bug where ``route_handlers`` of :class:`~litestar.routes.HTTPRoute`
        contained a route handler serving several HTTP methods once per method, which
        also made ``litestar routes`` print such a handler several times.

    .. change:: Channels: Redis streams backend no longer replays earlier events to new subscriptions
        :type: bugfix
        :pr: 5282

        :class:`~litestar.channels.backends.redis.RedisChannelsStreamBackend` read a
        stream from its beginning the first time a channel was subscribed to, and again
        every time the channels plugin started reading events, for example after a
        restart of the application or of its subscriber worker, so subscribers received
        the events still stored in the stream as new events. A subscription now starts
        at the last event of the stream; earlier events are available through the
        history only. A channel subscribed to again after being unsubscribed from also
        no longer receives the events published in between.

    .. change:: OpenAPI: Fix fields with constraints not matching their type documented as array
        :type: bugfix
        :pr: 5367

        Fix a bug where the schema of a constrained was set as ``type: array``
        if the field type was not a number, string, or a date, e.g.
        ``limit: Annotated[Any, QueryParameter(gt=3)]`` was documented as
        ``{"type": "array", "exclusiveMinimum": 3}``.

    .. change:: Add a ``--format`` option to the ``litestar routes`` command
        :type: feature
        :pr: 5348
        :issue: 4417

        The ``litestar routes`` CLI command accepts a new ``--format`` option. With
        ``--format json`` the routes are printed as a JSON array with one object per
        route path and handler, containing the keys ``path``, ``methods``, ``handler``
        (the name of the handler function), ``name`` (the name given to the handler, or
        ``null``) and ``type`` (``http``, ``websocket`` or ``asgi``), which can be
        consumed by other tools. The default, ``--format tree``, is the existing output.

    .. change:: Fix ``AppConfig.request_max_body_size`` having no default
        :type: bugfix
        :pr: 5344
        :issue: 4296

        Fix a bug where an application created with
        :meth:`Litestar.from_config <litestar.app.Litestar.from_config>` raised an
        :exc:`~litestar.exceptions.ImproperlyConfiguredException` if it had HTTP route
        handlers and ``request_max_body_size`` was not set on any layer.
        :attr:`AppConfig.request_max_body_size <litestar.config.app.AppConfig.request_max_body_size>`
        now defaults to 10MB, the same default as :class:`~litestar.app.Litestar`.

    .. change:: Infer the ``text/plain`` media type for a ``Literal`` of strings return annotation
        :type: bugfix
        :pr: 5343
        :issue: 4473

        Fix a bug where a route handler annotated as returning a :obj:`~typing.Literal`
        of strings, such as ``-> Literal["enabled", "disabled"]``, was inferred to have
        the ``application/json`` media type, while the returned string was sent as is,
        resulting in an invalid JSON response. Such a handler is now treated like one
        annotated with ``-> str`` and its media type is inferred as ``text/plain``, in the
        response and in the OpenAPI schema. An explicitly set ``media_type`` is not
        affected.

    .. change:: Validation error ``key`` keeps paths starting with an index and formats indices with brackets
        :type: bugfix
        :breaking:
        :pr: 5353
        :issue: 4215

        The ``key`` of a validation error message lost the location of the invalid value
        if its path started with an index or a dictionary key: an invalid item in a
        ``list[int]`` body was reported as ``data``, and in a ``list[int]`` query parameter
        as the name of the parameter. The index is now included, as ``[2]`` and
        ``dataList[2]``. A single invalid value of a list parameter is therefore reported
        as ``dataList[0]``.

        Indices in paths reported by Pydantic models are now formatted the same way, in
        brackets and without a leading dot: a ``key`` that was ``other_child.val.1`` is
        now ``other_child.val[1]``.

    .. change:: Allow weak references to ``Litestar`` instances
        :type: feature
        :pr: 5339
        :issue: 4186

        :class:`~litestar.app.Litestar` no longer defines ``__slots__``, so its instances
        can be weakly referenced, for example as keys of a
        :class:`weakref.WeakKeyDictionary`.
    .. change:: Channels: Remove channels and subscribers that are no longer subscribed
        :type: bugfix
        :pr: 5281

        With ``arbitrary_channels_allowed=True``, the
        :class:`~litestar.channels.plugin.ChannelsPlugin` kept an entry for every channel
        name ever subscribed to, and every unsubscribe iterated over all of them. A
        channel that was not passed to ``channels`` is now removed once its last
        subscriber unsubscribes.

        If subscribing failed, because the backend raised, the history could not be
        fetched or one of several channels was unknown, the new subscriber stayed
        registered and the channel was never subscribed to on the backend again. The
        subscriber is now removed and the error is raised as before; subscribers of the
        same channel that were subscribing at the same time are not affected.

        Unsubscribing from a channel that is not known no longer raises a ``KeyError``.

    .. change:: Keep the definition order of the route handlers of a ``Controller``
        :type: bugfix
        :breaking:
        :pr: 5354
        :issue: 3130

        :meth:`Controller.get_route_handlers() <litestar.controller.Controller.get_route_handlers>`
        now returns the route handlers in the order they are defined on the class,
        handlers inherited from a base class first, instead of sorting them
        alphabetically by name. The paths of a controller are therefore listed in
        definition order in the OpenAPI schema, as they already are for route handlers
        registered on a router or the application. An overridden handler keeps the
        position of the handler it overrides. Generated schemas and the output of
        ``litestar routes`` change order accordingly; routing is not affected.

    .. change:: Channels: Redis streams backend can keep streams without a TTL
        :type: feature
        :breaking:
        :pr: 5352
        :issue: 3609

        :class:`~litestar.channels.backends.redis.RedisChannelsStreamBackend` accepts
        ``stream_ttl=None`` to not set a TTL on its streams, which are then kept until
        they are deleted. Their length stays limited by ``history``.

        A ``stream_ttl`` of ``0`` or less now raises an
        :exc:`~litestar.exceptions.ImproperlyConfiguredException` when the backend is
        created. Such a value was passed to ``PEXPIRE`` as is, which made Redis delete
        the stream on every publish.

    .. change:: Show option names in full in the CLI ``--help`` output
        :type: bugfix
        :pr: 5346
        :issue: 3822

        With ``rich-click`` installed, the ``--help`` output of the CLI commands cut off
        long option names such as ``--create-self-signed-cert`` on a terminal 80 columns
        wide. The separate column for the type of an option is removed to make room for
        the names; the type is still shown after the description of the option.

    .. change:: Expire the session cookie when a server-side session is cleared
        :type: bugfix
        :pr: 5341
        :issue: 5171

        The cookie set by
        :class:`~litestar.middleware.session.server_side.ServerSideSessionBackend` after
        the session was cleared, for example with ``request.clear_session()``, still
        carried the configured ``Max-Age``. As ``Max-Age`` takes precedence over
        ``Expires``, browsers kept the ``null`` cookie and sent it with every request.
        The cookie is now set with ``Max-Age=0``, so it is removed.

    .. change:: Events: Allow emitting an event that has no listeners
        :type: feature
        :breaking:
        :pr: 5338
        :issue: 4263

        :meth:`SimpleEventEmitter.emit <litestar.events.SimpleEventEmitter.emit>`, and
        with it :meth:`Litestar.emit <litestar.app.Litestar.emit>`, no longer raises an
        :exc:`~litestar.exceptions.ImproperlyConfiguredException` if no listener is
        registered for the emitted event ID. Such an event is now ignored, so the code
        emitting an event does not need to know whether anything listens to it.
        As a consequence, a misspelled event ID is no longer reported.

    .. change:: Run ``sync_to_thread`` dependencies in the executor set with ``set_asyncio_executor``
        :type: bugfix
        :pr: 5332

        Fix a bug where a synchronous dependency declared with ``sync_to_thread=True``
        always ran in the default executor of the event loop, ignoring the one set with
        :func:`~litestar.concurrency.set_asyncio_executor`, which route handlers and
        synchronous generator dependencies use.

        Also fix a ``TypeError`` raised when a synchronous route handler run with
        ``sync_to_thread=True`` had a parameter named ``fn``.

    .. change:: OpenAPI: Add ``$dynamicRef`` and ``$dynamicAnchor`` to ``Schema``
        :type: feature
        :pr: 5331
        :issue: 4789

        Add the ``dynamic_ref`` and ``dynamic_anchor`` fields to
        :class:`~litestar.openapi.spec.schema.Schema`, for the ``$dynamicRef`` and
        ``$dynamicAnchor`` keywords of JSON Schema 2020-12.

    .. change:: Shorter ``repr`` of parameter declarations and OpenAPI spec objects
        :type: misc
        :pr: 5330
        :issue: 3379

        The ``repr`` of :class:`~litestar.params.KwargDefinition` and its subclasses, such
        as :class:`~litestar.params.QueryParameter`, and of the classes in
        :mod:`litestar.openapi.spec` no longer includes the fields that are set to their
        default value: ``repr(QueryParameter(ge=3))`` is now ``QueryParameter(ge=3)``
        instead of a listing of all of its fields. Fields declared with a
        ``default_factory`` are always included.

        This also fixes creating an :class:`~litestar.openapi.spec.open_api.OpenAPI`
        without ``servers``, which raised a :exc:`TypeError`.

    .. change:: Honour ``UVICORN_*`` environment variables in ``litestar run``
        :type: bugfix
        :pr: 5325
        :issue: 4415

        Fix a bug where ``litestar run`` ignored uvicorn's ``UVICORN_*`` environment
        variables, such as ``UVICORN_LOOP``, unless ``--reload`` or more than one
        worker was used. The application, host, port, reload and worker settings are
        always controlled by ``litestar run``, and its other options take precedence
        over the corresponding variable when given.

    .. change:: CLI: Look for the ``.env`` file in the application and current working directory
        :type: bugfix
        :breaking:
        :pr: 5324

        Fix a bug where the ``litestar`` CLI looked for the ``.env`` file to load
        starting from the directory Litestar is installed in, instead of the current
        working directory. A ``.env`` file in the project directory was only found if
        the virtual environment was located inside that directory.

        The file is now taken from the directory given with ``--app-dir`` if it has
        one, and otherwise from the current working directory or one of its parents.
        A ``.env`` file that is only reachable from the directory Litestar is
        installed in is no longer loaded.

    .. change:: Remove the unused ``PrometheusConfig.exclude_unhandled_paths`` option
        :type: misc
        :breaking:
        :pr: 5322
        :issue: 3532

        Remove ``exclude_unhandled_paths`` from
        :class:`~litestar.plugins.prometheus.PrometheusConfig`. The option had no
        effect: requests that do not match a route are never recorded.

    .. change:: Fix ``litestar run --debug`` raising an ``AttributeError``
        :type: bugfix
        :pr: 5321

        Fix a bug where ``litestar run --debug``, or ``litestar run`` with
        ``LITESTAR_DEBUG`` set, failed with
        ``AttributeError: property 'debug' of 'Litestar' object has no setter``.

        ``--debug`` and ``--pdb`` are now applied before the application is loaded,
        through the new ``LITESTAR_FORCE_DEBUG`` and ``LITESTAR_FORCE_PDB`` environment
        variables, instead of being set on the application afterwards. These variables
        take precedence over the ``debug`` and ``pdb_on_exception`` arguments of
        :class:`~litestar.app.Litestar`.

    .. change:: Fix ``RedisStore.get`` and ``ValkeyStore.get`` with a ``renew_for`` of a day or longer
        :type: bugfix
        :pr: 5320

        Fix a bug where :meth:`RedisStore.get <litestar.stores.redis.RedisStore.get>` and
        :meth:`ValkeyStore.get <litestar.stores.valkey.ValkeyStore.get>` converted a
        :class:`~datetime.timedelta` passed as ``renew_for`` with ``timedelta.seconds``,
        which drops whole days. ``timedelta(days=1)`` became ``0`` seconds and deleted
        the key instead of renewing it.

    .. change:: Add ``--env-file`` and ``--no-env-file`` options to the CLI
        :type: feature
        :pr: 5319
        :issue: 4211, 3217

        Add the ``--env-file`` option to the ``litestar`` command, to load environment
        variables from one or more specific files instead of the default ``.env``
        file, and the ``--no-env-file`` option, to not load the default ``.env`` file.
        If several files are given, later ones take precedence. Variables already set
        in the environment are never overridden.

        .. seealso::
            :ref:`usage/cli:Loading environment variables from a file`

    .. change:: Fix ``MutableScopeHeaders.__setitem__`` with more than two duplicate headers
        :type: bugfix
        :pr: 5312
        :issue: 5147

        Fix a bug where setting a header that was present more than twice raised an
        :exc:`IndexError`, or removed an unrelated header and left a stale duplicate
        in place.
    .. change:: Accept any sequence for the ``CORSConfig`` collections and treat a string as one value
        :type: bugfix
        :pr: 5315
        :issue: 4143

        Annotate ``allow_origins``, ``allow_methods``, ``allow_headers`` and
        ``expose_headers`` of :class:`~litestar.config.cors.CORSConfig` as
        :class:`~collections.abc.Sequence` instead of :class:`list`. Since ``list`` is
        invariant, a ``list[Method]`` passed as ``allow_methods`` was rejected by type
        checkers.

        A single string is now treated as one value, so ``allow_methods="*"`` is
        equivalent to ``allow_methods=["*"]``. Previously, a string was iterated
        character by character, and an ``allow_origins`` string containing a ``*``
        allowed every origin.
    .. change:: Fix the type of ``headers`` on ``ASGIStreamingResponse``
        :type: bugfix
        :pr: 5314
        :issue: 4780

        Annotate the ``headers`` parameter of
        :class:`~litestar.response.streaming.ASGIStreamingResponse` as accepting an
        iterable of ``(name, value)`` tuples, as its base class
        :class:`~litestar.response.base.ASGIResponse` already does.

    .. change:: Fix ``MemoryStore`` and ``FileStore`` treating ``expires_in=0`` as no expiry
        :type: bugfix
        :pr: 5313
        :issue: 5308

        Fix a bug where a value set with ``expires_in=0`` or ``expires_in=timedelta(0)``
        on a :class:`~litestar.stores.memory.MemoryStore` or
        :class:`~litestar.stores.file.FileStore` never expired. Such a value now
        expires immediately.

        This also applies to a
        :class:`~litestar.config.response_cache.ResponseCacheConfig` with
        ``default_expiration=0``, which cached responses indefinitely with these
        stores. Use ``default_expiration=None`` for that.

    .. change:: Escape cookie key in ``ClientSideSessionBackend`` regex
        :type: bugfix
        :pr: 5307

        Escape the configured session cookie ``key`` with ``re.escape()`` when
        compiling ``ClientSideSessionBackend.cookie_re`` so regex metacharacters
        in cookie names match literally instead of acting as wildcards or raising
        ``re.error``.

    .. change:: Fix an error response for a request without an optional layer parameter
        :type: bugfix
        :pr: 5303

        Fix a bug where a request returned a ``500`` (``4500`` for WebSocket handlers)
        status code if a layer parameter was declared as ``required=False``, no route
        handler or dependency declared that parameter, and the route handler declared
        and requested a dependency.

    .. change:: Always close file uploads when a guard raises an exception
        :type: bugfix
        :pr: 5302

        Fix a bug where ``UploadFile`` instances were not closed, if a guard read
        :meth:`~litestar.connection.Request.form`, and raised an exception
        afterwards.

    .. change:: DI: Lazy seeding
        :type: feature
        :pr: 5301

        Allow passing seeds to a DI context after it has been created, if
        ``allow_lazy_seeds=True``. :meth:`DIContext.seed <litestar.di.DIContext.seed>`,
        can be used to supply seeds that have been left out during the context's
        creation. Trying to resolve a missing seed, or to nest a context in one with a
        missing seed, will raise :exc:`~litestar.di.exceptions.MissingSeedError`.

    .. change:: Channels: Redis backends use ``key_prefix`` and the exact channel name
        :type: bugfix
        :breaking:
        :pr: 5288

        :class:`~litestar.channels.backends.redis.RedisChannelsStreamBackend` upper-cased
        channel names to build its stream keys, so channels whose names differed only by
        case shared one stream and one history. The stream key now contains the channel
        name as given. The key of a channel whose name is not all upper case changes:
        for such channels, instances running an earlier version do not exchange events
        with upgraded ones, and the history stored before the upgrade is not returned.

        :class:`~litestar.channels.backends.redis.RedisChannelsPubSubBackend` ignored
        ``key_prefix`` and always used the channel name as the Redis channel, so
        applications with different prefixes on the same Redis received each other's
        events. ``key_prefix`` now defaults to ``None``, which keeps using the channel
        name; if a prefix is given, the Redis channel is ``<key_prefix>_<channel>``.
        Applications that already pass ``key_prefix`` to this backend therefore change
        Redis channel: they no longer exchange events with instances running an earlier
        version or with other clients using the channel name. Remove the argument to
        keep the previous behaviour.

    .. change:: Channels: Apply concurrent subscription changes together in the psycopg backend
        :type: bugfix
        :pr: 5287

        :class:`~litestar.channels.backends.psycopg.PsycoPgChannelsBackend` stopped and
        restarted its listener for every ``LISTEN`` and ``UNLISTEN``, one at a time,
        each waiting up to 0.1 seconds. With many clients subscribing to and
        unsubscribing from channels at the same time, a subscription could wait for
        seconds. The listener now applies all pending changes together between two
        polls, so a change waits for the current poll and the changes applied with it
        instead of one poll for each change requested before it.

    .. change:: Channels: Skip events that cannot be sent as text
        :type: bugfix
        :pr: 5286

        With ``ws_send_mode="text"`` (the default), an event that was not valid UTF-8
        stopped the WebSocket handlers created by
        :class:`~litestar.channels.plugin.ChannelsPlugin` from sending any further event
        to the clients subscribed to its channel, while their connections stayed open.
        Such an event is now skipped and logged.

    .. change:: Channels: Limit the subscriber backlog by default
        :type: feature
        :breaking:
        :pr: 5285

        The backlog of a channels :class:`~litestar.channels.subscriber.Subscriber` was
        unlimited by default, so a recipient that did not consume its events, such as a
        WebSocket client that stopped reading, made it grow without bound.

        ``subscriber_max_backlog`` of :class:`~litestar.channels.plugin.ChannelsPlugin`
        now defaults to ``1000`` events; with the default ``backoff`` strategy, new events
        are dropped for a subscriber while its backlog is full. The ``dropleft`` strategy,
        which had no effect without a limit, now drops the oldest event instead. Pass
        ``subscriber_max_backlog=None`` to remove the limit.

        Events are handed to the subscribers at most ``subscriber_max_backlog`` at a time,
        so a subscriber that processes its backlog without waiting, such as one sending
        to a WebSocket client that reads, still receives a burst of more events than the
        limit. One that has to wait while processing an event receives about as many
        events of such a burst as its backlog holds. Of a history of more entries than the
        limit, the newest are kept.

        .. seealso::
            :doc:`/usage/channels`

    .. change:: Channels: Reject channel names PostgreSQL would truncate
        :type: bugfix
        :pr: 5284

        PostgreSQL truncates channel names to 63 bytes. With
        :class:`~litestar.channels.backends.psycopg.PsycoPgChannelsBackend`, an event
        published to a longer name was delivered to the subscribers of the truncated
        name, and not to its own; with
        :class:`~litestar.channels.backends.asyncpg.AsyncPgChannelsBackend`, the
        subscribers of a longer name never received anything. Both backends now raise a
        :exc:`~litestar.channels.plugin.ChannelsException` when subscribing or publishing
        to a channel name that is longer than 63 bytes or contains a NUL character, at
        which psycopg also cut the name. A channel passed to ``channels`` with such a
        name raises on startup.

    .. change:: Channels: Keep delivering events after a backend error
        :type: bugfix
        :pr: 5283

        If streaming events from the backend raised, for example because the connection
        to Redis was lost, the :class:`~litestar.channels.plugin.ChannelsPlugin` stopped
        delivering events to its subscribers for good and raised the error again on
        shutdown. The error is now logged and the stream is started again after one
        second, so the Redis backends deliver events again once Redis is reachable. The
        delay can be set with the new ``backend_retry_delay`` argument of the plugin.
        The PostgreSQL backends do not reconnect their listener connection.

    .. change:: Run dependencies and ``before_request`` hooks before serving a cached response
        :type: bugfix
        :pr: 5217

        Fix a bug where a cached response was served before ``before_request`` hooks,
        parameter parsing and dependencies ran, so access checks done there were
        skipped on a cache hit. The cache is now checked just before the handler is
        called, so hooks, parameter validation and dependencies run on every request.
        Responses returned before the handler is called, such as a ``before_request``
        result or a dependency error, are no longer cached.

    .. change:: Layer parameters as a sequence
        :type: feature

        ``parameters`` on the application, routers, controllers, and route handlers can
        now be declared as a sequence, e.g.
        ``parameters=[QueryParameter(name="limit", annotation=int, gt=0)]``.

        Compared to the old declaration, using the mapping's key to refer to both the
        name of the parameter on the request, and to determine if any handler on the
        layer refers to the same layer parameter via the handler's function parameter
        name, the sequence declaration only matches via one canonical name: That
        explicit passed to the parameter.

        As a consequence:

        - A parameter declared in a handler or dependency provider will match a
          parameter with the same ``name``, either by explicitly declaring a ``name``
          argument, or by using a marker on a function parameter with the same name.
          For a layer parameter ``QueryParameter(name="limit"; annotation=int, gt=0)``,
          both of these will match it: ``limit: FromQuery[int]``,
          ``page_size: Annotated[int, QueryParameter(name="limit")]``
        - A matching parameter declared in a handler or dependency provider will
          override a layer parameter if it defines any constraints itself

        That is to say, layer parameters defined in the new way now behave the same as
        any other parameter declaration in Litestar, with the declaration on the lowest
        layer always overriding that of layers above it.

        Declaring layer parameters as a mapping is deprecated in 3.0, and will be
        removed in 4.0.

        .. seealso::
            :ref:`usage/routing/parameters:layered parameters`

    .. change:: Override a layer parameter with a parameter declared in a handler / DI provider of the same name
        :type: bugfix
        :breaking:

        A handler or dependency parameter with a parameter marker, named like the key
        of a layer parameter given in a mapping, replaces it for that handler, unless
        its marker is of the layer parameter's kind and has no arguments (e.g.
        ``limit: FromQuery[int]``), which uses the layer's declaration. Previously:

        Fix a bug that would cause overrides and merging of layer parameter to not
        always occur as expected. In particular:

        - A marker that only set documentation field, (e.g.
          ``limit: Annotated[int, QueryParameter(description="...")]``) was ignored in
          the OpenAPI schema, which instead only documented the layer parameter
        - A marker of another type, and without arguments declared after a layer
          parameter received the value of the layer parameter (e.g.
          ``limit: FromHeader[int]`` on a handler with
          ``parameters={"limit": QueryParameter(annotation=int)}`` would make ``limit``
          a query parameter)
        - A dependency parameter with the same name as a layer parameter raised an
          exception during OpenAPI schema generation

    .. change:: Limit the size of the default response cache store
        :type: bugfix
        :breaking:
        :pr: 5280

        The :class:`~litestar.stores.memory.MemoryStore` created by default for the
        response cache had no size limit. Since the cache key includes the query
        string, requests with distinct query strings to a cached route made it grow
        without bound.

        This store is now limited to 100 MB of keys and values, and to 100,000 entries;
        once it is full, the oldest entries are deleted. A store registered explicitly,
        or created by a user-supplied
        :class:`~litestar.stores.registry.StoreRegistry`, is not changed.

    .. change:: ``MemoryStore``: Add ``max_size`` and ``max_entries``
        :type: feature
        :pr: 5280

        :class:`~litestar.stores.memory.MemoryStore` can be limited with the new
        ``max_size`` (total size of the keys and values in bytes) and ``max_entries``
        parameters; when a limit is exceeded, the oldest values are deleted. No limit is
        applied by default.

    .. change:: DTO: Store DTO backends on the route handler
        :type: misc
        :breaking:
        :pr: 5266

        A route handler keeps the backends of its DTOs, instead of the DTO class keeping
        them for every handler. This changes two methods that custom DTOs may override
        or call:
        :meth:`~litestar.dto.base_dto.AbstractDTO.create_for_field_definition` returns
        the backend it builds, where it returned ``None``, and
        :meth:`~litestar.dto.base_dto.AbstractDTO.create_openapi_schema` takes the
        ``route_handler`` instead of a ``handler_id``.

    .. change:: DTO: Remove the non-codegen DTO backend
        :type: misc
        :breaking:

        DTOs always transfer data through the codegen backend, the default since
        ``2.8.0``. The ``DTOConfig.experimental_codegen_backend`` option and the private
        ``DTOCodegenBackend`` class are removed.

    .. change:: Remove ``AbstractMiddleware`` and ``MiddlewareProtocol``
        :type: feature
        :pr: 5245
        :issue: 4009
        :breaking:

        Remove ``AbstractMiddleware`` and ``MiddlewareProtocol``. Use
        :class:`~litestar.middleware.ASGIMiddleware` instead.

        .. seealso::
            :ref:`asgi-middleware-migration`

    .. change:: Migrate ``OpenTelemetryInstrumentationMiddleware`` to ``ASGIMiddleware``
        :type: feature
        :pr: 5244
        :issue: 4009
        :breaking:

        :class:`~litestar.plugins.opentelemetry.OpenTelemetryInstrumentationMiddleware`
        has been moved from the legacy ``AbstractMiddleware`` base to
        :class:`~litestar.middleware.ASGIMiddleware`, as part of migrating all built-in
        middleware off the legacy bases.

        The middleware keeps its
        :class:`~litestar.plugins.opentelemetry.OpenTelemetryConfig`-based constructor,
        but no longer takes an ``app`` argument, and ``config`` is now keyword-only. Code
        that wrapped an ASGI app directly must apply the instance to it instead:

        .. code-block:: python

            # before
            asgi_app = OpenTelemetryInstrumentationMiddleware(next_app, config)

            # after
            asgi_app = OpenTelemetryInstrumentationMiddleware(config=config)(next_app)

        ``OpenTelemetryConfig.middleware`` and ``OpenTelemetryPlugin.middleware`` return a
        middleware instance instead of a ``DefineMiddleware``, and wrapping the middleware
        in ``DefineMiddleware`` raises a ``TypeError`` at startup.
        ``OpenTelemetryPlugin.middleware`` now uses
        :attr:`~litestar.plugins.opentelemetry.OpenTelemetryConfig.middleware_class`,
        which was ignored when the middleware was registered through
        ``plugins=[OpenTelemetryPlugin(config)]``.

        Subclasses set via
        :attr:`~litestar.plugins.opentelemetry.OpenTelemetryConfig.middleware_class` must
        rename ``__call__`` to ``handle``, which receives the OpenTelemetry-wrapped next
        ASGI app as an additional ``next_app`` argument, and drop the ``app`` parameter
        from an overridden ``__init__``. Class-level ``exclude``, ``exclude_opt_key`` and
        ``scopes`` overrides are no longer read; set them on the ``OpenTelemetryConfig``
        instead. The ``app``, ``exclude_pattern`` and ``open_telemetry_middleware``
        attributes have been removed, and ``scopes`` is now a tuple that also includes
        ``ScopeType.ASGI``.

    .. change:: Add option to run the ASGI lifespan protocol for ``asgi`` handlers
        :type: feature

        Add a flag ``lifespan`` to :func:`~litestar.handlers.asgi`, defaulting to
        ``False``. When set to ``True``, the ASGI lifespan protocol will be ran for the
        handler, after the host app's ``on_startup`` hooks.

    .. change:: Add ``copy_state`` option to ASGI route handlers
        :type: feature

        Add a ``copy_state`` flag to :func:`~litestar.handlers.asgi`, defaulting to
        ``False``. It works similar to ``copy_scope``, and, if set, the mounted
        application will receive a shallow copy of ``scope["state"]``, so values it sets
        there are not seen by the outer application.

    .. change:: Don't allow layer parameters without an associated type
        :type: bugfix
        :breaking:
        :pr: 5247

        Fix a bug that would cause the constraints of a layer parameter, e.g.
        ``parameters={"limit": QueryParameter(gt=0)}``, to be silently ignored if no
        type information was associated with it. That is, it was declared without an
        explicit ``annotation=`` and did not correspond to any declared parameter in a
        handler or dependency provider.

        Since these cases are ambiguous (no type declared anywhere means there's no
        type to provide in the OpenAPI schema, and no type to validate against), they
        will now raise an :exc:`ImproperlyConfiguredException`.

    .. change:: Add ``documentation_only`` to parameter declarations
        :type: feature
        :pr: 5247

        Add :attr:`~litestar.params.ParameterKwarg.documentation_only`. If set, the
        constraints of a parameter are included in the OpenAPI schema, but not applied
        to the value of a request.

    .. change:: DTO: Identify the data a handler receives through its body marker
        :type: misc
        :breaking:
        :pr: 5242

        Refactor :meth:`~litestar.dto.base_dto.AbstractDTO.create_for_field_definition`
        and :meth:`~litestar.dto.base_dto.AbstractDTO.create_openapi_schema` to identify
        request vs. response body by the markers on the parameter itself, instead of its
        name (``data``).

    .. change:: Apply the DTO of a handler to a request body declared only in a dependency provider
        :type: bugfix
        :breaking:
        :pr: 5241

        Fix a bug that occurred when a request body was only declared in a dependency
        provider of a handler, with that handler setting a ``dto=``. The request body
        would not be decoded by the DTO, and would receive the raw DTO data, e.g. a
        ``dict``. The DTO will now always be taken into consideration, independent of
        the point the request body is declared.

    .. change:: Deprecate request parameters ``Headers``, ``QueryParams``, ``RequestCookies`` and ``Scope``
        :type: feature
        :pr: 5238

        Deprecate
        :class:`~litestar.datastructures.Headers`, :data:`~litestar.params.QueryParams`,
        :data:`~litestar.params.RequestCookies`, and :data:`~litestar.types.Scope` as
        request parameters.

        :class:`~litestar.connection.ASGIConnection`\ 's ``headers``, ``query_params``,
        ``cookies``, or ``scope`` attributes should be used instead.

    .. change:: OpenAPI: Generate model schemas with pydantic and msgspec
        :type: feature
        :breaking:
        :pr: 5237

        The OpenAPI schemas of pydantic models are generated by pydantic, and those of
        dataclasses, msgspec Structs, ``TypedDict``\ s and attrs classes by msgspec, so the
        document describes the data the server accepts and returns. The schemas of DTO
        transfer models, of models handled by third-party schema plugins and of models
        msgspec cannot decode are still generated by Litestar.

        The generated document changes:

        - Component shapes follow the library, e.g. pydantic adds property titles, and
          same-named models are named after their module (``app.a.Item``).
        - Class docstrings become component descriptions.
        - A model whose request and response schemas differ gets two components,
          ``<Name>-Input`` and ``<Name>-Output``.
        - ``__schema_name__`` names the component, not only its title, and is not inherited
          by subclasses.
        - Metadata set where a model is used, such as a ``description`` on a request body,
          and examples generated with ``create_examples=True`` are set on an ``allOf``
          wrapper around the reference, and no longer modify the shared component.
        - Generated request examples of pydantic models use the keys validation accepts.
        - A :class:`~litestar.params.KwargDefinition` on a field of a model msgspec or
          pydantic documents only sets the field's ``title``, ``description`` and
          ``examples``; constraints such as ``ge`` or ``max_length`` are no longer
          documented, since the server does not enforce them on these fields.
        - pydantic types documented outside a model, such as an ``EmailStr`` response, have
          pydantic's schema, e.g. ``SecretStr`` is a ``writeOnly`` string with
          ``format: password``.
        - In schemas the libraries generate, keys in pydantic's ``json_schema_extra`` or
          msgspec's ``Meta(extra_json_schema=...)`` that are not JSON schema keywords
          Litestar can convert, such as ``x-*`` or ``externalDocs``, are left out with a
          :class:`~litestar.exceptions.LitestarWarning`.
        - Response schemas use aliases according to the ``prefer_alias`` option of
          :class:`~litestar.plugins.pydantic.PydanticPlugin` or
          :class:`~litestar.plugins.pydantic.PydanticInitPlugin`, which serialize the models.
          ``PydanticSchemaPlugin(prefer_alias=True)`` has no effect and emits a
          :class:`~litestar.exceptions.LitestarWarning`.
        - The TypeScript converter converts ``anyOf`` to a union and skips ``allOf`` members
          that only list required keys, such as the accepted keys in pydantic request schemas.

        Building the schemas of pydantic models takes about twice as long. This is a one-time
        cost, paid when the schema is first accessed.

        Removed and changed APIs:

        - The ``pydantic`` extra requires pydantic 2.11 or later.
        - ``PydanticSchemaPlugin.for_pydantic_model`` and
          ``litestar.plugins.pydantic.plugins.schema.PYDANTIC_TYPE_MAP`` are removed.
          pydantic models are always documented by pydantic, including as field types of DTO
          transfer models. Customize a model schema with pydantic's own options, such as
          ``json_schema_extra`` or ``WithJsonSchema``, or override ``to_openapi_schema`` in a
          subclass of :class:`~litestar.plugins.pydantic.PydanticSchemaPlugin` and return
          your own schema.
        - In ``litestar.plugins.pydantic.utils``, ``get_model_info()`` and
          ``create_field_definitions_for_computed_fields()`` no longer take ``prefer_alias``,
          ``is_pydantic_root_model()`` is removed, and ``PydanticModelInfo`` no longer has
          ``pydantic_version``, ``title``, ``example`` and ``is_generic``.

        For schema plugin authors:

        - What ``to_openapi_schema`` of the built-in schema plugins
          (:class:`~litestar.plugins.pydantic.PydanticSchemaPlugin`,
          :class:`~litestar.plugins.attrs.AttrsSchemaPlugin` and the dataclass, ``Struct`` and
          ``TypedDict`` plugins) returns is unspecified and may be a placeholder reference: a
          subclass calling ``super()`` may return it unchanged or wrap it, but changing it no
          longer changes the component.
        - ``SchemaRegistry.from_reference()`` raises
          :class:`~litestar.exceptions.ImproperlyConfiguredException` for the placeholder;
          ``SchemaRegistry.component_for()`` returns ``None`` for it.

        .. seealso::

            :ref:`usage/openapi/schema_generation:Model schemas`

    .. change:: Stop ``PydanticDTO`` from removing keys from a model field's ``json_schema_extra``
        :type: bugfix
        :pr: 5237

        Fix a bug where a ``PydanticDTO`` would remove the DTO field marker and the
        ``example`` key from the ``json_schema_extra`` of a pydantic model field, changing
        the model's own field information.

    .. change:: OpenAPI: Document IP networks and interfaces with the ``ipv4-cidr`` and ``ipv6-cidr`` formats
        :type: bugfix
        :issue: 5049
        :pr: 5237
        :breaking:

        :class:`ipaddress.IPv4Network`, :class:`ipaddress.IPv4Interface`,
        :class:`ipaddress.IPv6Network` and :class:`ipaddress.IPv6Interface` were documented
        with the ``ipv4`` and ``ipv6`` formats, which their values, such as ``192.168.0.0/24``,
        do not satisfy. They are now documented with the ``ipv4-cidr`` and ``ipv6-cidr``
        formats of the OpenAPI format registry, available as ``OpenAPIFormat.IPV4_CIDR`` and
        ``OpenAPIFormat.IPV6_CIDR``, including in pydantic models, whose schemas would
        otherwise carry pydantic's own ``ipv4network`` and ``ipv4interface`` formats. In
        pydantic models and parameters, pydantic's ``IPvAnyAddress``, ``IPvAnyInterface`` and
        ``IPvAnyNetwork`` are documented as an ``anyOf`` of the IPv4 and IPv6 formats instead
        of pydantic's ``ipvany*`` formats. ``PydanticDTO`` still documents these three types
        as strings without a format.

    .. change:: OpenAPI: Document DTOs that forbid unknown fields with ``additionalProperties: false``
        :type: bugfix
        :pr: 5237
        :breaking:

        The schemas of DTOs configured with ``forbid_unknown_fields=True``, including
        ``PydanticDTO`` over a model with ``extra="forbid"``, did not state that unknown fields
        are rejected. Their component schemas now set ``additionalProperties`` to ``false``,
        like those of the models they are generated from.
    .. change:: OpenAPI: Load Redoc 3 in the Redoc page
        :type: bugfix
        :breaking:
        :pr: 5235

        Fix the page of :class:`~litestar.openapi.plugins.RedocRenderPlugin`, which stayed blank since Redoc 3 was
        released: the plugin loaded the ``latest`` Redoc bundle as a classic script and called ``Redoc.init``, while
        the Redoc 3 bundle is an ES module. The page now imports ``init`` from the bundle as a module, and the
        default ``version`` is ``"v3.1.0"`` instead of ``"latest"``. A ``version`` or ``js_url`` must now refer to a
        Redoc 3 bundle.

    .. change:: OpenAPI: Update the default versions of Swagger UI and Stoplight Elements
        :type: misc
        :pr: 5235

        :class:`~litestar.openapi.plugins.SwaggerRenderPlugin` now loads Swagger UI 5.35.0 instead of 5.18.2, and
        :class:`~litestar.openapi.plugins.StoplightRenderPlugin` loads Stoplight Elements 9.0.29 instead of 7.7.18.

    .. change:: Apply the constraints of a layer parameter to corresponding handler / DI parameters
        :type: bugfix
        :breaking:
        :pr: 5227

        Fix a bug that would cause the constraints of a layer parameter, e.g.
        ``parameters={"limit": QueryParameter(gt=0)}``, to not be applied for a
        corresponding handler or dependency parameter.

    .. change:: Apply the ``type_decoders`` of a handler to that handler only
        :type: bugfix
        :pr: 5227

        Fix a bug that would leak the type decoder of a request parameter to other
        handlers without that decoder.

    .. change:: Run all parts of sync generator dependencies in a worker threads
        :type: bugfix
        :breaking:
        :pr: 5227

        Run all code of a synchronous generator dependency in threads. Previously, code
        up until the first ``yield`` would run on the main thread.

        All of the generator's code runs in a shared :class:`contextvars.Context`.

    .. change:: Drop reserved keyword arguments in handlers and DI
        :type: feature
        :breaking:
        :pr: 5227

        Drop the special meaning of the "reserved keyword arguments" in handlers and DI
        providers.

        The parameter names can now freely be used and assigned, as their meaning is
        derived from their respective annotation:

        - ``data``
        - ``body``
        - ``request``
        - ``socket``
        - ``state``

        ``litestar.constants.RESERVED_KWARGS``, ``litestar.constants.SKIP_VALIDATION_NAMES``,
        ``FieldDefinition.is_non_marker_parameter_field`` and ``ParameterKwarg.is_marker``
        are removed.

    .. change:: Don't overwrite a handler parameter with a dependency of the same name
        :type: bugfix
        :breaking:
        :pr: 5227

        Fix a bug that would overwrite a request parameter in a handler with
        dependency of the same name. Request parameters now follow the same rule as
        dependencies: Last declared wins. Since a parameter in a handler is always
        declared last, it will always win against a dependency of the same name.

        The OpenAPI schema already documented this correctly.

    .. change:: OpenAPI: Exclude a layer parameter with ``include_in_schema=False`` from the schema
        :type: bugfix
        :pr: 5227

        Fix a bug that would cause a layer parameter declared with
        ``include_in_schema=False`` to still be included in the OpenAPI schema, if it
        was also consumed by a handler of a dependency of that handler.

    .. change:: OpenAPI: Document header parameters case insensitively across handlers and dependencies
        :type: bugfix
        :pr: 5227

        Fix a bug that would cause header parameters declared with different casings
        (e.g. ``X-Token`` and ``x-token``) to be documented as two distinct parameters,
        if one of them was declared in a dependency and one in a handler.

    .. change:: OpenAPI: Fix schema generation for request body declared only in a dependency provider and a DTO set
        :type: bugfix
        :pr: 5227

        Fix a bug that occurred when a request body was only declared in a dependency
        provider of a handler, with that handler setting a ``dto=``. The schema would be
        generated from the raw model, not the DTO transformed one. The schema now takes
        the DTO into consideration, independent of the point the request body is
        declared.

    .. change:: OpenAPI: Document the default of a handler parameter that's also a layer parameter
        :type: bugfix
        :pr: 5227

        Fix a bug that would document a handler / DI parameter declared with a default,
        *and* corresponding to a layer parameter *without a default*, as required and
        without a default.

        The parameter is now correctly documented as not required, and with its default.

    .. change:: Raise an exception at startup for variadic handler / DI parameters
        :type: bugfix
        :pr: 5227

        Raise an exception at startup if a handler or DI provider declares variadic
        parameters (``*args`` or ``**kwargs``).

        Previously, ``*args`` would fail every request with a ``500`` error, and
        ``**kwargs`` would implicitly declare a query parameter named ``kwargs``.

    .. change:: Raise an exception if a generator dependency yields more than once
        :type: bugfix
        :breaking:
        :pr: 5227

        Raise an exception if a generator dependency ``yield``\ s more than once.
        Previously, no exception was raised, and the code after the second ``yield``
        never ran.

    .. change:: Raise a startup exception if an unmarked handler parameter is named like a layer parameter
        :type: bugfix
        :breaking:
        :pr: 5227

        A handler parameter without a marker raises
        :class:`~litestar.exceptions.ImproperlyConfiguredException` at startup. Ensure
        this is also the case if it is named like a layer parameter.

    .. change:: Raise a startup exception if a request body is declared in a ``GET`` or websocket handler, or any of its dependencies
        :type: bugfix
        :breaking:
        :pr: 5227

        Raise a startup exception if a ``GET`` HTTP or a WebSocket handler, or any of
        their dependencies declare a request body.

        Previously, declaring a body for such handlers in a dependency would work, and
        the body would be passed as ``b""``, ignoring a possible default. Requests to
        a WebSocket handler with such a declaration would fail.

    .. change:: Fix channel subscriptions hanging after a send error or a full backlog
        :type: bugfix
        :pr: 5218

        Fix a bug where a channel subscription could hang forever, keeping the
        subscriber registered: after an error while sending an event (for example to a
        disconnected WebSocket client), after a ``dropleft`` backlog had overflowed,
        when unsubscribing or replaying history with a full ``backoff`` backlog, or when
        a WebSocket client stopped reading before disconnecting. The send error is now
        logged, a full backlog no longer blocks, and the WebSocket handler no longer
        waits to send queued events after the client disconnects.

    .. change:: Keep publishing channel messages after a backend error
        :type: bugfix
        :pr: 5213

        Fix a bug that stopped :class:`~litestar.channels.plugin.ChannelsPlugin` from publishing
        any further messages after the backend raised an error for one of them, for
        example a payload over the PostgreSQL ``NOTIFY`` size limit. Messages were
        queued but never sent, and shutting down the application hung. The error is
        now logged and publishing continues.

    .. change:: Do not cache parsed url-encoded form bodies
        :type: bugfix
        :pr: 5212

        Fix a bug that kept up to 1024 url-encoded request bodies and their parsed
        values in memory, so distinct large form submissions could grow memory until
        the process ran out. Url-encoded bodies are no longer cached.

    .. change:: Only accept known charsets for multipart form fields
        :type: bugfix
        :pr: 5211
        :breaking:

        Fix a bug that decoded multipart form fields with any Python codec named in the
        part's ``charset``. Codecs such as ``punycode`` decode in quadratic time and
        blocked the event loop, every unknown charset name was cached for the lifetime
        of the process, and an unknown charset or undecodable data caused a 500.

        Only charsets listed in the new ``multipart_form_allowed_charsets`` parameter of
        :class:`~litestar.app.Litestar` are accepted now; other charsets and invalid data
        return a 400. The default,
        ``litestar.constants.DEFAULT_MULTIPART_FORM_ALLOWED_CHARSETS``, accepts UTF-8,
        ASCII and ISO-8859-1, and any alias Python knows for them. Other charsets, such
        as ``windows-1252`` or ``shift_jis``, must now be added explicitly.

    .. change:: Only strip ``root_path`` from the start of the request path
        :type: bugfix
        :pr: 5209

        Fix a bug that removed the ``root_path`` from anywhere in the request path when
        routing, instead of only from its start. With a ``root_path`` of ``/api``, a
        request to ``/public/api/admin`` was routed to ``/admin``.

    .. change:: Fix the paths of the ``OPTIONS`` handler added under an app with a ``path``
        :type: bugfix
        :pr: 5208

        Fix a bug that gave the ``OPTIONS`` handler Litestar adds to a route the app's
        ``path`` twice in its ``paths``, e.g. ``/api/api/members`` on an app with
        ``path="/api"``. The handler was served under the correct path.

    .. change:: Call ``after_exception`` hooks once for an exception on a route with middleware
        :type: bugfix
        :pr: 5203

        Fix a bug that, on a route with middleware, an exception that no exception
        handler creates a response for, ``after_exception`` hooks and
        ``pdb_on_exception`` would be called multiple times (once by the exception
        handling layer of the middleware and once by the application's).

        They are called exactly once per exception instance now.

    .. change:: Remove support for trio
        :type: feature
        :breaking:
        :pr: 5201

        Trio is no longer supported. ``set_trio_capacity_limiter`` and
        ``get_trio_capacity_limiter`` are removed from :mod:`litestar.concurrency`, along with
        ``litestar.types.AnyIOBackend`` and the ``backend`` parameter of
        :class:`~litestar.testing.TestClient` and :func:`~litestar.testing.create_test_client`.
        :func:`~litestar.concurrency.sync_to_thread` raises ``RuntimeError`` when called from
        trio. ``sniffio`` is no longer a dependency.

    .. change:: Remove the ``litestar.pagination`` module
        :type: feature
        :breaking:
        :pr: 5199
        :issue: 4009

        The ``ClassicPagination``, ``OffsetPagination`` and ``CursorPagination`` containers,
        the six abstract paginator base classes and the internal OpenAPI schema plugin for
        the containers have been removed.

        ``OffsetPagination`` was re-exported from ``advanced_alchemy.service`` whenever that
        package was installed, so import it from there instead, adding Advanced Alchemy as a
        dependency if the application did not already have it. The other two containers and
        the paginator bases have no replacement; declare the container you need as a generic
        dataclass of your own. Every paginated handler's OpenAPI schema is now a ``$ref``
        component with ``required`` fields and without the plugin's per-field descriptions,
        so regenerate any client generated from the document.

    .. change:: DI: Correctly set Pydantic dependency fields as required without a default
        :type: bugfix
        :pr: 5195

        Fix a bug, causing a Pydantic model used as a dependency to fail at startup with
        ``Missing declaration for parameter`` for each of its fields without a marker,
        since ``PydanticDIPlugin`` marked them as dependencies only in the signature,
        not in the type hints used by the rest of the machinery.

    .. change:: DI: Correctly set ``msgspec.Struct`` dependency fields as required without a default
        :type: bugfix
        :pr: 5194

        Fix a bug that would implicitly give a field of an ``msgspec.Struct`` used as
        a dependency a default of ``msgspec.NODEFAULT`` and mark it as optional.
        Struct fields without a default are now correctly marked as required.

    .. change:: Parse every ``cookie`` header of a request
        :type: bugfix
        :breaking:
        :issue: 5177

        Only the first ``cookie`` header was parsed into
        :attr:`~litestar.connection.ASGIConnection.cookies`. Over HTTP/2 and HTTP/3 the
        header may repeat, and browsers send one per cookie, so every cookie but those in
        the first header went missing. All ``cookie`` headers are now parsed, joined with
        the ``"; "`` delimiter :rfc:`9113` and :rfc:`9114` prescribe.

        A cookie name sent more than once now keeps its first value, where it kept its last
        one before, following the :rfc:`6265` ordering that serialises the cookie of the
        longer path first. Scope a cookie holding a session or a CSRF token with the
        ``__Host-`` prefix so that a cookie of the same name, set under a longer path,
        cannot take precedence over it. ``cookies`` of
        :class:`~litestar.middleware.logging.LoggingMiddleware`'s response log likewise
        holds the first of several ``set-cookie`` headers of one name, not the last.

    .. change:: Restore a session split across several cookies over HTTP/2 and HTTP/3
        :type: bugfix
        :issue: 5177

        A session too large for one cookie is stored across several, named ``session-0``,
        ``session-1`` and so on. Over HTTP/2 and HTTP/3 only the chunks carried by the first
        ``cookie`` header were read, and
        :class:`~litestar.middleware.session.client_side.ClientSideSessionBackend` yields an
        empty session when it cannot decode the value in full, so such a session was
        silently dropped and the user logged out. Every chunk is now read.

    .. change:: Send repeated headers separately from the test client
        :type: bugfix
        :breaking:
        :issue: 5177

        The test client merged headers of the same name into one comma-joined header, which
        is invalid for ``cookie``, and left a request carrying a repeated header impossible
        to simulate. Repeated headers now reach the application as they were given, on
        requests and on :meth:`~litestar.testing.TestClient.websocket_connect`, which
        dropped all but the last of them.

        A test passing a header of the same name twice is affected: the application now
        receives the two values it was given, rather than one comma-joined value. Header
        values are also passed on as the bytes they were given in, where they were decoded
        and re-encoded as UTF-8 before.

    .. change:: Fix ``Optional`` / ``Any`` + ``required=False`` + without default parameters receiving ``Empty``
        :type: bugfix
        :breaking:
        :pr: 5185

        Fix a bug that would cause a request parameter typed ``Optional`` or ``Any``,
        *and* declared without a default *and* annotated as ``required=False`` to
        receive the ``Empty`` sentinel when that parameter was missing from the request.

        A parameter annotated ``required=False`` that is consumed by any handler or
        dependency, and does not have a default, now raises
        :class:`~litestar.exceptions.ImproperlyConfiguredException` at startup.

        This includes a marker for a parameter also declared as a layer parameter
        with ``required=False``. Layer parameters that are *not* consumed are not
        affected by this.

    .. change:: Fix ``ModuleNotFoundError`` when Pydantic or attrs are not installed
        :type: bugfix
        :issue: 5142

        Fix a bug that would raise :exc:`ModuleNotFoundError` when attrs or Pydantic
        were not installed.

    .. change:: ServerSideSessionBackend: Prevent storing empty sessions and session cookies for every request
        :type: bugfix
        :issue: 5182
        :pr: 5172

        Fix a bug where ``ServerSideSessionBackend`` would store an empty session under
        a new session ID and set a session cookie for every request, even when that
        request did not have a session cookie attached.

        The fixed backend will now only store a session if the client has a session
        cookie set. Empty sessions for a request with a session cookie will now also
        be deleted reliably.

    .. change:: Apply ``allow_symlinks_outside_directory=False`` to every part of a static file's path
        :type: bugfix
        :pr: 5181

        Fix a bug that would resolve symlinks only for the directory path, not the file
        path, when ``allow_symlinks_outside_directory=False``. The whole path is now
        always resolved.

    .. change:: Match mounted ASGI apps on path segments
        :type: bugfix
        :pr: 5178
        :issue: 5173
        :breaking:

        A mount matched any path merely *starting with* its path string, so a mount on
        ``/admin`` served ``/administrator``, handing the mounted app ``istrator/`` as its
        path. A mount now matches only its own path and sub-paths of it, ``/admin`` and
        ``/admin/...``, and ``/`` still mounts everything that no more specific mount
        claims.

        Of several mounts matching a path, the longest one now receives the request, so a
        mount nested under another, e.g. ``/admin/inner`` under ``/admin``, is reachable.
        This also fixes mounts sharing a prefix shadowing one another, and mount paths
        containing regex metacharacters, which raised ``500 - Internal Server Error`` or
        failed application startup.

        An application relying on a mount absorbing sibling paths that merely share its
        prefix now receives ``404 - Not Found`` for them. Mount the application one path
        segment higher, or declare the sibling path as a further path of the mount, e.g.
        ``@asgi(["/admin", "/administrator"], is_mount=True)``.

    .. change:: Default ``copy_scope`` to ``True`` for ASGI handlers
        :type: feature
        :breaking:
        :pr: 5164

        Every ``asgi`` handler, mounted or not, now receives a copy of the ASGI ``scope``,
        so the wrapped application can no longer add, replace or remove top-level scope
        keys seen by the outer application. The default was ``None``, which passed the
        original scope through, warned at registration and warned again when the wrapped
        application mutated the scope; both warnings are gone.

        The copy is shallow, so nested values such as ``scope["state"]`` are still shared
        with the outer scope.

        Set ``copy_scope=False`` where the wrapped application is meant to communicate with
        the outer application through the scope, for example by writing ``scope["user"]``
        for outer middleware to read, or by calling ``Request.set_session`` or
        ``Request.clear_session``. All of these now fail silently.

    .. change:: Remove support for declaring ``DTOField`` via Pydantic's ``Field.extra``
        :type: feature
        :breaking:
        :pr: 5163

        Declaring a ``DTOField`` through Pydantic's ``Field.extra``, that is
        ``Field(**dto_field("read-only"))``, is no longer supported. The mark was already
        ignored in 2.x and only emitted a deprecation warning. Remove the declaration and
        use ``Annotated[int, DTOField(mark="read-only")]`` instead; leaving it in place can
        make OpenAPI schema generation fail.

    .. change:: Remove the deprecated ``ExperimentalFeatures.DTO_CODEGEN`` flag
        :type: feature
        :breaking:
        :pr: 5162

        The ``DTO_CODEGEN`` experimental feature flag has been removed. The DTO codegen
        backend has been enabled by default since ``2.8.0``, so the flag was a no-op that
        only emitted a warning. Drop it from ``Litestar(experimental_features=...)``.

    .. change:: Declare ``socket`` in the original signature of a ``websocket_stream`` handler
        :type: bugfix
        :pr: 5161

        A ``websocket_stream`` handler whose function takes no ``socket`` parameter adds
        one to its ``parsed_fn_signature``, but only to its ``parameters``, so its
        ``original_signature`` lacked a parameter its ``parameters`` declared. It now
        declares ``socket`` in both.

    .. change:: Read constraint metadata on ``data`` as on any other parameter
        :type: bugfix
        :pr: 5157

        A ``data`` parameter annotated with metadata, e.g.
        ``data: Annotated[int, annotated_types.Gt(0)]``, was interpreted as a request
        body without a body marker, which got around the check of ``data`` being
        missing a marker

    .. change:: Require "reserved kwargs" to be declared with their type
        :type: feature
        :breaking:
        :pr: 5154

        Declaring the "reserved kwargs" ``body``, ``cookies``, ``data``,
        ``headers``, ``query``, ``request``, ``scope`` and ``socket`` without the type
        listed below, or with a different one, raises
        :class:`~litestar.exceptions.ImproperlyConfiguredException` at startup.

        For this, add the types :data:`~litestar.params.RawBody`,
        :data:`~litestar.params.QueryParams` and :data:`~litestar.params.RequestCookies`,
        and the body marker :data:`~litestar.params.RequestBody`, which declares a body
        of the default media type, ``application/json``.

        .. list-table::
            :header-rows: 1
            :widths: 20 80

            * - Parameter
              - Type
            * - ``body``
              - :data:`~litestar.params.RawBody`
            * - ``cookies``
              - :data:`~litestar.params.RequestCookies`
            * - ``data``
              - A body marker, e.g. :data:`~litestar.params.JSONBody` or
                :data:`~litestar.params.RequestBody`
            * - ``headers``
              - :class:`~litestar.datastructures.Headers`
            * - ``query``
              - :data:`~litestar.params.QueryParams`
            * - ``request``
              - The request class configured for the handler, or one of its base classes,
                e.g. :class:`~litestar.connection.Request`
            * - ``scope``
              - :data:`~litestar.types.Scope`
            * - ``socket``
              - The websocket class configured for the handler, or one of its base
                classes, e.g. :class:`~litestar.connection.WebSocket`

        ``headers`` receives the request's :class:`~litestar.datastructures.Headers`.
        Before, ``headers: dict[str, str]`` received a :class:`dict` and
        ``headers: Headers`` failed validation with a ``400 - Bad Request``.

        In route handlers, ``cookies``, ``headers``, ``query`` and ``scope`` can also be
        accessed through the request, e.g. ``request.headers``.

        .. seealso:: :ref:`handler-function-kwargs`

    .. change:: Remove support for implicitly declared request parameters
        :type: feature
        :breaking:
        :pr:

        Remove the deprecated implicit request parameter declaration. All request
        parameters must now be explicitly marked (e.g. with
        :data:`~litestar.params.FromQuery`).

        .. list-table::
            :header-rows: 1
            :widths: 45 55

            * - Deprecated
              - Use instead
            * - ``def h(name: str)`` *(implicit query parameter)*
              - ``def h(name: FromQuery[str])``
            * - ``def h(user_id: int)`` *(implicit path parameter)*
              - ``def h(user_id: FromPath[int])``
            * - ``Annotated[str, Parameter(query="alias")]``
              - ``Annotated[str, QueryParameter(name="alias")]``
            * - ``Annotated[str, Parameter(header="X-API-KEY")]``
              - ``Annotated[str, HeaderParameter(name="X-API-KEY")]``
            * - ``Annotated[str, Parameter(cookie="session")]``
              - ``Annotated[str, CookieParameter(name="session")]``
            * - ``name: str = Parameter(...)`` *(default-value style)*
              - ``name: Annotated[str, QueryParameter(...)]``

        .. seealso::
            :doc:`/usage/routing/parameters`

    .. change:: Only read parameters marked as path parameters from the path
        :type: bugfix
        :pr: 5128
        :breaking:

        A parameter whose name matched a path segment was read from the path even when it
        was marked with ``FromQuery``, ``FromHeader``, ``FromCookie`` or the corresponding
        ``Parameter`` kwarg, and was documented as a path parameter. Such a parameter is
        now read from, and documented at, the location it is marked with.

        A parameter named like a path segment that declares no location, the deprecated
        inferred path parameter style, now raises ``ImproperlyConfiguredException`` when
        the application is created. Declare it with ``FromPath``.

    .. change:: Migrate ``AbstractAuthenticationMiddleware`` to ``ASGIMiddleware``
        :type: feature
        :pr: 5061
        :issue: 4009
        :breaking:

        :class:`~litestar.middleware.authentication.AbstractAuthenticationMiddleware`, and
        with it ``JWTAuthenticationMiddleware``, ``JWTCookieAuthenticationMiddleware`` and
        ``SessionAuthMiddleware``, have been moved from the legacy ``__call__`` based
        middleware shape to :class:`~litestar.middleware.ASGIMiddleware`, as part of
        migrating all built-in middleware off the legacy bases.

        Applications that configure authentication through
        :class:`~litestar.security.jwt.JWTAuth`, :class:`~litestar.security.jwt.JWTCookieAuth`,
        :class:`~litestar.security.jwt.OAuth2PasswordBearerAuth` or
        :class:`~litestar.security.session_auth.SessionAuth` are unaffected. Their
        ``middleware`` property now returns a middleware instance instead of a
        ``DefineMiddleware``.

        Subclasses of ``AbstractAuthenticationMiddleware`` keep implementing
        ``authenticate_request``, but the ``app`` argument is gone from the constructor,
        the remaining arguments are keyword-only, and the middleware is registered as an
        instance:

        .. code-block:: python

            # before
            middleware = DefineMiddleware(MyAuthenticationMiddleware, exclude="schema")

            # after
            middleware = MyAuthenticationMiddleware(exclude="schema")

        Changes for excluded routes:

        - ``exclude`` patterns are still matched against the request path. The new
          ``exclude_path_pattern`` argument, also available on the security
          configurations, matches against the handler's path (e.g.
          ``/user/{user_id:int}``) instead.
        - Handlers excluded via ``exclude_path_pattern`` or the exclude opt key now
          bypass the middleware entirely at startup rather than per request.
        - An empty ``exclude`` (``[]`` or ``""``) now excludes nothing, where it
          previously matched every path and disabled authentication entirely.

        Registering a subclass by passing the class itself in ``middleware=[...]`` is no
        longer supported; pass an instance.

        ``SessionAuth`` no longer wraps the session middleware inside its authentication
        middleware. ``SessionAuth.on_app_init`` registers the session middleware and the
        authentication middleware as two application-level middleware, and
        ``SessionAuth.middleware`` returns the authentication middleware only, so using it
        on a handler or router requires the session middleware to be installed on the
        application. As a side effect, the ``litestar sessions`` CLI commands now also work
        for applications configured through ``SessionAuth``.

        The :class:`~litestar.plugins.flash.FlashPlugin` requires a session middleware on
        the application and no longer accepts ``SessionAuth.middleware`` in its place.

        Since the authentication middleware is now registered as an instance,
        :class:`~litestar.middleware.constraints.MiddlewareConstraints` referencing
        ``AbstractAuthenticationMiddleware`` now also apply to the middleware created by
        these configurations, where they were previously not matched. Note that
        ``on_app_init`` registers the authentication middleware first, so a constraint
        requiring another middleware to run before it can only be satisfied by registering
        the middleware manually.

        .. seealso::
            :ref:`asgi-middleware-migration`

    .. change:: Migrate ``SessionMiddleware`` to ``ASGIMiddleware``
        :type: feature
        :pr: 5060
        :issue: 4009
        :breaking:

        :class:`~litestar.middleware.session.base.SessionMiddleware` has been moved from the
        legacy ``AbstractMiddleware`` base to :class:`~litestar.middleware.ASGIMiddleware`,
        as part of migrating all built-in middleware off the legacy bases.

        The middleware still takes a session backend, which keeps receiving its
        configuration unchanged, but no longer wraps an ``app``. The ``middleware``
        property of :class:`~litestar.middleware.session.server_side.ServerSideSessionConfig`
        and :class:`~litestar.middleware.session.client_side.CookieBackendConfig` now returns
        a ``SessionMiddleware`` instance instead of a ``DefineMiddleware`` wrapping it, so
        applications using ``middleware=[session_config.middleware]`` are unaffected. Code
        that constructed the middleware directly, or introspected the ``DefineMiddleware``,
        must be updated:

        .. code-block:: python

            # before
            middleware = SessionMiddleware(app=next_app, backend=backend)
            backend = session_config.middleware.kwargs["backend"]

            # after
            middleware = SessionMiddleware(backend=backend)
            asgi_app = middleware(next_app)
            backend = session_config.middleware.backend

        The new ``exclude_path_pattern`` option of the session configurations matches
        against the handler's path (e.g. ``/user/{user_id:int}``); handlers excluded this
        way, or via ``exclude_opt_key``, bypass the middleware entirely at startup rather
        than per request.

        Since ``ASGIMiddleware.__call__`` returns a closure rather than the middleware
        instance, a middleware stack can no longer be introspected by walking the ``.app``
        attribute of each layer.

        .. seealso::
            :ref:`asgi-middleware-migration`

    .. change:: Migrate ``PrometheusMiddleware`` to ``ASGIMiddleware``
        :type: feature
        :pr: 5006
        :issue: 4009
        :breaking:

        ``PrometheusMiddleware`` has been moved from the legacy ``AbstractMiddleware``
        base to :class:`~litestar.middleware.ASGIMiddleware`, as part of migrating all
        built-in middleware off the legacy bases.

        Since the middleware is now directly constructible, the
        :class:`~litestar.plugins.prometheus.PrometheusConfig` configuration object is
        obsolete and its ``middleware`` property is deprecated; it will be removed in
        ``4.0``. Pass a configured ``PrometheusMiddleware`` instance to the middleware
        list instead:

        .. code-block:: python

            # before
            config = PrometheusConfig(app_name="my-app", group_path=True)
            app = Litestar(..., middleware=[config.middleware])

            # after
            app = Litestar(
                ...,
                middleware=[PrometheusMiddleware(app_name="my-app", group_path=True)],
            )

        Subclasses of ``PrometheusMiddleware`` must rename ``__call__`` to ``handle``,
        which receives the next ASGI app as an additional ``next_app`` argument in place
        of ``self.app``, and read settings from the corresponding instance attributes
        instead of the removed private ``self._config``.

        ``exclude`` patterns are still matched against the request path. The new
        ``exclude_path_pattern`` argument matches against the handler's path (e.g.
        ``/user/{user_id:int}``) instead; handlers excluded this way, or via
        ``exclude_opt_key``, bypass the middleware entirely at startup rather than per
        request.

        Mounted ASGI apps stay wrapped regardless of the configured ``scopes``, with
        their connections filtered by scope type at runtime, so restricting the
        middleware to e.g. ``{"websocket"}`` also holds for connections through mounts.

    .. change:: Migrate ``RateLimitMiddleware`` to ``ASGIMiddleware``
        :type: feature
        :pr: 5005
        :issue: 4009
        :breaking:

        ``RateLimitMiddleware`` has been moved from the legacy ``AbstractMiddleware``
        base to :class:`~litestar.middleware.ASGIMiddleware`, as part of migrating all
        built-in middleware off the legacy bases.

        Since the middleware is now directly constructible, the
        :class:`~litestar.middleware.rate_limit.RateLimitConfig` configuration object is
        obsolete and its ``middleware`` property is deprecated; it will be removed in
        ``4.0``. Pass a configured ``RateLimitMiddleware`` instance to the middleware
        list instead:

        .. code-block:: python

            # before
            config = RateLimitConfig(rate_limit=("minute", 10), exclude=["/schema"])
            app = Litestar(..., middleware=[config.middleware])

            # after
            app = Litestar(
                ...,
                middleware=[RateLimitMiddleware(rate_limit=("minute", 10), exclude=["/schema"])],
            )

        ``exclude`` patterns are still matched against the request path. The new
        ``exclude_path_pattern`` argument matches against the handler's path (e.g.
        ``/user/{user_id:int}``) instead; handlers excluded this way, or via
        ``exclude_opt_key``, bypass the middleware entirely at startup rather than per
        request.

    .. change:: Add support for ``leeway`` parameter in JWT security backends
        :type: feature
        :pr: 5037
        :issue: 4584
        :breaking:

        Add support for ``leeway`` parameter in JWT security backends, which allows set
        a number of potential seconds as a clock error for expired tokens.

        ``Token.decode`` and ``Token.decode_payload`` now take a ``leeway`` argument.
        Custom token classes overriding either method must accept it and forward to
        ``super()``, otherwise decoding raises ``TypeError``.

    .. change:: Build the CORS ``Access-Control-Allow-Headers`` and ``Access-Control-Allow-Methods`` values once
        :type: misc
        :pr: 5035

        The CORS middleware builds the values of the ``Access-Control-Allow-Headers`` and
        ``Access-Control-Allow-Methods`` response headers once, when it is created,
        instead of sorting and joining the configured lists for every response.

    .. change:: Fix ``TypeError`` when generating a schema for a union of enums
        :type: bugfix
        :pr: 4997

        Annotating a handler with a union whose members are all enums (e.g.
        ``Color | Size``) crashed schema generation with ``TypeError: issubclass()
        arg 1 must be a class``, as the union was dispatched to the enum schema
        handler. Such unions are now documented as a ``oneOf`` with a component
        schema per enum.

    .. change:: Return HTTP 413 when the multipart form part limit is exceeded
        :type: feature
        :pr: 4990
        :issue: 4439
        :breaking:

        Exceeding the configured multipart form part limit now returns
        ``413 Request Entity Too Large`` instead of ``400 Bad Request``.

    .. change:: Remove the RapiDoc OpenAPI UI plugin
        :type: feature
        :pr: 4977
        :breaking:

        The ``RapidocRenderPlugin`` has been removed due to lack of upstream maintenance.

        Applications using ``RapidocRenderPlugin`` should migrate to another bundled UI
        plugin, such as ``ScalarRenderPlugin`` (the default), ``SwaggerRenderPlugin``,
        ``RedocRenderPlugin`` or ``StoplightRenderPlugin``.

    .. change:: Migrate ``AllowedHostsMiddleware`` to ``ASGIMiddleware``
        :type: feature
        :pr: 5001
        :issue: 4009
        :breaking:

        ``AllowedHostsMiddleware`` has been moved from the legacy ``AbstractMiddleware``
        base to :class:`~litestar.middleware.ASGIMiddleware`, as part of migrating all
        built-in middleware off the legacy bases.

        Applications that configure allowed hosts through
        :class:`~litestar.config.allowed_hosts.AllowedHostsConfig` or the
        ``allowed_hosts`` argument are unaffected, since Litestar constructs the
        middleware itself. The constructor takes keyword arguments now instead of an
        ``app`` and an ``AllowedHostsConfig``:

        .. code-block:: python

            # before
            middleware = AllowedHostsMiddleware(app=next_app, config=config)

            # after
            middleware = AllowedHostsMiddleware(
                allowed_hosts=config.allowed_hosts,
                exclude=config.exclude,
                exclude_opt_key=config.exclude_opt_key,
                scopes=config.scopes,
                www_redirect=config.www_redirect,
            )
            asgi_app = middleware(next_app)

        :attr:`~litestar.config.allowed_hosts.AllowedHostsConfig.exclude` patterns are
        still matched against the request path. The new
        :attr:`~litestar.config.allowed_hosts.AllowedHostsConfig.exclude_path_pattern`
        matches against the handler's path (e.g. ``/user/{user_id:int}``) instead;
        handlers excluded this way, or via ``exclude_opt_key``, bypass the middleware
        entirely at startup rather than per request.

    .. change:: Migrate ``CompressionMiddleware`` to ``ASGIMiddleware``
        :type: feature
        :pr: 4999
        :issue: 4009
        :breaking:

        ``CompressionMiddleware`` has been moved from the legacy ``AbstractMiddleware``
        base to :class:`~litestar.middleware.ASGIMiddleware`, as part of migrating all
        built-in middleware off the legacy bases.

        Applications that configure compression through
        :class:`~litestar.config.compression.CompressionConfig` are unaffected, since
        Litestar constructs the middleware itself. The middleware still takes the
        ``CompressionConfig`` - which the ``CompressionFacade`` protocol continues to
        receive unchanged - but no longer wraps an ``app``:

        .. code-block:: python

            # before
            middleware = CompressionMiddleware(app=next_app, config=config)

            # after
            middleware = CompressionMiddleware(config=config)
            asgi_app = middleware(next_app)

        Subclasses set via
        :attr:`~litestar.config.compression.CompressionConfig.middleware_class` must
        rename ``__call__`` to ``handle``, which receives the next ASGI app as an
        additional ``next_app`` argument in place of ``self.app``.

        :attr:`~litestar.config.compression.CompressionConfig.exclude` patterns are still
        matched against the request path. The new
        :attr:`~litestar.config.compression.CompressionConfig.exclude_path_pattern`
        matches against the handler's path (e.g. ``/user/{user_id:int}``) instead;
        handlers excluded this way, or via ``exclude_opt_key``, bypass the middleware
        entirely at startup rather than per request.

    .. change:: Migrate ``CSRFMiddleware`` to ``ASGIMiddleware``
        :type: feature
        :pr: 4998
        :issue: 4009
        :breaking:

        ``CSRFMiddleware`` has been moved from the legacy ``MiddlewareProtocol`` base to
        :class:`~litestar.middleware.ASGIMiddleware`, as part of migrating all built-in
        middleware off the legacy bases. It now lives in ``litestar.middleware._internal``.
        This removes the ``litestar.middleware.csrf`` module, including the
        ``generate_csrf_token`` and ``generate_csrf_hash`` helpers, from the public API.

        Applications that configure CSRF protection through
        :class:`~litestar.config.csrf.CSRFConfig` are unaffected, since Litestar
        constructs the middleware itself, via a ``from_config`` classmethod on the
        middleware.

        :attr:`~litestar.config.csrf.CSRFConfig.exclude` patterns are still matched
        against the request path. The new
        :attr:`~litestar.config.csrf.CSRFConfig.exclude_path_pattern` matches against the
        handler's path (e.g. ``/user/{user_id:int}``) instead; handlers excluded this way,
        or via ``exclude_from_csrf``, bypass the middleware entirely at startup rather
        than per request.

    .. change:: Migrate ``ResponseCacheMiddleware`` to ``ASGIMiddleware``
        :type: feature
        :pr: 4953
        :issue: 4009
        :breaking:

        ``ResponseCacheMiddleware`` has been moved from the legacy ``AbstractMiddleware``
        base to :class:`~litestar.middleware.ASGIMiddleware`, as part of migrating all
        built-in middleware off the legacy bases. It now lives in
        ``litestar.middleware._internal``, removing it from the public API.

        .. note::
            The move into ``litestar.middleware._internal`` does not affect usage:
            the middleware was only ever applied internally by Litestar to begin with.

        Applications that configure response caching through
        :class:`~litestar.config.response_cache.ResponseCacheConfig` and the handler-level
        ``cache`` argument are unaffected -- Litestar constructs the middleware itself.

        Code composing the middleware directly into an ASGI stack must drop the ``app``
        argument, pass the settings as keyword arguments rather than a
        ``ResponseCacheConfig``, and apply the instance to the next ASGI app:

        .. code-block:: python

            # before
            middleware = ResponseCacheMiddleware(app=next_app, config=response_cache_config)

            # after
            middleware = ResponseCacheMiddleware(
                default_expiration=response_cache_config.default_expiration,
                key_builder=response_cache_config.key_builder,
                store=response_cache_config.store,
                cache_response_filter=response_cache_config.cache_response_filter,
            )
            asgi_app = middleware(next_app)

        Since ``ASGIMiddleware.__call__`` returns a closure rather than the middleware
        instance, a middleware stack can no longer be introspected by walking the ``.app``
        attribute of each layer.

        .. seealso::
            :ref:`asgi-middleware-migration`

    .. change:: Migrate ``CORSMiddleware`` to ``ASGIMiddleware``
        :type: feature
        :pr: 4952
        :issue: 4009
        :breaking:

        ``CORSMiddleware`` has been moved from the legacy ``AbstractMiddleware`` base to
        :class:`~litestar.middleware.ASGIMiddleware`, as part of migrating all built-in
        middleware off the legacy bases.

        Applications that configure CORS through
        :class:`~litestar.config.cors.CORSConfig` are unaffected -- Litestar constructs
        the middleware itself.

        Code instantiating the middleware directly must drop the ``app`` argument, pass
        the settings as keyword arguments rather than a ``CORSConfig``, and apply the
        instance to the next ASGI app:

        .. code-block:: python

            # before
            middleware = CORSMiddleware(app=next_app, config=cors_config)

            # after
            middleware = CORSMiddleware(allow_origins=cors_config.allow_origins, ...)
            asgi_app = middleware(next_app)

        The settings are copied on construction, so mutating ``CORSConfig`` after the
        application has been created no longer affects the middleware.

        Since ``ASGIMiddleware.__call__`` returns a closure rather than the middleware
        instance, a middleware stack can no longer be introspected by walking the ``.app``
        attribute of each layer.

        .. seealso::
            :ref:`asgi-middleware-migration`

    .. change:: Stop caching responses of handlers that do not enable caching
        :type: bugfix
        :pr: 4953

        ``ResponseCacheMiddleware`` is applied per route, so a handler that never set
        ``cache`` still had its responses written to the store when it shared a path with
        a handler that did -- for example a ``POST`` handler on a path whose ``GET``
        handler sets ``cache=True``. Those entries were written on every request, without
        an expiry, and were never read back, since responses are only served from the
        cache for handlers that enable it.

        The middleware now passes such requests through untouched.
    .. change:: Harden the PsycoPg channels listener
        :type: bugfix

        Serialize subscription changes and consume notifications in a background task so
        dynamic ``LISTEN`` and ``UNLISTEN`` operations no longer contend with the listener.
        Psycopg 3.2.4 or newer is now required for development and documentation builds.

    .. change:: Base the test clients on ``httpx2``
        :type: feature
        :pr: 4974
        :breaking:

        The ``litestar[testing]`` extra now installs `httpx2 <https://pydantic.dev/docs/httpx2/>`_,
        the fork of ``httpx`` maintained by Pydantic, instead of ``httpx``.

        ``httpx2`` keeps the public API of ``httpx`` 0.28.1, but it is a distinct module,
        so every ``httpx`` reference in a test suite has to be renamed, including
        annotations such as ``response: httpx.Response``. Its exceptions no longer
        inherit from the ``httpx`` ones, so an ``except httpx.HTTPError`` around a test
        client call stops matching, silently where ``httpx`` remains installed for other
        reasons. Beyond the rename:

        - ``TestClient`` and ``AsyncTestClient`` now subclass ``httpx2.Client`` and
          ``httpx2.AsyncClient``, and ``subprocess_sync_client`` /
          ``subprocess_async_client`` return ``httpx2`` clients.
        - The logger is named ``httpx2``, which affects logging configuration and
          ``caplog`` assertions that reference the ``httpx`` logger.
        - The clients inherit ``httpx2``'s ``sse()``, so ``httpx-sse`` is no longer
          needed. The inherited ``websocket()`` does not work against the test
          transport; use :meth:`~litestar.testing.TestClient.websocket_connect` instead.
        - The subprocess clients send ``User-Agent: python-httpx2/<version>``;
          ``TestClient`` and ``AsyncTestClient`` keep sending ``testclient``.
        - The extra pulls ``anyio>=4.10`` and ``idna>=3.18``, neither of which can be
          satisfied alongside a lower pin, and verifies TLS against the operating system
          trust store via ``truststore`` rather than ``certifi``.

        ``httpx2.alias_httpx()``, which must run before anything imports ``httpx`` or
        ``httpcore``, makes ``import httpx`` resolve to ``httpx2`` process-wide for
        suites that cannot be renamed yet. Litestar never calls it.

        .. seealso::
            :doc:`/usage/testing`

    .. change:: Move ``httpx`` to the ``testing`` extra
        :type: feature
        :pr: 4950
        :breaking:

        ``httpx``, used by the test clients, has been moved from the default dependencies
        to the ``litestar[testing]`` extra, which is included in ``litestar[full]``. The
        extra went on to replace ``httpx`` with ``httpx2`` altogether, so 3.0 ships no
        dependency on ``httpx``.

        Importing anything from ``litestar.testing`` without the extra installed now
        raises a ``MissingDependencyException`` naming the extra to install.

        .. seealso::
            :doc:`/usage/testing`

    .. change:: Require ``rich-click>=1.9``
        :type: feature
        :pr: 4951
        :breaking:

        The ``litestar[cli]`` extra now requires ``rich-click>=1.9``. ``rich-click`` was
        previously capped at ``<1.9``, which silently disabled the CLI's ``star-box``
        theme: the underlying ``theme`` option only exists from 1.9 onwards, and
        assigning an unknown setting is ignored rather than raising.

        The CLI configuration has been migrated off the options 1.9 deprecates
        (``use_markdown`` / ``use_rich_markup`` in favour of ``text_markup``, and
        ``show_metavars_column`` / ``append_metavars_help`` in favour of
        ``options_table_column_types`` / ``options_table_help_sections``).

        The layout of the help output is preserved: option tables keep the long form in
        the first column, the ``*`` marker on required parameters, and the metavar
        appended directly after the help text. Colours do change, as the ``star-box``
        theme now takes effect for the first time.

        This only affects applications that additionally pin ``rich-click<1.9``
        themselves.

        .. seealso::
            :doc:`/usage/cli`

    .. change:: Move ``click``, ``rich`` and ``rich-click`` to the ``cli`` extra
        :type: feature
        :pr: 4949
        :breaking:

        ``click``, ``rich`` and ``rich-click``, which power the CLI, have been moved from
        the default dependencies to the ``litestar[cli]`` extra. They remain included in
        ``litestar[standard]`` and ``litestar[full]``.

        Installing ``litestar`` on its own therefore no longer provides the ``litestar``
        command. Invoking it without the extra now raises a
        ``MissingDependencyException`` naming the extra to install.

        .. seealso::
            :doc:`/usage/cli`

    .. change:: Remove deprecated ``litestar.contrib`` namespace
        :type: feature
        :issue: 4720
        :breaking:

        Remove the deprecated ``litestar.contrib`` namespace. Integrations previously
        available from this namespace have moved to their replacement modules.

    .. change:: Remove deprecated declaration of metadata through default values
        :type: feature
        :pr: 4819
        :breaking:

        Remove declaring parameter and body metadata through default values and setting
        defaults inside markers.

        - The ``default`` keyword has been removed from ``Parameter`` and ``Body``, along
          with the underlying ``KwargDefinition.default`` field. Passing it now raises a
          ``TypeError``.
        - Using a ``QueryParameter`` / ``HeaderParameter`` / ``PathParameter`` /
          ``CookieParameter`` or ``Body`` marker as a parameter *default value* (for
          example ``data: Foo = Body(...)`` or ``param: int = QueryParameter(...)``)
          now raises an exception

        **Migration**

        - If metadata is declared on the marker, move the marker into ``Annotated``:

          - ``data: Foo = Body(min_items=2)`` becomes ``data: Annotated[Foo, Body(min_items=2)]``
          - ``param: int = QueryParameter(gt=1)`` becomes ``param: Annotated[int, QueryParameter(gt=1)]``

          For the unconstrained case the dedicated markers can be used as a shorthand,
          e.g. ``JSONBody[Foo]``, ``MsgPackBody[Foo]``, ``MultipartBody[Foo]`` or
          ``URLEncodedBody[Foo]`` for bodies, and ``FromQuery[int]``, ``FromHeader[int]``,
          ``FromCookie[int]`` or ``FromPath[int]`` for parameters.

        - Hoist defaults set inside ``Annotated`` into the parameter default:
          ``param: Annotated[int, QueryParameter(default=5)]`` becomes
          ``param: Annotated[int, QueryParameter(...)] = 5``.

        .. seealso::
            :doc:`/usage/routing/parameters`

    .. change:: Remove deprecated ``params.Dependency`` and ``params.DependencyKwarg``
        :type: feature
        :pr: 4818
        :breaking:

        Remove ``params.Dependency`` and ``params.DependencyKwarg`` that were deprecated
        in ``2.23.0``.

        **Migration**

        - Replace ``foo: int = Dependency()`` with ``foo: NamedDependency[int]``
        - Replace ``foo: Annotated[int, Dependency(default=1)]`` by hoisting the
          default into the parameter default: ``foo: NamedDependency[int] = 1``
        - Replace ``foo: Annotated[int, Dependency(skip_validation=True)`` with
          ``foo: NamedDependency[SkipValidation[int]]``

    .. change:: Fix OpenAPI schema incorrectly marking nullable required fields as not required
        :type: bugfix
        :pr: 4687
        :issue: 4673

        Fields typed as ``T | None`` (nullable) without a default value are now correctly
        included in the OpenAPI schema's ``required`` array. Previously, Litestar conflated
        nullability (the type can be ``None``) with optionality (having a default value),
        causing the generated schema to diverge from the OpenAPI 3.1.0 specification.

        This affected all model types: dataclasses, msgspec Structs, attrs classes, and
        Pydantic models. For example, a field ``name: int | None`` with no default was
        previously excluded from ``required``; it is now correctly included.

        Runtime request validation behavior is unchanged — nullable parameters without
        defaults were already enforced as required at the validation layer.

    .. change:: Drop support for Pydantic 1
        :type: feature
        :breaking:

        Drop support for Pydantic 1.

        Pydantic 1 is no longer supported or tested against. No changes required for
        applications already using Pydantic 2. Applications using Pydantic 1 or a mix
        between 1 and 2 should upgrade to Pydantic 2.

    .. change:: Add ``ping_interval`` to ``ServerSentEvent`` for keepalive pings
        :type: feature
        :pr: 4623
        :issue: 4082

        Added optional ``ping_interval`` parameter to :class:`ServerSentEvent <litestar.response.ServerSentEvent>` that
        sends SSE comment keepalive pings at the specified interval to prevent connection timeouts from reverse proxies
        or clients.

    .. change:: Remove logging config and related constructs
        :type: feature
        :breaking:
        :pr: 4615
        :issue: 2858, 3913, 3455

        Remove Litestar's logging configuration, and related modules. In particular,
        the following have been removed:

        - ``Litestar.logging_config`` parameter
        - ``Litestar.logger`` attribute
        - ``Litestar.get_logger`` method
        - ``AppConfig.logging_config`` attribute
        - ``ASGIConnection.logger`` property
        - ``litestar.logging`` module
        - ``litestar.plugins.structlog`` module
        - ``litestar.middleware.lgging.LoggingMiddlewareConfig`` class

        Aside from debugging, there is only one place where Litestar logs, which is
        :class:`~litestar.middleware.logging.LoggingMiddleware`, which has been changed
        to accept a logger directly.
        ``litestar.middleware.lgging.LoggingMiddlewareConfig`` has also been removed,
        with ``LoggingMiddleware`` now accepting all configuration arguments directly.

        Users that have previously relied on Litestar to configure logging, can simply
        use the standard logging configuration provided by their logging library of
        choice.

        .. seealso::
            :doc:`/usage/logging`


    .. change:: Remove default exception handler for all unhandled exceptions
        :type: feature
        :breaking:
        :pr: 4610

        Remove the default exception handler for all unhandled exceptions. Unhandled
        exceptions will now be re-raised, for the server to handle.
        "Unhandled exceptions" in this context means any exception for which no custom
        exception handler exist, and that does not derive from :exc:`LitestarException`
        or :exc:`HTTPException`.

        .. important::

            Your application's runtime behaviour won't change in terms of *if*
            exceptions get handled. The main difference will be that, for an unhandled
            exception, it will be the ASGI server that creates a
            ``500 - Internal Server Error`` response, instead of Litestar

    .. change:: Fix ``raise_server_exceptions`` flag in test clients
        :type: bugfix
        :pr: 4610

        Fix the ``raise_server_exceptions``. This flag has been non-functional (i.e. did
        not change the behaviour at all) since version 1. This is now fixed, and
        unhandled exceptions will be re-raised by the test client

    .. change:: Fix swallowing of unhandled exceptions in WebSocket client
        :type: bugfix
        :pr: 4610

        Fix a bug that could lead to unhandled exceptions raised within websocket
        handlers, and not derived from :exc:`LitestarException` or :exc:`HTTPException`
        to be silently swallowed. This would lead to a closing of the WebSocket
        connection without any indication of an exception

    .. change:: Remove all SQLAlchemy modules in favor of direct advanced-alchemy imports
        :type: feature
        :breaking:
        :pr: 4340

        Remove all SQLAlchemy functionality from Litestar. Both ``litestar.contrib.sqlalchemy``
        and ``litestar.plugins.sqlalchemy`` modules have been completely removed. Users must now
        import directly from ``advanced_alchemy.extensions.litestar``.

        Migration:
        - ``from litestar.contrib.sqlalchemy import X`` → ``from advanced_alchemy.extensions.litestar import X``
        - ``from litestar.plugins.sqlalchemy import Y`` → ``from advanced_alchemy.extensions.litestar import Y``

        This completes the separation of concerns, with advanced-alchemy being the sole provider
        of SQLAlchemy integration for Litestar.

    .. change:: Remove deprecated ``litestar.contrib.prometheus`` module
        :type: feature
        :breaking:
        :pr: 4328
        :issue: 4305

        Remove the deprecated ``litestar.contrib.prometheus`` module. Code still using imports
        from this module should switch to using ``litestar.plugins.prometheus``.


    .. change:: Make ``AsyncTestClient`` async-native
        :type: feature
        :pr: 4291
        :issue: 1920
        :breaking:

        Re-implement :class:`~litestar.testing.AsyncTestClient` to be async-native, i.e. use the currently running event
        loop to run the application, instead of running a separate event loop in a new thread. Additionally, a new
        :class:`~litestar.testing.AsyncWebSocketTestSession` has been introduced, providing an async testing utility
        for WebSockets.

        To ensure consisten behaviour across ``TestClient`` and ``AsyncTestClient``, all testing utilities have been
        rewritten to be async first, with their synchronous counterparts proxying calls to the async implementation,
        which they run internally within a dedicated thread + event loop.

        .. seealso::
            :ref:`usage/testing:Test Clients`
            :ref:`usage/testing:Deciding which test client to use`

    .. change:: Remove deprecated plugin properties from ``Litestar``
        :type: feature
        :pr: 4297
        :breaking:

        Remove deprecated ``<plugin_type>_plugins`` properties from :class:`Litestar`.

        ===================================  ===================================
        Removed                              Use instead
        ===================================  ===================================
        ``Litestar.openapi_schema_plugins``  ``Litestar.plugins.openapi_schema``
        ``Litestar.cli_plugins``             ``Litestar.plugins.cli``
        ``Litestar.serialization_plugins``   ``Litestar.serialization.cli``
        ===================================  ===================================

    .. change:: Remove deprecated ``allow_reserved`` and ``allow_empty_value`` property from ``ResponseHeader`` and ``OpenAPIHeader``
        :type: feature
        :pr: 4299
        :breaking:

        Remove the deprecated properties ``allow_reserved`` and ``allow_empty_value`` from
        :class:`~litestar.datastructures.ResponseHeader` and :class:`~litestar.openapi.spec.OpenAPIHeader`.

    .. change:: Remove deprecated ``traceback_line_limit`` parameter of ``LoggingConfig``
        :type: feature
        :breaking:
        :pr: 4300

        The ``traceback_line_limit`` parameter of ``litestar.logging.config.LoggingConfig`` has been removed. This
        parameter had no effect since version ``2.9.0``, so it can be removed safely from applications without any
        change in behaviour.

    .. change:: Remove deprecated ``litestar.middleware.cors`` module
        :type: feature
        :breaking:
        :pr: 4309

        Remove the deprecated ``litestar.middleware.cors`` module and ``litestar.middleware.cors.CORSMiddleware``. To
        configure the CORS middleware, use :class:`~litestar.config.cors.CORSConfig`.

    .. change:: Remove deprecated ``encoded_headers`` parameter from ASGI response classes and ``to_asgi_response`` methods
        :type: feature
        :pr: 4311
        :breaking:

        The deprecated ``encoded_headers`` parameter has been removed from the following clases:

        - :class:`~litestar.response.base.ASGIResponse`
        - :meth:`~litestar.response.Response.to_asgi_response`
        - :class:`~litestar.response.file.ASGIFileResponse`
        - :meth:`~litestar.response.File.to_asgi_response`
        - :class:`~litestar.response.redirect.ASGIRedirectResponse`
        - :meth:`~litestar.response.Redirect.to_asgi_response`
        - :class:`~litestar.response.streaming.ASGIStreamingResponse`
        - :meth:`~litestar.response.Stream.to_asgi_response`
        - :meth:`~litestar.response.Template.to_asgi_response`

        Existing code still using ``encoded_headers`` should be migrated to using the ``headers`` parameter instead.

    .. change:: Remove deprecated ``litestar.contrib.htmx`` module
        :type: feature
        :breaking:
        :pr: 4316
        :issue: 4303

        Remove the deprecated ``litestar.contrib.htmx`` module. Code still using imports
        from this module should switch to using ``litestar_htmx``.

        Install it via ``litestar[htmx]`` extra.

    .. change:: Remove deprecated ``LitestarType``
        :type: feature
        :pr: 4312
        :breaking:

        Remove the deprecated ``litestar.types.internal_types.LitestarType`` type alias. In its stead,
        ``type[Litestar]`` can be used.

    .. change:: Remove deprecated ``TemplateContext``
        :type: feature
        :pr: 4313
        :breaking:

        Remove the deprecated ``litestar.template.base.TemplateContext`` type. Its usages should be replaced with
        :class:`collections.abc.Mapping`.

    .. change:: Remove deprecated ``ASGIResponse.encoded_headers`` property
        :type: feature
        :pr: 4314
        :breaking:

        Remove the deprecated ``ASGIResponse.encoded_headers`` property. Instead,
        :meth:`~litestar.response.base.ASGIResponse.encode_headers` should be used.

    .. change:: Remove deprecated ``pydantic_get_unwrapped_annotation_and_type_hints``
        :type: feature
        :pr: 4315
        :breaking:

        Remove the deprecated ``pydantic_get_unwrapped_annotation_and_type_hints`` function.

    .. change:: Remove deprecated ``litestar.contrib.attrs`` module
        :type: feature
        :breaking:
        :pr: 4322
        :issue: 4302

        Remove the deprecated ``litestar.contrib.attrs`` module. Code still using imports
        from this module should switch to using ``litestar.plugins.attrs``.

    .. change:: Remove deprecated ``litestar.contrib.jwt`` module
        :type: feature
        :breaking:
        :pr: 4333
        :issue: 4304

        Remove the deprecated ``litestar.contrib.jwt`` module. Code still using imports
        from this module should switch to using ``litestar.security.jwt``.

    .. change:: Remove deprecated ``litestar.contrib.repository`` module
        :type: feature
        :breaking:
        :pr: 4337
        :issue: 4307

        Remove the deprecated ``litestar.contrib.repository`` module. Code still using imports
        from this module should switch to using ``litestar.repository``.

    .. change:: Remove deprecated ``litestar.contrib.pydantic`` module
        :type: feature
        :breaking:
        :pr: 4339
        :issue: 4306

        Remove the deprecated ``litestar.contrib.pydantic`` module. Code still using imports
        from this module should switch to using ``litestar.plugins.pydantic``.

    .. change:: Remove deprecated module ``litestar/contrib/minijnja``
        :type: feature
        :breaking:
        :pr: 4357
        :issue: 4357

        Remove the deprecated module ``litestar.contrib.minijnja``. This module was created with a typo in its name
        (`minijnja` instead of `minijinja`). Instead ``litestar.contrib.minijinja`` should be used.

    .. change:: Add ``round_trip`` parameter to ``PydanticPlugin``
        :type: feature
        :pr: 4350
        :issue: 4349

        New ``round_trip: bool`` parameter
        to ``PydanticPlugin`` allows
        serializing types like ``pydanctic.Json`` correctly.

    .. change:: Remove deprecated ``litestar.contrib.minijinja.minijinja_from_state`` function
        :type: feature
        :breaking:
        :pr: 4355
        :issue: 4356

        Remove the deprecated ``litestar.contrib.minijinja.minijinja_from_state`` function.
        Instead use a callable that receives the minijinja ``State`` object as first argument.

    .. change:: Remove deprecated ``litestar.contrib.piccolo`` module
        :type: feature
        :breaking:
        :pr: 4363
        :issue: 4364

        Use ``litestar[piccolo]`` extra installation target
        and ``litestar_piccolo`` plugin instead:
        https://github.com/litestar-org/litestar-piccolo

    .. change:: Move ``litestar.contrib.opentelemetry`` to ``litestar.plugins.opentelemetry`` and add upstream parity
        :type: feature
        :breaking:
        :pr: 4691
        :issue: 4466, 4468

        Move the OpenTelemetry integration from ``litestar.contrib.opentelemetry`` to
        ``litestar.plugins.opentelemetry``. Code still using imports from the old
        module should switch to the new path.

        :class:`~litestar.plugins.opentelemetry.OpenTelemetryConfig` has been brought
        in line with the upstream
        ``opentelemetry.instrumentation.asgi.OpenTelemetryMiddleware`` configuration,
        adding ``client_request_hook_handler``, ``client_response_hook_handler``,
        ``tracer``, ``exclude``, ``exclude_opt_key``, ``exclude_urls_env_key``,
        ``exclude_spans``, ``http_capture_headers_server_request``,
        ``http_capture_headers_server_response``, and
        ``http_capture_headers_sanitize_fields``.

        Also fixes a ``KeyError: 'route_handler'`` raised on every request when
        ``exclude_opt_key`` was set, and corrects the ``OpenTelemetryHookHandler``
        signature to accept the span, ASGI scope, and ASGI message as documented by
        upstream.

    .. change:: Change ``Optional`` to ``NotRequired`` for pydantic fields with ``default_factory``
        :type: bugfix
        :pr: 4347
        :issue: 4294

        Now, in the OpenAPI schema, ``pydantic`` fields with ``default_factory`` are displayed as non-null and not required.
        Previously, this fields was nullable and not required.

    .. change:: Zero cost excluded middlewares
        :type: feature
        :breaking:

        Middlewares inheriting from :class:`~litestar.middleware.base.ASGIMiddleware`
        will now have zero runtime cost when they are excluded e.g. via the ``scope`` or
        ``exclude_opt_key`` options.

        Previously, the base middleware was always being invoked for every request,
        evaluating the exclusion criteria, and then calling the user defined middleware
        functions. If a middleware had defined ``scopes = (ScopeType.HTTP,)``, it would
        still be called for *every* request, regardless of the scope type. Only for
        requests with the type ``HTTP``, it would then call the user's function.

        With *zero cost exclusion*, the exclusion is being evaluated statically. At app
        creation time, when route handlers are registered and their middleware stacks
        are being built, a middleware that is to be excluded will simply not be included
        in the stack.

        .. note::
            Even though this change is marked as breaking, no runtime behaviour
            difference is expected. Some test cases may break though if they relied on
            the fact that the middleware wrapper created by ``ASGIMiddleware`` was
            always being called

    .. change:: Support for ``typing.ReadOnly`` in typed dict schemas
        :type: feature
        :issue: 4423
        :pr: 4424

        Support unwrapping ``ReadOnly`` type in schemas like:

        .. code:: python

          from typing import ReadOnly, TypedDict

          class User(TypedDict):
              id: ReadOnly[int]

        ``typing_extensions.ReadOnly`` should be used for python versions <3.13.


    .. change:: Add ``should_bypass_for_scope`` to ``ASGIMiddleware`` to allow excluding middlewares dynamically
        :type: feature
        :pr: 4441

        Add a new attribute :attr:`~litestar.middleware.ASGIMiddleware.should_bypass_for_scope`;
        A callable which takes in a :class:`~litestar.types.Scope` and returns a boolean
        to indicate whether to bypass the middleware for the current request.

    .. change:: Fix KeyError when ClassVar exists on msgspec Struct
        :type: bugfix
        :pr: 4665

        Fix a bug in :class:`MsgspecDTO` where a KeyError was raised if a :class:`msgspec.Struct` contained a :class:`~typing.ClassVar`. ClassVars are now correctly skipped when generating field definitions.
