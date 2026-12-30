"""The services of a request: their order, their phases and their errors.

How an application answers when they fail is in the tests of wolfsgi.wsgi.
"""
import pytest
import svcs
from contextlib import contextmanager
from itertools import permutations
from kettu.exceptions import HTTPError
from structlog.testing import capture_logs
from threading import Lock
from unittest.mock import Mock
from wolfsgi.core.container import Phase, RequestContainer, closing


class First:
    pass


class Second:
    pass


class Third:
    pass


@pytest.fixture
def closed():
    """What each service was told when it was closed, in order."""
    return []


@pytest.fixture
def registry():
    return svcs.Registry()


@pytest.fixture
def register(registry, closed):

    def register(service, *, fails_with=None, phase=None, **options):

        @contextmanager
        def factory():
            error = None
            try:
                yield service()
            except Exception as exc:
                error = exc
                raise
            finally:
                closed.append((service, error))
                if fails_with is not None:
                    raise fails_with

        if phase is not None:
            factory = closing(phase)(factory)
        options.setdefault("suppress_context_exit", False)
        registry.register_factory(service, factory, **options)

    return register


def names(logs):
    return [log["service"].rsplit(".", 1)[1] for log in logs
            if log["event"] == "A service failed while closing."]


def test_svcs_internals(registry, register):
    """`RequestContainer` relies on private attributes of svcs.

    If this fails after an update of svcs, `RequestContainer` has to be
    adapted: the errors could be hidden again, or the services not replaced.
    """
    register(First)
    container = svcs.Container(registry)
    container.get(First)
    (service, _), = container._instantiated.values()
    assert isinstance(service, First)
    assert list(container._instantiated) == [First]
    # A value can be given there, without its registration.
    container._instantiated[Second] = "given", None
    assert container.get(Second) == "given"
    (service, manager), = container._on_close
    assert service.name.endswith("First")
    assert hasattr(service, "factory")
    assert hasattr(manager, "__exit__")
    container.close()
    assert container._on_close == []
    # Without a local factory, there is no other registry to close.
    assert container._lazy_local_registry is None
    container.register_local_factory(Second, Second)
    assert container._lazy_local_registry is not None


def test_replace_a_service(registry, register, closed):
    register(First)
    with RequestContainer(registry) as container:
        given = container.get(First)
        for value in ("replaced", None, "again"):
            container.register_local_value(First, value)
            assert container.get(First) == value
        assert given not in (None, "again")
    assert closed == [(First, None)]


def test_local_value(registry):
    with RequestContainer(registry) as container:
        container.register_local_value(First, "given")
        assert container.get(First) == "given"
        # svcs would create one, at each request.
        assert container._lazy_local_registry is None

        container.register_local_factory(First, lambda: "made")
        assert container.get(First) == "made"
        container.register_local_value(First, "given again")
        assert container.get(First) == "given again"

    # For this request only.
    assert First not in container
    with RequestContainer(registry) as other:
        with pytest.raises(svcs.exceptions.ServiceNotFoundError):
            other.get(First)


def test_local_value_with_options(registry):
    ping = Mock()
    value = Mock(__enter__=Mock(return_value="entered"), __exit__=Mock())
    with RequestContainer(registry) as container:
        container.register_local_value(First, value, enter=True, ping=ping)
        assert container.get(First) == "entered"
    value.__exit__.assert_called_once()


def test_no_error(registry, register, closed):
    register(First)
    register(Second)
    with RequestContainer(registry) as container:
        container.get(First, Second)
    assert closed == [(Second, None), (First, None)]
    assert First not in container


def test_unused_service(registry, register, closed):
    register(First, fails_with=ValueError("first"))
    with RequestContainer(registry):
        pass
    assert closed == []


def test_error_is_raised_and_the_others_are_closed(
        registry, register, closed):
    error = ValueError("second")
    register(First)
    register(Second, fails_with=error)
    register(Third)
    with capture_logs() as logs:
        with pytest.raises(ValueError) as raised:
            with RequestContainer(registry) as container:
                container.get(First, Second, Third)

    assert raised.value is error
    # The third was closed before the error.
    assert closed == [(Third, None), (Second, None), (First, error)]
    assert names(logs) == ["Second"]
    assert "ValueError: second" in logs[0]["exception"]
    assert First not in container


