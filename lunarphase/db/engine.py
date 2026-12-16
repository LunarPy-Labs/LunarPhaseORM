import asyncio
import contextvars
import functools
import logging
import re
import sqlite3
import sys
import threading
import time
from contextlib import asynccontextmanager
from typing import (
    Any, AsyncIterator, Awaitable, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple, TypeVar, cast,
)
from urllib.parse import unquote, urlsplit

try:
    import aiosqlite
except ImportError:
    aiosqlite = None  # type: ignore[assignment]

try:
    import aiomysql
except ImportError:
    aiomysql = None  # type: ignore[assignment]

try:
    import asyncpg
except ImportError:
    asyncpg = None  # type: ignore[assignment]


def _dialect_from_url(url: str) -> str:
    """Map a database URL to a dialect name; unknown schemes are an error."""
    scheme = url.split(":", 1)[0].lower() if ":" in url else ""
    base = scheme.split("+", 1)[0]
    if base == "sqlite":
        return "sqlite"
    if base in ("postgres", "postgresql"):
        return "postgres"
    if base == "mysql":
        return "mysql"
    raise ValueError(
        f"Unsupported database URL {url!r}: expected a sqlite://, postgres(ql)://"
        " or mysql:// URL."
    )


class _Savepoint:
    """One nested ``transaction()`` block."""

    __slots__ = ("name", "foreign_writes")

    def __init__(self, name: str):
        self.name = name
        # Set when a statement from outside this block (another task) ran
        # while it was the innermost savepoint: rolling back to it would
        # undo that statement too.
        self.foreign_writes = False


#: The savepoint block the current task runs in (inherited by tasks it starts).
_current_savepoint: "contextvars.ContextVar[Optional[_Savepoint]]" = contextvars.ContextVar(
    "lunarphase_savepoint", default=None
)


class _Transaction:
    """Marker for an active transaction; holds the pinned connection and its
    open savepoints (innermost last).

    Hashable by identity, so it can also key per-transaction caches.
    """

    __slots__ = ("conn", "savepoints", "_counter", "doomed")

    def __init__(self, conn: Any):
        self.conn = conn
        self.savepoints: List[_Savepoint] = []
        self._counter = 0
        #: Why the transaction must roll back instead of committing, if it must.
        self.doomed: Optional[str] = None

    def note_statement(self) -> None:
        """Called before each statement while savepoints are open."""
        innermost = self.savepoints[-1]
        if _current_savepoint.get() is not innermost:
            innermost.foreign_writes = True

    def next_savepoint_name(self) -> str:
        self._counter += 1
        return f"lunarphase_sp_{self._counter}"