def test_first_of_several_errors_is_raised(registry, register, closed):
    first, third = ValueError("first"), ValueError("third")
    register(First, fails_with=first)
    register(Second)
    register(Third, fails_with=third)
    with capture_logs() as logs:
        with pytest.raises(ValueError) as raised:
            with RequestContainer(registry) as container:
                container.get(First, Second, Third)

    assert raised.value is third
    assert closed == [(Third, None), (Second, third), (First, third)]
    assert names(logs) == ["Third", "First"]


def test_error_of_the_view_is_kept(registry, register, closed):
    error = RuntimeError("view")
    register(First)
    register(Second, fails_with=ValueError("second"))
    with capture_logs() as logs:
        with pytest.raises(RuntimeError) as raised:
            with RequestContainer(registry) as container:
                container.get(First, Second)
                raise error

    assert raised.value is error
    assert closed == [(Second, error), (First, error)]
    assert names(logs) == ["Second"]


def test_suppress_context_exit(registry, register, closed):
    """The service is not told about the error, but its own is raised."""
    register(First, suppress_context_exit=True)
    register(Second, suppress_context_exit=True, fails_with=ValueError())
    with pytest.raises(ValueError):
        with RequestContainer(registry) as container:
            container.get(First, Second)
    assert closed == [(Second, None), (First, None)]


@pytest.mark.parametrize("phase, told", (
    (Phase.DEFAULT, False),
    (Phase.COMMIT, True),
    (Phase.AFTER_COMMIT, True),
    (Phase.RELEASE, False),
))
def test_phases_that_are_always_told(registry, register, closed, phase, told):
    """Without the flag of svcs, which is easily forgotten."""
    register(First, phase=phase, suppress_context_exit=True)
    error = HTTPError(400)
    with pytest.raises(HTTPError):
        with RequestContainer(registry) as container:
            container.get(First)
            raise error
    assert closed == [(First, error if told else None)]


@pytest.mark.parametrize("order", list(permutations((First, Second, Third))))
def test_no_phase(registry, register, closed, order):
    """Without a phase: the reverse order of the creation, as svcs does."""
    for service in order:
        register(service)
    for container_class in (svcs.Container, RequestContainer):
        closed.clear()
        with container_class(registry) as container:
            container.get(*order)
        assert closed == [(service, None) for service in reversed(order)]


@pytest.mark.parametrize("order", list(permutations(Phase)))
def test_phases(registry, closed, order):
    services = {phase: type(phase.name, (), {}) for phase in Phase}

    def factory_of(phase):
        @closing(phase)
        @contextmanager
        def factory():
            yield services[phase]()
            closed.append(phase)
        return factory

    for phase in Phase:
        registry.register_factory(services[phase], factory_of(phase))
    with RequestContainer(registry) as container:
        container.get(*(services[phase] for phase in order))
    assert closed == [
        Phase.DEFAULT, Phase.COMMIT, Phase.AFTER_COMMIT, Phase.RELEASE]


@pytest.mark.parametrize("phase", Phase)
def test_reverse_order_within_a_phase(registry, register, closed, phase):
    """Whatever is created between them, in another phase."""
    other = Phase.COMMIT if phase is Phase.DEFAULT else Phase.DEFAULT
    register(First, phase=phase)
    register(Second, phase=other)
    register(Third, phase=phase)
    with RequestContainer(registry) as container:
        container.get(First, Second, Third)
    order = [service for service, _ in closed]
    assert order.index(Third) < order.index(First)
    assert order.index(Second) == (2 if other > phase else 0)


@pytest.mark.parametrize("in_generator", (
    pytest.param(True, marks=pytest.mark.xfail(
        reason="needs https://github.com/hynek/svcs/pull/203")),
    False))
@pytest.mark.parametrize("requested", (
    (First,), (First, Second, Third), (Third, Second, First)))