class _LoopLocalLock:
    """An asyncio.Lock that is recreated when used from a different event loop.

    Engines are often created at import time and then used from one or more
    ``asyncio.run()`` calls; a plain Lock would stay bound to the first loop.
    """

    def __init__(self):
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._lock: Optional[asyncio.Lock] = None

    def get(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._loop is not loop:
            self._loop = loop
            self._lock = asyncio.Lock()
        return self._lock


#: Every SQL statement an engine sends is logged here: at DEBUG level, or at
#: INFO for engines created with ``echo=True``.
sql_logger = logging.getLogger("lunarphase.sql")
_MAX_LOGGED_PARAMS = 500  # characters of the parameters' repr
logger = logging.getLogger("lunarphase")

# Statements a read replica may run: SELECT / WITH, without row locks.
_READ_SQL = re.compile(r"\s*(?:SELECT|WITH)\b", re.IGNORECASE)
_LOCKING_READ = re.compile(
    r"\bFOR\s+(?:NO\s+KEY\s+)?(?:UPDATE|SHARE|KEY\s+SHARE)\b|\bLOCK\s+IN\s+SHARE\s+MODE\b", re.IGNORECASE
)
#: Seconds a replica that could not be reached is left out before it is tried again.
REPLICA_RETRY_AFTER = 30.0


class PoolOptions(NamedTuple):
    """Connection pool settings of an engine (``None``: the driver's default)."""

    size: Optional[int] = None
    min_size: Optional[int] = None
    recycle: Optional[float] = None
    connect_timeout: Optional[float] = None
    connect_args: Dict[str, Any] = {}


def _pool_options(
    pool_size: Any, pool_min_size: Any, pool_recycle: Any, connect_timeout: Any, connect_args: Any
) -> PoolOptions:
    def integer(name: str, value: Any, minimum: int) -> Optional[int]:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise ValueError(f"{name} must be an integer of at least {minimum}, got {value!r}")
        return value

    def seconds(name: str, value: Any) -> Optional[float]:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise ValueError(f"{name} must be a positive number of seconds, got {value!r}")
        return float(value)

    size = integer("pool_size", pool_size, 1)
    min_size = integer("pool_min_size", pool_min_size, 0)
    if size is not None and min_size is not None and min_size > size:
        raise ValueError(f"pool_min_size ({min_size}) cannot exceed pool_size ({size})")
    if connect_args is not None and not isinstance(connect_args, dict):
        raise TypeError(f"connect_args must be a dict, got {connect_args!r}")
    return PoolOptions(size, min_size, seconds("pool_recycle", pool_recycle),
                       seconds("connect_timeout", connect_timeout), dict(connect_args or {}))


def _redact(url: str) -> str:
    """A database URL without credentials, for messages."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host += f":{parts.port}"
    return f"{parts.scheme}://{host}{parts.path}"


class _PrimaryScope:
    """``with engine.primary():`` / ``async with engine.primary():``"""

    __slots__ = ("_var", "_token")

    def __init__(self, var: "contextvars.ContextVar[bool]"):
        self._var = var
        self._token: Optional[contextvars.Token] = None

    def __enter__(self) -> "_PrimaryScope":
        self._token = self._var.set(True)
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._token is not None:
            self._var.reset(self._token)
            self._token = None

    async def __aenter__(self) -> "_PrimaryScope":
        return self.__enter__()

    async def __aexit__(self, *exc: Any) -> None:
        self.__exit__()


def _enable_echo_output() -> None:
    """Make ``echo=True`` visible without any logging configuration (like SQLAlchemy)."""
    if sql_logger.level == logging.NOTSET or sql_logger.level > logging.INFO:
        sql_logger.setLevel(logging.INFO)
    if not sql_logger.handlers and not logging.getLogger().handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("[lunarphase.sql] %(message)s"))
        sql_logger.addHandler(handler)


class DatabaseEngine:
    """Base Async Database Engine abstraction."""

    _echo = False  # also for subclasses that do not call __init__
    _replicas: "List[DatabaseEngine]" = []
    _log_prefix = ""
    pool_options = PoolOptions()

    def __init__(
        self,
        url: str,
        echo: bool = False,
        *,
        pool_size: Optional[int] = None,
        pool_min_size: Optional[int] = None,
        pool_recycle: Optional[float] = None,
        connect_timeout: Optional[float] = None,
        connect_args: Optional[Dict[str, Any]] = None,
        replicas: Optional[Sequence[str]] = None,
        sticky: bool = True,
    ):
        self.url = url
        self.echo = echo
        self.dialect = self._parse_dialect(url)
        self.pool_options = _pool_options(pool_size, pool_min_size, pool_recycle, connect_timeout, connect_args)
        # Per-engine: which transaction (if any) the current task runs in.
        self._tx_var: contextvars.ContextVar[Optional[_Transaction]] = contextvars.ContextVar(
            f"lunarphase_tx_{id(self)}", default=None
        )
        #: After a write, reads of the same task go to the primary (read-your-writes).
        self.sticky = bool(sticky)
        self._wrote_var: contextvars.ContextVar[bool] = contextvars.ContextVar(
            f"lunarphase_wrote_{id(self)}", default=False
        )
        self._primary_var: contextvars.ContextVar[bool] = contextvars.ContextVar(
            f"lunarphase_primary_{id(self)}", default=False
        )
        if isinstance(replicas, str):
            raise TypeError("replicas must be a list of URLs, not one string")
        self._replicas = []
        for number, replica_url in enumerate(replicas or (), start=1):
            if _dialect_from_url(replica_url) != self.dialect:
                raise ValueError(f"replica {_redact(replica_url)} is not a {self.dialect} database")
            replica = type(self)(
                replica_url, echo=echo, pool_size=pool_size, pool_min_size=pool_min_size,
                pool_recycle=pool_recycle, connect_timeout=connect_timeout, connect_args=connect_args,
            )
            replica._log_prefix = f"[replica {number}] "
            self._replicas.append(replica)
        self._next_replica = 0
        self._replica_down_until = [0.0] * len(self._replicas)

    def _parse_dialect(self, url: str) -> str:
        return _dialect_from_url(url)

    @property
    def echo(self) -> bool:
        """Log every statement at INFO level (shown on stdout unless logging is configured)."""
        return self._echo

    @echo.setter
    def echo(self, value: bool) -> None:
        self._echo = bool(value)
        if self._echo:
            _enable_echo_output()

    def _log_sql(self, sql: str, params: Sequence[Any] = ()) -> None:
        if self._echo:
            level = logging.INFO
        elif sql_logger.isEnabledFor(logging.DEBUG):
            level = logging.DEBUG
        else:
            return
        if self._log_prefix:
            sql = self._log_prefix + sql
        if params:
            shown = repr(tuple(params))
            if len(shown) > _MAX_LOGGED_PARAMS:
                shown = shown[:_MAX_LOGGED_PARAMS] + " ...)"
            sql_logger.log(level, "%s  %s", sql, shown)
        else:
            sql_logger.log(level, "%s", sql)

    # ------------------------------------------------------------------
    # Read replicas
    # ------------------------------------------------------------------
    @property
    def replicas(self) -> Tuple["DatabaseEngine", ...]:
        """The read replica engines (empty without ``replicas=``)."""
        return tuple(self._replicas)

    def primary(self) -> _PrimaryScope:
        """Send every statement of the block to the primary database:
        ``with engine.primary():`` or ``async with engine.primary():``."""
        return _PrimaryScope(self._primary_var)

    def _note_write(self) -> None:
        if self._replicas and self.sticky:
            self._wrote_var.set(True)

    def _route(self, sql: str) -> "Optional[DatabaseEngine]":
        """The replica for a statement, or None for the primary.

        Only called when the engine has replicas.
        """
        if _READ_SQL.match(sql) is None or _LOCKING_READ.search(sql) is not None:
            self._note_write()
            return None
        if self._tx_var.get() is not None or self._primary_var.get() or (self.sticky and self._wrote_var.get()):
            return None
        return self._pick_replica()

    def _pick_replica(self) -> "Optional[DatabaseEngine]":
        """The next replica in turn that is not marked unreachable (None if all are)."""
        now = time.monotonic()
        count = len(self._replicas)
        for _ in range(count):
            index = self._next_replica
            self._next_replica = (index + 1) % count
            if self._replica_down_until[index] <= now:
                return self._replicas[index]
        return None

    async def _read_on_replica(self, replica: "Optional[DatabaseEngine]", method: str, sql: str, params: tuple) -> Any:
        """Run a read on ``replica``; on a connection error try the next one, then the primary."""
        while replica is not None:
            try:
                return await getattr(replica, method)(sql, params)
            except Exception as exc:
                if not replica._is_connection_error(exc):
                    raise
                index = self._replicas.index(replica)
                self._replica_down_until[index] = time.monotonic() + REPLICA_RETRY_AFTER
                logger.warning(
                    "Read replica %s could not be reached (%s: %s); leaving it out for %.0f s",
                    _redact(replica.url), type(exc).__name__, exc, REPLICA_RETRY_AFTER,
                )
                replica = self._pick_replica()
        token = self._primary_var.set(True)
        try:
            return await getattr(self, method)(sql, params)
        finally:
            self._primary_var.reset(token)

    def _is_connection_error(self, exc: BaseException) -> bool:
        """Whether ``exc`` means the database could not be reached (so a read may go elsewhere)."""
        return isinstance(exc, (OSError, asyncio.TimeoutError))

    async def __aenter__(self) -> "DatabaseEngine":
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.disconnect()

    async def connect(self):
        raise NotImplementedError

    async def disconnect(self):
        raise NotImplementedError

    # ------------------------------------------------------------------
    # Transactions
    # ------------------------------------------------------------------
    def in_transaction(self) -> bool:
        return self._tx_var.get() is not None

    def transaction_token(self) -> Optional[_Transaction]:
        """The active transaction of the current task, or None."""
        return self._tx_var.get()

    @asynccontextmanager
    async def transaction(self, savepoint: bool = True) -> AsyncIterator["DatabaseEngine"]:
        """Run the enclosed queries atomically.

        Every query issued by this task (and tasks it spawns) inside the block
        uses one pinned connection. Leaving the block commits; an exception
        rolls back and propagates.

        A nested ``transaction()`` is a savepoint: an exception rolls back only
        the nested block's changes (the outer transaction can go on if the
        exception is caught). ``savepoint=False`` joins the outer transaction
        instead, which saves two statements.
        """
        tx = self._tx_var.get()
        if tx is not None:
            if not savepoint:
                yield self
                return
            async with self._savepoint(tx):
                yield self
            return
        async with self._begin() as conn:
            tx = _Transaction(conn)
            token = self._tx_var.set(tx)
            sp_token = _current_savepoint.set(None)
            self._log_sql("BEGIN")
            try:
                yield self
                if tx.doomed:
                    raise RuntimeError(f"transaction rolled back: {tx.doomed}")
            except BaseException:
                self._log_sql("ROLLBACK")
                raise
            finally:
                _current_savepoint.reset(sp_token)
                self._tx_var.reset(token)
            self._log_sql("COMMIT")

    @asynccontextmanager
    async def _savepoint(self, tx: _Transaction) -> AsyncIterator[None]:
        savepoint = _Savepoint(tx.next_savepoint_name())
        await self.execute(f"SAVEPOINT {savepoint.name}")
        tx.savepoints.append(savepoint)
        token = _current_savepoint.set(savepoint)
        try:
            yield
        except BaseException:
            await self._end_savepoint(tx, savepoint, failed=True)
            raise
        else:
            await self._end_savepoint(tx, savepoint, failed=False)
        finally:
            _current_savepoint.reset(token)

    async def _end_savepoint(self, tx: _Transaction, savepoint: _Savepoint, failed: bool) -> None:
        stack = tx.savepoints
        innermost = stack[-1] is savepoint
        try:
            if not innermost:
                # A concurrent task opened a savepoint inside this one and has
                # not finished. Releasing ours would release theirs too, and
                # rolling back would undo their work: leave it to COMMIT.
                if failed:
                    tx.doomed = "a nested transaction failed while another task's nested transaction was open"
                return
            if failed:
                if savepoint.foreign_writes:
                    # Another task wrote inside this block: rolling back to the
                    # savepoint would undo its writes as well.
                    tx.doomed = "a nested transaction failed after another task wrote inside it"
                    return
                await self.execute(f"ROLLBACK TO SAVEPOINT {savepoint.name}")
            await self.execute(f"RELEASE SAVEPOINT {savepoint.name}")
        except BaseException:
            tx.doomed = tx.doomed or f"could not end savepoint {savepoint.name}"
            if not failed:
                raise
        finally:
            index = stack.index(savepoint)
            del stack[index]
            if savepoint.foreign_writes and index > 0:
                stack[index - 1].foreign_writes = True  # its statements now belong to the enclosing block

    def _begin(self):
        """Async context manager yielding a connection inside BEGIN..COMMIT."""
        raise NotImplementedError

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    async def fetch_all(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def fetch_one(self, sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        rows = await self.fetch_all(sql, params)
        return rows[0] if rows else None

    async def fetch_rows(self, sql: str, params: tuple = ()) -> Tuple[Tuple[str, ...], Sequence[Any]]:
        """``(column_names, rows)`` with index-accessible rows, without building a
        dict per row. Used internally to hydrate models; engines override it with
        their driver's native rows."""
        rows = await self.fetch_all(sql, params)
        columns = tuple(rows[0].keys()) if rows else ()
        return columns, [tuple(row.values()) for row in rows]

    async def execute(self, sql: str, params: tuple = ()) -> Any:
        raise NotImplementedError

    async def execute_insert(self, sql: str, params: tuple = (), pk_name: str = "id") -> Any:
        raise NotImplementedError

    async def execute_many(self, sql: str, param_sets: Sequence[tuple]) -> None:
        """Run one statement once per parameter tuple, as fast as the driver allows
        (SQLite and PostgreSQL send them together). Engines without a faster way
        run them one by one."""
        for params in param_sets:
            await self.execute(sql, params)

    def _log_many(self, sql: str, param_sets: Sequence[tuple]) -> None:
        if self._echo or sql_logger.isEnabledFor(logging.DEBUG):
            self._log_sql(f"{sql}  -- {len(param_sets)} parameter sets")


def _make_worker_daemon(conn: Any) -> None:
    """Mark an unstarted aiosqlite worker thread as a daemon thread.

    aiosqlite >= 0.22 runs each connection on a non-daemon thread that only
    stops when the connection is closed or garbage-collected. An engine still
    referenced at interpreter exit (e.g. the global default engine) would
    otherwise block shutdown forever. With autocommit there is no buffered
    work to lose; an interrupted transaction is rolled back by SQLite.
    """
    thread = conn if isinstance(conn, threading.Thread) else getattr(conn, "_thread", None)
    if isinstance(thread, threading.Thread) and not thread.is_alive():
        thread.daemon = True


def _sqlite_path(url: str) -> str:
    match = re.match(r"^sqlite(?:\+\w+)?://(.*)$", url, re.IGNORECASE)
    if not match:
        raise ValueError(f"Invalid SQLite URL {url!r}")
    rest = match.group(1)
    if rest in ("", "/", ":memory:", "/:memory:"):
        return ":memory:"
    # sqlite:///relative.db -> relative.db ; sqlite:////abs/path.db -> /abs/path.db
    return rest[1:] if rest.startswith("/") else rest


# Run inside aiosqlite's worker thread: execute, read the result and close the
# cursor in one call. Going through aiosqlite's Cursor API instead costs one
# thread round trip per step (execute, fetchall, close), ~40 us each.
def _sqlite_rows(db: Any, sql: str, params: tuple) -> Tuple[Tuple[str, ...], List[Any]]:
    cursor = db.execute(sql, params)
    try:
        rows = cursor.fetchall()  # sqlite3.Row: index-accessible
        columns = tuple(d[0] for d in cursor.description) if cursor.description else ()
        return columns, rows
    finally:
        cursor.close()