def test_closed_before_those_it_asked_for(registry, in_generator, requested):
    """First asks for Second, which asks for Third."""
    opened = []

    def register(service, *needed):
        @contextmanager
        def manage():
            if in_generator:
                container.get(*needed)
            opened.append(service)
            yield service()
            assert opened.pop() is service

        def factory():
            container.get(*needed)
            return manage()

        registry.register_factory(
            service, manage if in_generator else factory)

    register(First, Second)
    register(Second, Third)
    register(Third)
    with RequestContainer(registry) as container:
        container.get(*requested)
        assert opened == [Third, Second, First]
    assert opened == []


@pytest.mark.parametrize("suppress, failing, told", (
    # The view fails: `failing` is None.
    (False, None, set(Phase)),
    (True, None, {Phase.COMMIT, Phase.AFTER_COMMIT}),
    # A service fails: those of the next phases are told.
    (False, Phase.DEFAULT,
     {Phase.COMMIT, Phase.AFTER_COMMIT, Phase.RELEASE}),
    (True, Phase.DEFAULT, {Phase.COMMIT, Phase.AFTER_COMMIT}),
    (False, Phase.COMMIT, {Phase.AFTER_COMMIT, Phase.RELEASE}),
    (True, Phase.COMMIT, {Phase.AFTER_COMMIT}),
    (False, Phase.AFTER_COMMIT, {Phase.RELEASE}),
    (True, Phase.AFTER_COMMIT, set()),
    (False, Phase.RELEASE, set()),
    (True, Phase.RELEASE, set()),
))
@pytest.mark.parametrize("order", (tuple(Phase), tuple(reversed(Phase))))
def test_who_is_told_about_an_error(
        registry, register, closed, suppress, failing, told, order):
    """With a service in each phase. `suppress` is the default of svcs."""
    error = ValueError()
    services = {phase: type(phase.name, (), {}) for phase in Phase}
    for phase, service in services.items():
        register(
            service, phase=phase, suppress_context_exit=suppress,
            fails_with=error if phase is failing else None)
    with pytest.raises(ValueError) as raised:
        with RequestContainer(registry) as container:
            container.get(*(services[phase] for phase in order))
            if failing is None:
                raise error
    assert raised.value is error
    # All are closed, in the order of the phases.
    assert closed == [
        (services[phase], error if phase in told else None)
        for phase in Phase]


@pytest.mark.parametrize("phase", (Phase.COMMIT, Phase.AFTER_COMMIT))
def test_error_within_a_phase(registry, register, closed, phase):
    """The one created before is told, the one created after was closed."""
    error = ValueError()
    register(First, phase=phase)
    register(Second, phase=phase, fails_with=error)
    register(Third, phase=phase)
    with pytest.raises(ValueError):
        with RequestContainer(registry) as container:
            container.get(First, Second, Third)
    assert closed == [(Third, None), (Second, None), (First, error)]


@pytest.mark.parametrize("phase", Phase)
def test_service_created_while_closing(registry, register, closed, phase):
    """It is closed too, even if its phase is over."""
    @closing(Phase.COMMIT)
    def factory(svcs_container: svcs.Container):
        yield First()
        svcs_container.get(Second)

    registry.register_factory(First, factory)
    register(Second, phase=phase)
    with RequestContainer(registry) as container:
        container.get(First)
    assert closed == [(Second, None)]


@pytest.mark.parametrize("phase, protected", [
    (None, False),
    (Phase.RELEASE, True),
])
def test_release_a_lock(registry, phase, protected):
    """The lock has to be held until the commit is over."""
    lock = Lock()
    held = []

    @contextmanager
    def locked():
        with lock:
            yield First()

    @closing(Phase.COMMIT)
    @contextmanager
    def commit():
        yield Second()
        held.append(lock.locked())

    if phase is not None:
        locked = closing(phase)(locked)
    registry.register_factory(First, locked)
    registry.register_factory(Second, commit)
    with RequestContainer(registry) as container:
        container.get(First, Second)
    assert held == [protected]
    assert not lock.locked()