def _sqlite_dicts(db: Any, sql: str, params: tuple) -> List[Dict[str, Any]]:
    columns, rows = _sqlite_rows(db, sql, params)
    return [dict(zip(columns, row)) for row in rows]


def _sqlite_rowcount(db: Any, sql: str, params: tuple) -> int:
    cursor = db.execute(sql, params)
    try:
        return cursor.rowcount
    finally:
        cursor.close()


def _sqlite_lastrowid(db: Any, sql: str, params: tuple) -> Any:
    cursor = db.execute(sql, params)
    try:
        return cursor.lastrowid
    finally:
        cursor.close()


def _sqlite_executemany(db: Any, sql: str, param_sets: Any) -> int:
    cursor = db.executemany(sql, param_sets)
    try:
        return cursor.rowcount
    finally:
        cursor.close()


class SQLiteEngine(DatabaseEngine):
    def __init__(self, url: str, echo: bool = False, **options: Any):
        super().__init__(url, echo=echo, **options)  # pool settings do not apply: one connection
        self.db_path = _sqlite_path(url)
        self._conn: Optional["aiosqlite.Connection"] = None
        # SQLite uses one shared connection; this lock keeps other tasks'
        # queries out of an open transaction.
        self._lock = _LoopLocalLock()
        self._connect_lock = _LoopLocalLock()

    async def connect(self):
        if self._conn is not None:
            return
        if aiosqlite is None:
            raise ImportError("aiosqlite package is required for SQLite support. Install it with 'pip install aiosqlite'.")
        async with self._connect_lock.get():
            if self._conn is not None:
                return
            connect_args = dict(self.pool_options.connect_args)
            if "isolation_level" in connect_args:
                raise ValueError("connect_args: isolation_level is managed by LunarPhaseORM (autocommit)")
            # isolation_level=None: autocommit, transactions are explicit BEGINs.
            pending = aiosqlite.connect(self.db_path, isolation_level=None, **connect_args)
            _make_worker_daemon(pending)
            conn = await pending
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA foreign_keys = ON;")
            self._conn = conn

    async def disconnect(self):
        if self._conn:
            conn, self._conn = self._conn, None
            await conn.close()
        for replica in self._replicas:
            await replica.disconnect()

    def _is_connection_error(self, exc: BaseException) -> bool:
        if isinstance(exc, sqlite3.OperationalError) and "unable to open database file" in str(exc):
            return True
        return super()._is_connection_error(exc)

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[Any]:
        tx = self._tx_var.get()
        if tx is not None:
            if tx.savepoints:
                tx.note_statement()
            yield tx.conn
            return
        await self.connect()
        async with self._lock.get():
            yield self._conn

    @staticmethod
    async def _call(conn: Any, worker: Any, sql: str, params: Any) -> Any:
        """Run ``worker(sqlite3_connection, sql, params)`` in one thread round trip
        (``params`` is a sequence of tuples for ``_sqlite_executemany``)."""
        run_in_thread = getattr(conn, "_execute", None)
        db = getattr(conn, "_conn", None)
        if run_in_thread is not None and db is not None:
            return await run_in_thread(worker, db, sql, params)
        # aiosqlite without these internals: the public (slower) cursor API.
        if worker is _sqlite_executemany:
            async with conn.executemany(sql, params) as cursor:
                return cursor.rowcount
        async with conn.execute(sql, params) as cursor:
            if worker is _sqlite_rowcount:
                return cursor.rowcount
            if worker is _sqlite_lastrowid:
                return cursor.lastrowid
            rows = await cursor.fetchall()
            columns = tuple(d[0] for d in cursor.description) if cursor.description else ()
            if worker is _sqlite_dicts:
                return [dict(zip(columns, row)) for row in rows]
            return columns, rows

    @asynccontextmanager
    async def _begin(self) -> AsyncIterator[Any]:
        await self.connect()
        async with self._lock.get():
            conn = self._conn
            await self._call(conn, _sqlite_rowcount, "BEGIN", ())
            try:
                yield conn
            except BaseException:
                await self._call(conn, _sqlite_rowcount, "ROLLBACK", ())
                raise
            try:
                await self._call(conn, _sqlite_rowcount, "COMMIT", ())
            except BaseException:
                await self._call(conn, _sqlite_rowcount, "ROLLBACK", ())
                raise

    async def fetch_all(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        if self._replicas:
            replica = self._route(sql)
            if replica is not None:
                return await self._read_on_replica(replica, 'fetch_all', sql, params)
        self._log_sql(sql, params)
        async with self._connection() as conn:
            return await self._call(conn, _sqlite_dicts, sql, params)

    async def fetch_rows(self, sql: str, params: tuple = ()) -> Tuple[Tuple[str, ...], Sequence[Any]]:
        if self._replicas:
            replica = self._route(sql)
            if replica is not None:
                return await self._read_on_replica(replica, 'fetch_rows', sql, params)
        self._log_sql(sql, params)
        async with self._connection() as conn:
            return await self._call(conn, _sqlite_rows, sql, params)

    async def execute(self, sql: str, params: tuple = ()) -> Any:
        if self._replicas:
            self._note_write()
        self._log_sql(sql, params)
        async with self._connection() as conn:
            return await self._call(conn, _sqlite_rowcount, sql, params)

    async def execute_insert(self, sql: str, params: tuple = (), pk_name: str = "id") -> Any:
        if self._replicas:
            self._note_write()
        self._log_sql(sql, params)
        async with self._connection() as conn:
            return await self._call(conn, _sqlite_lastrowid, sql, params)

    async def execute_many(self, sql: str, param_sets: Sequence[tuple]) -> None:
        if not param_sets:
            return
        if self._replicas:
            self._note_write()
        self._log_many(sql, param_sets)
        async with self._connection() as conn:
            await self._call(conn, _sqlite_executemany, sql, param_sets)  # one thread round trip


# SQL tokens that may contain a "?" that is not a placeholder: string
# literals, quoted identifiers and comments.
_QUOTED = r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|`(?:[^`]|``)*`|--[^\n]*|/\*.*?\*/"
_PG_TOKENS = re.compile(rf"{_QUOTED}|\?", re.DOTALL)
_MYSQL_TOKENS = re.compile(rf"{_QUOTED}|%s|%|\?", re.DOTALL)


def _to_mysql_paramstyle(sql: str) -> str:
    """Convert ``?`` placeholders to ``%s`` and escape literal ``%`` as ``%%``.

    ``?`` inside string literals, quoted identifiers and comments is left
    alone; ``%`` is escaped everywhere because the driver %-formats the
    whole statement. Existing ``%s`` placeholders are kept.
    """
    def replace(match: "re.Match[str]") -> str:
        token = match.group()
        if token == "?" or token == "%s":
            return "%s"
        return token.replace("%", "%%")

    return _MYSQL_TOKENS.sub(replace, sql)


def _to_postgres_paramstyle(sql: str) -> str:
    """Convert ``?`` placeholders to ``$1``, ``$2``, ... outside literals and comments."""
    count = 0

    def replace(match: "re.Match[str]") -> str:
        nonlocal count
        if match.group() != "?":
            return match.group()
        count += 1
        return f"${count}"

    return _PG_TOKENS.sub(replace, sql)


class MySQLEngine(DatabaseEngine):
    def __init__(self, url: str, echo: bool = False, **options: Any):
        super().__init__(url, echo=echo, **options)
        # URL format: mysql[+driver]://user:password@host:port/database
        # Credentials may be percent-encoded (e.g. p%40ss for p@ss).
        parts = urlsplit(url)
        self.host = parts.hostname or "localhost"
        self.port = parts.port or 3306
        self.user = unquote(parts.username) if parts.username else "root"
        self.password = unquote(parts.password) if parts.password else ""
        self.db = unquote(parts.path.lstrip("/"))
        self._pool: Any = None  # created by connect()

    async def connect(self):
        if not self._pool:
            if aiomysql is None:
                raise ImportError("aiomysql is required for MySQL support. Install it with 'pip install \"lunarphase-orm[mysql]\"'.")
            from pymysql.constants import CLIENT  # installed with aiomysql

            options = self.pool_options
            kwargs = dict(options.connect_args)
            managed = sorted({"host", "port", "user", "password", "db", "autocommit"} & set(kwargs))
            if managed:
                raise ValueError(f"connect_args: {', '.join(managed)} come from the URL / LunarPhaseORM")
            if options.size is not None:
                kwargs["maxsize"] = options.size  # aiomysql's default minsize (1) always fits
            if options.min_size is not None:
                kwargs["minsize"] = options.min_size
            if options.recycle is not None:
                kwargs["pool_recycle"] = options.recycle
            if options.connect_timeout is not None:
                kwargs["connect_timeout"] = options.connect_timeout
            # UPDATE reports the rows it matched, not only those whose value
            # changed, as SQLite and PostgreSQL do.
            kwargs["client_flag"] = kwargs.get("client_flag", 0) | CLIENT.FOUND_ROWS
            self._pool = await aiomysql.create_pool(
                host=self.host,
                port=self.port,
                user=self.user,
                password=self.password,
                db=self.db,
                autocommit=True,
                **kwargs,
            )

    async def disconnect(self):
        if self._pool:
            self._pool.close()
            await self._pool.wait_closed()
            self._pool = None
        for replica in self._replicas:
            await replica.disconnect()

    # Client errors for an unreachable server, a lost connection and too many connections.
    _CONNECTION_ERRORS = frozenset({1040, 1053, 2002, 2003, 2005, 2006, 2013})

    def _is_connection_error(self, exc: BaseException) -> bool:
        import pymysql

        if isinstance(exc, pymysql.err.OperationalError) and exc.args and exc.args[0] in self._CONNECTION_ERRORS:
            return True
        return super()._is_connection_error(exc)

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[Any]:
        tx = self._tx_var.get()
        if tx is not None:
            if tx.savepoints:
                tx.note_statement()
            yield tx.conn
            return
        await self.connect()
        async with self._pool.acquire() as conn:
            yield conn

    @asynccontextmanager
    async def _begin(self) -> AsyncIterator[Any]:
        await self.connect()
        async with self._pool.acquire() as conn:
            await conn.begin()
            try:
                yield conn
            except BaseException:
                await conn.rollback()
                raise
            await conn.commit()

    async def _run(self, cur: Any, sql: str, params: tuple) -> Any:
        if params:
            sql = _to_mysql_paramstyle(sql)
            self._log_sql(sql, params)
            return await cur.execute(sql, params)
        # Without parameters the driver does no %-formatting, so SQL is sent verbatim.
        self._log_sql(sql)
        return await cur.execute(sql)

    async def fetch_all(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        if self._replicas:
            replica = self._route(sql)
            if replica is not None:
                return await self._read_on_replica(replica, 'fetch_all', sql, params)
        async with self._connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await self._run(cur, sql, params)
                rows = await cur.fetchall()
                return list(rows)

    async def fetch_rows(self, sql: str, params: tuple = ()) -> Tuple[Tuple[str, ...], Sequence[Any]]:
        if self._replicas:
            replica = self._route(sql)
            if replica is not None:
                return await self._read_on_replica(replica, 'fetch_rows', sql, params)
        async with self._connection() as conn:
            async with conn.cursor() as cur:  # plain cursor: tuples
                await self._run(cur, sql, params)
                rows = await cur.fetchall()
                columns = tuple(d[0] for d in cur.description) if cur.description else ()
                return columns, rows

    async def execute(self, sql: str, params: tuple = ()) -> Any:
        if self._replicas:
            self._note_write()
        async with self._connection() as conn:
            async with conn.cursor() as cur:
                return await self._run(cur, sql, params)

    async def execute_insert(self, sql: str, params: tuple = (), pk_name: str = "id") -> Any:
        if self._replicas:
            self._note_write()
        async with self._connection() as conn:
            async with conn.cursor() as cur:
                await self._run(cur, sql, params)
                return cur.lastrowid

    async def execute_many(self, sql: str, param_sets: Sequence[tuple]) -> None:
        # aiomysql folds INSERTs into one statement; other statements still
        # run one at a time (Model.bulk_update() uses CASE statements instead).
        if not param_sets:
            return
        if self._replicas:
            self._note_write()
        sql = _to_mysql_paramstyle(sql)
        self._log_many(sql, param_sets)
        async with self._connection() as conn:
            async with conn.cursor() as cur:
                await cur.executemany(sql, list(param_sets))


class PostgresEngine(DatabaseEngine):
    def __init__(self, url: str, echo: bool = False, **options: Any):
        super().__init__(url, echo=echo, **options)
        # asyncpg only understands postgres:// and postgresql:// schemes.
        self.dsn = re.sub(r"^postgres(?:ql)?\+\w+://", "postgresql://", url, flags=re.IGNORECASE)
        self._pool: Any = None  # created by connect()

    async def connect(self):
        if not self._pool:
            if asyncpg is None:
                raise ImportError("asyncpg is required for PostgreSQL support. Install it with 'pip install \"lunarphase-orm[postgres]\"'.")
            options = self.pool_options
            kwargs = dict(options.connect_args)
            if "dsn" in kwargs:
                raise ValueError("connect_args: dsn comes from the URL")
            if options.size is not None:
                kwargs["max_size"] = options.size
                kwargs["min_size"] = min(10, options.size)  # asyncpg's default, kept within the size
            if options.min_size is not None:
                kwargs["min_size"] = options.min_size
            if options.recycle is not None:
                kwargs["max_inactive_connection_lifetime"] = options.recycle
            if options.connect_timeout is not None:
                kwargs["timeout"] = options.connect_timeout
            self._pool = await asyncpg.create_pool(self.dsn, **kwargs)

    async def disconnect(self):
        if self._pool:
            await self._pool.close()
            self._pool = None
        for replica in self._replicas:
            await replica.disconnect()

    def _is_connection_error(self, exc: BaseException) -> bool:
        errors = asyncpg.exceptions
        if isinstance(exc, (errors.PostgresConnectionError, errors.CannotConnectNowError,
                            errors.TooManyConnectionsError)):
            return True
        return super()._is_connection_error(exc)

    def _convert_placeholders(self, sql: str) -> str:
        return _to_postgres_paramstyle(sql)

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[Any]:
        tx = self._tx_var.get()
        if tx is not None:
            if tx.savepoints:
                tx.note_statement()
            yield tx.conn
            return
        await self.connect()
        async with self._pool.acquire() as conn:
            yield conn

    @asynccontextmanager
    async def _begin(self) -> AsyncIterator[Any]:
        await self.connect()
        async with self._pool.acquire() as conn:
            tr = conn.transaction()
            await tr.start()
            try:
                yield conn
            except BaseException:
                await tr.rollback()
                raise
            await tr.commit()

    async def fetch_all(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        if self._replicas:
            replica = self._route(sql)
            if replica is not None:
                return await self._read_on_replica(replica, 'fetch_all', sql, params)
        sql_conv = self._convert_placeholders(sql)
        self._log_sql(sql_conv, params)
        async with self._connection() as conn:
            records = await conn.fetch(sql_conv, *params)
            return [dict(r) for r in records]

    async def fetch_rows(self, sql: str, params: tuple = ()) -> Tuple[Tuple[str, ...], Sequence[Any]]:
        if self._replicas:
            replica = self._route(sql)
            if replica is not None:
                return await self._read_on_replica(replica, 'fetch_rows', sql, params)
        sql_conv = self._convert_placeholders(sql)
        self._log_sql(sql_conv, params)
        async with self._connection() as conn:
            records = await conn.fetch(sql_conv, *params)  # asyncpg.Record: index-accessible
        columns = tuple(records[0].keys()) if records else ()
        return columns, records

    async def execute(self, sql: str, params: tuple = ()) -> Any:
        if self._replicas:
            self._note_write()
        sql_conv = self._convert_placeholders(sql)
        self._log_sql(sql_conv, params)
        async with self._connection() as conn:
            return await conn.execute(sql_conv, *params)

    async def execute_insert(self, sql: str, params: tuple = (), pk_name: str = "id") -> Any:
        if self._replicas:
            self._note_write()
        sql_conv = self._convert_placeholders(sql)
        if "RETURNING" not in sql_conv.upper():
            sql_conv = f"{sql_conv.rstrip().rstrip(';')} RETURNING {pk_name}"
        self._log_sql(sql_conv, params)
        async with self._connection() as conn:
            row = await conn.fetchrow(sql_conv, *params)
        if row is None:
            return None
        try:
            return row[pk_name]
        except KeyError:
            return None

    async def execute_many(self, sql: str, param_sets: Sequence[tuple]) -> None:
        if not param_sets:
            return
        if self._replicas:
            self._note_write()
        sql_conv = self._convert_placeholders(sql)
        self._log_many(sql_conv, param_sets)
        async with self._connection() as conn:
            await conn.executemany(sql_conv, param_sets)  # pipelined: no round trip per row


_default_engine: Optional[DatabaseEngine] = None


def set_engine(engine: Optional[DatabaseEngine]):
    global _default_engine
    _default_engine = engine


def get_engine() -> DatabaseEngine:
    if _default_engine is None:
        raise RuntimeError(
            "No database engine configured. Call lunarphase.create_engine(url) "
            "(or set_engine(engine)) before running queries."
        )
    return _default_engine


def _peek_engine() -> Optional[DatabaseEngine]:
    """The default engine if one is configured, without raising."""
    return _default_engine


_F = TypeVar("_F", bound=Callable[..., Awaitable[Any]])


def on_primary(func: _F) -> _F:
    """Decorator: the default engine sends every statement of ``func`` to the
    primary database, never to a read replica (migrations read the schema and
    their own bookkeeping, which must not lag behind)."""
    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        engine = _default_engine
        if engine is None or not engine._replicas:
            return await func(*args, **kwargs)
        with engine.primary():
            return await func(*args, **kwargs)

    return cast(_F, wrapper)


def create_engine(
    url: str,
    echo: bool = False,
    *,
    pool_size: Optional[int] = None,
    pool_min_size: Optional[int] = None,
    pool_recycle: Optional[float] = None,
    connect_timeout: Optional[float] = None,
    connect_args: Optional[Dict[str, Any]] = None,
    replicas: Optional[Sequence[str]] = None,
    sticky: bool = True,
) -> DatabaseEngine:
    """Create the engine for ``url`` and make it the default one.

    * ``echo=True`` logs every SQL statement and its parameters (see ``sql_logger``).
    * ``pool_size`` / ``pool_min_size``: most / fewest open connections
      (PostgreSQL and MySQL; SQLite uses one connection).
    * ``pool_recycle``: seconds after which connections are replaced. MySQL:
      connections older than this (keep it below ``wait_timeout``);
      PostgreSQL: connections idle for this long.
    * ``connect_timeout``: seconds to wait for a new connection.
    * ``connect_args``: more keyword arguments for the driver
      (``asyncpg.create_pool``, ``aiomysql.create_pool``, ``aiosqlite.connect``).
    * ``replicas``: URLs of read replicas. ``SELECT`` statements outside a
      transaction go to them in turn; everything else goes to ``url``. With
      ``sticky`` (the default), a task's reads go to ``url`` once it has written.
    """
    dialect = _dialect_from_url(url)
    engine_class: type = SQLiteEngine if dialect == "sqlite" else MySQLEngine if dialect == "mysql" else PostgresEngine
    engine: DatabaseEngine = engine_class(
        url, echo=echo, pool_size=pool_size, pool_min_size=pool_min_size, pool_recycle=pool_recycle,
        connect_timeout=connect_timeout, connect_args=connect_args, replicas=replicas, sticky=sticky,
    )
    set_engine(engine)
    return engine
